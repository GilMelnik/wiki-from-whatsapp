"""The Editor page of the review server: ``python -m review_tool --tool editor`` (task 127b).
The owner edits a written page's text and deletes references from a browser, a phone first;
each save is stored as the owner's own edit through the one store of the pages
(``page_engine.runs.editor_store.EditorStore``: checked, backed up, undoable, with a record of
just the differences that a later save can restore). A saved change reaches the public site and
the AI agents' copy of it at the next build of the site (step 12 builds both from the same
page bodies). Endpoints, under ``/api/editor`` (the answers: ``views``):

- ``GET  /pages``   every planned page with text (``views.pages_list``)
- ``GET  /page?page_id=``  one page: its sections, the claim of every mark, its history
  (``views.page_view``); 404 when it has no text
- ``POST /check``   ``{page_id, body | restores, digest?}`` → what the new body (or the
  restore of the save ``restores``) does, nothing stored (``views.edit_answer``): the
  differences drawn, ``refused``, ``warnings`` and their ``warnings_digest``, ``leaving``,
  ``returning``, ``stopped``; 409 when ``digest`` is given and the page changed since
- ``POST /save``    ``{page_id, digest, body | restores, note, warnings_digest}`` → ``{result,
  list, page}``: the save (``EditorStore.save``: its id, the claims it took off the page, its
  warnings and the waiting proposals it left unfit), then the list and the page as they are
  now. A RESTORE is a save with ``restores``. Refused (409) when the page changed since the
  ``digest`` was read, when the check refuses the change, or when its warnings are not the
  ones the screen showed (``warnings_digest`` of ``/check``; none sent: no warning)
- ``POST /undo``    ``{id}`` → ``{result, list, page}``: the store's last accept put back
  (``FixStore.undo``; the screen offers it when that accept is an owner's save)

The tool reads the Outline's snapshot of the pages and the fixes (``OutlineTool.store_handle``,
shared as the Proofreading tool shares it) and saves on its page files (``mover``). It writes
the pages and the fixes file (``WRITES``): the server answers 423 to every POST of the tool (a
check too) while a step that rewrites them runs, and to a save while another process holds
their locks.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from page_engine.runs.editor_store import EditorStore, checked_edit, edit_check
from page_engine.runs.fix_store import FixRefused, FixStore, page_digest
from page_engine.runs.page_files import PageFiles
from review_tool.registry import ToolSpec
from review_tool.stores import StoreHandle
from review_tool.tools.editor.views import edit_answer, page_view, pages_list, worded
from review_tool.tools.outline.proposals import UndoBody, as_http_errors
from review_tool.tools.outline.view import OutlineView


class CheckBody(BaseModel):
    page_id: str
    body: str | None = None
    restores: str | None = None
    digest: str | None = None


class SaveBody(CheckBody):
    note: str = ""
    warnings_digest: str | None = None


class EditorTool:
    NAME = "editor"
    TITLE = "Editor"
    READS = ("claims", "entities", "plan", "assignments", "pages")
    WRITES = ("pages", "page_fixes")

    def __init__(self, view: StoreHandle[OutlineView], files: Callable[[], PageFiles]) -> None:
        self.view = view
        self.files = files
        router = APIRouter()
        router.add_api_route("/pages", self.pages, methods=["GET"])
        router.add_api_route("/page", self.page, methods=["GET"])
        router.add_api_route("/check", self.check, methods=["POST"])
        router.add_api_route("/save", self.save, methods=["POST"])
        router.add_api_route("/undo", self.undo, methods=["POST"])
        self.spec = ToolSpec(name=self.NAME, title=self.TITLE, router=router,
                             reads=self.READS, writes=self.WRITES)

    def _get(self) -> OutlineView:
        with as_http_errors():
            return self.view.get()

    def pages(self) -> dict[str, Any]:
        return pages_list(self._get())

    def page(self, page_id: str) -> dict[str, Any]:
        try:
            return page_view(self._get(), page_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"The page {page_id} has no text.") from exc

    def check(self, body: CheckBody) -> dict[str, Any]:
        view = self._get()
        with as_http_errors():
            check = edit_check(view.wiki, view.jobs.get(body.page_id), body.page_id)
            if body.digest is not None and body.digest != page_digest(
                    view.wiki.page(body.page_id), check.saves):
                raise FixRefused(f"The page {body.page_id} changed since this screen was "
                                 "loaded: look at it again.")
            found = checked_edit(check, body.body, body.restores)
        return edit_answer(view, check, found)

    def _done(self, result: dict[str, Any], page_id: str) -> dict[str, Any]:
        """A save's (or an undo's) answer with the list and the page as they are now (a save's
        claims and proposals in words, ``views.worded``)."""
        view = self._get()
        if "save" in result:
            result = {**result, **worded(view, result)}
        try:
            page = page_view(view, page_id)
        except KeyError:
            page = None
        return {"result": result, "list": pages_list(view), "page": page}

    def save(self, body: SaveBody) -> dict[str, Any]:
        if body.digest is None:
            raise HTTPException(status_code=422, detail="Load the page first: a save is made "
                                                        "only with its digest.")
        with as_http_errors():
            result = EditorStore(self.files()).save(
                body.page_id, body.digest, body=body.body, restores=body.restores,
                note=body.note, warnings_digest=body.warnings_digest)
        return self._done(result, body.page_id)

    def undo(self, body: UndoBody) -> dict[str, Any]:
        with as_http_errors():
            entry = FixStore(self.files()).undo(body.id)
        return self._done(entry, entry["page_id"])
