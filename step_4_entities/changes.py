"""What a fold of step 4 changed in the entities, and the record of the last folds.

``entity_changes.json`` (``ENTITY_CHANGES_PATH``) lives beside the entities files; nothing
about it is written into them. Shape (one run per fold that changed something)::

    {"runs": [{"at": "<utc time of the fold>",
               "new": [entity_id],
               "gained_name": {entity_id: [member name]},
               "gained_look_alike": {entity_id: [what conflict_with gained]}}]}

``fold_changes`` computes one run's changes from the entities before and after a fold (two
plain lists of entity records). ``ChangeRecord`` appends a run (keeping the last
``entities.update_changes.keep_runs``), empties the record (a first run or ``--rebuild``
makes every entity anew) and says which changes make up "the last update": the runs whose
``at`` lies within ``window_hours`` before the newest run's (a slice and the whole step are
minutes or hours apart, two updates weeks apart).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from utils.config import ENTITIES_CONFIG
from utils.json_io import read_json_if_present
from utils.reconcile import guarded_write
from utils.timestamps import utc_now

CHANGES_CONFIG = ENTITIES_CONFIG["update_changes"]
NEW = "new"
GAINED_NAME = "gained_name"
GAINED_LOOK_ALIKE = "gained_look_alike"


def _names(entity: dict[str, Any]) -> set[str]:
    return {member["name"] for member in entity.get("members") or []}


def _look_alikes(entity: dict[str, Any]) -> set[str]:
    return set(entity.get("conflict_with") or [])


def fold_changes(
    before: list[dict[str, Any]], after: list[dict[str, Any]]
) -> dict[str, Any]:
    """What a fold changed: ``{"new": [entity_id], "gained_name": {entity_id: [name]},
    "gained_look_alike": {entity_id: [conflict_with entry]}}`` (ids and values sorted).

    ``new``: entities in ``after`` that ``before`` does not hold. ``gained_name`` /
    ``gained_look_alike``: for an entity in both, the member names / ``conflict_with`` entries
    it holds after and did not hold before. An entity that only got more claims under names
    it had, or that vanished, is not recorded.
    """

    old = {entity["entity_id"]: entity for entity in before}
    new: list[str] = []
    gained: dict[str, dict[str, list[str]]] = {GAINED_NAME: {}, GAINED_LOOK_ALIKE: {}}
    for entity in sorted(after, key=lambda e: e["entity_id"]):
        entity_id = entity["entity_id"]
        was = old.get(entity_id)
        if was is None:
            new.append(entity_id)
            continue
        for kind, values in ((GAINED_NAME, _names), (GAINED_LOOK_ALIKE, _look_alikes)):
            added = values(entity) - values(was)
            if added:
                gained[kind][entity_id] = sorted(added)
    return {NEW: new, **gained}


def _union(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """The changes of several runs together, in ``fold_changes``'s shape."""

    new: set[str] = set()
    gained: dict[str, dict[str, set[str]]] = {GAINED_NAME: {}, GAINED_LOOK_ALIKE: {}}
    for run in runs:
        new.update(run.get(NEW) or [])
        for kind, by_entity in gained.items():
            for entity_id, values in (run.get(kind) or {}).items():
                by_entity.setdefault(entity_id, set()).update(values)
    return {
        NEW: sorted(new),
        **{kind: {entity_id: sorted(values) for entity_id, values in sorted(by_entity.items())}
           for kind, by_entity in gained.items()},
    }


def _time(run: dict[str, Any], path: Path) -> datetime:
    """A run's ``at`` (a time without an offset is read as UTC)."""

    try:
        at = datetime.fromisoformat(run["at"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"{path}: a run without a valid ISO time in `at`: {run.get('at')!r}"
                         ) from exc
    return at if at.tzinfo is not None else at.replace(tzinfo=timezone.utc)


class ChangeRecord:
    """``entity_changes.json``: the runs of the last folds (see the module docstring)."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def runs(self) -> list[dict[str, Any]]:
        """The recorded runs, oldest first; none when there is no file."""

        return list((read_json_if_present(self.path) or {}).get("runs") or [])

    def append(self, changes: dict[str, Any], at: str | None = None) -> bool:
        """Add a run with ``changes`` (``fold_changes``'s shape) at ``at`` (default: now, UTC);
        keep the last ``keep_runs``. A run with nothing in it is not added (returns False)."""

        if not any(changes.get(kind) for kind in (NEW, GAINED_NAME, GAINED_LOOK_ALIKE)):
            return False
        runs = [*self.runs(), {"at": at or utc_now(), **changes}]
        runs.sort(key=lambda run: _time(run, self.path))
        guarded_write(self.path, {"runs": runs[-CHANGES_CONFIG["keep_runs"]:]}, backup=False)
        return True

    def clear(self) -> None:
        """Keep no run: every entity was made anew (a first run or ``--rebuild``)."""

        guarded_write(self.path, {"runs": []}, backup=False)

    def last_update(self) -> dict[str, Any]:
        """The changes of "the last update": every run whose ``at`` is within ``window_hours``
        before the newest run's (that one included), in ``fold_changes``'s shape; empty when
        nothing is recorded."""

        runs = self.runs()
        if not runs:
            return _union([])
        newest = max(_time(run, self.path) for run in runs)
        since = newest - timedelta(hours=CHANGES_CONFIG["window_hours"])
        return _union([run for run in runs if _time(run, self.path) >= since])
