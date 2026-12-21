"""Proposed changes to the plan: sets of plan operations, written by hand into
``plan_change_sets.json`` next to the plan, that the owner reads in full and applies one set at a
time in the Plan tool ("Proposed changes"). Optional: without the file there is nothing to show.

The file (2-space JSON)::

    {"change_sets": [
      {"id": "cs-01", "title": "short, English", "why": "a few sentences, English",
       "operations": [{"op": "edit", "item_id": "costs", "changes": {"scope": "..."}}, ...],
       "expects": {"pages": {"costs": {"scope": "the text the set was written against"}},
                   "categories": {"medical": {"title_he": "..."}}},
       "status": "pending"}
    ]}

``operations`` are exactly the requests of ``step_6_plan.operation_requests`` (a key that their
model does not have is refused, so a typo never goes unnoticed), run in order; ``expects`` is
optional. Whoever writes the file writes everything except ``status`` (``pending`` | ``applied``
| ``skipped``) and ``applied_at``, which only the tool writes.

A set fits the plan as it is now when every text under ``expects`` is still the plan's and every
operation runs; ``run`` answers that (and the plan after it) without saving anything.

Validation without the server (logs to the step 6 log)::

    python -m review_tool.tools.plan.change_sets [FILE] [--in-order]

For every set: whether it fits the plan now, or why not; the pages it touches; the references
it would leave pointing nowhere. ``--in-order`` checks the pending sets one after the other, each
on the plan the previous ones leave. Exit status 1 when the file cannot be read or a pending set
does not fit.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from review_tool.tools.plan.change_set_diff import difference
from review_tool.tools.plan.references import broken_references
from step_6_plan.model import PlanError, find_node, live_ids
from step_6_plan.operation_requests import Operation, quote
from step_6_plan.operations import PlanEdit
from utils.json_io import read_json_file, read_json_if_present, write_json_file
from utils.logging_setup import setup_step_logging
from utils.paths import PLAN, PLAN_CHANGE_SETS_PATH, STEP_6, resolve
from utils.timestamps import utc_now

logger = logging.getLogger(__name__)

PENDING, APPLIED, SKIPPED = "pending", "applied", "skipped"
FIELD_NAMES = {"title_he": "title", "description": "short description", "scope": "scope",
               "aliases": "aliases"}


class Expects(BaseModel):
    """The texts a set was written against: page id → field → value, category id → field →
    text."""

    model_config = ConfigDict(extra="forbid")
    pages: dict[str, dict[Literal["title_he", "description", "scope", "aliases"], Any]] = {}
    categories: dict[str, dict[Literal["title_he", "description"], str]] = {}


class ChangeSet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    title: str
    why: str
    operations: list[Operation] = Field(min_length=1)
    expects: Expects = Expects()
    status: Literal["pending", "applied", "skipped"] = PENDING
    applied_at: str | None = None


class ChangeSetFileError(ValueError):
    """The file cannot be read as change sets (``args[0]``: why, in English), or a set is not
    in it."""


@dataclass(frozen=True)
class Entry:
    """One set of the file: ``change_set`` once it reads as one, else ``problem`` says why."""

    raw: dict[str, Any]
    change_set: ChangeSet | None
    problem: str | None

    @property
    def id(self) -> str:
        return self.raw["id"]


def _unknown_keys(raw: dict[str, Any], change_set: ChangeSet) -> list[str]:
    return [f"operation {number} ({op.op}) has no field {key!r}"
            for number, (raw_op, op) in enumerate(zip(raw["operations"], change_set.operations), 1)
            for key in raw_op if key not in type(op).model_fields]


def _entry(raw: dict[str, Any]) -> Entry:
    try:
        change_set = ChangeSet.model_validate(raw)
    except ValidationError as exc:
        details = "; ".join(f"{'.'.join(map(str, error['loc'])) or 'the set'}: {error['msg']}"
                            for error in exc.errors())
        return Entry(raw, None, f"The set is not written correctly: {details}")
    unknown = _unknown_keys(raw, change_set)
    if unknown:
        return Entry(raw, None, f"The set is not written correctly: {'; '.join(unknown)}")
    return Entry(raw, change_set, None)


class ChangeSetFile:
    """The file on disk; read fresh on every call (it is small and written by hand)."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _raw(self) -> list[dict[str, Any]]:
        try:
            data = read_json_if_present(self.path)
        except ValueError as exc:
            raise ChangeSetFileError(f"The proposed changes cannot be read: {exc}") from exc
        if data is None:
            return []
        sets = data.get("change_sets") if isinstance(data, dict) else None
        if not isinstance(sets, list):
            raise ChangeSetFileError(f"The proposed changes cannot be read: {self.path} must be an "
                                     'object with a list "change_sets".')
        ids = [raw.get("id") if isinstance(raw, dict) else None for raw in sets]
        problems = [f"set {number} has no text id" for number, set_id in enumerate(ids, 1)
                    if not isinstance(set_id, str)]
        problems += [f"the id {set_id} is used more than once"
                     for set_id in dict.fromkeys(ids) if isinstance(set_id, str) and ids.count(set_id) > 1]
        if problems:
            raise ChangeSetFileError(f"The proposed changes cannot be read: {'; '.join(problems)}.")
        return sets

    def entries(self) -> list[Entry]:
        """Every set in file order (``[]`` without a file; ``ChangeSetFileError`` when the file
        is not a list of sets with distinct ids)."""

        return [_entry(raw) for raw in self._raw()]

    def set_status(self, set_id: str, status: str) -> None:
        """Write one set's ``status`` (and ``applied_at`` when applied); nothing else changes."""

        data = read_json_file(self.path)
        raw = next((raw for raw in data["change_sets"] if raw.get("id") == set_id), None)
        if raw is None:
            raise ChangeSetFileError(f"There is no proposed change with the id {set_id}.")
        raw["status"] = status
        if status == APPLIED:
            raw["applied_at"] = utc_now()
        else:
            raw.pop("applied_at", None)
        write_json_file(data, self.path)
        logger.info(f"Proposed change {set_id}: {status}; saved {self.path}")


@dataclass(frozen=True)
class Outcome:
    """What running a set on a plan gives: the operations in words (as far as they ran), the
    plan after them with what they mean downstream (``None`` when one failed), and why the
    set does not fit (empty = it fits); ``mismatches`` are the ``expects`` texts that differ."""

    labels: list[str]
    edit: PlanEdit | None
    problems: list[str] = field(default_factory=list)
    mismatches: list[dict[str, Any]] = field(default_factory=list)

    @property
    def fits(self) -> bool:
        return not self.problems


def _mismatches(expects: Expects, plan: dict[str, Any]) -> tuple[list[str], list[dict[str, Any]]]:
    problems: list[str] = []
    found: list[dict[str, Any]] = []
    sides = [("page", page_id, fields, plan["pages"].get(page_id))
             for page_id, fields in expects.pages.items()]
    for node_id, fields in expects.categories.items():
        try:
            node = find_node(plan, node_id)[0]
        except PlanError:
            node = None
        sides.append(("category", node_id, fields, None if node_id in plan["pages"] else node))
    for kind, item_id, fields, item in sides:
        if item is None:
            problems.append(f"The {kind} {item_id} that this change was written for is no longer in "
                            "the plan.")
            continue
        for name, text in fields.items():
            if item[name] != text:
                found.append({"kind": kind, "id": item_id, "title_he": item["title_he"],
                              "field": name, "expected": text, "now": item[name]})
                problems.append(
                    f"The {FIELD_NAMES[name]} of the {kind} {quote(item['title_he'])} is no longer "
                    "the text this change was written against (it was edited since), so the "
                    "change cannot be applied as it is.")
    return problems, found


def _resolved(redirects: dict[str, str]) -> dict[str, str]:
    def follow(item_id: str) -> str:
        seen = {item_id}
        while item_id in redirects and redirects[item_id] not in seen:
            item_id = redirects[item_id]
            seen.add(item_id)
        return item_id

    return {old: follow(old) for old in redirects}


def _union(*groups: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(item for group in groups for item in group))


def combined(before: dict[str, Any], edits: Sequence[PlanEdit]) -> PlanEdit:
    """One ``PlanEdit`` for edits made one after the other: the last plan, what exists at the
    end that did not before, what existed before and is gone, redirects followed to the end."""

    after = edits[-1].plan
    redirects = _resolved({old: new for e in edits for old, new in e.redirects.items()})
    fresh = live_ids(after) - live_ids(before)
    return PlanEdit(
        after,
        created=tuple(i for i in _union(*(e.created for e in edits)) if i in fresh),
        removed_pages=tuple(i for i in _union(*(e.removed_pages for e in edits)) if i in before["pages"]),
        removed_labels=tuple(i for i in _union(*(e.removed_labels for e in edits))
                             if i in before["labels"]),
        redirects=redirects,
        reassign=tuple(i for i in _union([redirects.get(i, i) for e in edits for i in e.reassign])
                       if i in after["pages"]),
    )


def run(change_set: ChangeSet, plan: dict[str, Any]) -> Outcome:
    """Run the set's operations in order on ``plan`` (never changed), all or nothing."""

    problems, mismatches = _mismatches(change_set.expects, plan)
    labels: list[str] = []
    edits: list[PlanEdit] = []
    current = plan
    total = len(change_set.operations)
    for number, op in enumerate(change_set.operations, 1):
        labels.append(op.describe(current))
        try:
            edits.append(op.apply(current))
        except PlanError as exc:
            lead = (f"Step {number} of {total} ({labels[-1]}) cannot be made, because the plan "
                    "after it would break these rules:")
            problems.append("\n".join([lead, *(f"• {line}" for line in exc.errors)]))
            return Outcome(labels, None, problems, mismatches)
        current = edits[-1].plan
    return Outcome(labels, combined(plan, edits), problems, mismatches)


# --------------------------------------------------------------------- validation command


def _report(entry: Entry, plan: dict[str, Any]) -> tuple[bool, PlanEdit | None]:
    """Log one set's check; answers whether it fits and the plan change it makes."""

    head = f"{entry.id} [{entry.raw.get('status', PENDING)}] {entry.raw.get('title', '')!r}"
    if entry.change_set is None:
        logger.error(f"{head}: {entry.problem}")
        return False, None
    if entry.change_set.status == APPLIED:
        logger.info(f"{head}: applied at {entry.change_set.applied_at}; not checked again.")
        return True, None
    outcome = run(entry.change_set, plan)
    steps = " · ".join(outcome.labels)
    if not outcome.fits:
        logger.error(f"{head}: does NOT fit the plan. Steps: {steps}. Why: "
                     + " | ".join(outcome.problems))
        return False, None
    shown = difference(plan, outcome.edit, entry.change_set.operations)
    pages = ", ".join(f"{card['id']} ({card['status']}, {card['role']})" for card in shown["pages"])
    logger.info(f"{head}: fits. Steps: {steps}. Pages it touches: {pages or 'none'}.")
    for ref in broken_references(plan, outcome.edit.plan):
        before = ", ".join(page["id"] for page in ref["matched_before"])
        logger.warning(f"{head}: the {ref['field']} of {ref['page_id']} quotes {ref['reference']!r}, "
                       f"which named {before} before this change and names no page after it.")
    return True, outcome.edit


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the proposed plan changes against the plan.")
    parser.add_argument("file", nargs="?", type=Path, default=PLAN_CHANGE_SETS_PATH,
                        help="the change-set file (default: the one next to the plan)")
    parser.add_argument("--in-order", action="store_true",
                        help="check the pending sets one after the other, each on the plan the "
                             "previous ones leave")
    args = parser.parse_args(argv)
    setup_step_logging(STEP_6)
    plan_path = resolve(PLAN)
    if not args.file.is_file():
        logger.error(f"No proposed changes: {args.file} does not exist.")
        return 1
    try:
        entries = ChangeSetFile(args.file).entries()
        plan = read_json_file(plan_path)
    except (ChangeSetFileError, OSError, ValueError) as exc:
        logger.error(f"{exc}")
        return 1
    logger.info(f"Checking {len(entries)} proposed changes in {args.file} against {plan_path}")
    failed = []
    for entry in entries:
        fits, edit = _report(entry, plan)
        if entry.raw.get("status", PENDING) == PENDING and not fits:
            failed.append(entry.id)
        if args.in_order and edit is not None and entry.change_set.status == PENDING:
            plan = edit.plan
    if failed:
        logger.error(f"Pending sets that do not fit the plan: {', '.join(failed)}")
        return 1
    logger.info("Every pending set fits the plan.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
