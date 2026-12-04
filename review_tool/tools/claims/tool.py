"""The Claims page of the review server: ``python -m review_tool --tool claims`` (read only).

The owner finds claims by their short ids (as the orchestrator's reports name them) or by
their text, and opens each in the conversation step 3 wrote it from, the messages it rests on
marked: what the Plan tool's claim dialog shows, without its correction form. Nothing here
writes a file. The claims are read through the Plan tool's store and the conversations through
the Conversations tool's, both shared with those tools (``review_tool.toolset``), so nothing is
loaded twice. Endpoints, under ``/api/claims``:

- ``GET /search?q=&offset=&limit=``  ``{query, by_id, items, missing, total, offset, limit}``
  (``search``): ``by_id`` when the query is nothing but short ids; then ``items`` are those
  claims in the order given (a claim the repair dropped too, ``repair_dropped``) and
  ``missing`` the ids no claim has; else ``items`` is one page of the claims whose text, entity
  names or short id hold the query. An item is a claim row as the Plan tool's lists show it.
- ``GET /claims/{short_id}/conversation``  the Plan tool's claim dialog answer
  (``review_tool.tools.plan.conversation``): the claim, where it is now, its conversation, the
  other claims of that conversation; an unknown short id -> 404.

Without a wiki plan (step 6) both answer 409, as the Plan tool does.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from review_tool.registry import ToolSpec
from review_tool.stores import StoreHandle
from review_tool.tools.claims.search import search
from review_tool.tools.plan.assignment_views import REVIEW_CONFIG
from review_tool.tools.plan.conversation import ClaimConversation
from review_tool.tools.plan.store import ItemNotFound, PlanStore
from review_tool.tools.threads.store import ThreadsStore


class ClaimsTool:
    NAME = "claims"
    TITLE = "Claims"
    # What the answers show: the claims and their entities, the pages they are on, the
    # conversations. The assignments (optional, step 7) are watched by the page itself.
    READS = ("claims", "entities", "plan", "threads")

    def __init__(self, plan: StoreHandle[PlanStore], threads: StoreHandle[ThreadsStore]) -> None:
        """``plan`` and ``threads``: the Plan and the Conversations tools' store handles."""
        self._plan = plan
        self._threads = threads
        router = APIRouter()
        router.add_api_route("/search", self.search, methods=["GET"])
        router.add_api_route("/claims/{short_id}/conversation", self.conversation, methods=["GET"])
        self.spec = ToolSpec(name=self.NAME, title=self.TITLE, router=router, reads=self.READS)

    def _claims(self) -> ClaimConversation:
        return ClaimConversation(self._plan.get(), self._threads)

    def search(
        self,
        q: str = "",
        offset: int = Query(0, ge=0),
        limit: int = Query(REVIEW_CONFIG["claims_page_size"], ge=1,
                           le=REVIEW_CONFIG["max_claims_page_size"]),
    ) -> dict[str, Any]:
        return search(self._claims(), q, offset, limit)

    def conversation(self, short_id: str) -> dict[str, Any]:
        try:
            return self._claims().answer(short_id)
        except ItemNotFound as exc:
            raise HTTPException(status_code=404, detail=exc.args[0]) from exc
