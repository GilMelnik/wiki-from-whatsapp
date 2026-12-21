"""The plan tool's store: a thin layer over ``step_6_plan.operations`` and the assignments.

It reads the effective plan (edited copy, else the original the planning step wrote), the
claim records (C6, ``step_5_same_complaint.claim_records``, for the texts), the coverage report of the
planning run and, when step 7 has run, the effective assignments
(``assignments.AssignmentsFile``). A plan change runs one operation; the operation validates
the whole new plan, so an invalid plan is never written. A claim move or a proposal decision
changes the assignments. Every change is
written to the edited files only, after backing up the previous edited file
(``guarded_write`` semantics; the caller already holds the locks). The original files are
never touched: the plan's keeps the model's proposal, which the views compare against, the
assignments' what the assignment step decided.

Saving a plan operation never rewrites the assignments: the next assignment run follows
merges, clears deleted ids and asks again what the change affects; until then the views read
the assignments through today's plan (``assignment_views``).

Undo: ``history.PlanHistory`` (owned by the tool, so it survives reloads) covers both files.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from step_3_extract.corrections import by_repair, hand_corrected
from review_tool.tools.plan import proposals as decisions
from review_tool.tools.plan.assignment_views import REVIEW_CONFIG, AssignmentView
from review_tool.tools.plan.change_sets import APPLIED, PENDING, ChangeSetFile
from review_tool.tools.plan.assignments import (
    AssignmentsConflict,
    AssignmentsFile,
    ClaimEdit,
    changed_record,
    check_changes,
    describe_edit,
)
from review_tool.tools.plan.checks import plan_warnings
from review_tool.tools.plan.history import PlanHistory, UndoEntry
from review_tool.tools.plan.views import (
    branches,
    budget,
    changes,
    claim_summary,
    coverage_view,
    flat_tree,
    labels_by_kind,
)
from step_5_same_complaint.claim_records import ClaimSources, Record, load_claim_records
from step_5_same_complaint.release import withheld_ids
from step_6_plan.model import (
    PLAN_CONFIG,
    PlanError,
    live_ids,
    retired_ids,
    slug_error,
    validation_errors,
)
from step_6_plan.operation_requests import Delete, Merge, Operation, quote, title_of
from step_6_plan.operations import PlanEdit, kind_of
from update_run.last_update import LatestUpdate
from utils.json_io import read_json_file, write_json_file
from utils.paths import resolve_claims_path
from utils.reconcile import backup_file
from utils.timestamps import utc_now

logger = logging.getLogger(__name__)

EDITED_BY = "plan_tool"
KIND_NAMES = {"page": "page", "node": "category", "label": "label"}
METADATA_SHOWN = ("top_level_rationale", "model", "generated_at", "claim_count", "edited_at")
# What a plan file that is not a walkable C7 plan raises while the views are built.
_UNREADABLE = (KeyError, TypeError, AttributeError, StopIteration)


class PlanConflict(Exception):
    """A change that cannot be made (409); ``args[0]`` is an English message followed by the
    rules the change would break, verbatim, one per line."""


class ItemNotFound(Exception):
    """An id the plan does not have (404)."""


def _claims_by_id(sources: ClaimSources) -> dict[str, Record] | None:
    """The claim records by short id, ``None`` while an input they need (the claims or step
    3's audit) does not exist yet: the tool then shows ids without text."""

    try:
        return {claim["short_id"]: claim for claim in load_claim_records(sources)}
    except FileNotFoundError as exc:
        logger.warning(f"Plan tool: no claim records yet, so no claim text: {exc}")
        return None


def _conflict(lead: str, error: PlanError) -> PlanConflict:
    return PlanConflict("\n".join([lead, *(f"• {line}" for line in error.errors)]))


def edit_fields(edit: PlanEdit) -> dict[str, Any]:
    return {
        "created": list(edit.created),
        "removed_pages": list(edit.removed_pages),
        "removed_labels": list(edit.removed_labels),
        "redirects": dict(edit.redirects),
        "reassign": list(edit.reassign),
    }


class PlanStore:
    def __init__(
        self,
        plan_original: Path,
        plan_edited: Path,
        sources: ClaimSources,
        assignments_original: Path,
        assignments_edited: Path,
        coverage_path: Path,
        history: PlanHistory,
        change_sets_path: Path,
        update: LatestUpdate = LatestUpdate(),
    ) -> None:
        self.plan_edited = plan_edited
        self.source = plan_edited if plan_edited.is_file() else plan_original
        if not self.source.is_file():
            raise FileNotFoundError(
                f"{plan_original} (no wiki plan yet: run step 6, python -m step_6_plan.run)"
            )
        self.plan: dict[str, Any] = read_json_file(self.source)
        self.proposal = read_json_file(plan_original) if plan_original.is_file() else None
        self.sources = sources
        self.claims = _claims_by_id(sources)
        self._claims_path = sources.claims or resolve_claims_path()
        self._raw_claims: dict[str, dict[str, Any]] | None = None
        # Once per load: the rule, minus what the same-complaint check released.
        self.withheld = (withheld_ids(list(self.claims.values()), sources)
                         if self.claims is not None else frozenset())
        self.coverage_report = read_json_file(coverage_path) if coverage_path.is_file() else None
        self.assignments = AssignmentsFile(assignments_original, assignments_edited)
        self.history = history
        self.change_sets = ChangeSetFile(change_sets_path)
        self.update = update
        self._view: AssignmentView | None = None

    # --- reads ------------------------------------------------------------------

    @property
    def raw_claims(self) -> dict[str, dict[str, Any]]:
        """The claims file the records were joined from (C3), by claim id, read on first use:
        what a record leaves out (the messages a claim rests on, its names as step 3 wrote them)."""

        if self._raw_claims is None:
            claims = read_json_file(self._claims_path).get("claims") or []
            self._raw_claims = {claim["claim_id"]: claim for claim in claims}
        return self._raw_claims

    @property
    def corrected(self) -> frozenset[str]:
        """The short ids of the claims whose wording the owner corrected by hand."""

        return frozenset(sid for sid, record in (self.claims or {}).items()
                         if hand_corrected(self.raw_claims.get(record["claim_id"], {})))

    @property
    def repaired(self) -> frozenset[str]:
        """The short ids of the claims whose wording is the repair's rewrite."""

        return frozenset(sid for sid, record in (self.claims or {}).items()
                         if by_repair(self.raw_claims.get(record["claim_id"], {})))

    @property
    def new_ids(self) -> frozenset[str]:
        """The short ids of the claims that rest on a message the last update brought."""

        if not self.update.message_ids:
            return frozenset()
        return frozenset(sid for sid, record in (self.claims or {}).items()
                         if self.update.brought(self.raw_claims.get(record["claim_id"], {})
                                                .get("supporting_message_ids") or []))

    def _latest(self) -> UndoEntry | None:
        return self.history.latest((self.plan, self.assignments.fingerprint))

    @property
    def view(self) -> AssignmentView:
        """The assignments read through today's plan (``AssignmentsConflict`` without a
        usable assignments file)."""

        self.assignments.require()
        if self._view is None:
            self._view = AssignmentView(self.plan, self.assignments.data, self.claims,
                                        self.withheld, self.corrected, self.repaired, self.new_ids)
        return self._view

    def overview(self) -> dict[str, Any]:
        """Everything the tool shows about the plan except the example texts and the lists
        of claims."""

        plan = self.plan
        latest = self._latest()
        answer = {
            "file": str(self.source),
            "edited_exists": self.plan_edited.is_file(),
            "errors": validation_errors(plan),
            "undo": {"label": latest.label, "at": latest.at, "change_set": latest.change_set}
            if latest else None,
            "claims_available": self.claims is not None,
            "last_update": self.update.summary(),
        }
        try:
            coverage = self._coverage()
            return {
                **answer,
                "metadata": {key: plan["metadata"].get(key) for key in METADATA_SHOWN},
                "nodes": flat_tree(plan),
                "pages": plan["pages"],
                "labels": plan["labels"],
                "label_kinds": labels_by_kind(plan),
                "budget": budget(plan),
                "branches": branches(plan),
                "retired_ids": sorted(retired_ids(plan)),
                "changes": changes(plan, self._readable_proposal()),
                "coverage": coverage,
                "warnings": plan_warnings(
                    plan,
                    claims=self.claims,
                    sizes=self.view.summary()["sizes"] if self.assignments.usable else None,
                ),
                "newer_claims": self._newer_claims(),
                "assignments": self._assignments_overview(),
            }
        except _UNREADABLE as exc:
            logger.warning(f"{self.source} cannot be shown as a C7 plan: {exc!r}")
            return {**answer, "unreadable": True}

    def _assignments_overview(self) -> dict[str, Any]:
        """Whether step 7 has run, and its numbers read against today's plan."""

        files = self.assignments
        answer = {"exists": files.exists, "file": str(files.source),
                  "edited_exists": files.edited.is_file(), "problem": files.problem}
        return {**answer, **self.view.summary()} if files.usable else answer

    def _newer_claims(self) -> dict[str, int] | None:
        """Claims the planning model never saw (newer than the plan) and how many of them the
        assignment step has placed already; ``None`` when the plan does not say."""

        planned = self.plan["metadata"].get("planned_claims")
        if planned is None or self.claims is None:
            return None
        planned_ids = set(planned)
        newer = [sid for sid in self.claims if sid not in planned_ids]
        records = self.assignments.records if self.assignments.usable else {}
        return {"count": len(newer), "assigned": sum(1 for sid in newer if sid in records)}

    def _readable_proposal(self) -> dict[str, Any] | None:
        if self.proposal is None or validation_errors(self.proposal):
            return None
        return self.proposal

    def _coverage(self) -> dict[str, Any] | None:
        return coverage_view(self.coverage_report, self.plan, self._readable_proposal())

    def page_detail(self, page_id: str) -> dict[str, Any]:
        """What judging a page's scope needs: once step 7 has run, its exact size, a sample of
        its claims (least certain first) and the closest claims it did not get; the model's
        example claims with their text, and the coverage numbers of the planning run."""

        page = self.plan["pages"].get(page_id)
        if page is None:
            raise ItemNotFound(f"The plan has no page with the id {page_id}.")
        coverage = self._coverage()
        answer = {
            "page_id": page_id,
            "examples": self._summaries(page["example_claims"]),
            "coverage": coverage["pages"][page_id] if coverage else None,
            "size": None,
            "sample": None,
            "near": None,
        }
        if not self.assignments.usable:
            return answer
        limit = REVIEW_CONFIG["scope_sample"]
        sample = self.view.claims_list(scope="page", item_id=page_id, role="primary",
                                       sort="uncertain", q="", offset=0, limit=limit)
        return {**answer, "size": self.view.summary()["sizes"][page_id],
                "sample": sample["items"], "near": self.view.near_claims(page_id, limit)}

    def _summaries(self, short_ids: list[str]) -> list[dict[str, Any]]:
        claims = self.claims or {}
        return [
            claim_summary(claims[sid]) if sid in claims else {"short_id": sid, "missing": True}
            for sid in short_ids
        ]

    def unplaced(self) -> dict[str, Any]:
        """The sampled claims the coverage check could not place confidently, with text."""

        report = self.coverage_report or {}
        return {
            "none": self._summaries(report.get("none_claims") or []),
            "unsure": self._summaries(report.get("unsure_claims") or []),
        }

    def claims_list(self, *, scope: str, item_id: str | None, role: str, sort: str, q: str,
                    offset: int, limit: int, updated: bool = False) -> dict[str, Any]:
        """One page of the claims on a page / with a label / on no page / waiting."""

        view = self.view
        if scope in ("page", "label"):
            items = self.plan["pages"] if scope == "page" else self.plan["labels"]
            if item_id not in items:
                raise ItemNotFound(f"The plan has no {scope} with the id {item_id}.")
        return view.claims_list(scope=scope, item_id=item_id, role=role, sort=sort, q=q,
                                offset=offset, limit=limit, updated=updated)

    def proposals(self) -> dict[str, Any]:
        return self.view.proposals_view(self.check_id)

    def check_id(self, item_id: str) -> dict[str, Any]:
        """Whether ``item_id`` can be given to a new item, with the reason in English."""

        problem = None
        if not item_id:
            problem = "Type an id."
        elif len(item_id) > PLAN_CONFIG["slug_max_length"]:
            problem = f"The id is longer than {PLAN_CONFIG['slug_max_length']} characters."
        elif slug_error(item_id):
            problem = ("An id is made of small Latin letters and digits, with words separated by "
                       "a single hyphen (e.g. surrogate-gifts).")
        elif item_id in live_ids(self.plan):
            kind = KIND_NAMES[kind_of(self.plan, item_id)]
            problem = f"The id is already in use: the {kind} {quote(title_of(self.plan, item_id))}."
        elif item_id in retired_ids(self.plan):
            problem = ("The id was retired (merged or deleted) and will not be used again, so that "
                       "old links or assignments do not point at something else.")
        return {"id": item_id, "ok": problem is None, "problem": problem}

    # --- plan changes -------------------------------------------------------------

    def _run(self, op: Operation, lead: str) -> PlanEdit:
        try:
            return op.apply(self.plan)
        except PlanError as exc:
            raise _conflict(lead, exc) from exc

    def preview(self, op: Operation) -> dict[str, Any]:
        """What ``op`` would do, without saving (``PlanConflict`` if it cannot be done), also
        to the assignments (``None`` before step 7 has run)."""

        edit = self._run(op, "This change is not possible, because the resulting plan breaks the rules:")
        effect = self.view.plan_edit_effect(edit) if self.assignments.usable else None
        return {"label": op.describe(self.plan), "edit": edit_fields(edit), "assignments": effect}

    def apply(self, op: Operation) -> dict[str, Any]:
        """Run ``op`` and save the result; answers the new overview, what the change means
        downstream and which item to show next."""

        edit = self._run(op, "The change was not saved, because the resulting plan breaks the rules:")
        label = op.describe(self.plan)
        focus = self._focus(op, edit)
        before = self.plan
        after = self._save(edit.plan)
        self.history.record(UndoEntry(label, focus, utc_now(), after, self.assignments.fingerprint,
                                      plan_before=before))
        logger.info(f"Plan tool: {label} ({op.op}) {edit_fields(edit)}; saved {self.plan_edited}")
        return {"overview": self.overview(), "label": label, "edit": edit_fields(edit),
                "focus": focus}

    def _focus(self, op: Operation, edit: PlanEdit) -> str | None:
        """The item to show after ``op``: what it created, the survivor of a merge, the
        parent of a deleted node (``None`` after deleting a label), else the item itself."""

        if edit.created:
            return edit.created[0]
        if isinstance(op, Merge):
            return op.survivor_id
        if isinstance(op, Delete):
            if op.item_id in self.plan["labels"]:
                return None
            return {row["id"]: row["parent_id"] for row in flat_tree(self.plan)}[op.item_id]
        return getattr(op, "item_id", None)

    def _save(self, plan: dict[str, Any], *, stamp: bool = True) -> dict[str, Any]:
        if stamp:
            plan["metadata"] = {**plan["metadata"], "edited_by": EDITED_BY, "edited_at": utc_now()}
        backup_file(self.plan_edited)
        write_json_file(plan, self.plan_edited)
        self.plan = plan
        self.source = self.plan_edited
        self._view = None
        return plan

    def save_change_set(self, set_id: str, label: str, edit: PlanEdit,
                        focus: str | None) -> dict[str, Any]:
        """Save the plan a proposed change set made (``edit``, already checked) and mark the
        set applied, as one change: undo takes back the whole set and makes it pending again."""

        plan_before = self.plan
        after = self._save(edit.plan)
        try:
            self.change_sets.set_status(set_id, APPLIED)
        except (OSError, ValueError):  # ValueError: also a file that no longer reads as JSON
            self._save(plan_before, stamp=False)
            raise
        self.history.record(UndoEntry(label, focus, utc_now(), after, self.assignments.fingerprint,
                                      plan_before=plan_before, change_set=set_id))
        logger.info(f"Plan tool: {label} {edit_fields(edit)}; saved {self.plan_edited}")
        return {"overview": self.overview(), "label": label, "edit": edit_fields(edit),
                "focus": focus}

    # --- assignment changes -------------------------------------------------------

    def _save_assignments(self, label: str, records: dict[str, Any],
                          proposals: list[dict[str, Any]] | None = None, *,
                          plan_before: dict[str, Any] | None = None,
                          focus: str | None = None) -> None:
        before = self.assignments.save(records, proposals)
        self._view = None
        self.history.record(UndoEntry(label, focus, utc_now(), self.plan, self.assignments.fingerprint,
                                      plan_before=plan_before, assignments_before=before))
        logger.info(f"Plan tool: {label}; saved {self.assignments.edited}")

    def edit_claims(self, edit: ClaimEdit) -> dict[str, Any]:
        """Move the given claims (pins them, see ``assignments``); answers the new overview,
        the change in words and how many records changed (0: nothing to save)."""

        self.view  # noqa: B018 - requires a usable assignments file
        check_changes(edit.changes, self.plan)
        records = self.assignments.records
        unknown = [sid for sid in edit.claims if sid not in records]
        if unknown:
            raise AssignmentsConflict(
                "These claims have no assignment yet (they are new since the last assignment run, "
                f"or no longer among the claims); run the assignment step: {', '.join(unknown)}"
            )
        changed = {}
        for sid in dict.fromkeys(edit.claims):
            record = changed_record(records[sid], edit.changes, self.plan)
            if record != records[sid]:
                changed[sid] = record
        label = describe_edit(edit, lambda item_id: title_of(self.plan, item_id))
        if changed:
            self._save_assignments(label, changed)
        return {"overview": self.overview(), "label": label, "changed": len(changed)}

    def _proposal(self, proposal_id: str, wanted: str, action: str) -> dict[str, Any]:
        self.view  # noqa: B018 - requires a usable assignments file
        proposal = decisions.find(self.assignments.proposals, proposal_id)
        if proposal is None:
            raise ItemNotFound(f"There is no proposal with the id {proposal_id}.")
        decisions.check_decidable(proposal, wanted, action)
        return proposal

    def decide(self, proposal_id: str, status: str) -> dict[str, Any]:
        """Reject a pending proposal, or put a rejected one back to pending."""

        rejecting = status == decisions.REJECTED
        proposal = self._proposal(proposal_id, decisions.PENDING if rejecting else decisions.REJECTED,
                                  "be rejected" if rejecting else "be put back to pending")
        proposals = decisions.with_status(self.assignments.proposals, proposal_id, status)
        title = quote(proposal.get("title_he", ""))
        label = f"Rejected the proposal {title}" if rejecting else f"Put the proposal {title} back to pending"
        self._save_assignments(label, {}, proposals)
        return {"overview": self.overview(), "label": label}

    def accept(self, proposal_id: str, op: Operation) -> dict[str, Any]:
        """Save the plan operation the proposal stands for (as the owner corrected it) and
        mark the proposal accepted, as one change: everything is checked before either file
        is written, and undo puts back both."""

        proposal = self._proposal(proposal_id, decisions.PENDING, "be accepted")
        decisions.check_operation(proposal, op, self.plan)
        edit = self._run(op, "The proposal was not accepted, because the resulting plan breaks the rules:")
        label = f"Accepted the proposal {quote(proposal.get('title_he', ''))}: {op.describe(self.plan)}"
        focus = self._focus(op, edit)
        plan_before = self.plan
        proposals = decisions.with_status(self.assignments.proposals, proposal_id,
                                          decisions.ACCEPTED)
        self._save(edit.plan)
        try:
            self._save_assignments(label, {}, proposals, plan_before=plan_before, focus=focus)
        except OSError:
            self._save(plan_before, stamp=False)
            raise
        return {"overview": self.overview(), "label": label, "edit": edit_fields(edit),
                "focus": focus}

    # --- undo -----------------------------------------------------------------------

    def undo(self) -> dict[str, Any]:
        """Put back the plan and / or the assignments as they were before the newest change
        of this session."""

        latest = self._latest()
        if latest is None:
            raise PlanConflict(
                "There is no change to undo: no change was made in the tool since the server "
                "started, or the plan or the assignments changed outside the tool (for example a "
                "re-plan or an assignment run), so undoing is no longer safe."
            )
        if latest.plan_before is not None:
            self._save(latest.plan_before, stamp=False)
        if latest.assignments_before is not None:
            self.assignments.restore(latest.assignments_before)
            self._view = None
        self.history.pop()
        if latest.change_set is not None:
            try:
                self.change_sets.set_status(latest.change_set, PENDING)
            except (OSError, ValueError) as exc:
                logger.warning(f"Plan tool: the proposed change {latest.change_set} could not be "
                               f"put back to pending: {exc}")
        logger.info(f"Plan tool: undid {latest.label}")
        focus = latest.focus if latest.focus in live_ids(self.plan) else None
        return {"overview": self.overview(), "label": latest.label, "focus": focus}
