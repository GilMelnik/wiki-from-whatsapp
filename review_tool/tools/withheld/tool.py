"""The Withheld page of the review server: ``python -m review_tool --tool withheld``.

The wiki publishes a negative claim about a named provider, place or public body only when at
least two different members back it (``withhold`` in ``config.json``). The same-complaint check
(``step_5_same_complaint.run``) releases a lone one when a model found a second person
making the same complaint. Here the owner reviews what the check released, before the pages are
written, group by group: each claim of a group the rule withholds is "Released" or "Withheld"
(the marks below); goes through the claims that stay withheld and releases any of them by hand
(one decision per claim); and sees and undoes their own releases. Each list holds one kind
only, released or withheld, also under "Changed by the last update". Nothing here calls a
model. Until 2026-12-14 no person was shown, only how many back a
claim; since the owner asked that day to see the supports on this page ("On the withheld tab
main panel, I want to see the supports"), each claim card shows the chat messages that support
or dispute it, with their senders exactly as the Conversations tab shows them, and the
reactions as emoji and count (no reactor is named, no phone number, no other field of the
audit; ``supports``). Endpoints, under ``/api/withheld``:

- ``GET  /summary``                   ``tabs``: ``{released, withheld}``, each ``{all, updated}``
  (``WithheldView.tabs``: the claims the rule withholds by where they stand now, of all and of
  the last update's), counts (withheld by the rule, released by the check,
  released by you, still withheld, kept, groups, ``updated``: the claims the last update
  changed), the lists per state of the check (answered, waiting, unusable; a waiting list
  changed since its answer, or was never answered: until the check answers it again, the
  groups of its earlier answer still release, restricted to the claims still in the list),
  ``min_supporters``, ``answered_at`` (when the check last wrote its answers) and
  ``last_update: {chat_until, problem}`` (the update "Changed by the last update" means; null
  when none is recorded)
- ``GET  /released``                  ``{entities: [{entity_id, entity_name, released, groups:
  [{key, label, people, people_unmarked, claims: [claim + status]}]}], by_you: [claim + status
  + groups]}``: the groups that release a claim, or would without the owner's marks (those of a
  waiting list included), the most released first, each reviewed on a screen of its own; and
  the claims the owner released by hand. Nothing else: a claim withheld in no such group is in
  the "Still withheld" view only (the owner's request of 2026-12-14: "I don't want both on the
  same list")
- ``GET  /withheld?q=``               ``{items: [claim + withheld + why + filed_under +
  filed_under_claims + published_siblings + groups], total, by_id}``: every claim the rule
  withholds (``q``: text or entity names; or nothing but short ids, ``by_id``: those claims), each
  saying whether it is withheld now (``total`` counts those), so a claim the owner just
  released keeps its place in the page's list; ``filed_under`` is the most specific entity it
  names (the one the fewest claims name) and ``filed_under_claims`` how many claims name that
  entity; ``published_siblings`` is how many claims that are not withheld rest on a message
  this claim rests on (above zero: the claim is one piece of a message the wiki tells in part)
- ``GET  /supports?ids=``             ``{short_id: supports}`` for the claims named (the cards
  the main panel shows; ``supports.ClaimSupports.view``: the supporting and opposing messages
  with their reactions, the line that makes up the card's numbers, the messages no
  conversation holds now); an unknown short id is left out
- ``GET  /claims/{short_id}/around``  the claim's conversation around its messages
  (``supports.ClaimSupports.around``, ``review.withheld.context_messages`` before and after) ->
  404 for an unknown short id
- ``POST /claims/{short_id}/keep``    ``{keep}`` -> ``{summary}``: set or take away the "keep
  withheld" mark (setting it takes a hand release away); a group's "Withheld" choice is
  ``{keep: true}``
- ``POST /claims/{short_id}/release`` ``{release}`` -> ``{summary}``: release the claim by hand,
  or withhold it again (``WithheldView.release_marks``: the fewest marks that leave it published,
  or withheld; releasing a claim kept withheld that the check releases only takes the "keep
  withheld" mark away); a group's "Released" choice is ``{release: true}``: the "keep withheld"
  mark taken away, and a hand release when the check would still not release the claim

A claim is ``{short_id, thread_id, message_ids, text, stance, supporter_count, month,
entity_names, kept, hand_released, update}`` (``thread_id`` and ``message_ids``, the messages
the claim rests on, only open the conversation on this local site and mark them there;
``update``: why the last update changed it, ``[]`` or one of ``new`` | ``released`` |
``withheld_again`` | ``withheld``, see ``step_5_same_complaint.changes``); ``status`` is
released | kept | by_you | short | published, ``why`` is kept | waiting | unusable | short |
same_person | unmatched | alone (``short``: the owner's "keep withheld" marks left the claim's
group with too few people; ``same_person``: the check found the same complaint in another
claim, but one person made them all). ``groups`` (a claim shown on its own: the "Still withheld"
view, and the Released view's ``by_you``; task 113, the owner could not tell
how a claim backed by one person had been released): every group of the check that holds the
claim, ``[{entity_id, entity_name, key, label, people, people_unmarked, claims: [claim +
status]}]`` (``key``: the group's row in the Released view),
``claims`` being the group's OTHER claims, so the page shows what backs the claim through its
group (``people``: the different people backing the group's claims not kept withheld;
``people_unmarked``: the same before the owner's "keep withheld" marks); ``[]`` when the check
put it in no group. An unknown short id -> 404; marking a claim the rule does not withhold ->
409; the marks file locked by another writer -> 423.

The page follows its files without a restart: the claims, entities and answers, the audit,
step 5's record of runs and the update driver's state are watched (``StoreHandle``); the
conversations are read through the Conversations tool's store (shared, it follows its own
files). ``/summary`` also gives ``config``: ``{supports_shown, chat_cut}`` (how many supporting
messages a card shows before "N more"; how long a chat around is before its middle is cut).
"""

from __future__ import annotations

from functools import partial
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from review_tool.artifacts import ArtifactGraph
from review_tool.registry import ToolSpec
from review_tool.stores import StoreHandle
from review_tool.tools.withheld.overview import ClaimsData, WithheldView
from review_tool.tools.claims.search import short_ids_in
from review_tool.tools.threads.gold_windows import GoldWindows
from review_tool.tools.threads.store import OldFormat, ThreadsStore
from review_tool.tools.threads.views import ThreadViews
from review_tool.tools.threads.tool import threads_handle
from review_tool.tools.withheld.store import MarksTable
from review_tool.tools.withheld.supports import ClaimSupports
from step_5_same_complaint.withhold import withholds
from update_run.last_update import LatestUpdate, latest_update
from utils.config import section
from utils.paths import AUDIT_PATH, SAME_COMPLAINT_CHANGES_PATH, UPDATE_STATE_PATH

CARD_CONFIG = section("review")["withheld"]

CLAIMS_KEY = "claims"
ENTITIES_KEY = "entities"
ANSWERS_KEY = "same_complaint"
MARKS_KEY = "withheld_vetoes"


class KeepRequest(BaseModel):
    keep: bool


class ReleaseRequest(BaseModel):
    release: bool


class WithheldTool:
    NAME = "withheld"
    TITLE = "Withheld"
    READS = (CLAIMS_KEY, ENTITIES_KEY, ANSWERS_KEY)
    WRITES = (MARKS_KEY,)

    def __init__(self, graph: ArtifactGraph, *, audit: Path = AUDIT_PATH,
                 changes: Path = SAME_COMPLAINT_CHANGES_PATH,
                 update_state: Path = UPDATE_STATE_PATH,
                 threads: StoreHandle[ThreadsStore] | None = None,
                 lock_timeout: float | None = None) -> None:
        """``threads``: the Conversations tool's store handle, shared so the conversations are
        held once (``None``: a handle of its own over ``graph``'s files)."""
        self._threads = threads or threads_handle(graph, GoldWindows.from_config())
        marks = graph.node(MARKS_KEY).original
        self._marks: StoreHandle[MarksTable] = StoreHandle(
            partial(MarksTable, marks), (marks,), lock_timeout=lock_timeout
        )
        self._data: StoreHandle[ClaimsData] = StoreHandle(
            partial(ClaimsData, graph.node(CLAIMS_KEY), graph.node(ENTITIES_KEY), audit,
                    graph.node(ANSWERS_KEY).original, changes),
            (*graph.files(*self.READS), audit, changes),
        )
        self._update: StoreHandle[LatestUpdate] = StoreHandle(
            partial(latest_update, update_state), (update_state,))
        router = APIRouter()
        router.add_api_route("/summary", self.summary, methods=["GET"])
        router.add_api_route("/released", self.released, methods=["GET"])
        router.add_api_route("/withheld", self.withheld, methods=["GET"])
        router.add_api_route("/supports", self.supports, methods=["GET"])
        router.add_api_route("/claims/{short_id}/around", self.around, methods=["GET"])
        router.add_api_route("/claims/{short_id}/keep", self.keep, methods=["POST"])
        router.add_api_route("/claims/{short_id}/release", self.release, methods=["POST"])
        self.spec = ToolSpec(
            name=self.NAME, title=self.TITLE, router=router, reads=self.READS, writes=self.WRITES
        )

    def _view(self) -> WithheldView:
        return WithheldView(self._data.get(), self._marks.get().marks, self._update.get())

    def summary(self) -> dict[str, Any]:
        return {**self._view().summary(),
                "config": {key: CARD_CONFIG[key] for key in ("supports_shown", "chat_cut")}}

    def _views(self) -> ThreadViews | None:
        """The conversations' views, ``None`` when there are none to show (no file yet, or a
        file of the old format)."""
        try:
            return self._threads.get().views
        except (FileNotFoundError, OldFormat):
            return None

    def _supports(self, short_id: str) -> ClaimSupports:
        data = self._data.get()
        record = next((r for r in data.records if r["short_id"] == short_id), None)
        if record is None:
            raise HTTPException(status_code=404, detail=f"No claim {short_id} (any more); reload the page.")
        return ClaimSupports(data.audit.get(record["claim_id"]) or {}, self._views())

    def supports(self, ids: list[str] = Query([])) -> dict[str, Any]:
        data = self._data.get()
        known = {r["short_id"]: r["claim_id"] for r in data.records}
        views = self._views()
        return {short_id: ClaimSupports(data.audit.get(known[short_id]) or {}, views).view(short_id)
                for short_id in dict.fromkeys(ids) if short_id in known}

    def around(self, short_id: str) -> dict[str, Any]:
        return self._supports(short_id).around(CARD_CONFIG["context_messages"])

    def released(self) -> dict[str, Any]:
        view = self._view()
        return {"entities": view.released_entities(), "by_you": view.by_you()}

    def withheld(self, q: str = "") -> dict[str, Any]:
        items = self._view().rule_withheld(q)
        return {"items": items, "total": sum(1 for item in items if item["withheld"]),
                "by_id": short_ids_in(q) is not None}

    def _require_withheld_by_rule(self, short_id: str, nothing_to: str) -> None:
        record = next((r for r in self._data.get().records if r["short_id"] == short_id), None)
        if record is None:
            raise HTTPException(status_code=404, detail=f"No claim {short_id} (any more); reload the page.")
        if not withholds(record):
            raise HTTPException(
                status_code=409,
                detail="Two or more people back this claim (or it names nothing, or it is not "
                       f"negative): the rule does not withhold it, so there is nothing to {nothing_to}.",
            )

    def keep(self, short_id: str, body: KeepRequest) -> dict[str, Any]:
        self._require_withheld_by_rule(short_id, "keep")
        with self._marks.mutate() as table:
            table.keep(short_id, body.keep)
        return {"summary": self.summary()}

    def release(self, short_id: str, body: ReleaseRequest) -> dict[str, Any]:
        self._require_withheld_by_rule(short_id, "release")
        with self._marks.mutate() as table:
            table.replace(WithheldView(self._data.get(), table.marks).release_marks(short_id, body.release))
        return {"summary": self.summary()}
