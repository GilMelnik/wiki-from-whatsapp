"""The pending proposed changes in file order: each one run on the plan as the earlier pending
ones leave it, which is how the owner reads them (a set written as part of a chain assumes the
earlier ones are applied), next to whether it fits the plan as it is now (applying stays
strict: a set is applied only when it fits now).

The chain starts from the plan now and runs every earlier pending, readable set on the running
plan: one that fits there is kept (its plan carries on), one that does not is passed over. An
applied or skipped set is never part of it.

``waits_for`` (a set that fits in order but not now: the earlier pending sets to apply first)
is found by footprints. A set's footprint is the ids its operations name (with the parent they
put something under), the ids of its ``expects``, and every item its run changes (a page's or
label's fields, a node's title or description; for an item that is new, removed or moved, also
its parent before and after). Walking the kept sets backwards from the set, a kept set whose
footprint shares an id with what is needed so far is taken, and its footprint is needed too.
The pick is then checked: the taken sets alone, in order, then the set; when it does not fit
there, every kept set is named. So a needed set is never missing (the check proves the named
ones suffice, and the set fits after all kept ones by definition); at worst more are named
than needed. Cost: two runs per set (in order and now), plus the check (a run per named set)
for a set that fits in order, not now, and needs only some of the kept sets.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from review_tool.tools.plan.change_set_diff import named_ids
from review_tool.tools.plan.change_sets import PENDING, ChangeSet, Entry, Outcome, run
from step_6_plan.model import iter_nodes


@dataclass(frozen=True)
class Placed:
    """A pending set run in order: ``base`` is the plan the earlier pending sets leave (the
    ones of ``shown_after`` ran there), ``outcome`` the set run on it."""

    entry: Entry
    base: dict[str, Any]
    outcome: Outcome
    fits_now: bool
    shown_after: tuple[Entry, ...]
    waits_for: tuple[Entry, ...]


@dataclass(frozen=True)
class _Kept:
    entry: Entry
    footprint: frozenset[str]


def _shape(plan: dict[str, Any]) -> dict[str, tuple[Any, ...]]:
    """Every live item as a footprint compares it: ``(parent, fields)`` (a page's fields
    without its path, which follows its categories)."""

    shape: dict[str, tuple[Any, ...]] = {}
    for node, ancestors in iter_nodes(plan["tree"]):
        shape[node["id"]] = (ancestors[-1] if ancestors else None, node["title_he"], node["description"])
    for page_id, page in plan["pages"].items():
        shape[page_id] = (shape.get(page_id, (None,))[0], {key: value for key, value in page.items() if key != "path"})
    for label_id, label in plan["labels"].items():
        shape[label_id] = (None, label)
    return shape


def _changed(before: dict[str, tuple[Any, ...]], after: dict[str, tuple[Any, ...]]) -> set[str]:
    """The items that differ, and the parents of those that are new, removed or moved."""

    changed = {item_id for item_id in before.keys() | after.keys() if before.get(item_id) != after.get(item_id)}
    parents = {side[item_id][0] for item_id in changed for side in (before, after)
               if item_id in side and before.get(item_id, (None,))[0] != after.get(item_id, (None,))[0]}
    return changed | (parents - {None})


def _footprint(change_set: ChangeSet, changed: Iterable[str]) -> frozenset[str]:
    ops = change_set.operations
    parents = {op.parent_id for op in ops if getattr(op, "parent_id", None)}
    expects = {*change_set.expects.pages, *change_set.expects.categories}
    return frozenset({*named_ids(ops), *parents, *expects, *changed})


class _Chain:
    """The kept sets so far, over the plan now; remembers the plan after each run of a subset
    of them (a later set often needs the same sets plus one), so the checks stay cheap."""

    def __init__(self, plan: dict[str, Any]) -> None:
        self.plan = plan
        self.kept: list[_Kept] = []
        self._after: dict[tuple[str, ...], dict[str, Any]] = {(): plan}

    def _plan_after(self, taken: Sequence[_Kept]) -> dict[str, Any]:
        """The plan once ``taken`` ran in order on the plan now (each kept when it fits)."""

        ids = tuple(earlier.entry.id for earlier in taken)
        start = max(size for size in range(len(ids) + 1) if ids[:size] in self._after)
        plan = self._after[ids[:start]]
        for size in range(start + 1, len(ids) + 1):
            outcome = run(taken[size - 1].entry.change_set, plan)
            plan = outcome.edit.plan if outcome.fits else plan
            self._after[ids[:size]] = plan
        return plan

    def waits_for(self, change_set: ChangeSet, footprint: frozenset[str]) -> tuple[Entry, ...]:
        """The kept sets ``change_set`` needs applied first (see the module's docstring)."""

        needed, taken = set(footprint), []
        for earlier in reversed(self.kept):
            if earlier.footprint & needed:
                taken.insert(0, earlier)
                needed |= earlier.footprint
        # Every kept set taken: nothing to check, the set fits after all of them (in order).
        if len(taken) < len(self.kept) and not (taken and run(change_set, self._plan_after(taken)).fits):
            taken = list(self.kept)
        return tuple(earlier.entry for earlier in taken)


def in_order(entries: Sequence[Entry], plan: dict[str, Any], until: str | None = None) -> list[Placed]:
    """Every pending, readable set of ``entries`` (file order) run in order on ``plan`` (never
    changed), up to and with the set ``until`` (``None``: all of them)."""

    placed: list[Placed] = []
    chain = _Chain(plan)
    running, running_shape = plan, _shape(plan)
    for entry in entries:
        change_set = entry.change_set
        if change_set is None or change_set.status != PENDING:
            continue
        outcome = run(change_set, running)
        kept = tuple(earlier.entry for earlier in chain.kept)
        fits_now = outcome.fits if not kept else run(change_set, plan).fits  # no kept set: running is plan
        waits_for: tuple[Entry, ...] = ()
        if outcome.fits:
            after_shape = _shape(outcome.edit.plan)
            footprint = _footprint(change_set, _changed(running_shape, after_shape))
            if not fits_now:
                waits_for = chain.waits_for(change_set, footprint)
        placed.append(Placed(entry, running, outcome, fits_now, kept, waits_for))
        if entry.id == until:
            break
        if outcome.fits:
            chain.kept.append(_Kept(entry, footprint))
            running, running_shape = outcome.edit.plan, after_shape
    return placed
