"""The language edits of step 11 as a kind of proposal the readers judge.

An item is one edit, judged against the editor's own instructions
(``step_11_proofread.proofreader.SYSTEM``); a reader who does not call it sound may write another
replacement of the same old text. An edit that passes the owner's rule is accepted; NOTHING IS
EVER REJECTED: one that does not pass stays proposed for the owner in the Proofreading tab, with
every review and the orchestrator's pick under it.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from page_engine.fixes.fixes_file import ACCEPTED, LANGUAGE, PROPOSED, language_edits
from page_engine.fixes.language import LanguageCheck, page_check
from page_engine.fixes.reviews_file import VERDICTS
from page_engine.model.checks import strip_definitions
from page_engine.model.edits import locate, spliced
from page_engine.model.rules import object_schema
from page_engine.runs.language_store import LANGUAGE_EDITS, page_and_context
from page_engine.runs.page_files import PageFiles
from proposal_readers.kind import Decision, Kind, Packet, ProposalsNow, ReviewPages, page_of
from proposal_readers.language_packets import language_packet, near
from proposal_readers.panel import READERS_CONFIG, StageError
from proposal_readers.proposal_decisions import Corrections, PickedReviews, RuleDecision
from proposal_readers.round import Round
from proposal_readers.rule import MINE, WAIT, Readings
from step_11_proofread.proofreader import SYSTEM
from utils.paths import PROOFREAD_REVIEWS_PATH, STEP_11

READER_VERSION = "The reader's own replacement for the same text."
_TEXT = {"type": "string"}
SCHEMA = object_schema({
    "reviews": {"type": "array", "items": object_schema({
        "id": _TEXT, "verdict": {"type": "string", "enum": list(VERDICTS)}, "note": _TEXT,
        "suggestion": {"anyOf": [_TEXT, {"type": "null"}]}})},
    "summary": _TEXT})
# What an accept may change of a page (``language_store.stored_page``).
MAY_CHANGE = {"body_md", "front_matter", "language_edits"}


class LanguageNow(ProposalsNow):
    """The language edits still proposed and the pages they stand on."""

    def __init__(self, files: PageFiles) -> None:
        super().__init__(LANGUAGE, files)
        self._checks: dict[str, tuple[LanguageCheck, dict[str, Any]]] = {}

    def _page(self, page_id: str) -> tuple[LanguageCheck, dict[str, Any]]:
        """The page as an edit is checked on it, and its claim records by id."""
        if page_id not in self._checks:
            found = page_and_context(self.wiki, page_id)
            if found is None:
                raise StageError(f"the page {page_id} has no text or no claims now")
            self._checks[page_id] = (page_check(*found, self.wiki.corpus.plan),
                                     {record["id"]: record for record in found[1].records})
        return self._checks[page_id]

    def packet(self, page_id: str, proposals: Sequence[Mapping[str, Any]]) -> Packet:
        check, claims = self._page(page_id)
        return language_packet(page_id, check.body, proposals, claims)

    def problem(self, proposal: Mapping[str, Any]) -> str:
        return self._page(page_of(proposal["id"]))[0].alone(proposal).problem

    def reader_version(self, proposal: Mapping[str, Any], suggestion: Any
                       ) -> dict[str, Any] | None:
        text = suggestion.strip()
        if text in ("", proposal["old"], proposal["new"]):
            return None
        return {"new": text, "why": READER_VERSION}


class LanguageKind(Kind):
    """See the module docstring."""

    name = LANGUAGE
    own_statuses = (MINE, WAIT)

    def __init__(self, reviews_path: Path = PROOFREAD_REVIEWS_PATH, rounds: Path | None = None
                 ) -> None:
        super().__init__(STEP_11, reviews_path, LANGUAGE_EDITS, rounds)

    @property
    def instructions(self) -> str:
        return SYSTEM

    @property
    def schema(self) -> dict[str, Any]:
        return SCHEMA

    def entry_problem(self, entry: Mapping[str, Any]) -> str:
        if set(entry) != {"id", "verdict", "note", "suggestion"}:
            return "an entry has exactly the fields id, verdict, note, suggestion"
        if entry["verdict"] not in VERDICTS:
            return f"its verdict is not one of {', '.join(VERDICTS)}"
        if not isinstance(entry["note"], str) or not isinstance(entry["suggestion"], str | None):
            return "its note is a text and its suggestion a text or null"
        return ""

    def now(self, files: PageFiles) -> ProposalsNow:
        return LanguageNow(files)

    def shown(self, item_id: str, item: Mapping[str, Any]) -> list[str]:
        return [f"### {item_id}  ({item['kind']}, {item['group']}: {item['why']})",
                f"OLD: {item['old']}", f"NEW: {item['new'] or '(deleted)'}",
                f"PLACE: {near(item['paragraph'], READERS_CONFIG['near_chars'])}",
                f"AFTER: {item['after']}", *item["claim_lines"]]

    def published(self, now: ProposalsNow, readings: Readings) -> ReviewPages:
        return PickedReviews(now, readings, deciding=False).pages()

    def decision(self, stage: Round, now: ProposalsNow, readings: Readings,
                 logger: logging.Logger) -> Decision:
        if stage.first is not None:
            return Corrections(stage.first, now, readings, self.reviews_path, logger)
        return RuleDecision(now, readings, logger)

    def verify(self, readings: Readings, before: Mapping[str, Any], files: PageFiles) -> list[str]:
        """Every edit of the round has the status the rule gives it; each page of the round
        reads as before with its accepted edits made one after another, and nothing but
        ``MAY_CHANGE`` changed on it; no other page changed at all."""
        wiki, kept = files.load(), readings.kept
        after = wiki.effective
        pages = {item["page"] for item in readings.items.values()}
        wrong: list[str] = []
        for page_id in sorted(pages):
            if page_id not in before or page_id not in after:
                wrong.append(f"{page_id}: not in the pages' file before or after the decision")
                continue
            old, new = before[page_id], after[page_id]
            body = strip_definitions(old["body_md"])
            for edit in language_edits(wiki.fixes, page_id):
                if edit["id"] not in readings.items:
                    continue
                expected = ACCEPTED if edit["id"] in kept else PROPOSED
                if edit["status"] != expected:
                    wrong.append(f"{edit['id']}: {edit['status']}, not {expected}")
                if expected == ACCEPTED:
                    place = locate(body, edit)
                    if place is None:
                        wrong.append(f"{edit['id']}: not found once on the page before it")
                        continue
                    body = spliced(body, [place])
            if strip_definitions(new["body_md"]) != body:
                wrong.append(f"{page_id}: its text is not the text before with the accepted edits")
            other = sorted(key for key in {*old, *new} - MAY_CHANGE
                           if old.get(key) != new.get(key))
            if other:
                wrong.append(f"{page_id}: changed besides its text and record: {other}")
        outside = sorted(page_id for page_id in {*before, *after} - pages
                         if before.get(page_id) != after.get(page_id))
        return wrong + ([f"pages outside the round changed: {outside}"] if outside else [])
