"""The PII review tool of the review server: ``python -m review_tool --tool pii``.

The owner goes through every claim whose phone numbers or emails step 3 scrubbed and either
keeps the removal or restores the values (all, or some). Endpoints, under ``/api/pii``:

- ``GET  /summary``                        counters, pending redactions by type, file read,
  ``last_update: {chat_until, problem} | null`` (the update "Changed by the last update" means) and
  ``updated`` (how many claims of the queue rest on a message it brought)
- ``GET  /claims?offset&limit&updated``    one page of the queue: to decide, removal kept,
  restored (``status`` says which); ``updated``: only the claims of the last update
- ``GET  /claims/{claim_id}?updated``      the claim, its place in the queue (``position`` None
  when ``updated`` and the claim is not of the last update), and what the decision rests on:
  its chat messages (``messages``, each with the details it ``holds``) and per removed detail
  the entities that list it as a contact (``owners``)
- ``POST /claims/{claim_id}/decision``     ``{decision, restore?, updated?}`` → ``{claim,
  next_id, summary}`` (``next_id``: the next claim still to decide, of the last update with
  ``updated``)
- ``POST /claims/{claim_id}/undo``         → ``{claim, summary}``
- ``POST /corrections/{claim_id}``         ``{text, entities: [name]}``: correct ANY claim's text
  and entity names (the Plan tool's claim dialog; ``step_3_extract.corrections``) →
  ``{claim_id, claim_text, entities, correction, dropped}``
- ``POST /corrections/{claim_id}/undo``    the wording before the first correction (by hand or
  by the claim repair; undoing a repair is final) → the same
- ``POST /corrections/{claim_id}/restore`` a claim the claim repair dropped brought back (final)
  → the same, with ``dropped`` ``None``

A row and a claim say whether they rest on a message the last update brought (``update``:
``["new"]`` or ``[]``; ``update_run.last_update``, the driver's state watched like the files).

Unknown claim → 404; a change that does not fit the claim's state (a refused correction too) → 409;
missing claims file → 409; claims file locked by a step → 423. The chat export and the entities are read when
they exist (``review_tool.tools.pii.context``); without them the claim shows no messages or
owners.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from review_tool.artifacts import ArtifactGraph
from review_tool.registry import ToolSpec
from review_tool.stores import StoreHandle
from review_tool.tools.pii.context import ChatMessages, KnownContacts, with_context
from step_3_extract.corrections import CorrectionRefused
from review_tool.tools.pii.store import ClaimNotFound, Decision, PiiReviewStore, ReviewConflict
from update_run.last_update import LatestUpdate, latest_update
from utils.paths import UPDATE_STATE_PATH

CLAIMS_KEY = "claims"
EXPORT_KEY = "export"
ENTITIES_KEY = "entities"


class DecisionRequest(BaseModel):
    decision: Decision
    # Mark numbers (from 0, in text order) to restore; omitted = every mark.
    restore: list[int] | None = None
    # The owner works through the claims of the last update only (where to go next).
    updated: bool = False


class CorrectionRequest(BaseModel):
    text: str
    # One name per entry, as step 3 lists them; blank entries are dropped.
    entities: list[str]


class PiiTool:
    NAME = "pii"
    TITLE = "Privacy"
    READS = (CLAIMS_KEY,)
    WRITES = (CLAIMS_KEY,)

    def __init__(self, graph: ArtifactGraph, *, update_state: Path = UPDATE_STATE_PATH,
                 lock_timeout: float | None = None) -> None:
        node = graph.node(CLAIMS_KEY)
        self._handle: StoreHandle[PiiReviewStore] = StoreHandle(
            partial(PiiReviewStore, node.original, node.edited),
            graph.files(*self.READS),
            lock_paths=graph.files(*self.WRITES),
            lock_timeout=lock_timeout,
        )
        export = graph.node(EXPORT_KEY).original
        entities = graph.node(ENTITIES_KEY)
        self._chat: StoreHandle[ChatMessages] = StoreHandle(partial(ChatMessages, export), (export,))
        self._contacts: StoreHandle[KnownContacts] = StoreHandle(
            partial(KnownContacts, entities.original, entities.edited), graph.files(ENTITIES_KEY)
        )
        self._update: StoreHandle[LatestUpdate] = StoreHandle(
            partial(latest_update, update_state), (update_state,))
        router = APIRouter()
        router.add_api_route("/summary", self.summary, methods=["GET"])
        router.add_api_route("/claims", self.claims, methods=["GET"])
        router.add_api_route("/claims/{claim_id}", self.claim, methods=["GET"])
        router.add_api_route("/claims/{claim_id}/decision", self.decide, methods=["POST"])
        router.add_api_route("/claims/{claim_id}/undo", self.undo, methods=["POST"])
        router.add_api_route("/corrections/{claim_id}", self.correct, methods=["POST"])
        router.add_api_route("/corrections/{claim_id}/undo", self.undo_correction, methods=["POST"])
        router.add_api_route("/corrections/{claim_id}/restore", self.restore, methods=["POST"])
        self.spec = ToolSpec(
            name=self.NAME, title=self.TITLE, router=router, reads=self.READS, writes=self.WRITES
        )

    def _of_update(self, store: PiiReviewStore) -> frozenset[str]:
        return store.claims_of(self._update.get())

    def summary(self) -> dict[str, Any]:
        store = self._handle.get()
        return {**store.summary(), "last_update": self._update.get().summary(),
                "updated": len(self._of_update(store))}

    def claims(self, limit: int = Query(ge=1), offset: int = Query(0, ge=0),
               updated: bool = False) -> dict[str, Any]:
        store = self._handle.get()
        ids = self._of_update(store)
        page = store.page(offset, limit, ids if updated else None)
        return {**page, "items": [_badged(row, ids) for row in page["items"]]}

    def claim(self, claim_id: str, updated: bool = False) -> dict[str, Any]:
        store = self._handle.get()
        ids = self._of_update(store)
        with _as_http_errors():
            detail = store.detail(claim_id, ids if updated else None)
        claim = with_context(detail["claim"], self._chat.get(), self._contacts.get())
        return {**detail, "claim": _badged(claim, ids)}

    def decide(self, claim_id: str, body: DecisionRequest) -> dict[str, Any]:
        with _as_http_errors(), self._handle.mutate() as store:
            ids = self._of_update(store)
            answer = store.decide(claim_id, body.decision, body.restore,
                                  ids if body.updated else None)
            return {**answer, "claim": _badged(answer["claim"], ids)}

    def undo(self, claim_id: str) -> dict[str, Any]:
        with _as_http_errors(), self._handle.mutate() as store:
            answer = store.undo(claim_id)
            return {**answer, "claim": _badged(answer["claim"], self._of_update(store))}

    def correct(self, claim_id: str, body: CorrectionRequest) -> dict[str, Any]:
        with _as_http_errors(), self._handle.mutate() as store:
            return store.correct(claim_id, body.text, body.entities)

    def undo_correction(self, claim_id: str) -> dict[str, Any]:
        with _as_http_errors(), self._handle.mutate() as store:
            return store.undo_correction(claim_id)

    def restore(self, claim_id: str) -> dict[str, Any]:
        with _as_http_errors(), self._handle.mutate() as store:
            return store.restore(claim_id)


def _badged(claim: dict[str, Any], of_update: frozenset[str]) -> dict[str, Any]:
    """``claim`` (a row or a detail) with ``update``: ``["new"]`` when it is of the last update."""
    return {**claim, "update": ["new"] if claim["claim_id"] in of_update else []}


@contextmanager
def _as_http_errors() -> Iterator[None]:
    """Turn the store's own errors into HTTP errors whose detail the UI shows as is."""
    try:
        yield
    except ClaimNotFound as exc:
        raise HTTPException(status_code=404, detail=exc.args[0]) from exc
    except (ReviewConflict, CorrectionRefused) as exc:
        raise HTTPException(status_code=409, detail=exc.args[0]) from exc
