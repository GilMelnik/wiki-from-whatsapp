"""The reviews and the decisions of a kind whose items are whole proposals, and whose proposals
that do not pass the rule stay PROPOSED for the owner (never rejected) with the orchestrator's
PICK: the version he supports.

A pick is ``"model"`` (the proposal as it is), ``"old"`` (leave the text as it is),
``"reader-<n>"`` (that reader's version) or a version of his own (the fields of the kind's
``reviews_file.Versions``: a language edit's ``{"new", "why"}``).

``PickedReviews`` builds a round's part of the site's reviews file; ``RuleDecision`` accepts what
passes; ``Corrections`` decides a SECOND READING: proposals corrected after the first one
(``refix.json``) and read again.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from page_engine.fixes.reviews_file import (
    FAULT,
    MINOR,
    SOUND,
    VERSIONS,
    fix_of,
    in_version,
    read_reviews,
)
from page_engine.runs.fix_store import FixStore
from proposal_readers.kind import Decision, ProposalsNow, ReviewPages, Settled, page_of, reason
from proposal_readers.panel import StageError
from proposal_readers.round import Round
from proposal_readers.rule import KEEP, MINE, Readings

ORCHESTRATOR = "orchestrator"
MODEL, OLD = "model", "old"
PICKS = {MODEL: "My pick: the model's edit as proposed.", OLD: "My pick: leave the text as it is."}
PICK_OWN = "My pick: my own version."
ALL_SOUND = "All three readers call it sound: accepted under the owner's rule."
TWO_AND_MINE = "Two readers call it sound and so do I: accepted under the owner's rule."
# Before the decision nothing is accepted yet, so the note does not say it is.
TWO_AND_MINE_YET = "Two readers call it sound and so do I."
PASSED = "accepted in this version under the owner's rule."
WAITS = "it does not pass, so the edit waits for the owner."


class PickedReviews:
    """The reviews of a round's proposals. ``deciding``: they are written with the decision, so
    the orchestrator's review of each is due and says what became of it; else (``publish``) only
    what he answered is shown and nothing is said to be accepted. What a kind says or builds in
    its own way is in the methods below ``pages`` and in ``picks``."""

    # The sentence of each pick that names no version.
    picks = PICKS

    def __init__(self, now: ProposalsNow, readings: Readings, *, deciding: bool) -> None:
        self.now = now
        self.readings = readings
        self.deciding = deciding
        self.versions = VERSIONS[now.name]

    def pages(self) -> ReviewPages:
        """``{page id: {proposal id: {of, reviews}}}`` of the items that have an outcome and are
        still proposed."""
        pages: ReviewPages = {}
        for item_id, entry in self.readings.outcome.items():
            page_id = page_of(item_id)
            proposal = self.now.waiting(page_id).get(item_id)
            if proposal is None:
                continue
            reviews = [self._reader(name, entry, proposal) for name in entry["verdicts"]]
            own = self.own(entry, proposal)
            pages.setdefault(page_id, {})[item_id] = {
                "of": fix_of(proposal, self.now.name),
                "reviews": self.finished(reviews + ([own] if own else []), proposal)}
        return pages

    def finished(self, reviews: list[dict[str, Any]], proposal: Mapping[str, Any]
                 ) -> list[dict[str, Any]]:
        """The reviews of a proposal, once all are made (as they are)."""
        return reviews

    def left_out(self, misfit: str) -> str:
        """What a reader's note says of a version the page refuses."""
        return f"(This reader's own replacement is left out: {misfit})"

    def reader_version(self, name: str, entry: Mapping[str, Any], proposal: Mapping[str, Any]
                       ) -> dict[str, Any] | None:
        """The version the reader ``name`` wrote (``None``: none); not checked."""
        suggestion = entry["suggestions"].get(name)
        return None if suggestion is None else self.now.reader_version(proposal, suggestion)

    def own_version(self, mine: Mapping[str, Any], proposal: Mapping[str, Any]) -> dict[str, Any]:
        """The orchestrator's own version, his pick (``StageError``: it has not the shape of
        one)."""
        shape = self.versions.problem(mine["pick"])
        if shape:
            raise StageError(f"{proposal['id']}: the orchestrator's own version: {shape}")
        return mine["pick"]

    def _misfit(self, proposal: Mapping[str, Any], version: Mapping[str, Any]) -> str:
        return self.now.problem(in_version(proposal, version, self.now.name))

    def _reader(self, name: str, entry: Mapping[str, Any], proposal: Mapping[str, Any]
                ) -> dict[str, Any]:
        """One reader's review; a version the page refuses is left out, and the note says so."""
        verdict = entry["verdicts"][name]
        note = entry["notes"].get(name) or ("Sound." if verdict == SOUND else
                                            "The reader wrote no note.")
        version = self.reader_version(name, entry, proposal)
        if version is not None:
            misfit = self._misfit(proposal, version)
            if misfit:
                note += f" {self.left_out(misfit)}"
                version = None
        return {"by": name, "verdict": verdict, "note": note, "suggestion": version}

    def own(self, entry: Mapping[str, Any], proposal: Mapping[str, Any]) -> dict[str, Any] | None:
        """The orchestrator's review of a proposal (``None``: there is none to show)."""
        mine = self.readings.own.get(proposal["id"])
        if entry["status"] == KEEP and proposal["id"] in self.readings.kept:
            return ({"by": ORCHESTRATOR, "verdict": SOUND, "note": ALL_SOUND, "suggestion": None}
                    if self.deciding else None)
        if mine is None:
            return None
        if entry["status"] == MINE and mine["verdict"] == SOUND:
            said = TWO_AND_MINE if self.deciding else TWO_AND_MINE_YET
            return {"by": ORCHESTRATOR, "verdict": SOUND, "note": mine["note"] or said,
                    "suggestion": None}
        if mine["pick"] is None and not self.deciding:
            return None
        sentence, version = self._picked(entry, mine, proposal)
        return {"by": ORCHESTRATOR, "verdict": mine["verdict"],
                "note": f"{sentence} {mine['note']}".strip(), "suggestion": version}

    def _picked(self, entry: Mapping[str, Any], mine: Mapping[str, Any],
                proposal: Mapping[str, Any]) -> tuple[str, dict[str, Any] | None]:
        """The sentence that names his pick, and the picked version when it is neither the
        model's nor the text as it is. ``StageError``: no pick, one that disagrees with his
        verdict, a reader who wrote no version, or a version that does not fit the page."""
        item_id, pick, verdict = proposal["id"], mine["pick"], mine["verdict"]
        if pick is None:
            raise StageError(f"{item_id}: an item that is not accepted needs the orchestrator's "
                             "pick")
        if (verdict == SOUND) != (pick == MODEL) and not (pick == MODEL and verdict == MINOR):
            raise StageError(f"{item_id}: the pick and the verdict {verdict!r} disagree (a sound "
                             "proposal is picked as proposed; the model's is picked only when it "
                             "is sound or borderline)")
        if isinstance(pick, str) and pick in self.picks:
            return self.picks[pick], None
        if isinstance(pick, str):
            version = self.reader_version(pick, entry, proposal)
            if version is None:
                raise StageError(f"{item_id}: {pick!r} is no pick: that reader wrote no version "
                                 "of their own")
            sentence = f"My pick: {pick.replace('reader-', 'Reader ')}'s version."
        else:
            sentence, version = PICK_OWN, self.own_version(mine, proposal)
        misfit = self._misfit(proposal, version)
        if misfit:
            raise StageError(f"{item_id}: the picked version does not fit the page: "
                             f"{reason(misfit)}")
        return sentence, version


class RuleDecision(Decision):
    """A first reading: what passes is accepted as the model proposed it, page by page (one
    accept, one backup and one undo a page); the rest stays proposed with the orchestrator's
    pick."""

    # What builds the reviews it writes.
    reviews_of_round: type[PickedReviews] = PickedReviews

    def __init__(self, now: ProposalsNow, readings: Readings, logger: logging.Logger) -> None:
        self.now, self.readings, self.logger = now, readings, logger
        self.kept = readings.kept
        unpicked = [item_id for item_id in readings.outcome if item_id not in self.kept
                    and readings.own.get(item_id, {}).get("pick") is None]
        if unpicked:
            raise StageError(f"{len(unpicked)} items that are not accepted have no pick of the "
                             f"orchestrator: {unpicked[:6]}")
        self.plan: dict[str, list[str]] = {}
        gone, self.unfit = [], []
        for item_id in readings.items:
            page_id = page_of(item_id)
            proposal = now.waiting(page_id).get(item_id)
            if proposal is None:
                gone.append(item_id)
            elif item_id in self.kept:
                self.plan.setdefault(page_id, []).append(item_id)
                if now.problem(proposal):
                    self.unfit.append(item_id)
        if gone:
            raise StageError(f"{len(gone)} items of the round are no longer proposed: {gone[:6]}")

    def reviews(self) -> ReviewPages:
        return self.reviews_of_round(self.now, self.readings, deciding=True).pages()

    def lines(self) -> list[str]:
        outcome = self.readings.outcome
        three = sum(1 for item_id in self.kept if outcome[item_id]["status"] == KEEP)
        return [f"{len(self.kept)} of {len(outcome)} pass the rule (three sound: {three}; two "
                f"sound and the orchestrator: {len(self.kept) - three}); "
                f"{len(outcome) - len(self.kept)} stay proposed for the owner; by page: "
                f"{ {page_id: len(ids) for page_id, ids in self.plan.items()} }",
                f"passing items that do not fit their page alone now: {len(self.unfit)} "
                f"{self.unfit}"]

    def apply(self, store: FixStore) -> Settled:
        settled = Settled()
        for page_id, ids in self.plan.items():
            answer = store.accept(page_id, ids)
            settled.accepted += len(answer["accepted"])
            settled.refused.update(answer["refused"])
            self.logger.info(f"{page_id}: accepted {len(answer['accepted'])} of {len(ids)} "
                             f"(accept {answer['accept']})")
        return settled


class Corrections(Decision):
    """A second reading of the corrected proposals of the round ``first``: one that passes the
    rule is accepted IN THE CORRECTED VERSION; one that does not stays proposed. Either way the
    orchestrator's review of it is written again: who corrected it, what the second readers said
    and what became of it, with the corrected version unless a review already shows the same one.
    One the owner decided meanwhile is left as it is."""

    def __init__(self, first: Round, now: ProposalsNow, readings: Readings, reviews_path: Path,
                 logger: logging.Logger) -> None:
        self.now, self.readings, self.logger = now, readings, logger
        self.kept = readings.kept
        self.refix: dict[str, dict[str, Any]] = first.read(first.refix_path)
        self.before = Readings.of(first)
        unjudged = [item_id for item_id in self.refix if item_id not in readings.outcome
                    or item_id not in self.before.outcome]
        if unjudged:
            raise StageError(f"{len(unjudged)} corrected proposals lack a first or a second "
                             f"reading: {unjudged[:6]}")
        self.first_reviews = PickedReviews(now, self.before, deciding=True)
        self.stored = read_reviews(reviews_path, now.name)["pages"]
        self.waiting = {item_id: proposal for item_id in self.refix
                        if (proposal := now.waiting(page_of(item_id)).get(item_id))}

    def reviews(self) -> ReviewPages:
        pages: ReviewPages = {}
        for item_id, proposal in self.waiting.items():
            page_id = page_of(item_id)
            entry = self.stored.get(page_id, {}).get(item_id)
            if entry is None:
                raise StageError(f"{item_id}: a corrected proposal without stored reviews (decide "
                                 "its first round first)")
            readers = [review for review in entry["reviews"] if review["by"] != ORCHESTRATOR]
            pages.setdefault(page_id, {})[item_id] = {
                "of": entry["of"], "reviews": [*readers, self._review(proposal, readers)]}
        return pages

    def _version(self, item_id: str) -> dict[str, Any]:
        """The corrected version, without who wrote it."""
        return {key: self.refix[item_id][key] for key in VERSIONS[self.now.name].fields}

    def _review(self, proposal: Mapping[str, Any], readers: list[dict[str, Any]]
                ) -> dict[str, Any]:
        item_id = proposal["id"]
        version, by = self._version(item_id), self.refix[item_id]["by"]
        earlier = self.first_reviews.own(self.before.outcome[item_id], proposal)
        shown = any(review["suggestion"] is not None
                    and VERSIONS[self.now.name].same(review["suggestion"], version)
                    for review in readers)
        worst = FAULT if any(review["verdict"] == FAULT for review in readers) else MINOR
        verdicts = ", ".join(self.readings.outcome[item_id]["verdicts"].values())
        note = (f"{earlier['note'] if earlier else ''} Corrected by {' and '.join(by)}: "
                f"{version['why']} Three readers read the corrected edit again ({verdicts}): "
                f"{PASSED if item_id in self.kept else WAITS}").strip()
        suggestion = (earlier["suggestion"] if earlier and earlier["suggestion"]
                      else None if shown else version)
        return {"by": ORCHESTRATOR, "verdict": earlier["verdict"] if earlier else worst,
                "note": note, "suggestion": suggestion}

    def lines(self) -> list[str]:
        decided = [item_id for item_id in self.refix if item_id not in self.waiting]
        passing = [item_id for item_id in self.waiting if item_id in self.kept]
        return [f"{len(decided)} corrected proposals were decided by the owner meanwhile and are "
                f"left as they are: {decided}",
                f"{len(self.refix)} corrected proposals: {len(passing)} pass their second "
                f"reading, {len(self.waiting) - len(passing)} wait for the owner"]

    def apply(self, store: FixStore) -> Settled:
        settled = Settled()
        for item_id, proposal in self.waiting.items():
            if item_id not in self.kept:
                continue
            answer = store.accept_as(page_of(item_id), item_id, self._version(item_id),
                                     fix_of(proposal, self.now.name), list(self.refix[item_id]["by"]))
            settled.accepted += len(answer["accepted"])
            settled.refused.update(answer["refused"])
        return settled
