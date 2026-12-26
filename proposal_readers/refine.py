"""The refined sections of step 10 as a kind of proposal the readers judge.

An item is one EDIT of a section (``proposal_readers.refine_packets``), judged against the
model's own instructions (``step_10_refine.refiner.SYSTEM``); a reader gives a verdict and a note
and writes no version. The decision is made per section
(``proposal_readers.refine_decisions``): a section is accepted with the edits that pass the
owner's rule, or rejected when none does. The orchestrator reads only the two-sound edits; there
are no picks and no second reading.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from page_engine.fixes.fix import FixMisfit, edited_body
from page_engine.fixes.fixes_file import ACCEPTED, REFINE, page_proposals
from page_engine.fixes.reviews_file import VERDICTS, VERSIONS
from page_engine.model.rules import TEXT, object_schema
from page_engine.runs.page_files import PageFiles
from page_engine.runs.refine_store import REFINED_SECTIONS
from proposal_readers.kind import Decision, Kind, ProposalsNow, ReviewPages
from proposal_readers.refine_decisions import PagePlan, RefineNow, SectionDecision, sections_of
from proposal_readers.round import Round
from proposal_readers.rule import MINE, Readings
from step_10_refine.refiner import SYSTEM
from utils.paths import REFINE_REVIEWS_PATH, STEP_10

SCHEMA = object_schema({
    "reviews": {"type": "array", "items": object_schema({
        "id": TEXT, "verdict": {"type": "string", "enum": list(VERDICTS)}, "note": TEXT})},
    "summary": TEXT})


class RefineKind(Kind):
    """See the module docstring."""

    name = REFINE
    own_statuses = (MINE,)
    second_reading = False

    def __init__(self, reviews_path: Path = REFINE_REVIEWS_PATH, rounds: Path | None = None
                 ) -> None:
        super().__init__(STEP_10, reviews_path, REFINED_SECTIONS, rounds)

    @property
    def instructions(self) -> str:
        return SYSTEM

    @property
    def schema(self) -> dict[str, Any]:
        return SCHEMA

    def entry_problem(self, entry: Mapping[str, Any]) -> str:
        if set(entry) != {"id", "verdict", "note"}:
            return "an entry has exactly the fields id, verdict, note"
        if entry["verdict"] not in VERDICTS or not isinstance(entry["note"], str):
            return f"its verdict is one of {', '.join(VERDICTS)} and its note a text"
        return ""

    def now(self, files: PageFiles) -> ProposalsNow:
        return RefineNow(files)

    def shown(self, item_id: str, item: Mapping[str, Any]) -> list[str]:
        return [f"### {item_id}  ({item['kind']}: {item['why']})", f"OLD: {item['old'].strip()}",
                f"NEW: {item['new'].strip() or '(deleted)'}"]

    def published(self, now: RefineNow, readings: Readings) -> ReviewPages:
        return SectionDecision(now, readings, now.files.logger, deciding=False).reviews()

    def decision(self, stage: Round, now: RefineNow, readings: Readings,
                 logger: logging.Logger) -> Decision:
        return SectionDecision(now, readings, logger, deciding=True)

    def verify(self, readings: Readings, before: Mapping[str, Any], files: PageFiles) -> list[str]:
        """Every section of the round has the status and the edits the rule gives it on the page
        as it was; each page reads as before with its accepted sections' edits made; no page
        without an accepted section changed at all."""
        now = RefineNow(files)
        after = now.wiki.effective
        wrong: list[str] = []
        written: set[str] = set()
        for page_id, sections in sections_of(readings).items():
            stored = {proposal["id"]: proposal
                      for proposal in page_proposals(now.wiki.fixes, page_id, REFINE)
                      if proposal["id"] in sections}
            if page_id not in before or page_id not in after or len(stored) != len(sections):
                wrong.append(f"{page_id}: the page before or after the decision, or a section of "
                             "the round, is not in its file")
                continue
            proposed = [{**proposal, **VERSIONS[REFINE].model_version(proposal)}
                        for proposal in stored.values()]
            plan = PagePlan(now, page_id, before[page_id], proposed, readings)
            made = []
            for section in plan.sections:
                proposal = stored[section.proposal["id"]]
                if proposal["status"] != section.status:
                    wrong.append(f"{proposal['id']}: {proposal['status']}, not {section.status}")
                elif section.status == ACCEPTED and proposal["edits"] != section.edits:
                    wrong.append(f"{proposal['id']}: accepted with other edits than those that "
                                 "pass the rule")
                if proposal["status"] == ACCEPTED:
                    written.add(page_id)
                    made += proposal["edits"]
            try:
                body = edited_body(plan.parts.body, made)
            except FixMisfit:
                wrong.append(f"{page_id}: its accepted edits do not fit its text before")
                continue
            if made and now.parts(page_id, after[page_id]).body != body:
                wrong.append(f"{page_id}: its text is not the text before with the accepted edits")
        still = sorted(page_id for page_id in {*before, *after} - written
                       if before.get(page_id) != after.get(page_id))
        return wrong + ([f"pages without an accepted section changed: {still}"] if still else [])
