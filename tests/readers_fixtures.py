"""Synthetic rounds of the readers' stage (``proposal_readers``): the sectioned wiki of
``tests.section_fixtures`` with language edits proposed by step 11 (a fake editor), the kind with
its folders in a temp folder, and a fake route that answers from the prompt it gets. Nothing here
comes from real data and no model is called."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from page_engine.fixes.fixes_file import language_edits, read_fixes
from proposal_readers.collect import collect
from proposal_readers.decide import RoundDecision
from proposal_readers.language import LanguageKind
from proposal_readers.panel import Reader
from proposal_readers.prepare import prepare
from proposal_readers.read import Reading
from proposal_readers.round import Round
from proposal_readers.routes import Answer, Call, Route
from step_11_proofread.run import run
from tests.pages_fixtures import FakeProofreader
from tests.section_fixtures import SectionWorkspace
from utils.json_io import read_json_file, write_json_file
from utils.paths import resolve

LOGGER = logging.getLogger("readers_tests")
QUEUE, OPENING, CHECKS, BIRTH = "clinics:L1.1", "clinics:L1.2", "clinics:L1.3", "hospital:L1.1"
EDITS = {
    "clinics": [("משפט על תורים", "משפט על התורים", "grammar"),
                ("פתיח על מרפאות", "פתיחה על מרפאות", "calque"),
                ("משפט על בדיקות", "משפט על הבדיקות", "other")],
    "hospital": [("משפט על לידה", "משפט על הלידה", "grammar")]}
OTHER = "משפט על התורות"     # a reader's replacement that fits the page
DIGIT = "משפט על 3 תורים"    # one it refuses: a number that was not there
_ITEM = re.compile(r"^### Edit (\S+)$", re.MULTILINE)
Verdict = tuple[str, str, str | None]  # verdict, note, suggestion
SOUND: Verdict = ("sound", "", None)


def items_in(user: str) -> list[str]:
    """The ids of the edits a prompt shows."""
    return _ITEM.findall(user)


def answer_of(verdicts: Mapping[str, Verdict]) -> dict[str, Any]:
    """A reader's answer with these verdicts by item id."""
    return {"reviews": [{"id": item_id, "verdict": verdict, "note": note, "suggestion": text}
                        for item_id, (verdict, note, text) in verdicts.items()],
            "summary": "A synthetic summary."}


def all_sound(call: Call) -> Any:
    return answer_of(dict.fromkeys(items_in(call.user), SOUND))


class FakeRoute(Route):
    """Answers each call with ``respond(call)`` (an ``Answer`` or the parsed object) and records
    the calls of every ``ask``."""

    name = "fake"
    paid = False

    def __init__(self, respond: Callable[[Call], Any] = all_sound) -> None:
        self.respond = respond
        self.asked: list[list[Call]] = []

    def ask(self, calls: Sequence[Call]) -> Iterator[Answer]:
        self.asked.append(list(calls))
        for call in calls:
            value = self.respond(call)
            yield value if isinstance(value, Answer) else Answer(call, value, usage={"tokens": 1})

    def estimate(self, calls: Sequence[Call]) -> list[str]:
        return [f"{len(calls)} calls"]

    def spent(self, answers: Sequence[Answer]) -> list[str]:
        return [f"{len(answers)} answers"]


def by_reader(verdicts: Mapping[str, Sequence[Verdict]]) -> FakeRoute:
    """A route whose readers 1 to 3 give an item the verdicts listed for it (default: sound)."""
    return FakeRoute(lambda call: answer_of({
        item_id: verdicts[item_id][call.reader.number - 1] if item_id in verdicts else SOUND
        for item_id in items_in(call.user)}))


class ReadersWorkspace:
    """The synthetic wiki with four proposed language edits, and the stage's commands on it."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.ws = ws = SectionWorkspace(root)
        self.files = ws.page_files()
        self.reviews_path = root / "proofread_reviews.json"
        self.kind = LanguageKind(self.reviews_path, root / "readers")
        proposals = {page_id: [{"old": old, "new": new, "kind": kind, "why": "reads better"}
                               for old, new, kind in edits] for page_id, edits in EDITS.items()}
        run(**ws.step_record(11), pages_artifact=ws.artifact, record_path=root / "proofread.json",
            sources=ws.sources, plan_path=ws.plan_path, fixes_path=ws.fixes_path,
            assignments_path=resolve(ws.assignments_artifact),
            llm=FakeProofreader(lambda page_id, body: proposals.get(page_id, [])))

    def round(self, name: str = "one") -> Round:
        return Round(self.kind.rounds, name)

    def prepare(self, name: str = "one", **options: Any) -> Round:
        prepare(self.kind, self.round(name), self.files, LOGGER, **options)
        return self.round(name)

    def read(self, route: Route, name: str = "one", attempts: int = 2) -> list[str]:
        return Reading(self.kind, self.round(name), route, LOGGER).run(attempts)

    def collected(self, verdicts: Mapping[str, Sequence[Verdict]], name: str = "one",
                  **options: Any) -> Round:
        """A round prepared, read with ``verdicts`` (``by_reader``) and collected."""
        self.prepare(name, **options)
        assert self.read(by_reader(verdicts), name) == []
        collect(self.kind, self.round(name), LOGGER)
        return self.round(name)

    def decision(self, name: str = "one") -> RoundDecision:
        return RoundDecision(self.kind, self.round(name), self.files, LOGGER)

    def answer(self, file: str, answers: Mapping[str, Any], name: str = "one") -> None:
        """The orchestrator's answers in ``file`` (such as ``mine/M01.json``)."""
        write_json_file(dict(answers), self.round(name).folder / file)

    def edits(self) -> dict[str, dict[str, Any]]:
        fixes = read_fixes(self.ws.fixes_path)
        return {edit["id"]: edit for page_id in EDITS for edit in language_edits(fixes, page_id)}

    def statuses(self) -> dict[str, str]:
        return {edit_id: edit["status"] for edit_id, edit in self.edits().items()}

    def body(self, page_id: str) -> str:
        return read_json_file(self.ws.artifact.edited)["pages"][page_id]["body_md"]

    def reviews(self, item_id: str) -> dict[str, dict[str, Any]]:
        """The stored reviews of an edit, by who wrote them."""
        page = read_json_file(self.reviews_path)["pages"][item_id.partition(":")[0]]
        return {review["by"]: review for review in page[item_id]["reviews"]}


def make_call(call_id: str = "G01-A", number: int = 1, model: str = "claude-opus-5-5",
              effort: str = "high", **fields: Any) -> Call:
    """A call about two made-up items."""
    given = {"system": "A synthetic brief.",
             "user": f"Reader {number} of 3.\n\n### Edit p:L1.1\n### Edit p:L1.2\n",
             "schema": {"type": "object"}, "items": 2, **fields}
    return Call(call_id, Reader(number, model, effort), **given)
