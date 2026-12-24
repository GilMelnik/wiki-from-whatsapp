"""The fixes of written pages as a kind of proposal the readers judge: what the update call
proposed when a page's claims changed (step 8) or when the owner's moves touched it (step 9).

An item is one fix, judged against the editor's own instructions (``update_prompt.UPDATE_SYSTEM``);
the answer also says whether the fix tells anything new (``new_information``). A reader who does
not call it sound may write a version of the whole fix (``proposal_readers.fix_versions``); one
that does not fit the page is no reason to ask again: the reviews leave it out and say so.

The owner's rule, with one thing more: the orchestrator may also answer for a fix all three
readers call sound (in any of his files, such as ``mine/M01.json``), and one he does not call sound
is not accepted. NOTHING IS EVER REJECTED: a fix that does not pass stays proposed for the owner in
the Outline with every review and the orchestrator's pick under it. His own version, as a pick,
has the shape of a reader's. There is no second reading of corrected fixes: once a fix of a page
is accepted, the stored versions of the page's other fixes may no longer fit it, so their reviews
could not be written again as they are.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence
from functools import cached_property
from pathlib import Path
from typing import Any

from page_engine.fixes.fix import PageParts, base_page, checked
from page_engine.fixes.fixes_file import ACCEPTED, FIXES, PROPOSED, latest_ask, page_fixes
from page_engine.fixes.reviews_file import SOUND, VERDICTS
from page_engine.fixes.update_prompt import UPDATE_SYSTEM
from page_engine.model.rules import object_schema
from page_engine.model.text import current_text
from page_engine.runs.fix_store import CONTENT
from page_engine.runs.page_files import PageFiles
from page_engine.runs.planner import Job
from proposal_readers.fix_packets import fix_packet, page_titles, suggestion_lines
from proposal_readers.fix_versions import (
    SUGGESTION_SCHEMA,
    as_version,
    suggestion_problem,
    unified,
)
from proposal_readers.kind import Decision, Kind, Packet, ProposalsNow, ReviewPages, page_of
from proposal_readers.panel import StageError
from proposal_readers.proposal_decisions import (
    ALL_SOUND,
    MODEL,
    ORCHESTRATOR,
    PICKS,
    TWO_AND_MINE_YET,
    PickedReviews,
    RuleDecision,
)
from proposal_readers.round import Round
from proposal_readers.rule import KEEP, MINE, WAIT, Readings
from utils.paths import FIX_REVIEWS_PATH, STEP_8

NEW_INFORMATION = ("new", "partly", "repeat", "mark")
_TEXT = {"type": "string"}
SCHEMA = object_schema({
    "reviews": {"type": "array", "items": object_schema({
        "id": _TEXT, "new_information": {"type": "string", "enum": list(NEW_INFORMATION)},
        "verdict": {"type": "string", "enum": list(VERDICTS)}, "note": _TEXT,
        "suggestion": {"anyOf": [SUGGESTION_SCHEMA, {"type": "null"}]}})},
    "summary": _TEXT})
TWO_AND_MINE = "Accepted under your rule: two readers and I call it sound."
WAITS = ("Waits for you, because fewer than two readers call it sound; I would accept it as it "
         "is.")
LEFT_OUT = "(This reviewer's own wording is not shown: it does not fit the page.)"
# How an orchestrator's note on a sound fix may open, which the sentence of the rule replaces.
_OPENING = re.compile(r"^(Accept as it is[.;:,]\s*|Sound:\s*|Either is fine\.\s*)")


class FixReadings(Readings):
    """A round of fixes as read: a verdict of the orchestrator that is not ``sound`` also holds
    back a fix all three readers call sound."""

    @property
    def kept(self) -> set[str]:
        return {item_id for item_id in super().kept
                if item_id not in self.own or self.own[item_id]["verdict"] == SOUND}


class FixesNow(ProposalsNow):
    """The fixes still proposed and the pages they stand on."""

    def __init__(self, files: PageFiles) -> None:
        super().__init__(FIXES, files)
        self._bases: dict[str, PageParts] = {}

    @cached_property
    def _jobs(self) -> dict[str, Job]:
        return self.files.runner(self.wiki, self.wiki.corpus)[1]

    def _job(self, page_id: str) -> Job:
        job = self._jobs.get(page_id)
        if job is None or job.source is None:
            raise StageError(f"the page {page_id} has no text or no claims now")
        return job

    def base(self, page_id: str) -> PageParts:
        """The page as a fix is checked on it and applied to it."""
        if page_id not in self._bases:
            job = self._job(page_id)
            self._bases[page_id] = base_page(current_text(job.source), job.context).page
        return self._bases[page_id]

    def shared(self) -> dict[str, str]:
        return {"page_titles": page_titles(self.wiki.corpus.plan)}

    def packet(self, page_id: str, proposals: Sequence[Mapping[str, Any]]) -> Packet:
        return fix_packet(page_id, self.base(page_id).body, proposals, self.wiki.corpus.claims,
                          latest_ask(self.wiki.fixes, page_id)["delta"]["new"])

    def problem(self, proposal: Mapping[str, Any]) -> str:
        page_id = page_of(proposal["id"])
        return checked(self.base(page_id), proposal, self._job(page_id).context,
                       self.wiki.corpus.plan).problem

    def reader_version(self, proposal: Mapping[str, Any], suggestion: Any) -> dict[str, Any]:
        return as_version(proposal, suggestion,
                          self._job(page_of(proposal["id"])).context.main_ids)


class FixReviews(PickedReviews):
    """The reviews of a round's fixes: a version's ``why`` is its reviewer's note, versions with
    one effect on the page have the same fields, and the orchestrator's note on a fix he calls
    sound opens with what the rule makes of it."""

    now: FixesNow
    picks = {**PICKS, MODEL: "My pick: the model's fix as proposed."}

    def finished(self, reviews: list[dict[str, Any]], proposal: Mapping[str, Any]
                 ) -> list[dict[str, Any]]:
        return unified(self.now.base(page_of(proposal["id"])), proposal, reviews)

    def left_out(self, misfit: str) -> str:
        return LEFT_OUT

    def reader_version(self, name: str, entry: Mapping[str, Any], proposal: Mapping[str, Any]
                       ) -> dict[str, Any] | None:
        version = super().reader_version(name, entry, proposal)
        return None if version is None else {**version, "why": entry["notes"][name]}

    def own_version(self, mine: Mapping[str, Any], proposal: Mapping[str, Any]) -> dict[str, Any]:
        shape = suggestion_problem(mine["pick"])
        if shape:
            raise StageError(f"{proposal['id']}: the orchestrator's own version: {shape}")
        return self.now.reader_version(proposal, mine["pick"])

    def own(self, entry: Mapping[str, Any], proposal: Mapping[str, Any]) -> dict[str, Any] | None:
        review = super().own(entry, proposal)
        mine = self.readings.own.get(proposal["id"])
        if mine is None:
            return review
        if mine["verdict"] == SOUND and (review is not None or entry["status"] == KEEP):
            rest = _OPENING.sub("", mine["note"].strip())
            note = f"{self._stands(entry['status'])} {rest[:1].upper()}{rest[1:]}".strip()
            return {"by": ORCHESTRATOR, "verdict": SOUND, "note": note, "suggestion": None}
        if review is not None and review["suggestion"] is not None and mine["note"]:
            review["suggestion"] = {**review["suggestion"], "why": mine["note"]}
        return review

    def _stands(self, status: str) -> str:
        """What the rule makes of a fix the orchestrator calls sound (before the decision
        nothing is accepted yet, so it does not say so)."""
        if status == WAIT:
            return f"{WAITS} {self.picks[MODEL]}"
        if not self.deciding:
            return "All three readers and I call it sound." if status == KEEP else TWO_AND_MINE_YET
        return ALL_SOUND if status == KEEP else TWO_AND_MINE


class FixDecision(RuleDecision):
    """What passes the rule is accepted, page by page; the rest stays proposed."""

    reviews_of_round = FixReviews


class FixesKind(Kind):
    """See the module docstring."""

    name = FIXES
    own_statuses = (MINE, WAIT)
    second_reading = False
    backs_up_reviews = True

    def __init__(self, reviews_path: Path = FIX_REVIEWS_PATH, rounds: Path | None = None) -> None:
        super().__init__(STEP_8, reviews_path, CONTENT, rounds)

    @property
    def instructions(self) -> str:
        return UPDATE_SYSTEM

    @property
    def schema(self) -> dict[str, Any]:
        return SCHEMA

    def entry_problem(self, entry: Mapping[str, Any]) -> str:
        if set(entry) != {"id", "new_information", "verdict", "note", "suggestion"}:
            return "an entry has exactly the fields id, new_information, verdict, note, suggestion"
        if entry["new_information"] not in NEW_INFORMATION:
            return f"its new_information is not one of {', '.join(NEW_INFORMATION)}"
        if entry["verdict"] not in VERDICTS:
            return f"its verdict is not one of {', '.join(VERDICTS)}"
        if not isinstance(entry["note"], str) or not entry["note"].strip():
            return "its note is empty"
        return "" if entry["suggestion"] is None else suggestion_problem(entry["suggestion"])

    def now(self, files: PageFiles) -> FixesNow:
        return FixesNow(files)

    def readings(self, stage: Round) -> Readings:
        return FixReadings.of(stage)

    def shown(self, item_id: str, item: Mapping[str, Any]) -> list[str]:
        return [f"################ {item_id}", item["text"]]

    def said(self, name: str, review: Mapping[str, Any], item: Mapping[str, Any]) -> list[str]:
        lines = [f"--- {name} says {review['verdict'].upper()} (new information: "
                 f"{review['new_information']}): {review['note'].strip()}"]
        if review["suggestion"]:
            lines += [f"{name} would write:",
                      *suggestion_lines(review["suggestion"], item["edits"])]
        return lines

    def published(self, now: ProposalsNow, readings: Readings) -> ReviewPages:
        return FixReviews(now, readings, deciding=False).pages()

    def decision(self, stage: Round, now: ProposalsNow, readings: Readings,
                 logger: logging.Logger) -> Decision:
        return FixDecision(now, readings, logger)

    def verify(self, readings: Readings, before: Mapping[str, Any], files: PageFiles) -> list[str]:
        """Every fix of the round has the status the rule gives it, and no page but those with a
        fix that passes changed."""
        wiki, kept = files.load(), readings.kept
        status = {fix["id"]: fix["status"] for page_id in {item["page"] for item in
                                                           readings.items.values()}
                  for fix in page_fixes(wiki.fixes, page_id)}
        wrong = []
        for item_id in readings.items:
            expected = ACCEPTED if item_id in kept else PROPOSED
            found = status.get(item_id, "no longer in the fixes file")
            if found != expected:
                wrong.append(f"{item_id}: {found}, not {expected}")
        after = wiki.effective
        may_change = {readings.items[item_id]["page"] for item_id in kept}
        outside = sorted(page_id for page_id in {*before, *after} - may_change
                         if before.get(page_id) != after.get(page_id))
        return wrong + ([f"pages without an accepted fix changed: {outside}"] if outside else [])
