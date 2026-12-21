"""The process in numbers: the counts that fill the number placeholders of the about page.

The about page's source (``step_12_site/pages/about.md``) names its numbers with placeholders,
e.g. ``{messages} הודעות חולקו ל-{conversations} שיחות.``; ``info_pages.OwnPages`` fills each
one with ``ProcessNumbers.sentence`` and leaves out a paragraph whose number is not shown
(the paragraph is the about page's "sentence" below). The numbers are never typed: each one is
counted from the pipeline's own files when the site is built (the edited file where a step has one),
with the steps' own readers. Counts only: nothing else of the data reaches the page.

The counts:

- ``messages``: the messages with content in the chat export (``CHAT_ANDROID_PATH``, read by
  step 1's ``load_export_messages``); ``conversations``: the conversations of step 1;
- ``kept_conversations``: the conversations step 2 kept (``knowledge_thread_ids``);
- ``claims``: the claim records (C6, ``load_claim_records``: the claims of step 3 without those
  deleted in step 4's review); ``entities``: the entities of step 4;
- ``withheld_claims``: the claims withheld from the wiki now (``withheld_ids``);
- ``plan_claims`` / ``plan_prompt_claims``: the claims allowed for publication when the plan
  was made, and how many of them its prompt held (the plan's ``metadata.claim_count`` and
  ``metadata.shown_claim_count``; a plan without them is a missing number);
- ``plan_pages`` / ``plan_labels``: the pages and labels of the plan (step 6);
- ``placed_claims``: the claims step 7 put on at least one page;
- ``pages``: the pages written by step 8;
- ``placement_findings``: the usable findings of every run of step 9's placement check (its
  record, ``PLACEMENT_PATH``: the findings without a ``problem``); the record must exist, else
  the check never ran; ``moved_units``: the sections and paragraphs the owner moved, the moves
  of the move log (``SECTION_MOVES_PATH``) that were not undone (no log: none moved);
- ``fixes_proposed`` / ``fixes_accepted``: the fixes the update call proposed for written
  pages (every fix any ask returned, also those dropped when the page was asked again) and the
  ones the owner accepted (the fixes file, ``PAGE_FIXES_PATH``; no file: none);
- ``proofread_changes``: the language edits the owner accepted (step 11 proposes them, task
  106), summed over the pages, each since its last step-11 pass (``language_edits.applied``);
  the pass's record must exist, else proofreading never ran;
- step 10's tightening, from the fixes file (``PAGE_FIXES_PATH``; no file: nothing):
  ``refine_suggestions``: the edits the model returned, summed over the asks of the pages'
  ``refine`` side (an ask's ``returned``; an ask filed by hand returned none);
  ``refine_applied``: the model's edits that were accepted: the edits of the accepted refined
  sections (the proposals of kind ``refine`` with status ``accepted``, in the version that was
  accepted) of every ask that holds edits of the model; an ask that holds none (its ``kept``
  is 0) is a change made by hand afterwards, such as a date put back, and its edits are no
  suggestions; ``refined_words``: the words the edits of all accepted refined sections took
  out, net (per edit: the words of its old text less those of its new text, as
  ``prose_words`` counts them; a hand-made edit that puts words back counts against them);
  ``refined_from_words``: the
  words all pages had before, i.e. the words of every page now plus ``refined_words``;
  ``refined_page_fractions``: the part of its words each page lost, summed over the pages (a
  page without an accepted section lost none). With no accepted section there is nothing to
  show (``NothingToShow``);
- ``entity_tags``: the tag pages of named things; not in a file: step 12 counts them while it
  builds (``ProcessNumbers.with_counts``).

The ratios (``RATIOS``), made from two of the counts above:

- ``messages_per_conversation`` (messages / conversations) and ``claims_per_conversation``
  (claims / kept_conversations): averages;
- ``kept_percent`` (kept_conversations / conversations), ``withheld_percent`` (withheld_claims
  / claims), ``plan_prompt_percent`` (plan_prompt_claims / plan_claims), ``placed_percent``
  (placed_claims / claims), ``refine_applied_percent`` (refine_applied / refine_suggestions),
  ``refined_percent`` (refined_words / refined_from_words: by how much the whole wiki became
  shorter) and ``refined_page_percent`` (refined_page_fractions / pages: by how much a page
  became shorter on average): percents. The sentence carries the percent sign after the
  placeholder (``{kept_percent}%``); only the number is filled, as plain text, so the sign
  stands to its right on the right-to-left page.

A ratio whose part cannot be counted, or whose denominator is 0, is a missing number.

A number with nothing to show (``NothingToShow``: no refined section was accepted), or a ratio
made from one, leaves its sentence out, in the build and in the preview alike: it is not
missing, so the build goes on (logged at INFO). A count of 0 elsewhere is shown as 0.

The formats are in ``site.about``: ``number_format`` for a count, ``average_format`` for an
average, and for a percent ``percent_format``, or ``small_percent_format`` below
``small_percent_below``.

``ProcessNumbers(strict=True)`` (step 12's build) raises ``MissingNumber`` naming the
placeholder and the file it could not read, so a real build never publishes a sentence with a
hole. ``strict=False`` (the preview, ``python -m step_12_site.info_pages --out FILE``) leaves such
a sentence out and logs why. An unknown placeholder is an error in both.
"""

from __future__ import annotations

import copy
import logging
import string
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from page_engine.fixes.fixes_file import ACCEPTED, REFINE, read_fixes, side_proposals, summary
from page_engine.model.checks import prose_words
from step_1_threads_split.run import load_export_messages
from step_3_extract.run import knowledge_thread_ids
from step_5_same_complaint.claim_records import ClaimSources, Record, load_claim_records
from step_5_same_complaint.release import withheld_ids
from utils.config import section
from utils.json_io import read_json_file, read_json_if_present
from utils.paths import (
    ASSIGNMENTS,
    CHAT_ANDROID_PATH,
    PAGE_FIXES_PATH,
    PLACEMENT_PATH,
    PROOFREAD_RECORD,
    SECTION_MOVES_PATH,
    resolve,
    resolve_classified_path,
    resolve_entities_path,
    resolve_plan_path,
    resolve_threads_path,
    resolve_wiki_pages_path,
)

logger = logging.getLogger(__name__)
ABOUT_CONFIG = section("site")["about"]
# Counted by step 12 while it builds the site, never read from a file.
BUILD_COUNTS = ("entity_tags",)


class MissingNumber(RuntimeError):
    """A placeholder of the about page that cannot be counted (its file is missing, the file
    lacks the field, or a ratio's part is missing or its denominator 0)."""


class NotCounted(LookupError):
    """A count that its file does not hold, or a ratio that cannot be made; the message says why."""


class NothingToShow(LookupError):
    """A count with nothing to show (no refined section was accepted): its sentence is left
    out, also in a strict build; the message says why."""


@dataclass(frozen=True)
class Ratio:
    """``numerator / denominator`` of two counts, times 100 when ``percent``."""

    numerator: str
    denominator: str
    percent: bool

    def value(self, numerator: float, denominator: float) -> float:
        if not denominator:
            raise NotCounted(f"it divides by {{{self.denominator}}}, which is 0")
        return (100 if self.percent else 1) * numerator / denominator

    def text(self, value: float) -> str:
        """``value`` formatted as ``site.about`` says (see the module docstring)."""
        if not self.percent:
            return ABOUT_CONFIG["average_format"].format(value)
        small = value < ABOUT_CONFIG["small_percent_below"]
        return ABOUT_CONFIG["small_percent_format" if small else "percent_format"].format(value)


RATIOS = {
    "messages_per_conversation": Ratio("messages", "conversations", percent=False),
    "kept_percent": Ratio("kept_conversations", "conversations", percent=True),
    "claims_per_conversation": Ratio("claims", "kept_conversations", percent=False),
    "withheld_percent": Ratio("withheld_claims", "claims", percent=True),
    "plan_prompt_percent": Ratio("plan_prompt_claims", "plan_claims", percent=True),
    "placed_percent": Ratio("placed_claims", "claims", percent=True),
    "refine_applied_percent": Ratio("refine_applied", "refine_suggestions", percent=True),
    "refined_percent": Ratio("refined_words", "refined_from_words", percent=True),
    "refined_page_percent": Ratio("refined_page_fractions", "pages", percent=True),
}


@dataclass(frozen=True)
class PipelineFiles:
    """The files the numbers are counted from; ``None`` means the step's effective file (the
    edited copy when present), resolved when the count is made."""

    export: Path = CHAT_ANDROID_PATH
    threads: Path | None = None
    classified: Path | None = None
    sources: ClaimSources = ClaimSources()
    plan: Path | None = None
    assignments: Path | None = None
    pages: Path | None = None
    placement: Path = PLACEMENT_PATH
    moves: Path = SECTION_MOVES_PATH
    fixes: Path = PAGE_FIXES_PATH
    proofread: Path = PROOFREAD_RECORD


class PipelineCounts:
    """One count per placeholder, from its file; a missing file raises ``FileNotFoundError``."""

    def __init__(self, files: PipelineFiles) -> None:
        self.files = files
        self._records: list[Record] | None = None

    def _claim_records(self) -> list[Record]:
        if self._records is None:
            self._records = load_claim_records(self.files.sources)
        return self._records

    def _plan_path(self) -> Path:
        return self.files.plan or resolve_plan_path()

    def _plan(self) -> dict[str, Any]:
        return read_json_file(self._plan_path())

    def _plan_metadata(self, field: str) -> int:
        """A count the plan recorded when it was made (``metadata.<field>``)."""
        metadata = self._plan().get("metadata") or {}
        if field not in metadata:
            raise NotCounted(f"the plan {self._plan_path()} has no metadata.{field} "
                             "(it was made before step 6 recorded it)")
        return metadata[field]

    def _pages(self) -> dict[str, Any]:
        return read_json_file(self.files.pages or resolve_wiki_pages_path())["pages"]

    def messages(self) -> int:
        return len(load_export_messages(self.files.export))

    def conversations(self) -> int:
        return len(read_json_file(self.files.threads or resolve_threads_path())["threads"])

    def kept_conversations(self) -> int:
        return len(knowledge_thread_ids(read_json_file(self.files.classified or resolve_classified_path())))

    def claims(self) -> int:
        return len(self._claim_records())

    def entities(self) -> int:
        return len(read_json_file(self.files.sources.entities or resolve_entities_path())["entities"])

    def withheld_claims(self) -> int:
        return len(withheld_ids(self._claim_records(), self.files.sources))

    def plan_claims(self) -> int:
        return self._plan_metadata("claim_count")

    def plan_prompt_claims(self) -> int:
        return self._plan_metadata("shown_claim_count")

    def plan_pages(self) -> int:
        return len(self._plan()["pages"])

    def plan_labels(self) -> int:
        return len(self._plan()["labels"])

    def placed_claims(self) -> int:
        assignments = read_json_file(self.files.assignments or resolve(ASSIGNMENTS))["assignments"]
        return sum(1 for record in assignments.values() if record["pages"])

    def pages(self) -> int:
        return len(self._pages())

    def placement_findings(self) -> int:
        if not self.files.placement.is_file():
            raise FileNotFoundError(f"the record of step 9 is missing: {self.files.placement} "
                                    "(python -m step_9_review.run has not run)")
        return sum(1 for finding in read_json_file(self.files.placement)["findings"]
                   if not finding["problem"])

    def moved_units(self) -> int:
        log = read_json_if_present(self.files.moves) or {"moves": []}
        return sum(1 for move in log["moves"] if not move.get("undone"))

    def fixes_proposed(self) -> int:
        return summary(read_fixes(self.files.fixes))["proposed"]

    def fixes_accepted(self) -> int:
        return summary(read_fixes(self.files.fixes))["accepted"]

    def _refined(self) -> dict[str, list[dict[str, Any]]]:
        """``{page id: its accepted refined sections}`` (pages with one only); ``NothingToShow``
        when no refined section was accepted."""
        fixes = read_fixes(self.files.fixes)
        accepted = {page_id: [proposal for proposal in side_proposals(fixes, page_id, REFINE)
                              if proposal["status"] == ACCEPTED]
                    for page_id in fixes["pages"]}
        if not any(accepted.values()):
            raise NothingToShow(f"no refined section of step 10 was accepted ({self.files.fixes})")
        return {page_id: found for page_id, found in accepted.items() if found}

    def _refined_page_words(self) -> dict[str, int]:
        """``{page id: the words its accepted edits took out, net}``."""
        return {page_id: sum(prose_words(edit["old"]) - prose_words(edit["new"])
                             for proposal in proposals for edit in proposal["edits"])
                for page_id, proposals in self._refined().items()}

    def refine_suggestions(self) -> int:
        self._refined()
        fixes = read_fixes(self.files.fixes)
        return sum(ask.get("returned", 0) for page in fixes["pages"].values()
                   for ask in page.get(REFINE, {}).get("asks", []))

    def refine_applied(self) -> int:
        fixes = read_fixes(self.files.fixes)
        by_hand = {(page_id, ask["ask"]) for page_id, page in fixes["pages"].items()
                   for ask in page.get(REFINE, {}).get("asks", []) if ask.get("kept") == 0}
        return sum(len(proposal["edits"]) for page_id, proposals in self._refined().items()
                   for proposal in proposals if (page_id, proposal["ask"]) not in by_hand)

    def refined_words(self) -> int:
        return sum(self._refined_page_words().values())

    def refined_from_words(self) -> int:
        return sum(prose_words(page["body_md"]) for page in self._pages().values()) + self.refined_words()

    def refined_page_fractions(self) -> float:
        taken = self._refined_page_words()
        words = {page_id: prose_words(page["body_md"]) for page_id, page in self._pages().items()}
        return sum(taken[page_id] / (words[page_id] + taken[page_id])
                   for page_id in words if taken.get(page_id) and words[page_id] + taken[page_id])

    def proofread_changes(self) -> int:
        if not self.files.proofread.is_file():
            raise FileNotFoundError(f"the record of step 11 is missing: {self.files.proofread} "
                                    "(python -m step_11_proofread.run has not run)")
        return sum(len((page.get("language_edits") or {}).get("applied") or [])
                   for page in self._pages().values())

    def counters(self) -> dict[str, Callable[[], float]]:
        """``{placeholder: count}`` for every placeholder read from a file."""
        return {
            "messages": self.messages,
            "conversations": self.conversations,
            "kept_conversations": self.kept_conversations,
            "claims": self.claims,
            "entities": self.entities,
            "withheld_claims": self.withheld_claims,
            "plan_claims": self.plan_claims,
            "plan_prompt_claims": self.plan_prompt_claims,
            "plan_pages": self.plan_pages,
            "plan_labels": self.plan_labels,
            "placed_claims": self.placed_claims,
            "pages": self.pages,
            "placement_findings": self.placement_findings,
            "moved_units": self.moved_units,
            "fixes_proposed": self.fixes_proposed,
            "fixes_accepted": self.fixes_accepted,
            "proofread_changes": self.proofread_changes,
            "refine_suggestions": self.refine_suggestions,
            "refine_applied": self.refine_applied,
            "refined_words": self.refined_words,
            "refined_from_words": self.refined_from_words,
            "refined_page_fractions": self.refined_page_fractions,
        }


# Every number a sentence may use: the counts read from a file, those step 12 makes, the ratios.
NUMBER_NAMES = frozenset({*PipelineCounts(PipelineFiles()).counters(), *BUILD_COUNTS, *RATIOS})


def placeholders(sentence: str) -> list[str]:
    """The placeholder names of ``sentence``, in order."""
    return [field for _, field, _, _ in string.Formatter().parse(sentence) if field is not None]


class ProcessNumbers:
    """Fills the ``numbers`` sentences (see the module docstring); each count is made once."""

    def __init__(self, files: PipelineFiles, *, strict: bool) -> None:
        self.strict = strict
        self._counters = PipelineCounts(files).counters()
        self._values: dict[str, float | None] = {}  # None: nothing to show
        self._missing: dict[str, str] = {}

    def known(self) -> set[str]:
        """Every placeholder a sentence may use."""
        return set(NUMBER_NAMES)

    def with_counts(self, **known: int) -> ProcessNumbers:
        """These numbers plus counts step 12 made itself (``entity_tags``); the counts made so
        far are shared, ``self`` is left as it is."""
        numbers = copy.copy(self)
        numbers._values = {**self._values, **known}
        numbers._missing = {name: why for name, why in self._missing.items() if name not in known}
        return numbers

    def _make(self, name: str) -> float:
        """The value of ``name``; ``FileNotFoundError`` or ``NotCounted`` when it cannot be made,
        ``NothingToShow`` when it (or a ratio's part) has nothing to show."""
        if name in BUILD_COUNTS:
            raise NotCounted("it is counted only while step 12 builds the site")
        if name not in RATIOS:
            return self._counters[name]()
        ratio = RATIOS[name]
        parts = []
        for part in (ratio.numerator, ratio.denominator):
            if part not in self._values and part not in self._missing:
                self._count(part)
            if part in self._missing:
                raise NotCounted(f"it needs {{{part}}}, which cannot be counted: {self._missing[part]}")
            if self._values[part] is None:
                raise NothingToShow(f"it needs {{{part}}}, which has nothing to show")
            parts.append(self._values[part])
        return ratio.value(*parts)

    def _count(self, name: str) -> None:
        """Count ``name`` into ``_values`` (``None`` when it has nothing to show, logged), or note
        in ``_missing`` why it cannot be counted (and log it, once, when the numbers are lenient)."""
        try:
            self._values[name] = self._make(name)
        except NothingToShow as error:
            self._values[name] = None
            logger.info(f"the about page's number {{{name}}} is left out: {error}")
        except (FileNotFoundError, NotCounted) as error:
            self._missing[name] = str(error)
            if not self.strict:
                logger.warning(self._message(name))

    def _message(self, name: str) -> str:
        return f"the about page's number {{{name}}} cannot be counted: {self._missing[name]}"

    def _value(self, name: str) -> float | None:
        """The value of ``name``; ``None`` when it has nothing to show; when it cannot be made,
        ``MissingNumber`` (strict) or ``None``."""
        if name not in self._values and name not in self.known():
            known = sorted(self.known())
            raise ValueError(f"the about page uses the unknown number {{{name}}}; the known ones are {known}")
        if name not in self._values and name not in self._missing:
            self._count(name)
        if name in self._missing and self.strict:
            raise MissingNumber(self._message(name))
        return self._values.get(name)

    def sentence(self, template: str) -> str | None:
        """``template`` with every placeholder filled (see the module docstring for the
        formats), or ``None`` when a number has nothing to show, or is missing and the numbers
        are lenient."""
        values = {name: self._value(name) for name in placeholders(template)}
        if any(value is None for value in values.values()):
            return None
        return template.format(**{name: _text(name, value) for name, value in values.items()})


def _text(name: str, value: float) -> str:
    """A filled number as plain text: a ratio in its own format, a count with ``number_format``."""
    return RATIOS[name].text(value) if name in RATIOS else ABOUT_CONFIG["number_format"].format(value)
