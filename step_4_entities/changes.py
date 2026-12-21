"""What a fold of step 4 changed in the entities, and the record of the last folds.

``entity_changes.json`` (``ENTITY_CHANGES_PATH``) lives beside the entities files; nothing
about it is written into them. Shape (one run per fold that changed something)::

    {"runs": [{"at": "<utc time of the fold, information only>",
               "chat_until": "<YYYY-MM-DD: the date of the chat's latest message>",
               "new": [entity_id],
               "gained_name": {entity_id: [member name]},
               "gained_look_alike": {entity_id: [what conflict_with gained]}}]}

An update is identified by ``chat_until``: the date of the newest message of the chat the
pipeline held when step 4 folded (``chat_until_of`` reads it from the C1 threads). A slice
and the whole step of one update share it however far apart they ran; the next export of
the chat brings a later one.

``fold_changes`` computes one run's changes from the entities before and after a fold (two
plain lists of entity records). ``EntityChangeRecord`` appends a run (keeping every run of the
last ``entities.update_changes.keep_updates`` distinct ``chat_until`` dates), empties the record
(a first run or ``--rebuild`` makes every entity anew) and says which changes make up "the last
update": every run whose ``chat_until`` is the newest one recorded.

``ChangeRecord`` (a record of runs, update by update, whatever a run holds) and
``chat_until_of`` are step 4's because step 4 used them first; step 5 keeps its own record of
the same-complaint check with them (``step_5_same_complaint.changes``). A record keeps every
run of its last ``keep_updates`` dates, oldest update first, the runs of one update in the
order they ran.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from utils.config import ENTITIES_CONFIG
from utils.json_io import read_input, read_json_if_present
from utils.reconcile import guarded_write
from utils.threads_io import messages_period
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


def _checked_day(value: Any, where: str) -> str:
    """``value`` when it is a ``YYYY-MM-DD`` date, else a ``ValueError`` naming ``where``."""

    try:
        if isinstance(value, str) and date.fromisoformat(value).isoformat() == value:
            return value
    except ValueError:
        pass
    raise ValueError(f"{where}: `chat_until` must be a date YYYY-MM-DD, not {value!r}")


def chat_until_of(threads_path: Path, step: str = "step 4") -> str:
    """The date (``YYYY-MM-DD``) of the latest message of the C1 threads at ``threads_path``;
    ``FileNotFoundError`` / ``ValueError`` naming the file (and ``step``) when it has none."""

    threads = read_input(threads_path, step, "conversations (step 1), for the chat's date")
    try:
        _, latest = messages_period(threads)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"{threads_path}: no message with a date, so the update the run of "
                         f"{step} belongs to is unknown ({exc})") from exc
    return _checked_day(str(latest)[:10], str(threads_path))


class ChangeRecord:
    """One step's record (see the module docstring). ``kinds``: the keys of a run that hold
    what it recorded; a run with all of them empty is not added."""

    def __init__(self, path: Path, keep_updates: int, kinds: tuple[str, ...]) -> None:
        self.path = path
        self.keep_updates = keep_updates
        self.kinds = kinds

    def runs(self) -> list[dict[str, Any]]:
        """The recorded runs, oldest update first; none when there is no file."""

        return list((read_json_if_present(self.path) or {}).get("runs") or [])

    def _day(self, run: dict[str, Any]) -> str:
        return _checked_day(run.get("chat_until"), str(self.path))

    def append(self, changes: dict[str, Any], chat_until: str, at: str | None = None) -> bool:
        """Add a run with ``changes`` (the ``kinds`` keys) of the update ``chat_until``
        (``YYYY-MM-DD``), run at ``at`` (default: now, UTC); keep every run of the last
        ``keep_updates`` dates. A run with nothing in it is not added (returns False)."""

        if not any(changes.get(kind) for kind in self.kinds):
            return False
        run = {"at": at or utc_now(), "chat_until": _checked_day(chat_until, "append"), **changes}
        runs = sorted([*self.runs(), run], key=self._day)  # stable: runs keep their order
        kept = sorted({self._day(r) for r in runs})[-self.keep_updates:]
        guarded_write(self.path, {"runs": [r for r in runs if self._day(r) in kept]},
                      backup=False)
        return True

    def clear(self) -> None:
        """Keep no run."""

        guarded_write(self.path, {"runs": []}, backup=False)

    def newest(self) -> tuple[str | None, list[dict[str, Any]]]:
        """The newest ``chat_until`` recorded and its runs (``None, []`` when there is none)."""

        runs = self.runs()
        newest = max((self._day(run) for run in runs), default=None)
        return newest, [run for run in runs if self._day(run) == newest]

    def runs_of(self, chat_until: str) -> list[dict[str, Any]]:
        """Every run of the update ``chat_until``, in the order they ran."""

        day = _checked_day(chat_until, "runs of")
        return [run for run in self.runs() if self._day(run) == day]

    def first_run_of(self, chat_until: str) -> dict[str, Any] | None:
        """The first run of the update ``chat_until`` (None when none is recorded)."""

        day = _checked_day(chat_until, "first run")
        return next((run for run in self.runs() if self._day(run) == day), None)

    def last_run_before(self, chat_until: str) -> dict[str, Any] | None:
        """The last run of the newest update older than ``chat_until`` (None when no run is)."""

        older = [run for run in self.runs() if self._day(run) < _checked_day(chat_until, "before")]
        return older[-1] if older else None


class EntityChangeRecord(ChangeRecord):
    """``entity_changes.json``: the runs of the last folds (see the module docstring)."""

    def __init__(self, path: Path) -> None:
        super().__init__(path, CHANGES_CONFIG["keep_updates"], (NEW, GAINED_NAME, GAINED_LOOK_ALIKE))

    def last_update(self) -> dict[str, Any]:
        """The changes of "the last update": every run whose ``chat_until`` is the newest
        recorded, in ``fold_changes``'s shape plus that ``chat_until`` (None, and nothing
        changed, when no run is recorded)."""

        newest, runs = self.newest()
        return {"chat_until": newest, **_union(runs)}
