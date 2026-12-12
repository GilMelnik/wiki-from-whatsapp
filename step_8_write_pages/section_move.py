"""Move one section of a written page to another page, or cut it, by code: no model call and
no rewriting (the owner's flow of 2026-12-08). ``SectionMover.plan`` works it all out and
stores nothing (the preview); ``step_8_write_pages.section_store`` stores a plan.

What moves (``MoveRequest``; the text work is ``step_8_write_pages.sections``):

- the UNIT's text exactly as written, with its marks; a wiki link in it to the target page
  becomes plain text (its visible text), a link to the source page stays (it is a valid link
  on the target), every other link is untouched;
- every claim the unit cites that is a claim of the source page: in its assignment record
  the source page becomes the target (a main claim becomes a main claim of the target, a
  mention a mention), pinned by hand (``manual: true``) as the Plan tool pins a moved claim,
  so the assignment step never asks for it again;
- the points whose claims all move; a point with moved and staying claims stays on the
  source with the staying ones, and a copy of it (same kind and statement) holding the moved
  ones goes to the target (``split_points``), so both pages account for every main claim;
- on the source, outside the unit, only the moved claims' marks are taken out: every word
  stays. Each sentence that lost a mark is reported (``sentences``), flagged when it is left
  with no mark at all, for the owner to edit by hand after the move (step 8's checks do not
  require a mark on every sentence).

A PARAGRAPH of a unit's own text moves the same way (``MoveRequest.paragraph``; the text work
is ``step_8_write_pages.paragraphs``): its blocks leave the unit, and on the target they are a
new unit under the heading the request carries, at its place. Everything above and below holds
for it as for a unit: the same code works out both (``paragraphs.taken`` says what leaves). A
paragraph that is no longer the text named, that is not in one unit's own text, or that is all
of a unit's text (move the whole section instead) is refused.

``cut`` (no place): the same on the source and in the assignments, but no text and no point
reaches the target: its next step-8 run writes it (or updates it) with the claims, a paid
call that is the point of a cut (the flow that writes a new page from cut sections).

Both pages must be CURRENT for step 8 before a move (``jobs.Job.movable``: step 8 has
nothing to write for their claims; a page that is due only to be asked about earlier moves, or
whose fixes wait for the owner, is current, task 98, and so is a page that only lost claims it
never told, task 99: they stay in its stored state until a run settles them or an ask covers
them); otherwise the move is refused, so a move
never hides a change step 8 still has to write. After the move each page is stored as step 8
stores a page (``PagesRun.item``: the front matter built in code, the withheld claims
accounted for) with the state step 8 computes for it from the new assignments
(``PagesRun.plan``), so the next step-8 run asks no full write for either; it asks both pages
for fixes about the move (``moves_due``). For a page whose fixes wait, what the move did not
change keeps its stored state (``fixes_file.carried_state``), so a change the page was not
written for yet stays due. A third page whose stored claim records change because a moved
claim is mentioned there or contradicts one of its claims (its text and claims stay the same)
gets its state refreshed the same way (``PagesRun.kept``) when it was current before; it is
listed in ``others``.

The text a move starts from is the EFFECTIVE page (the owner's edited copy when there is
one), and the stored page holds it with the move applied, so no edit of the owner's is lost.
A page's ``language_edits`` record stays with it; the target's also gets the fingerprints of
the moved sentences that had been proofread on the source, so proofreading reads only the
sentences the move changed.

The checks: step 8's own (``checks.problems``) on both pages before and after, with the
sentences each page held before (and, on the target, the moved ones) treated as kept text
(``AnswerRules.frozen``) as an update treats them; a problem found after but not before is
NEW (``checks.new_problems``: a problem whose list only shrank is not). A plan lists the problems; the store refuses a plan with new problems unless told, and
any plan whose ``digest`` is not the one the owner previewed.
"""

from __future__ import annotations

import copy
import logging
from collections.abc import Collection, Mapping
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from step_5_same_complaint.claim_records import ClaimSources
from step_5_same_complaint.withhold import REASON as WITHHELD
from step_8_write_pages.checks import (
    SENTENCES,
    cited_ids,
    new_problems,
    problems,
    rules_for,
    sentences,
)
from step_8_write_pages.fixes_file import STATE_KEYS, carried_state, read_fixes
from step_8_write_pages.inputs import MAIN, PAGES_CONFIG, Corpus, PageContext
from step_8_write_pages.jobs import KEEP
from step_8_write_pages.names_in_text import link_text
from step_8_write_pages.paragraphs import Paragraph, taken
from step_8_write_pages.points import LeftOut, Point
from step_8_write_pages.run import WRITE_CONFIG, Job, PagesRun
from step_8_write_pages.sections import (
    AFTER,
    END_OF,
    START_OF,
    SUB,
    Place,
    SectionError,
    SentenceChange,
    UnitRef,
    find_unit,
    inserted,
    strip_marks,
    unlinked,
)
from step_8_write_pages.writer import current_text, text_report
from utils.config import LLM_CONFIG
from utils.json_io import read_json_if_present
from utils.paths import ASSIGNMENTS, PAGE_FIXES_PATH, SECTION_MOVES_PATH, WIKI_PAGES, Artifact, resolve
from utils.reconcile import fingerprint, load_previous
from utils.timestamps import utc_now_z

MOVE_MODE = PAGES_CONFIG["sections"]["move_mode"]
MANUAL = "manual"


class MoveRefused(Exception):
    """The move cannot be made now; ``args[0]`` says why in English. Nothing was written."""


@dataclass(frozen=True)
class MoveRequest:
    """Move ``unit`` of page ``source`` to page ``target`` at ``place``; no place: cut.
    ``paragraph``: move only that paragraph of the unit's own text, as a new unit under its
    heading (a cut of a paragraph takes it off the source; its heading is checked but not used,
    as no text reaches the target)."""

    source: str
    unit: UnitRef
    target: str
    place: Place | None = None
    paragraph: Paragraph | None = None

    @property
    def cut(self) -> bool:
        return self.place is None

    def describe(self) -> str:
        """What moves, in English, for the log."""
        if self.paragraph is None:
            return self.unit.describe()
        return (f"a paragraph of {len(self.paragraph.blocks)} block(s) of {self.unit.describe()} "
                f"as «{self.paragraph.heading}»")

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class PageChange:
    """One page's text before and after the move and step 8's problems on each."""

    page_id: str
    before: str
    after: str
    problems_before: list[str]
    problems_after: list[str]

    @property
    def new_problems(self) -> list[str]:
        return new_problems(self.problems_before, self.problems_after)


@dataclass
class MovePlan:
    """Everything a move does (see the module docstring); ``records``, ``items`` and
    ``states`` are what a store writes (assignment records by short id; C9 items and
    ``metadata.pages`` states by page id)."""

    request: MoveRequest
    unit: str
    claims: list[str]
    points: list[Point]
    split_points: list[dict[str, Any]]
    sentences: list[SentenceChange]
    unlinked: int
    pages: dict[str, PageChange]
    others: list[str]
    target_due: bool
    records: dict[str, dict[str, Any]] = field(default_factory=dict)
    items: dict[str, dict[str, Any]] = field(default_factory=dict)
    states: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def new_problems(self) -> dict[str, list[str]]:
        return {pid: change.new_problems for pid, change in self.pages.items()
                if change.new_problems}

    @property
    def digest(self) -> str:
        """A fingerprint of what the move writes and the preview shows: both pages' resulting
        text, the sentence changes, the claims, the split points, the third pages and the new
        problems. A store refuses a plan whose digest is not the previewed one."""
        return fingerprint({
            "request": self.request.as_dict(), "unit": self.unit, "claims": self.claims,
            "pages": {pid: change.after for pid, change in self.pages.items()},
            "sentences": [asdict(change) for change in self.sentences],
            "split_points": self.split_points, "others": self.others,
            "new_problems": self.new_problems})

    def summary(self) -> dict[str, Any]:
        """The plan as the review site shows it (what a store writes left out), with its
        ``digest``."""
        return {
            "request": self.request.as_dict(), "cut": self.request.cut, "unit": self.unit,
            "claims": self.claims, "points": self.points, "split_points": self.split_points,
            "sentences": [asdict(change) for change in self.sentences],
            "unlinked": self.unlinked, "others": self.others, "target_due": self.target_due,
            "pages": {pid: {**asdict(change), "new_problems": change.new_problems}
                      for pid, change in self.pages.items()},
            "new_problems": self.new_problems, "digest": self.digest,
        }


@dataclass(frozen=True)
class Wiki:
    """The files a move reads: the corpus (claim records, effective plan and assignments),
    step 8's own pages file, the owner's edited copy (``None``: none), the effective
    assignments payload, the fixes file and the moves of the moves log."""

    corpus: Corpus
    previous: dict[str, Any]
    edited: dict[str, Any] | None
    assignments: dict[str, Any]
    fixes: dict[str, Any] = field(default_factory=dict)
    moves: list[dict[str, Any]] = field(default_factory=list)

    @property
    def effective(self) -> dict[str, Any]:
        return dict(((self.edited or self.previous).get("pages")) or {})

    def page(self, page_id: str) -> dict[str, Any] | None:
        """The effective page (the owner's edit when there is one)."""
        return self.effective.get(page_id) or (self.previous.get("pages") or {}).get(page_id)


def moved_record(record: Mapping[str, Any], source: str, target: str) -> dict[str, Any]:
    """The assignment record with the page ``source`` replaced by ``target`` (each page once,
    the order kept) and pinned by hand."""
    pages = list(dict.fromkeys(target if pid == source else pid for pid in record["pages"]))
    return {**copy.deepcopy(dict(record)), "pages": pages, MANUAL: True}


def _checked_left_out(left_out: Collection[LeftOut]) -> list[LeftOut]:
    """``left_out`` as the writer answers it: without the withheld claims code adds."""
    return [dict(entry) for entry in left_out if entry["reason"] != WITHHELD]


class SectionMover:
    """Plans section moves on the pipeline's files (defaults) or on the given ones;
    ``model``: the write stage's model step 8 runs with (default: the configured one)."""

    def __init__(self, *, pages: Artifact = WIKI_PAGES, assignments: Artifact = ASSIGNMENTS,
                 sources: ClaimSources = ClaimSources(), plan_path: Path | None = None,
                 model: str | None = None, logger: logging.Logger | None = None,
                 moves: Path = SECTION_MOVES_PATH, fixes: Path = PAGE_FIXES_PATH) -> None:
        self.pages = pages
        self.assignments = assignments
        self.moves = moves
        self.fixes = fixes
        self.sources = sources
        self.plan_path = plan_path
        self.logger = logger or logging.getLogger(__name__)
        # the write stage's model: who step 8's next run says writes the pages
        self.model = model or LLM_CONFIG["stages"][WRITE_CONFIG["stage"]]["model"]

    def load(self) -> Wiki:
        """The files as they are now."""
        assignments_path = resolve(self.assignments)
        corpus = Corpus.load(self.sources, self.plan_path, assignments_path)
        previous = load_previous(self.pages)
        if not previous.get("pages"):
            raise MoveRefused("No page is written yet: run step 8 first.")
        return Wiki(corpus, previous, read_json_if_present(self.pages.edited),
                    read_json_if_present(assignments_path) or {}, read_fixes(self.fixes),
                    (read_json_if_present(self.moves) or {}).get("moves") or [])

    def runner(self, wiki: Wiki, corpus: Corpus) -> tuple[PagesRun, dict[str, Job]]:
        """Step 8's run over ``corpus`` and the stored pages, and what it would do per page."""
        run = PagesRun(corpus, wiki.previous, wiki.effective, model=self.model, rebuild=False,
                       only=None, logger=self.logger, fixes=wiki.fixes, moves=wiki.moves)
        return run, {job.page_id: job for job in run.plan()}

    def plan(self, request: MoveRequest, wiki: Wiki | None = None,
             jobs: Mapping[str, Job] | None = None) -> MovePlan:
        """Work the move out on ``wiki`` (default: the files now); ``MoveRefused`` when it
        cannot be made. Stores nothing. ``jobs``: what step 8 would do per page on ``wiki``
        (``runner(wiki, wiki.corpus)[1]``), when the caller already has it for that very
        snapshot; worked out here otherwise. Neither is changed."""
        wiki = wiki or self.load()
        try:
            return _Move(self, wiki, request, jobs).plan()
        except SectionError as exc:
            raise MoveRefused(exc.args[0]) from exc


class _Move:
    """One move worked out on one snapshot of the files."""

    def __init__(self, mover: SectionMover, wiki: Wiki, request: MoveRequest,
                 jobs: Mapping[str, Job] | None = None) -> None:
        self.mover = mover
        self.wiki = wiki
        self.request = request
        self.plan_pages = wiki.corpus.plan["pages"]
        self.old_jobs = mover.runner(wiki, wiki.corpus)[1] if jobs is None else jobs

    def _require(self) -> None:
        request = self.request
        for page_id in (request.source, request.target):
            if page_id not in self.plan_pages:
                raise MoveRefused(f"The plan has no page {page_id}.")
        if request.source == request.target:
            raise MoveRefused("The section is already on that page.")
        pages = [request.source] if request.cut else [request.source, request.target]
        for page_id in pages:
            if self.wiki.page(page_id) is None:
                raise MoveRefused(f"The page {page_id} has no text yet"
                                  + ("." if page_id == request.source else
                                     ": cut the section instead (step 8 then writes the page)."))
            job = self.old_jobs.get(page_id)
            if job is None or not job.movable:
                raise MoveRefused(
                    f"The page {page_id} is due for step 8 (its claims, plan fields or writer "
                    "changed since it was written): run step 8 first, then move the section.")

    def _problems(self, context: PageContext, page: Mapping[str, Any],
                  frozen: Collection[str] = ()) -> list[str]:
        rules = rules_for(context.page_id, context.records, self.wiki.corpus.plan,
                          required=context.required_ids(), frozen=frozen,
                          withheld=context.withheld)
        return problems({**page, "left_out": _checked_left_out(page["left_out"])}, rules)

    def _split(self, points: list[Point], main: set[str]
               ) -> tuple[list[Point], list[Point], list[dict[str, Any]]]:
        """(the source's points, those that go, the split ones) for the moved main claims."""
        stay, go, split = [], [], []
        for point in points:
            moved = [sid for sid in point["claims"] if sid in main]
            kept = [sid for sid in point["claims"] if sid not in main]
            if moved:
                go.append({**point, "claims": moved})
            if kept:
                stay.append({**point, "claims": kept})
            if moved and kept:
                split.append({"kind": point["kind"], "statement": point["statement"],
                              "kept": kept, "moved": moved})
        return stay, go, split

    def _arrival(self, body: str, place: Place, heading: str) -> UnitRef:
        """The unit's name on the target once it is at ``place``."""
        if place.at == AFTER:
            anchor = find_unit(body, place.ref)
            return UnitRef(heading, anchor.parent if anchor.level == SUB else None)
        if place.at in (START_OF, END_OF):
            return UnitRef(heading, place.heading)
        return UnitRef(heading)

    def plan(self) -> MovePlan:
        request, wiki, corpus = self.request, self.wiki, self.wiki.corpus
        self._require()
        source = current_text(wiki.page(request.source))
        old_source = self.old_jobs[request.source].context
        part = taken(source["body"], find_unit(source["body"], request.unit), request.paragraph)
        raw = part.text
        claims = [sid for sid in cited_ids(raw) if sid in old_source.ids]
        main = {record["id"] for record in old_source.records
                if record["role"] == MAIN and record["id"] in claims}
        rest, changes = strip_marks(part.rest, claims)
        stay, go, split = self._split(source["points"], main)
        left = _checked_left_out(source["left_out"])
        new_source = {"body": rest, "points": stay,
                      "left_out": [entry for entry in left if entry["claim"] not in main]}
        records = {sid: moved_record(corpus.assignments[sid], request.source, request.target)
                   for sid in claims}
        new_corpus = replace(corpus, assignments={**corpus.assignments, **records})
        texts = {request.source: (source, new_source)}
        moved, count = raw, 0
        if not request.cut:
            target = current_text(wiki.page(request.target))
            text, count = unlinked(raw, request.target,
                                   lambda link: link_text(link, corpus.plan))
            body, moved = inserted(target["body"], text, part.level, part.has_subsections,
                                   request.place)
            arrival = self._arrival(target["body"], request.place, part.heading)
            try:
                find_unit(body, arrival)
            except SectionError as exc:
                raise MoveRefused(f"The page {request.target} already has a section "
                                  f"{arrival.describe()}: rename one first.") from exc
            texts[request.target] = (target, {
                "body": body, "points": [*target["points"], *go],
                "left_out": [*_checked_left_out(target["left_out"]),
                             *(entry for entry in left if entry["claim"] in main)]})
        new_run, new_jobs = self.mover.runner(wiki, new_corpus)
        if new_jobs.get(request.source) is None:
            raise MoveRefused(f"The page {request.source} would have no claims left: change the "
                              "plan instead (merge or delete the page).")
        plan = MovePlan(request, moved, claims, go, split, changes, count, {},
                        [], bool(request.cut and request.target in new_jobs
                                 and not new_jobs[request.target].movable),
                        records)
        for page_id, (before, after) in texts.items():
            self._page(plan, new_run, new_jobs[page_id], before, after,
                       frozen=sentences(before["body"]) + (sentences(moved) if page_id == request.target else []))
        self._others(plan, new_run, new_jobs)
        return plan

    def _page(self, plan: MovePlan, run: PagesRun, job: Job, before: Mapping[str, Any],
              after: Mapping[str, Any], frozen: Collection[str]) -> None:
        """The page's check results and the item and state a store writes."""
        page_id, request = job.page_id, self.request
        old = self._problems(self.old_jobs[page_id].context, before)
        new = self._problems(job.context, after, frozen)
        plan.pages[page_id] = PageChange(page_id, before["body"], after["body"], old, new)
        page = self.wiki.page(page_id)
        rules = rules_for(page_id, job.context.records, self.wiki.corpus.plan,
                          required=job.context.required_ids(), withheld=job.context.withheld)
        report = {"calls": 0, "first_problems": [], "final_problems": new, "repairs": [],
                  **text_report(after, rules, job.context),
                  MOVE_MODE: {"source": request.source, "target": request.target,
                              "unit": asdict(request.unit), "cut": request.cut,
                              "paragraph": (None if request.paragraph is None
                                            else asdict(request.paragraph))}}
        state = self.carried(page_id, job)
        plan.states[page_id] = {**state, "mode": MOVE_MODE, "report": report}
        plan.items[page_id] = run.item(
            replace(job, state=state), body=after["body"], questions=before["questions"],
            related=list(page["front_matter"].get("related") or []), points=after["points"],
            left_out=after["left_out"], generated_at=utc_now_z(),
            language_edits=self._language_edits(page_id, plan.unit))

    def carried(self, page_id: str, job: Job) -> dict[str, Any]:
        """The state the move stores for the page: the one step 8 computes after the move
        (``job``), except what the move did not change on a page whose fixes wait
        (``fixes_file.carried_state``)."""
        stored = self.wiki.previous["metadata"]["pages"][page_id]
        return carried_state(stored, self.old_jobs[page_id].state, job.state)

    def _language_edits(self, page_id: str, moved: str) -> dict[str, Any] | None:
        """The page's record of proofread sentences; the target's gains the moved sentences
        that were proofread on the source."""
        record = self.wiki.page(page_id).get("language_edits")
        if page_id != self.request.target:
            return record
        done = set((self.wiki.page(self.request.source).get("language_edits") or {})
                   .get(SENTENCES) or ())
        carried = {fingerprint(sentence) for sentence in sentences(moved)} & done
        if not carried:
            return record
        return {**(record or {}), SENTENCES: sorted({*((record or {}).get(SENTENCES) or ()),
                                                     *carried})}

    def _others(self, plan: MovePlan, run: PagesRun, jobs: Mapping[str, Job]) -> None:
        """Third pages whose claim records the move changes: their state refreshed (when
        they were current), their text checked again."""
        moving = {self.request.source, self.request.target}
        for page_id, job in jobs.items():
            old = self.old_jobs.get(page_id)
            if (page_id in moving or old is None or not old.movable
                    or all(job.state[key] == old.state[key] for key in STATE_KEYS)):
                continue
            page = self.wiki.page(page_id)
            text = current_text(page)
            stored = run.old_states[page_id]
            state = {**stored, **self.carried(page_id, job)}
            plan.items[page_id] = run.kept(Job(page_id, KEEP, job.context, state, page))
            plan.states[page_id] = state
            plan.pages[page_id] = PageChange(
                page_id, text["body"], text["body"], self._problems(old.context, text),
                self._problems(job.context, text))
            plan.others.append(page_id)
