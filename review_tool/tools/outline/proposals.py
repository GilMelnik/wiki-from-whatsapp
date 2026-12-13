"""One kind of proposal of the pages-and-fixes store, as routes (task 107): the pages with
proposals of that kind, one page's proposals, accept, reject and undo of the last accept, all
decided by ``page_engine.runs.fix_store.FixStore``. The Outline tool serves the fixes by one
(``/fixes``), the Proofreading tool the language edits by another (``/edits``); both read the
one snapshot of the files the Outline holds (``StoreHandle[OutlineView]``, shared).

Under ``route``:

- ``GET  <route>``             the listing (``listing(view, fixes_path)``)
- ``GET  <route>/page?page_id=``  one page's proposals (``shown(view, page_id)``); 404 when the
  page has none
- ``POST <route>/accept`` | ``<route>/reject``  ``{page_id, fix_ids, digest, group}`` →
  ``{result, list, page}``: what ``FixStore.accept`` / ``reject`` answered, then the listing
  and the page as they are now; refused (409) when the page or its proposals changed since the
  ``digest`` was read. ``fix_ids`` ``null`` decides every still-proposed proposal of the page
  at once, of ``group`` when one is named: only as the desk's ``bulk`` allows (the group each
  of accept and reject takes at once; ``None``: no group), else 422
- ``POST <route>/undo``        ``{id}`` → ``{result, list, page}``: the last accept put back
  (``FixStore.undo``; the last accept of either kind)

A decision that cannot be made (``page_files.Refused``: ``FixRefused``, no page written yet)
→ 409 with the reason in English; the files locked by another writer → 423.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from page_engine.model.sections import SectionError
from page_engine.runs.fix_store import FixStore, Proposals
from page_engine.runs.page_files import PageFiles, Refused
from review_tool.stores import StoreHandle
from review_tool.tools.outline.view import OutlineView
from step_6_plan.model import PlanError

ACCEPT, REJECT = "accept", "reject"
# The bulk decisions of a kind without groups: every still-proposed proposal of a page.
NO_GROUPS: Mapping[str, str | None] = {ACCEPT: None, REJECT: None}
Listing = Callable[[OutlineView, Path], dict[str, Any]]
Shown = Callable[[OutlineView, str], dict[str, Any]]


class UndoBody(BaseModel):
    id: int


class ProposalsBody(BaseModel):
    page_id: str
    fix_ids: list[str] | None = None
    digest: str | None = None
    group: str | None = None


@contextmanager
def as_http_errors() -> Iterator[None]:
    """A refusal of the page files as 409, their locks held by another writer as 423."""
    try:
        yield
    except (Refused, SectionError, PlanError, FileNotFoundError) as exc:
        raise HTTPException(status_code=409, detail=str(exc.args[0])) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=423, detail=f"The pages are being written by another "
                                                    f"process; try again in a moment ({exc}).") from exc


class ProposalDesk:
    """The routes of one kind of proposal (see the module docstring): ``view`` the shared
    snapshot, ``files`` the page files a decision works on (the section mover), ``kind`` whose
    proposals, ``listing`` / ``shown`` the list and one page as the screens show them,
    ``bulk`` the group accept and reject each take at once."""

    def __init__(self, view: StoreHandle[OutlineView], files: Callable[[], PageFiles],
                 kind: Proposals, listing: Listing, shown: Shown,
                 bulk: Mapping[str, str | None] = NO_GROUPS) -> None:
        self.view = view
        self.files = files
        self.kind = kind
        self.listing = listing
        self.shown = shown
        self.bulk = bulk

    def add_routes(self, router: APIRouter, route: str) -> None:
        router.add_api_route(route, self.pages, methods=["GET"])
        router.add_api_route(f"{route}/page", self.page, methods=["GET"])
        router.add_api_route(f"{route}/{ACCEPT}", self.accept, methods=["POST"])
        router.add_api_route(f"{route}/{REJECT}", self.reject, methods=["POST"])
        router.add_api_route(f"{route}/undo", self.undo, methods=["POST"])

    def _get(self) -> OutlineView:
        with as_http_errors():
            return self.view.get()

    def pages(self) -> dict[str, Any]:
        return self.listing(self._get(), self.files().fixes)

    def page(self, page_id: str) -> dict[str, Any]:
        try:
            return self.shown(self._get(), page_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"The page {page_id} has no "
                                                        f"{self.kind.plural}.") from exc

    def _decided(self, result: dict[str, Any], page_id: str) -> dict[str, Any]:
        """A decision's answer with the listing and the page as they are now."""
        view = self._get()
        try:
            page = self.shown(view, page_id)
        except KeyError:
            page = None
        return {"result": result, "list": self.listing(view, self.files().fixes), "page": page}

    def _decide(self, body: ProposalsBody, route: str) -> dict[str, Any]:
        if body.digest is None:
            raise HTTPException(status_code=422, detail=f"Load the page's {self.kind.plural} "
                                                        "first: a decision is made only with "
                                                        "their digest.")
        allowed = self.bulk[route]
        if body.fix_ids is None and body.group != allowed:
            raise HTTPException(status_code=422, detail=(
                f"A {route} of every waiting {self.kind.one} of a page takes "
                + (f"the group {allowed!r} only." if allowed else "no group.")))
        store = FixStore(self.files(), self.kind)
        with as_http_errors():
            decide = store.accept if route == ACCEPT else store.reject
            result = decide(body.page_id, body.fix_ids, digest=body.digest, group=body.group)
        return self._decided(result, body.page_id)

    def accept(self, body: ProposalsBody) -> dict[str, Any]:
        return self._decide(body, ACCEPT)

    def reject(self, body: ProposalsBody) -> dict[str, Any]:
        return self._decide(body, REJECT)

    def undo(self, body: UndoBody) -> dict[str, Any]:
        with as_http_errors():
            entry = FixStore(self.files()).undo(body.id)
        return self._decided(entry, entry["page_id"])
