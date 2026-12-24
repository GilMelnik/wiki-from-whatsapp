"""The reviews and the decision of refined sections, whose items are the EDITS of a section.

An edit is kept when the owner's rule passes it. Per section (``SectionPlan``):

- every edit kept: accepted as the model proposed it;
- some kept: accepted in the orchestrator's VERSION, which holds only the kept edits. Step 10's
  own judging code (``step_10_refine.tighten.Tightening``) builds it from the kept edits of the
  whole page, so the claims it leaves out are right for the page as it will stand;
- none kept: rejected;
- step 10's code drops every edit the rule kept (the page changed under them): the section stays
  proposed for the owner. Nothing the readers passed is ever rejected.

There are no picks: an edit that is not kept is left out. A section is reviewed as a whole on the
site: a reader's review of it is the worst of their verdicts on its edits, with how many they call
sound and their notes edit by edit. A section the owner decided meanwhile is left as it is.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from page_engine.fixes.fix import PageParts, base_page
from page_engine.fixes.fixes_file import ACCEPTED, PROPOSED, REFINE, REJECTED
from page_engine.fixes.reviews_file import FAULT, MINOR, SOUND, VERDICTS, VERSIONS, fix_of
from page_engine.model.text import current_text
from page_engine.runs.fix_store import FixRefused, FixStore
from page_engine.runs.page_files import PageFiles
from page_engine.runs.planner import Job
from page_engine.runs.reviews_check import FITS
from proposal_readers.kind import Decision, Packet, ProposalsNow, ReviewPages, Settled, page_of
from proposal_readers.panel import StageError
from proposal_readers.proposal_decisions import ORCHESTRATOR
from proposal_readers.refine_packets import refine_packet
from proposal_readers.rule import MINE, Readings
from step_10_refine.tighten import Tightened, Tightening

# The verdicts from the best to the worst.
_WORSE = {verdict: rank for rank, verdict in enumerate(VERDICTS)}


class RefineNow(ProposalsNow):
    """The refined sections still proposed and the pages they stand on."""

    def __init__(self, files: PageFiles) -> None:
        super().__init__(REFINE, files)
        self._jobs = files.runner(self.wiki, self.wiki.corpus)[1]

    def _job(self, page_id: str) -> Job:
        job = self._jobs.get(page_id)
        if job is None or job.source is None:
            raise StageError(f"the page {page_id} has no text or no claims now")
        return job

    def source(self, page_id: str) -> dict[str, Any]:
        """The effective page as it is now."""
        return self._job(page_id).source

    def parts(self, page_id: str, page: Mapping[str, Any]) -> PageParts:
        """``page`` (a stored page of ``page_id``) as its sections are checked on it: after what
        needs no model."""
        return base_page(current_text(page), self._job(page_id).context).page

    def packet(self, page_id: str, proposals: Sequence[Mapping[str, Any]]) -> Packet:
        body = self.parts(page_id, self.source(page_id)).body
        return refine_packet(page_id, body, proposals, {
            record["id"]: record for record in self._job(page_id).context.records})

    def problem(self, proposal: Mapping[str, Any]) -> str:
        page_id = page_of(proposal["id"])
        self._job(page_id)
        return FITS[REFINE](self.wiki, self._jobs, page_id)(proposal)

    def reader_version(self, proposal: Mapping[str, Any], suggestion: Any) -> None:
        """A reader of tightening edits writes no version."""

    def judged(self, page_id: str, parts: PageParts, edits: Sequence[Mapping[str, str]]
               ) -> Tightened:
        """Step 10's own judgement of ``edits`` made on ``parts``."""
        return Tightening(parts, self._job(page_id).context, self.wiki.corpus.plan,
                          frozenset()).judged(edits)


@dataclass(frozen=True)
class SectionPlan:
    """What the rule makes of one section: its ``proposal`` (as the model wrote it), its items by
    their number in it, how many edits ``passed`` the rule, the numbers of those ``left`` out and
    the ``version`` that holds the others (``None``: every edit is kept, or none)."""

    proposal: Mapping[str, Any]
    items: Mapping[int, str]
    passed: int
    left: list[int]
    version: dict[str, Any] | None

    @property
    def status(self) -> str:
        """The section's status once the plan is carried out."""
        if self.version is not None or not self.left:
            return ACCEPTED
        return PROPOSED if self.passed else REJECTED

    @property
    def edits(self) -> list[dict[str, str]]:
        """The edits the page takes once the plan is carried out."""
        if self.status != ACCEPTED:
            return []
        return (self.version or self.proposal)["edits"]

    def review(self, deciding: bool) -> dict[str, Any]:
        """The orchestrator's review; ``deciding``: it also says what became of the section."""
        total = len(self.items)
        verdict = MINOR
        if not self.left:
            verdict = SOUND
            note = f"All {total} edits pass the readers' rule"
            done = "accepted as the model proposed."
        elif not self.passed:
            verdict = FAULT
            note, done = f"None of the {total} edits passes the readers' rule", "rejected."
        elif self.version is None:
            note = (f"{self.passed} of {total} edits pass the readers' rule, but step 10's own "
                    "check drops them on the page as it is now")
            done = "the section waits for the owner."
        else:
            dropped = self.passed - (total - len(self.left))
            note = (f"{self.passed} of {total} edits pass the readers' rule; edits "
                    f"{', '.join(map(str, self.left))} are left out of this version"
                    + (f" (step 10's own check drops {dropped} that pass)" if dropped else ""))
            done = ""
        said = f"{note}; {done}" if deciding and done else f"{note}."
        return {"by": ORCHESTRATOR, "verdict": verdict, "note": said, "suggestion": self.version}


def sections_of(readings: Readings) -> dict[str, dict[str, dict[int, str]]]:
    """The round's items by page and section: ``{page id: {proposal id: {the edit's number in
    it, from 1: item id}}}``."""
    pages: dict[str, dict[str, dict[int, str]]] = {}
    for item_id, item in readings.items.items():
        sections = pages.setdefault(item["page"], {})
        sections.setdefault(item["proposal"], {})[item["index"] + 1] = item_id
    return pages


class PagePlan:
    """The plans of the sections ``proposals`` of a page (as the model wrote them) whose text is
    ``page``. ``judged``: step 10's judgement of the kept edits, all together."""

    def __init__(self, now: RefineNow, page_id: str, page: Mapping[str, Any],
                 proposals: Sequence[Mapping[str, Any]], readings: Readings) -> None:
        sections, kept = sections_of(readings)[page_id], readings.kept
        passing: list[dict[str, str]] = []
        for proposal in proposals:
            for number, item_id in sorted(sections[proposal["id"]].items()):
                if item_id in kept:
                    item = readings.items[item_id]
                    passing.append({**proposal["edits"][number - 1], "kind": item["kind"],
                                    "why": item["why"]})
        self.parts = now.parts(page_id, page)
        self.judged = now.judged(page_id, self.parts, passing)
        self.sections = [self._section(proposal, sections[proposal["id"]], kept)
                         for proposal in proposals]

    def _section(self, proposal: Mapping[str, Any], items: Mapping[int, str], kept: set[str]
                 ) -> SectionPlan:
        edits = proposal["edits"]
        found = next((version for version in self.judged.proposals
                      if all(edit in edits for edit in version["edits"])), None)
        held = found["edits"] if found else []
        left = [number for number in sorted(items) if edits[number - 1] not in held]
        version = ({key: found[key] for key in VERSIONS[REFINE].fields} if found and left
                   else None)
        return SectionPlan(proposal, items, len(kept.intersection(items.values())), left, version)


class SectionDecision(Decision):
    """The round's still-proposed sections under the rule (see the module docstring).
    ``deciding`` false (``publish``): the orchestrator's review is there only where he answered,
    on a section with a two-sound edit once every such edit of its page has his verdict, and
    nothing is said to be accepted or rejected."""

    def __init__(self, now: RefineNow, readings: Readings, logger: logging.Logger, *,
                 deciding: bool) -> None:
        self.now, self.readings, self.logger, self.deciding = now, readings, logger, deciding
        self.decided: list[str] = []
        self.pages: dict[str, PagePlan] = {}
        for page_id, sections in sections_of(readings).items():
            waiting = now.waiting(page_id)
            self.decided += [section for section in sections if section not in waiting]
            proposals = [waiting[section] for section in waiting if section in sections
                         and all(item_id in readings.outcome
                                 for item_id in sections[section].values())]
            changed = [item_id for proposal in proposals
                       for number, item_id in sections[proposal["id"]].items()
                       if proposal["edits"][number - 1]
                       != {key: readings.items[item_id][key] for key in ("old", "new")}]
            if changed:
                raise StageError(f"{len(changed)} edits are not the ones that were read: "
                                 f"{changed[:6]}")
            if proposals:
                self.pages[page_id] = PagePlan(now, page_id, now.source(page_id), proposals,
                                               readings)

    def _reader(self, name: str, items: Mapping[int, str]) -> dict[str, Any]:
        """One reader's review of a section."""
        verdicts, notes = {}, []
        for number, item_id in sorted(items.items()):
            entry = self.readings.outcome[item_id]
            verdicts[number], note = entry["verdicts"][name], entry["notes"].get(name, "")
            if note or verdicts[number] != SOUND:
                notes.append(f"Edit {number}: {verdicts[number]}. {note}".strip())
        sound = sum(1 for verdict in verdicts.values() if verdict == SOUND)
        return {"by": name, "verdict": max(verdicts.values(), key=_WORSE.__getitem__),
                "note": " ".join([f"{sound} of {len(items)} edits sound.", *notes]),
                "suggestion": None}

    def _answered(self, plan: PagePlan, section: SectionPlan) -> bool:
        """Whether a published section carries the orchestrator's review."""
        def asked(items: Mapping[int, str]) -> set[str]:
            return {item_id for item_id in items.values()
                    if self.readings.outcome[item_id]["status"] == MINE}

        return (bool(asked(section.items))
                and all(asked(other.items) <= set(self.readings.own) for other in plan.sections))

    def reviews(self) -> ReviewPages:
        pages: ReviewPages = {}
        for page_id, plan in self.pages.items():
            for section in plan.sections:
                readers = self.readings.outcome[section.items[1]]["verdicts"]
                reviews = [self._reader(name, section.items) for name in readers]
                if self.deciding or self._answered(plan, section):
                    reviews.append(section.review(self.deciding))
                pages.setdefault(page_id, {})[section.proposal["id"]] = {
                    "of": fix_of(section.proposal, REFINE), "reviews": reviews}
        return pages

    def lines(self) -> list[str]:
        sections = [section for plan in self.pages.values() for section in plan.sections]
        found = Counter("accepted in the orchestrator's version" if section.version
                        else f"{section.status} as the model proposed"
                        if section.status == ACCEPTED else section.status for section in sections)
        words = {key: sum(plan.judged.words[key] for plan in self.pages.values())
                 for key in ("now", "after")}
        dropped = {page_id: dict(plan.judged.dropped) for page_id, plan in self.pages.items()
                   if plan.judged.dropped}
        unfit = [section.proposal["id"] for section in sections
                 if section.status == ACCEPTED and section.version is None
                 and self.now.problem(section.proposal)]
        return [f"{len(self.readings.kept)} of {len(self.readings.outcome)} edits pass the rule; "
                f"sections: {dict(found)}; decided meanwhile and left as they are: "
                f"{len(self.decided)} {self.decided}",
                f"words of the pages: {words['now']} now, {words['after']} after",
                f"passing edits that step 10's own check drops, by page: {dropped}",
                f"sections to accept as proposed that do not fit their page alone now: "
                f"{len(unfit)} {unfit}"]

    def _taken(self, store: FixStore, page_id: str, section: SectionPlan) -> dict[str, str]:
        """Accept one section; returns why the store refused it (``{}``: accepted)."""
        proposal = section.proposal
        try:
            if section.version is None:
                return store.accept(page_id, [proposal["id"]])["refused"]
            return store.accept_as(page_id, proposal["id"], section.version,
                                   fix_of(proposal, REFINE), [ORCHESTRATOR])["refused"]
        except FixRefused as exc:
            return {proposal["id"]: exc.args[0]}

    def apply(self, store: FixStore) -> Settled:
        """Page by page: the rejects, then the accepts one by one, in more passes until a pass
        takes none (a section can depend on another being accepted first)."""
        settled = Settled()
        for page_id, plan in self.pages.items():
            rejects = [section.proposal["id"] for section in plan.sections
                       if section.status == REJECTED]
            if rejects:
                settled.rejected += len(store.reject(page_id, rejects)["rejected"])
            left = [section for section in plan.sections if section.status == ACCEPTED]
            accepts = len(left)
            refused: dict[str, str] = {}
            while left:
                refused = {}
                for section in left:
                    refused.update(self._taken(store, page_id, section))
                waiting = [section for section in left if section.proposal["id"] in refused]
                if len(waiting) == len(left):
                    break
                left = waiting
            settled.accepted += accepts - len(refused)
            settled.refused.update(refused)
            self.logger.info(f"{page_id}: accepted {accepts - len(refused)} of {accepts} "
                             f"sections, rejected {len(rejects)}")
        return settled
