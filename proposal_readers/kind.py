"""What a kind of proposal must supply for the readers' stage (``proposal_readers.run``).

The stage itself is the same for every kind: groups, prompts, calls, the check of an answer's
ids, the owner's rule (``proposal_readers.rule``), the merge into the site's reviews file. A
``Kind`` says the rest:

- what the readers are told: its brief (``briefs/<name>.md``), the ``instructions`` of the model
  whose proposals they judge, the ``schema`` of their answer and what else must hold of one entry
  (``entry_problem``);
- what they are shown and what they judge: ``ProposalsNow.packet``, a page's files, its block in
  the user message (``Packet.parts``) and its ITEMS (an item can be a whole proposal, as a
  language edit is, or a part of one), and ``ProposalsNow.shared``, what stands before the pages;
- what the orchestrator reads himself: ``own_statuses``, ``shown`` and ``said``, and what his
  answers count for (``readings``);
- how the reviews look on the site: ``published``, checked by the site's own checker;
- what the outcome MEANS: ``decision`` (a ``Decision``): what it still needs of the orchestrator
  beyond the rule, the reviews it writes, and what becomes of the items that pass and of those
  that do not;
- how a real decision is verified: ``verify``.

``proposal_readers.proposal_decisions`` holds the reviews and decisions of a kind whose items are
whole proposals and whose leftovers wait for the owner with the orchestrator's pick.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple

from page_engine.fixes.fixes_file import PROPOSED, page_proposals
from page_engine.runs.fix_store import FixStore, Proposals
from page_engine.runs.page_files import PageFiles
from proposal_readers.panel import READERS_CONFIG
from proposal_readers.round import Round
from proposal_readers.rule import Readings
from utils.paths import step_path

_BRIEFS = Path(__file__).parent / "briefs"
# A part of a reviews file: ``{page id: {proposal id: {of, reviews}}}``.
ReviewPages = dict[str, dict[str, Any]]


def page_of(item_id: str) -> str:
    """The page of a proposal or an item, by its id (``<page id>:...``)."""
    return item_id.partition(":")[0]


def reason(problem: str) -> str:
    """Why a proposal does not fit its page, for a log: without what follows the first colon,
    which can quote the page."""
    return problem.partition(":")[0]


class Part(NamedTuple):
    """One part of what the readers are shown of a page: its ``tag`` in the user message, the
    ending of its file (``groups/G<nn>/<page>.<ending>``) and its ``text``."""

    tag: str
    ending: str
    text: str


@dataclass(frozen=True)
class Packet:
    """What the readers are shown of one page (``article``, and ``edits``: its proposals as
    text), its ``items`` (``{item id: {page, ...}}``) and its ``words``."""

    page_id: str
    article: str
    edits: str
    items: dict[str, dict[str, Any]]
    words: int

    def parts(self) -> list[Part]:
        """The parts of the page's block in the user message, in order."""
        return [Part("article", "page.md", self.article), Part("edits", "edits.md", self.edits)]


class ProposalsNow(ABC):
    """The pages and their still-proposed proposals of one kind, as they are now."""

    def __init__(self, name: str, files: PageFiles) -> None:
        self.name = name
        self.files = files
        self.wiki = files.load()

    def waiting(self, page_id: str) -> dict[str, dict[str, Any]]:
        """The page's still-proposed proposals, by id."""
        return {proposal["id"]: proposal
                for proposal in page_proposals(self.wiki.fixes, page_id, self.name)
                if proposal["status"] == PROPOSED}

    def pages(self) -> dict[str, list[dict[str, Any]]]:
        """Every page with a still-proposed proposal, and those proposals."""
        found = {page_id: list(self.waiting(page_id).values())
                 for page_id in self.wiki.fixes["pages"]}
        return {page_id: proposals for page_id, proposals in found.items() if proposals}

    def shared(self) -> dict[str, str]:
        """What every group is shown before its pages, by tag (nothing)."""
        return {}

    @abstractmethod
    def packet(self, page_id: str, proposals: Sequence[Mapping[str, Any]]) -> Packet:
        """What the readers are shown of ``proposals`` on the page."""

    @abstractmethod
    def problem(self, proposal: Mapping[str, Any]) -> str:
        """Why ``proposal`` cannot be accepted alone on its page now, in English (``""``: it
        can)."""

    @abstractmethod
    def reader_version(self, proposal: Mapping[str, Any], suggestion: Any
                       ) -> dict[str, Any] | None:
        """A reader's ``suggestion`` as a version of ``proposal`` (``reviews_file.Versions``;
        ``None``: it is no version of its own); not checked."""


@dataclass
class Settled:
    """What a real decision did: how many proposals were ``accepted`` (and ``rejected``), and why
    the store refused some, by id."""

    accepted: int = 0
    rejected: int = 0
    refused: dict[str, str] = field(default_factory=dict)


class Decision(ABC):
    """What a round's outcome means for a kind's proposals. Making one, or asking for its
    ``reviews``, raises ``StageError`` when it cannot be decided yet."""

    @abstractmethod
    def reviews(self) -> ReviewPages:
        """The reviews the decision writes, each proposal's readers and the orchestrator."""

    @abstractmethod
    def lines(self) -> list[str]:
        """What it would do, for the log (ids and counts)."""

    @abstractmethod
    def apply(self, store: FixStore) -> Settled:
        """Make it, through the review site's own store."""


class Kind(ABC):
    """One kind of proposal (see the module docstring). ``name``: its name in the fixes file, in
    the command and in ``config.json`` (``readers.kinds``)."""

    name: str
    # The statuses of the rule whose items the orchestrator reads himself (``rule.OWN_FILES``).
    own_statuses: tuple[str, ...]
    # Whether a round can be a second reading of corrected proposals (``prepare --refix-of``).
    second_reading = True
    # Whether the reviews file is backed up before a round is merged into it.
    backs_up_reviews = False

    def __init__(self, step: str, reviews_path: Path, proposals: Proposals,
                 rounds: Path | None = None) -> None:
        self.step = step
        self.reviews_path = reviews_path
        self.proposals = proposals
        self.rounds = rounds or step_path(step, READERS_CONFIG["rounds_folder"])

    @property
    def config(self) -> dict[str, Any]:
        return READERS_CONFIG["kinds"][self.name]

    @property
    def brief(self) -> str:
        """The readers' system prompt."""
        return (_BRIEFS / f"{self.name}.md").read_text(encoding="utf-8")

    @property
    @abstractmethod
    def instructions(self) -> str:
        """The instructions of the model whose proposals the readers judge."""

    @property
    @abstractmethod
    def schema(self) -> dict[str, Any]:
        """The JSON schema of a reader's answer: ``{reviews: [{id, verdict, note, ...}],
        summary}``; an entry holds ``suggestion`` when a reader may write a version."""

    @abstractmethod
    def entry_problem(self, entry: Mapping[str, Any]) -> str:
        """What is wrong with one entry of an answer beside its id (``""``: nothing)."""

    @abstractmethod
    def now(self, files: PageFiles) -> ProposalsNow:
        """The proposals and their pages as they are now."""

    @abstractmethod
    def shown(self, item_id: str, item: Mapping[str, Any]) -> list[str]:
        """The lines that show an item to the orchestrator."""

    def said(self, name: str, review: Mapping[str, Any], item: Mapping[str, Any]) -> list[str]:
        """The lines that show him what the reader ``name``, who does not call the item sound,
        said of it and would write."""
        lines = [f"{name} says {review['verdict'].upper()}: {review['note'].strip()}"]
        if review.get("suggestion"):
            lines.append(f"{name} would write: {review['suggestion']}")
        return lines

    def readings(self, stage: Round) -> Readings:
        """A round as read, with which items pass the rule."""
        return Readings.of(stage)

    @abstractmethod
    def published(self, now: ProposalsNow, readings: Readings) -> ReviewPages:
        """The reviews of a round before it is decided."""

    @abstractmethod
    def decision(self, stage: Round, now: ProposalsNow, readings: Readings,
                 logger: logging.Logger) -> Decision:
        """What the outcome of the round means for the proposals."""

    @abstractmethod
    def verify(self, readings: Readings, before: Mapping[str, Any], files: PageFiles) -> list[str]:
        """What is wrong after the round's real decision (``before``: the pages of the edited
        file as they were before it)."""
