"""The plan review tool of the review server: ``python -m review_tool --tool plan``.

The owner reviews the wiki plan the planning model proposed (contract C7) and makes it
theirs: renames, re-scopes, merges, splits, adds, deletes and moves pages and categories, and
manages labels. Every change is one call of ``step_6_plan.operations``; the plan it returns is
validated, so an invalid plan is never written. Once step 7 has run, the owner also checks
where the classifier put each claim (contract C8): moves claims between pages and labels
(which pins them) and decides on the step's proposals. The claims are the C6 records
(``step_5_same_complaint.claim_records``), joined from the claims, the entities and step 3's
audit; a change to any of them reloads the store, and so does a change to the same-complaint
check's answers or the owner's marks of the Withheld page (they decide which claims the rows
mark as withheld from the wiki). Endpoints, under
``/api/plan``:

- ``GET  /plan``                  the plan as the tool shows it (tree rows, pages, labels by
  kind, page budget, branch depths, warnings, coverage, changes since the proposal, undo)
- ``GET  /pages/{page_id}``       the page's example claims with their text + coverage
- ``GET  /coverage/unplaced``     sampled claims the coverage check could not place
- ``GET  /ids?id=``               whether an id can be given to a new item (English reason)
- ``POST /operations/preview``    an operation (``{op, ...}``, see ``requests``) → what it
  would do downstream (``edit``: created, removed_pages, removed_labels, redirects, reassign)
- ``POST /operations``            the same operation, saved → ``{overview, label, edit, focus}``
- ``GET  /assignments/claims``     a list of claims (``scope`` page | label | unplaced |
  waiting, ``id``, ``role`` all | primary | mention, ``sort`` uncertain | certain | date |
  support, ``q``, ``offset``, ``limit``, ``updated``: only the claims of the last update) →
  ``{items, total, offset, limit, counts, manual}``
- ``POST /assignments/edit``       ``{claims, changes: [{action, page_id?, label_id?}]}``
  → ``{overview, label, changed}`` (see ``assignments.ClaimChange``)
- ``GET  /proposals``              the step's proposals, pending first, with their claims
- ``POST /proposals/{id}/accept``  ``{operation}`` (the plan operation, as corrected) → saved
  with ``status: accepted`` in one change → ``{overview, label, edit, focus}``
- ``POST /proposals/{id}/reject``, ``/proposals/{id}/reopen`` → ``{overview, label}``
- ``POST /undo``                  the newest change of this session undone (plan and / or
  assignments) → ``{overview, label, focus}``
- ``GET  /entity-tags``, ``POST /entity-tags/{entity_id}``  the numbers of the entity tag rule and
  the owner's covered / tag decisions (``entity_tags``)
- ``GET  /change-sets``, ``GET /change-sets/{id}``, ``POST /change-sets/{id}/apply`` | ``skip`` |
  ``reopen``  the proposed changes to the plan, each shown as what it would do to the plan the
  earlier pending ones leave, applied as one change only when it fits the plan now
  (``change_set_desk``; the file is optional and read on every call)
- ``GET  /move-suggestions``, ``POST /move-suggestions/{group_id}/{claim}/dismiss`` | ``restore``
  claims with a suggested page, to accept (an ordinary ``/assignments/edit``) or dismiss
  (``move_suggestions``; the file is optional and read on every call)
- ``GET  /claims/{short_id}/conversation``  one claim in its conversation: the claim, where it
  is, the conversation's messages, the other claims step 3 wrote from it (``conversation``;
  the conversations are read through the Conversations tool's store, only when asked); a claim
  the repair dropped opens too (the Claims tool serves the same answer, read only)
- ``GET  /repaired?kind=rewritten|dropped&fault&name_removed&offset&limit``  what the claim
  repair changed: one page of its rewrites (all, or those that took a name off the claim) or of
  its drops, with both counts and the counts per fault
  (``repaired``; undo and restore are the Privacy tool's routes, the claims file's one writer)

"Changed by the last update" (``update_run.last_update``; the driver's state is watched with
the store's files): ``/plan`` gives ``last_update: {chat_until, problem} | null`` and, in its
``assignments``, ``update`` (how many claims of the last update there are, unplaced, waiting,
per page, per label, and the pending proposals that name one); every claim row has ``update``
(``["new"]`` or ``[]``) and every proposal ``update`` (``["new_claims"]`` or ``[]``) with
``update_count``.

Unknown page / label / proposal → 404; a change that breaks the plan's rules, a move or a
decision that does not fit (or nothing to undo) → 409 in English; missing plan, or no
assignments file for the assignment endpoints → 409; a file locked by a step → 423. The
assignments are an optional file (step 7 runs after the plan review), so they are a write of
the tool, watched by hand, not a read: without them the plan tool works as before.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Body, HTTPException, Query

from review_tool.artifacts import ArtifactGraph
from review_tool.registry import ToolSpec
from review_tool.stores import StoreHandle
from review_tool.tools.plan.assignment_views import REVIEW_CONFIG, ROLES, SCOPES, SORTS
from review_tool.tools.plan.assignments import AssignmentsConflict, ClaimEdit
from review_tool.tools.plan.change_set_desk import ChangeSetDesk
from review_tool.tools.plan.change_sets import PENDING as SET_PENDING
from review_tool.tools.plan.change_sets import SKIPPED
from review_tool.tools.plan.conversation import ClaimConversation
from review_tool.tools.plan.entity_tags import EntityTagsView, TagDecision
from review_tool.tools.plan.history import PlanHistory
from review_tool.tools.plan.move_suggestions import MoveSuggestionDesk, MoveSuggestionsFile
from review_tool.tools.plan.proposals import PENDING, REJECTED
from review_tool.tools.plan.repaired import Kind, RepairedClaims
from review_tool.tools.plan.store import ItemNotFound, PlanConflict, PlanStore
from review_tool.tools.threads.gold_windows import GoldWindows
from review_tool.tools.threads.store import ThreadsStore
from review_tool.tools.threads.tool import threads_handle
from step_5_same_complaint.claim_records import ClaimSources
from step_6_plan.operation_requests import Operation
from utils.paths import (
    AUDIT_PATH,
    ENTITY_TAG_DECISIONS_PATH,
    PLAN_CHANGE_SETS_PATH,
    PLAN_COVERAGE_PATH,
    PLAN_MOVE_SUGGESTIONS_PATH,
    UPDATE_STATE_PATH,
)
from update_run.last_update import latest_update

PLAN_KEY = "plan"
CLAIMS_KEY = "claims"
ENTITIES_KEY = "entities"
ASSIGNMENTS_KEY = "assignments"
# Optional files that decide which claims are withheld now (watched, never required).
WITHHELD_KEYS = ("same_complaint", "withheld_vetoes")
Scope = Literal[SCOPES]
Role = Literal[ROLES]
Sort = Literal[SORTS]


class PlanTool:
    NAME = "plan"
    TITLE = "Wiki plan"
    READS = (PLAN_KEY, CLAIMS_KEY, ENTITIES_KEY)
    WRITES = (PLAN_KEY, ASSIGNMENTS_KEY)

    def __init__(
        self,
        graph: ArtifactGraph,
        *,
        coverage_path: Path = PLAN_COVERAGE_PATH,
        audit_path: Path = AUDIT_PATH,
        decisions_path: Path = ENTITY_TAG_DECISIONS_PATH,
        change_sets_path: Path = PLAN_CHANGE_SETS_PATH,
        move_suggestions_path: Path = PLAN_MOVE_SUGGESTIONS_PATH,
        threads: StoreHandle[ThreadsStore] | None = None,
        update_state: Path = UPDATE_STATE_PATH,
        lock_timeout: float | None = None,
    ) -> None:
        """``threads``: the Conversations tool's store handle, shared so the conversations are
        held once (``None``: a handle of its own over ``graph``'s files). ``store_handle`` is
        the plan store's handle, also read by the Claims tool (one load of the claims)."""
        plan, assignments = graph.node(PLAN_KEY), graph.node(ASSIGNMENTS_KEY)
        claims, entities = graph.node(CLAIMS_KEY), graph.node(ENTITIES_KEY)
        answers, vetoes = (graph.node(key).original for key in WITHHELD_KEYS)
        self._history = PlanHistory()
        self._suggestions = MoveSuggestionsFile(move_suggestions_path)

        def factory() -> PlanStore:
            sources = ClaimSources(claims.effective, entities.effective, audit_path, answers,
                                   vetoes)
            return PlanStore(plan.original, plan.edited, sources, assignments.original,
                             assignments.edited, coverage_path, self._history, change_sets_path,
                             latest_update(update_state))

        # The coverage report is written by step 6 next to the plan; watched so a re-plan's
        # new numbers show up. The assignments (a write, optional) are watched too, and so are
        # the claim records' input that has no node of its own (the audit), and
        # the files that decide which claims are withheld now. The proposed changes and the
        # suggested moves are read fresh on every call (not watched); their status is written
        # under the same locks. The update driver's state says what the last update brought.
        self.store_handle: StoreHandle[PlanStore] = StoreHandle(
            factory,
            (*graph.files(*self.READS, ASSIGNMENTS_KEY, *WITHHELD_KEYS), coverage_path,
             audit_path, update_state),
            lock_paths=(*graph.files(*self.WRITES), change_sets_path, move_suggestions_path),
            lock_timeout=lock_timeout,
        )
        self._threads = threads or threads_handle(graph, GoldWindows.from_config())
        self._tags = EntityTagsView(graph, audit_path=audit_path, decisions_path=decisions_path,
                                    lock_timeout=lock_timeout)
        router = APIRouter()
        for path, endpoint in (
            ("/plan", self.overview),
            ("/pages/{page_id}", self.page),
            ("/coverage/unplaced", self.unplaced),
            ("/ids", self.check_id),
            ("/assignments/claims", self.claims),
            ("/proposals", self.proposals),
            ("/entity-tags", self._tags.view),
            ("/change-sets", self.change_sets),
            ("/change-sets/{set_id}", self.change_set),
            ("/move-suggestions", self.move_suggestions),
            ("/repaired", self.repaired),
            ("/claims/{short_id}/conversation", self.conversation),
        ):
            router.add_api_route(path, endpoint, methods=["GET"])
        for path, endpoint in (
            ("/operations/preview", self.preview),
            ("/operations", self.apply),
            ("/assignments/edit", self.edit_claims),
            ("/proposals/{proposal_id}/accept", self.accept),
            ("/proposals/{proposal_id}/reject", self.reject),
            ("/proposals/{proposal_id}/reopen", self.reopen),
            ("/undo", self.undo),
            ("/entity-tags/{entity_id}", self.decide_tag),
            ("/change-sets/{set_id}/apply", self.apply_change_set),
            ("/change-sets/{set_id}/skip", self.skip_change_set),
            ("/change-sets/{set_id}/reopen", self.reopen_change_set),
            ("/move-suggestions/{group_id}/{claim}/dismiss", self.dismiss_move),
            ("/move-suggestions/{group_id}/{claim}/restore", self.restore_move),
        ):
            router.add_api_route(path, endpoint, methods=["POST"])
        self.spec = ToolSpec(
            name=self.NAME, title=self.TITLE, router=router, reads=self.READS, writes=self.WRITES
        )

    def overview(self) -> dict[str, Any]:
        return self.store_handle.get().overview()

    def page(self, page_id: str) -> dict[str, Any]:
        with _as_http_errors():
            return self.store_handle.get().page_detail(page_id)

    def unplaced(self) -> dict[str, Any]:
        return self.store_handle.get().unplaced()

    def check_id(self, id: str = "") -> dict[str, Any]:
        return self.store_handle.get().check_id(id.strip())

    def preview(self, op: Operation = Body()) -> dict[str, Any]:
        with _as_http_errors():
            return self.store_handle.get().preview(op)

    def apply(self, op: Operation = Body()) -> dict[str, Any]:
        with _as_http_errors(), self.store_handle.mutate() as store:
            return store.apply(op)

    def claims(
        self,
        scope: Scope,
        id: str | None = None,
        role: Role = "all",
        sort: Sort = "uncertain",
        q: str = "",
        offset: int = Query(0, ge=0),
        limit: int = Query(REVIEW_CONFIG["claims_page_size"], ge=1,
                           le=REVIEW_CONFIG["max_claims_page_size"]),
        updated: bool = False,
    ) -> dict[str, Any]:
        with _as_http_errors():
            return self.store_handle.get().claims_list(scope=scope, item_id=id, role=role, sort=sort,
                                                  q=q, offset=offset, limit=limit, updated=updated)

    def conversation(self, short_id: str) -> dict[str, Any]:
        with _as_http_errors():
            return ClaimConversation(self.store_handle.get(), self._threads).answer(short_id)

    def proposals(self) -> dict[str, Any]:
        with _as_http_errors():
            return self.store_handle.get().proposals()

    def edit_claims(self, edit: ClaimEdit = Body()) -> dict[str, Any]:
        with _as_http_errors(), self.store_handle.mutate() as store:
            return store.edit_claims(edit)

    def accept(self, proposal_id: str, operation: Operation = Body(embed=True)) -> dict[str, Any]:
        with _as_http_errors(), self.store_handle.mutate() as store:
            return store.accept(proposal_id, operation)

    def reject(self, proposal_id: str) -> dict[str, Any]:
        with _as_http_errors(), self.store_handle.mutate() as store:
            return store.decide(proposal_id, REJECTED)

    def reopen(self, proposal_id: str) -> dict[str, Any]:
        with _as_http_errors(), self.store_handle.mutate() as store:
            return store.decide(proposal_id, PENDING)

    def undo(self) -> dict[str, Any]:
        with _as_http_errors(), self.store_handle.mutate() as store:
            return store.undo()

    def decide_tag(self, entity_id: str, body: TagDecision = Body()) -> dict[str, Any]:
        with _as_http_errors():
            return self._tags.decide(entity_id, body.decision)

    def change_sets(self) -> dict[str, Any]:
        return ChangeSetDesk(self.store_handle.get()).listing()

    def change_set(self, set_id: str) -> dict[str, Any]:
        with _as_http_errors():
            return ChangeSetDesk(self.store_handle.get()).detail(set_id)

    def apply_change_set(self, set_id: str) -> dict[str, Any]:
        with _as_http_errors(), self.store_handle.mutate() as store:
            return ChangeSetDesk(store).apply(set_id)

    def skip_change_set(self, set_id: str) -> dict[str, Any]:
        with _as_http_errors(), self.store_handle.mutate() as store:
            return ChangeSetDesk(store).decide(set_id, SKIPPED)

    def reopen_change_set(self, set_id: str) -> dict[str, Any]:
        with _as_http_errors(), self.store_handle.mutate() as store:
            return ChangeSetDesk(store).decide(set_id, SET_PENDING)

    def move_suggestions(self) -> dict[str, Any]:
        return MoveSuggestionDesk(self.store_handle.get(), self._suggestions).listing()

    def dismiss_move(self, group_id: str, claim: str) -> dict[str, Any]:
        with _as_http_errors(), self.store_handle.mutate() as store:
            return MoveSuggestionDesk(store, self._suggestions).decide(group_id, claim, dismiss=True)

    def restore_move(self, group_id: str, claim: str) -> dict[str, Any]:
        with _as_http_errors(), self.store_handle.mutate() as store:
            return MoveSuggestionDesk(store, self._suggestions).decide(group_id, claim, dismiss=False)

    def repaired(
        self,
        kind: Kind,
        fault: str | None = None,
        name_removed: bool = False,
        offset: int = Query(0, ge=0),
        limit: int = Query(REVIEW_CONFIG["claims_page_size"], ge=1,
                           le=REVIEW_CONFIG["max_claims_page_size"]),
    ) -> dict[str, Any]:
        return RepairedClaims(self.store_handle.get()).listing(kind, fault or None, offset, limit,
                                                          name_removed)


@contextmanager
def _as_http_errors() -> Iterator[None]:
    """Turn the store's own errors into HTTP errors whose detail the UI shows as is."""
    try:
        yield
    except ItemNotFound as exc:
        raise HTTPException(status_code=404, detail=exc.args[0]) from exc
    except (PlanConflict, AssignmentsConflict) as exc:
        raise HTTPException(status_code=409, detail=exc.args[0]) from exc
