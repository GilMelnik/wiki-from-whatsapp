"""The Plan tool's "Proposed changes": the endpoints' work over the plan store and the change-set
file (``change_sets``). Endpoints, under ``/api/plan``:

- ``GET  /change-sets``               ``{file, exists, problem, pending, items: [{id, title, why,
  status, applied_at, problem}]}`` in file order (``problem``: why the file or a set cannot be
  read; the rest of the tool works on)
- ``GET  /change-sets/{id}``          one set, computed against the plan as it is now:
  ``{...item, steps, fits, problems, mismatches, edit, assignments, diff, references}`` (see
  ``detail``)
- ``POST /change-sets/{id}/apply``    its operations saved as ONE change of the tool's history
  (undo takes the whole set back and makes it pending again) → ``{overview, label, edit, focus}``
- ``POST /change-sets/{id}/skip``, ``/change-sets/{id}/reopen`` → ``{label, listing}``

A set that does not fit, a set that is not pending (or not skipped, to reopen) or a file that
cannot be read → 409 in English; an unknown set → 404.
"""

from __future__ import annotations

from typing import Any

from review_tool.tools.plan.change_set_diff import difference, named_ids
from review_tool.tools.plan.change_sets import (
    APPLIED,
    PENDING,
    SKIPPED,
    ChangeSet,
    ChangeSetFileError,
    Entry,
    run,
)
from review_tool.tools.plan.references import broken_references
from review_tool.tools.plan.store import ItemNotFound, PlanConflict, PlanStore, edit_fields
from step_6_plan.model import live_ids
from step_6_plan.operation_requests import quote, title_of

STATUS_TEXT = {PENDING: "is pending", APPLIED: "was already applied", SKIPPED: "was skipped"}


def _item(entry: Entry) -> dict[str, Any]:
    raw = entry.raw
    text = {key: raw.get(key) if isinstance(raw.get(key), str) else "" for key in ("title", "why")}
    return {"id": entry.id, **text, "status": raw.get("status", PENDING),
            "applied_at": raw.get("applied_at"), "problem": entry.problem}


class ChangeSetDesk:
    """The proposed changes of one store (built per request; the store is fresh, and locked
    for the writes)."""

    def __init__(self, store: PlanStore) -> None:
        self.store = store
        self.file = store.change_sets

    def _entries(self) -> list[Entry]:
        try:
            return self.file.entries()
        except ChangeSetFileError as exc:
            raise PlanConflict(exc.args[0]) from exc

    def _entry(self, set_id: str) -> Entry:
        found = next((entry for entry in self._entries() if entry.id == set_id), None)
        if found is None:
            raise ItemNotFound(f"There is no proposed change with the id {set_id}.")
        return found

    def listing(self) -> dict[str, Any]:
        answer = {"file": str(self.file.path), "exists": self.file.path.is_file(), "problem": None,
                  "pending": 0, "items": []}
        try:
            items = [_item(entry) for entry in self.file.entries()]
        except ChangeSetFileError as exc:
            return {**answer, "problem": exc.args[0]}
        pending = sum(1 for item in items if item["status"] == PENDING)
        return {**answer, "pending": pending, "items": items}

    def detail(self, set_id: str) -> dict[str, Any]:
        """One set against the plan now: ``steps`` (its operations in words, as far as they
        run), ``fits`` and the ``problems`` why not, the ``mismatches`` of its ``expects``
        (``{kind, id, title_he, field, expected, now}``), and when its operations run: ``edit``
        (what they mean downstream), ``assignments`` (for the claims, once step 7 has run),
        ``diff`` (``change_set_diff.difference``) and ``references`` (left pointing nowhere).
        ``touched``: the items its operations name that are in the plan now (``{id, title_he}``).
        An applied set is not run again (``fits``: ``None``; ``steps`` named on the plan now)."""

        entry = self._entry(set_id)
        answer = {**_item(entry), "steps": [], "fits": False, "problems": [], "mismatches": [],
                  "edit": None, "assignments": None, "diff": None, "references": [], "touched": []}
        change_set = entry.change_set
        if change_set is None:
            return {**answer, "problems": [entry.problem]}
        plan = self.store.plan
        live = live_ids(plan)
        answer["touched"] = [{"id": item_id, "title_he": title_of(plan, item_id)}
                             for item_id in named_ids(change_set.operations) if item_id in live]
        if change_set.status == APPLIED:
            return {**answer, "fits": None, "steps": [op.describe(plan) for op in change_set.operations]}
        outcome = run(change_set, plan)
        answer = {**answer, "steps": outcome.labels, "fits": outcome.fits,
                  "problems": outcome.problems, "mismatches": outcome.mismatches}
        if outcome.edit is None:
            return answer
        store = self.store
        return {
            **answer,
            "edit": edit_fields(outcome.edit),
            "assignments": store.view.plan_edit_effect(outcome.edit) if store.assignments.usable else None,
            "diff": difference(plan, outcome.edit, change_set.operations),
            "references": broken_references(plan, outcome.edit.plan),
        }

    def apply(self, set_id: str) -> dict[str, Any]:
        """Save the set's plan as one change and mark it applied; nothing is saved when it
        does not fit."""

        entry = self._entry(set_id)
        change_set = self._decidable(entry, PENDING, "be applied")
        outcome = run(change_set, self.store.plan)
        if not outcome.fits:
            raise PlanConflict("\n".join([
                f"The proposed change {quote(change_set.title)} was not applied; nothing changed:",
                *outcome.problems]))
        cards = difference(self.store.plan, outcome.edit, change_set.operations)["pages"]
        live = live_ids(outcome.edit.plan)
        focus = next((i for i in [*outcome.edit.created, *(c["id"] for c in cards)] if i in live), None)
        label = f"Applied the proposed change {set_id} {quote(change_set.title)}"
        return self.store.save_change_set(set_id, label, outcome.edit, focus)

    def decide(self, set_id: str, status: str) -> dict[str, Any]:
        """Skip a pending set, or reopen a skipped one."""

        skipping = status == SKIPPED
        change_set = self._decidable(self._entry(set_id), PENDING if skipping else SKIPPED,
                                     "be skipped" if skipping else "be reopened")
        self.file.set_status(set_id, status)
        verb = "Skipped" if skipping else "Reopened"
        return {"label": f"{verb} the proposed change {set_id} {quote(change_set.title)}",
                "listing": self.listing()}

    @staticmethod
    def _decidable(entry: Entry, wanted: str, action: str) -> ChangeSet:
        """The entry's set when its status is ``wanted``; ``action`` (after "cannot") names
        what was refused."""

        if entry.change_set is None:
            raise PlanConflict(f"The proposed change {entry.id} cannot {action}: {entry.problem}")
        status = entry.change_set.status
        if status != wanted:
            raise PlanConflict(f"The proposed change {entry.id} {STATUS_TEXT[status]}, so it cannot "
                               f"{action}.")
        return entry.change_set
