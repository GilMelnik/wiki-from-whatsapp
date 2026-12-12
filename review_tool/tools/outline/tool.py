"""The Outline page of the review server: ``python -m review_tool --tool outline``.

The owner scans the written wiki as an outline (every page in the plan's order, under its
categories, with its lead and its ``##`` / ``###`` sections and the words and claims of each),
reads a section, and moves it, or one paragraph of its own text under a heading the owner
types, to another page with a click: code does the move (``step_9_review.section_move``),
no model is called and no page is rewritten. The sections and paragraphs the placement check
suggests moving carry a mark (``suggestions``). Endpoints, under ``/api/outline``:

- ``GET  /outline``      ``{pages: [view.OutlineView page + marks per section], suggestions:
  {file, exists, problem, counts, groups: [{id, title, why, items: [item + state, reason,
  target_title]}]}, moves, last_move}``; a section's ``marks`` are the waiting items naming
  it or a paragraph of it (``blocks`` set); ``moves`` how many moves are stored (not undone);
  ``last_move`` the last one not undone (``{id, at, request, cut, claims, title,
  target_title}``, ``request.paragraph`` set for a paragraph; ``null``: none), the one
  ``/undo`` can undo
- ``GET  /unit?page_id=&heading=&parent=``  one section's markdown with its counts and
  ``paragraphs`` (the blocks of its own text: ``{id, text, words, claims}``) and ``after``
  (its text after them: its sub-sections); no ``heading``: the page's lead (no paragraphs)
- ``POST /preview``      a ``MoveBody`` (``paragraph: {blocks, heading}`` to move a paragraph
  of the section as a new section with that heading) → the move's plan
  (``MovePlan.summary``, with its ``digest``) and ``highlights``: each page whose text the
  move changes, as the parts the reader draws (``highlights``; ``null`` when they cannot be
  worked out, a bug that is logged), nothing stored
- ``POST /move``         a ``MoveBody`` with the preview's ``digest`` and ``accept_problems``
  → the stored move (the plan with ``id``, ``at`` and ``backups``); refused when the plan made under
  the locks is not the previewed one; every suggested item whose text the move took off its
  page is marked ``moved`` (``step_9_review.suggestions_file.carried``)
- ``POST /undo``         ``{id}`` → the move's log entry: the files of the last move put back
  exactly as they were before it (``SectionStore.undo``); the suggestions that move marked
  ``moved`` wait again
- ``POST /suggestions/dismiss`` | ``/suggestions/restore``  ``{page_id, heading, parent,
  blocks}`` (``blocks``: a paragraph item's, ``null`` for a unit's) → the listing of
  ``GET /outline``
- ``GET  /fixes``        the pages with fixes the update call proposed, with counts by status
  (``fixes.fixes_list``)
- ``GET  /fixes/page?page_id=``  one page's fixes, each checked on the page as it stands now,
  a proposed fix's edits shown where they stand as ``passages`` (the paragraphs they touch in
  full, marked, with the unchanged paragraph and headings around them as context, and the
  headings they stand under) and ``undrawn`` (``highlights.fix_passages``), and the page's
  ``digest`` (``fixes.fixes_page``); 404 when the page has none
- ``POST /fixes/accept`` | ``/fixes/reject``  ``{page_id, fix_ids, digest}`` (``fix_ids``
  ``null``: every still-proposed fix of the page) → ``{result, list, page}``: what
  ``FixStore.accept`` / ``reject`` answered, then ``GET /fixes`` and ``GET /fixes/page`` as
  they are now; refused (409) when the page or its fixes changed since the ``digest`` was read
- ``POST /fixes/undo``   ``{id}`` → ``{result, list, page}``: the last accept put back
  (``FixStore.undo``)
- ``GET /language``, ``GET /language/page?page_id=``, ``POST /language/accept`` |
  ``/language/reject`` | ``/language/undo``: the same for the language edits step 10 proposed
  (``fixes.fixes_list`` of ``LANGUAGE``, ``fixes.language_page``; ``FixStore`` with
  ``language_store.LANGUAGE_EDITS``), by the same handlers; an accept of every edit of a page
  (``fix_ids`` ``null``) leaves those with a warning and names them (``left``)

A move or a decision on fixes that cannot be made (``page_files.Refused``, ``MoveRefused``,
``FixRefused``: no page written yet, a section or paragraph that is not there (or no
longer the text named), a page that is due for step 8, a heading the target has already or
that is not one line of plain text, new problems not accepted, pages changed since the
preview, an undo of a move that is not the last or whose files changed since) → 409 with the reason in
English; a page or unit the outline does not have → 404; the files locked by another writer →
423; while a step rewrites the pages or the assignments the frame answers 423 to every write.
The move takes the file locks itself (``SectionStore``), so no ``StoreHandle.mutate`` is held
here; the outline reloads when any file it reads changed. A preview is worked out on the
outline's snapshot of the files (``OutlineView``: the wiki read and what step 8 would do per
page, neither changed by a plan), so ``watched`` must name every file a move reads (the
toolset passes them all); a file changed since makes the snapshot load again first. The stored
move is planned again by the store on the files as they are then, under its locks, and must
come out as the previewed one (its digest).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from page_engine.fixes.fixes_file import FIXES, LANGUAGE
from page_engine.model.paragraphs import Paragraph
from page_engine.model.sections import Place, SectionError, UnitRef
from page_engine.runs.fix_store import CONTENT, FixStore
from page_engine.runs.language_store import LANGUAGE_EDITS
from page_engine.runs.page_files import Refused
from review_tool.registry import ToolSpec
from review_tool.stores import StoreHandle
from review_tool.tools.outline.fixes import fixes_list, fixes_page, language_page
from review_tool.tools.outline.highlights import highlights
from review_tool.tools.outline.suggestions import STATES, WAITING, item_state
from review_tool.tools.outline.view import OutlineView
from step_6_plan.model import PlanError
from step_9_review.section_move import MoveRequest, SectionMover
from step_9_review.section_store import SectionStore
from step_9_review.suggestions_file import (
    DISMISSED,
    Key,
    PlaceModel,
    SuggestionsError,
    SuggestionsFile,
)
from utils.json_io import read_json_if_present

logger = logging.getLogger(__name__)
# Each kind of proposal: its kind in the store, its page as the screen shows it, and the word
# a missing page's answer uses.
KINDS = {FIXES: (CONTENT, fixes_page, "fixes"), LANGUAGE: (LANGUAGE_EDITS, language_page,
                                                          "language edits")}


class UndoBody(BaseModel):
    id: int


class FixesBody(BaseModel):
    page_id: str
    fix_ids: list[str] | None = None
    digest: str | None = None


def _key(page_id: str, heading: str, parent: str | None, blocks: list[str] | None) -> Key:
    return page_id, heading, parent, None if blocks is None else tuple(blocks)


class UnitBody(BaseModel):
    page_id: str
    heading: str
    parent: str | None = None
    blocks: list[str] | None = None

    @property
    def key(self) -> Key:
        return _key(self.page_id, self.heading, self.parent, self.blocks)


class ParagraphBody(BaseModel):
    blocks: list[str]
    heading: str


class MoveBody(BaseModel):
    source: str
    heading: str
    parent: str | None = None
    target: str
    place: PlaceModel | None = None
    paragraph: ParagraphBody | None = None
    digest: str | None = None
    accept_problems: bool = False

    @property
    def key(self) -> Key:
        """The key of the suggestion this move carries out, if one names it."""
        return _key(self.source, self.heading, self.parent,
                    None if self.paragraph is None else self.paragraph.blocks)

    def request(self) -> MoveRequest:
        place = None if self.place is None else Place(**self.place.model_dump())
        paragraph = (None if self.paragraph is None
                     else Paragraph(tuple(self.paragraph.blocks), self.paragraph.heading))
        return MoveRequest(self.source, UnitRef(self.heading, self.parent), self.target, place,
                           paragraph)


@contextmanager
def _as_http_errors() -> Iterator[None]:
    try:
        yield
    except (Refused, SectionError, PlanError, FileNotFoundError) as exc:
        raise HTTPException(status_code=409, detail=str(exc.args[0])) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=423, detail=f"The pages are being written by another "
                                                    f"process; try again in a moment ({exc}).") from exc


class OutlineTool:
    NAME = "outline"
    TITLE = "Outline"
    READS = ("claims", "entities", "plan", "assignments", "pages")
    WRITES = ("assignments", "pages")

    def __init__(self, watched: Iterable[Path], suggestions: Path, moves: Path, *,
                 mover: Callable[[], SectionMover] = SectionMover) -> None:
        self.mover = mover
        self.suggestions = SuggestionsFile(suggestions)
        self.moves = moves
        self._view: StoreHandle[OutlineView] = StoreHandle(
            self._load, (*watched, moves, mover().fixes), lock_paths=())
        router = APIRouter()
        router.add_api_route("/outline", self.outline, methods=["GET"])
        router.add_api_route("/unit", self.unit, methods=["GET"])
        router.add_api_route("/preview", self.preview, methods=["POST"])
        router.add_api_route("/move", self.move, methods=["POST"])
        router.add_api_route("/undo", self.undo, methods=["POST"])
        router.add_api_route("/suggestions/dismiss", self.dismiss, methods=["POST"])
        router.add_api_route("/suggestions/restore", self.restore, methods=["POST"])
        router.add_api_route("/fixes", self.fixes, methods=["GET"])
        router.add_api_route("/fixes/page", self.fixes_page, methods=["GET"])
        router.add_api_route("/fixes/accept", self.accept_fixes, methods=["POST"])
        router.add_api_route("/fixes/reject", self.reject_fixes, methods=["POST"])
        router.add_api_route("/fixes/undo", self.undo_accept, methods=["POST"])
        router.add_api_route("/language", self.language, methods=["GET"])
        router.add_api_route("/language/page", self.language_page, methods=["GET"])
        router.add_api_route("/language/accept", self.accept_language, methods=["POST"])
        router.add_api_route("/language/reject", self.reject_language, methods=["POST"])
        router.add_api_route("/language/undo", self.undo_language, methods=["POST"])
        self.spec = ToolSpec(name=self.NAME, title=self.TITLE, router=router,
                             reads=self.READS, writes=self.WRITES)

    def _load(self) -> OutlineView:
        mover = self.mover()
        wiki = mover.load()
        return OutlineView(wiki, mover.runner(wiki, wiki.corpus)[1])

    def _get(self) -> OutlineView:
        with _as_http_errors():
            return self._view.get()

    # ------------------------------------------------------------------ reads

    def _suggestions(self, view: OutlineView, moves: list[dict[str, Any]]) -> dict[str, Any]:
        answer = {"file": str(self.suggestions.path), "exists": self.suggestions.path.is_file(),
                  "problem": None, "counts": dict.fromkeys(STATES, 0), "groups": []}
        try:
            groups = self.suggestions.groups()
        except SuggestionsError as exc:
            return {**answer, "problem": exc.args[0]}
        bodies = {page_id: view.body(page_id) for page_id in view.plan["pages"]}
        titles = {pid: page["title_he"] for pid, page in view.plan["pages"].items()}
        moved_blocks: dict[tuple[str, str, str | None], set[str]] = {}
        for entry in moves:
            request = entry["request"]
            if not entry.get("undone") and request.get("paragraph"):
                unit = (request["source"], request["unit"]["heading"], request["unit"]["parent"])
                moved_blocks.setdefault(unit, set()).update(request["paragraph"]["blocks"])
        shown = []
        for group in groups:
            items = []
            for item in group.items:
                state, reason = item_state(item, view.plan, bodies, moved_blocks)
                answer["counts"][state] += 1
                items.append({**item.model_dump(), "state": state, "reason": reason,
                              "title": titles.get(item.page_id),
                              "target_title": titles.get(item.target_page_id)})
            shown.append({"id": group.id, "title": group.title, "why": group.why,
                          "items": items})
        return {**answer, "groups": shown}

    def outline(self) -> dict[str, Any]:
        view = self._get()
        moves = (read_json_if_present(self.moves) or {}).get("moves") or []
        suggestions = self._suggestions(view, moves)
        marks: dict[tuple[str, str, str | None], list[dict[str, Any]]] = {}
        for group in suggestions["groups"]:
            for item in group["items"]:
                if item["state"] == WAITING:
                    marks.setdefault((item["page_id"], item["heading"], item["parent"]), []).append(
                        {**item, "group_id": group["id"]})
        pages = [{**page, "sections": [
            {**section, "marks": marks.get((page["id"], section["heading"], section["parent"]), [])}
            for section in page["sections"]]} for page in view.pages()]
        last = next((entry for entry in reversed(moves) if not entry.get("undone")), None)
        titles = {pid: page["title_he"] for pid, page in view.plan["pages"].items()}
        last_move = None if last is None else {
            key: last.get(key) for key in ("id", "at", "request", "cut", "claims")} | {
            "title": titles.get(last["request"]["source"]),
            "target_title": titles.get(last["request"]["target"])}
        return {"pages": pages, "suggestions": suggestions,
                "moves": sum(1 for entry in moves if not entry.get("undone")),
                "last_move": last_move}

    def unit(self, page_id: str, heading: str | None = None,
             parent: str | None = None) -> dict[str, Any]:
        view = self._get()
        try:
            return view.unit(page_id, heading, parent)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"The page {page_id} has no text.") from exc
        except SectionError as exc:
            raise HTTPException(status_code=404, detail=exc.args[0]) from exc

    def preview(self, body: MoveBody) -> dict[str, Any]:
        view = self._get()
        with _as_http_errors():
            plan = self.mover().plan(body.request(), view.wiki, view.jobs)
        try:
            marked = highlights(plan, view.plan)
        except ValueError as exc:
            logger.error(f"The highlights of the move of {plan.request.describe()} could not be "
                         f"worked out: {exc}")
            marked = None
        return {**plan.summary(), "highlights": marked}

    # ------------------------------------------------------------------ writes

    def move(self, body: MoveBody) -> dict[str, Any]:
        if body.digest is None:
            raise HTTPException(status_code=422, detail="Preview the move first: a move is stored "
                                                        "only with its preview's digest.")
        with _as_http_errors():
            stored = SectionStore(self.mover(), self.moves).store(
                body.request(), body.digest, accept_problems=body.accept_problems)
        try:
            self.suggestions.mark_moved(body.request(), stored["id"])
        except (SuggestionsError, TimeoutError) as exc:
            logger.warning(f"The move is stored; its suggestions could not be marked: {exc}")
        return stored

    def undo(self, body: UndoBody) -> dict[str, Any]:
        with _as_http_errors():
            entry = SectionStore(self.mover(), self.moves).undo(body.id)
        request = entry["request"]
        unit, paragraph = request["unit"], request.get("paragraph")
        key = _key(request["source"], unit["heading"], unit["parent"],
                   None if paragraph is None else paragraph["blocks"])
        try:
            self.suggestions.unmark_moved(entry["id"], key, request["target"])
        except (SuggestionsError, TimeoutError) as exc:
            logger.warning(f"The move is undone; its suggestions could not be set back: {exc}")
        return entry

    def _decide(self, body: UnitBody, dismiss: bool) -> dict[str, Any]:
        try:
            item = self.suggestions.find(body.key)
        except SuggestionsError as exc:
            raise HTTPException(status_code=409, detail=exc.args[0]) from exc
        if item is None:
            raise HTTPException(status_code=404, detail="No suggestion names "
                                + ("the section" if body.blocks is None else "that paragraph of")
                                + f" «{body.heading}» of {body.page_id}.")
        if dismiss and item.status is not None:
            raise HTTPException(status_code=409, detail=f"That suggestion is already {item.status}.")
        if not dismiss and item.status != DISMISSED:
            raise HTTPException(status_code=409, detail="That suggestion is not dismissed.")
        with _as_http_errors():
            self.suggestions.set_status(body.key, DISMISSED if dismiss else None)
        return self.outline()

    def dismiss(self, body: UnitBody) -> dict[str, Any]:
        return self._decide(body, True)

    def restore(self, body: UnitBody) -> dict[str, Any]:
        return self._decide(body, False)

    # ------------------------------------------------------------------ fixes and language

    def _list(self, kind: str) -> dict[str, Any]:
        return fixes_list(self._get(), self.mover().fixes, kind)

    def _page(self, kind: str, page_id: str) -> dict[str, Any]:
        _, shown, words = KINDS[kind]
        try:
            return shown(self._get(), page_id)
        except KeyError as exc:
            raise HTTPException(status_code=404,
                                detail=f"The page {page_id} has no {words}.") from exc

    def _decided(self, result: dict[str, Any], page_id: str, kind: str) -> dict[str, Any]:
        """A decision's answer with the list and the page of ``kind`` as they are now."""
        view = self._get()
        try:
            page = KINDS[kind][1](view, page_id)
        except KeyError:
            page = None
        return {"result": result, "list": fixes_list(view, self.mover().fixes, kind),
                "page": page}

    def _decide_proposals(self, body: FixesBody, accept: bool, kind: str) -> dict[str, Any]:
        if body.digest is None:
            raise HTTPException(status_code=422, detail="Load the page's fixes first: a decision "
                                                        "is made only with their digest.")
        store = FixStore(self.mover(), KINDS[kind][0])
        with _as_http_errors():
            decide = store.accept if accept else store.reject
            result = decide(body.page_id, body.fix_ids, digest=body.digest)
        return self._decided(result, body.page_id, kind)

    def _undo(self, body: UndoBody, kind: str) -> dict[str, Any]:
        with _as_http_errors():
            entry = FixStore(self.mover()).undo(body.id)
        return self._decided(entry, entry["page_id"], kind)

    def fixes(self) -> dict[str, Any]:
        return self._list(FIXES)

    def fixes_page(self, page_id: str) -> dict[str, Any]:
        return self._page(FIXES, page_id)

    def accept_fixes(self, body: FixesBody) -> dict[str, Any]:
        return self._decide_proposals(body, True, FIXES)

    def reject_fixes(self, body: FixesBody) -> dict[str, Any]:
        return self._decide_proposals(body, False, FIXES)

    def undo_accept(self, body: UndoBody) -> dict[str, Any]:
        return self._undo(body, FIXES)

    def language(self) -> dict[str, Any]:
        return self._list(LANGUAGE)

    def language_page(self, page_id: str) -> dict[str, Any]:
        return self._page(LANGUAGE, page_id)

    def accept_language(self, body: FixesBody) -> dict[str, Any]:
        return self._decide_proposals(body, True, LANGUAGE)

    def reject_language(self, body: FixesBody) -> dict[str, Any]:
        return self._decide_proposals(body, False, LANGUAGE)

    def undo_language(self, body: UndoBody) -> dict[str, Any]:
        return self._undo(body, LANGUAGE)
