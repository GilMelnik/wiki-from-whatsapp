"""Store a section move (``step_8_write_pages.section_move``), and undo the last one.

``SectionStore.store(request, digest, accept_problems=False)`` takes the cross-process locks
of every file it writes, works the move out again on the files as they are now
(``SectionMover.plan``), refuses it when that plan is not the one the owner previewed (its
``digest`` differs: the pages changed since the preview) or has a NEW step-8 problem (unless
``accept_problems``: the owner saw the problems in the preview and takes them), backs up each
file it changes (``utils.reconcile.backup_file``) and writes, in this order:

1. the assignments' EDITED file (created from the effective assignments when there is none):
   the moved claims' records, pinned by hand, as the Plan tool writes a claim move;
2. the pages' edited copy, when the owner has one: three-way merged as step 8 merges its own
   output into it (``utils.reconcile.merge_edited`` with step 8's refresh keys), so the moved
   pages take the stored text (which already holds the owner's edits) and every other page
   keeps the owner's version;
3. step 8's own pages file: the moved pages' items, their ``metadata.pages`` states and
   ``metadata.inputs`` fingerprints (and those of the third pages the move refreshed).

The pages file is written last, so it is newer than the assignments and step 8's next run
writes nothing when nothing else changed. When a write fails, the files already written are
put back from their backups. Each stored move is added to ``SECTION_MOVES_PATH``::

    {"moves": [{id, at, request, cut, claims, others, accepted_problems,
                sentences: {page_id, changed, unreferenced},
                backups: {name: path | null}, written: {name: {path, sha1 | null}}, undone?}]}

(``id``: 1, 2, … in the order stored; ``request``: ``MoveRequest.as_dict``, with the
``paragraph`` (its block ids and new heading, ``null`` for a unit; left out by moves stored
before paragraphs could move); ids, headings, counts and file names; no text of the pages). ``undo(move_id)`` puts the files of the LAST move that is not undone back exactly as
they were before it: only when ``move_id`` names
that move and every file it wrote still has the sha1 it had as written (and the pages' edited
copy, when the move found none, is still missing); each file is restored
from its backup (a file the move created is removed) under the same locks, and the entry gets
``undone`` (when), and the still-proposed fixes of the asks that covered the move are dropped
from the fixes file (they were made for text that is no longer there). Otherwise it refuses
and says which file changed since.
"""

from __future__ import annotations

import copy
import hashlib
from collections.abc import Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any

from step_8_write_pages.fixes_file import drop_for_move, read_fixes, write_fixes
from step_8_write_pages.inputs import input_fingerprint
from step_8_write_pages.run_guard import REFRESH_KEYS
from step_8_write_pages.section_move import MovePlan, MoveRefused, MoveRequest, SectionMover, Wiki
from utils.file_lock import file_lock
from utils.json_io import read_json_if_present, write_json_file
from utils.paths import Artifact
from utils.reconcile import backup_file, merge_edited, restore_backup
from utils.timestamps import utc_now_z


def pages_payloads(wiki: Wiki, items: Mapping[str, dict[str, Any]],
                   states: Mapping[str, dict[str, Any]]
                   ) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Step 8's pages file and the owner's edited copy (``None``: none) once the C9 ``items``
    and their ``metadata.pages`` ``states`` (by page id) are stored."""
    original = copy.deepcopy(wiki.previous)
    metadata = original.setdefault("metadata", {})
    for page_id, item in items.items():
        original["pages"][page_id] = item
        metadata.setdefault("pages", {})[page_id] = states[page_id]
        metadata.setdefault("inputs", {})[page_id] = input_fingerprint(states[page_id])
    if wiki.edited is None:
        return original, None
    merged = merge_edited(wiki.previous["pages"], wiki.edited.get("pages") or {},
                          original["pages"], refresh_keys=REFRESH_KEYS)
    return original, {**original, "pages": merged.items}


class SectionStore:
    """Stores moves planned by ``mover`` (on its files) and keeps the list of moves."""

    def __init__(self, mover: SectionMover, moves_path: Path | None = None) -> None:
        self.mover = mover
        self.moves_path = moves_path or mover.moves
        self.logger = mover.logger

    @property
    def files(self) -> tuple[Path, ...]:
        return (self.mover.assignments.edited, self.mover.pages.edited,
                self.mover.pages.original, self.moves_path, self.mover.fixes)

    @contextmanager
    def _locked(self) -> Iterator[None]:
        with ExitStack() as stack:
            for path in sorted({path.resolve() for path in self.files}):
                stack.enter_context(file_lock(path))
            yield

    def _log(self) -> dict[str, Any]:
        return read_json_if_present(self.moves_path) or {"moves": []}

    def store(self, request: MoveRequest, digest: str, *,
              accept_problems: bool = False) -> dict[str, Any]:
        """Store the move the owner previewed (``digest``: its plan's ``MovePlan.digest``; see
        the module docstring); returns the plan's summary with ``at`` and the ``backups``.
        ``MoveRefused`` (nothing written) when it cannot be made, is not the previewed plan or
        has new problems that were not accepted."""
        with self._locked():
            wiki = self.mover.load()
            plan = self.mover.plan(request, wiki)
            if plan.digest != digest:
                raise MoveRefused("The pages changed since the preview; preview again.")
            if plan.new_problems and not accept_problems:
                raise MoveRefused(
                    "The move would bring new problems to step 8's checks; look at them in the "
                    "preview and confirm to move anyway: "
                    + "; ".join(f"{pid}: {' / '.join(found)}"
                                for pid, found in plan.new_problems.items()))
            log = self._log()
            backups, written = self._write(wiki, plan)
            entry = {"id": len(log["moves"]) + 1, "at": utc_now_z(), "request": request.as_dict(), "cut": request.cut,
                     "claims": plan.claims, "others": plan.others,
                     "accepted_problems": plan.new_problems,
                     "sentences": {"page_id": request.source, "changed": len(plan.sentences),
                                   "unreferenced": sum(1 for change in plan.sentences
                                                       if change.unreferenced)},
                     "backups": {name: str(path) if path else None
                                 for name, path in backups.items()},
                     "written": written}
            log["moves"].append(entry)
            write_json_file(log, self.moves_path)
        self.logger.info(f"Moved {request.describe()} from {request.source} to "
                         f"{request.target}{' (cut)' if request.cut else ''}: claims "
                         f"{plan.claims}, other pages refreshed {plan.others}, backups {backups}")
        return {**plan.summary(), "id": entry["id"], "at": entry["at"],
                "backups": entry["backups"]}

    def last_move(self) -> dict[str, Any] | None:
        """The last stored move that is not undone (``None``: none)."""
        return next((entry for entry in reversed(self._log()["moves"])
                     if not entry.get("undone")), None)

    def undo(self, move_id: int) -> dict[str, Any]:
        """Undo the move ``move_id`` (see the module docstring); returns its log entry.
        ``MoveRefused`` (nothing written) when it is not the last move or a file it wrote
        changed since."""
        with self._locked():
            log = self._log()
            entry = next((entry for entry in reversed(log["moves"]) if not entry.get("undone")),
                         None)
            if entry is None or entry.get("id") != move_id:
                raise MoveRefused("Only the last move that is not undone can be undone"
                                  + (f" (the move of {entry['at']})." if entry else "; there is none."))
            if "written" not in entry:
                raise MoveRefused("This move was stored without the record an undo needs; put "
                                  "its files back from the backups by hand.")
            changed = changed_since(entry)
            if changed:
                raise MoveRefused(f"{changed} since the move, so the move cannot be undone; its "
                                  f"backups are listed in {self.moves_path.name}.")
            restore_written(entry)
            entry["undone"] = utc_now_z()
            write_json_file(log, self.moves_path)
            fixes = read_fixes(self.mover.fixes)
            dropped = drop_for_move(fixes, move_id)
            if dropped:
                write_fixes(self.mover.fixes, fixes)
                self.logger.info(f"Move {move_id} is undone: the waiting fixes of the asks "
                                 f"that covered it are dropped on {dropped}")
        self.logger.info(f"Undid move {move_id}: {list(entry['written'])} put back from "
                         f"their backups")
        return entry

    def _write(self, wiki: Wiki, plan: MovePlan
               ) -> tuple[dict[str, Path | None], dict[str, dict[str, str]]]:
        """Back up and write the three files; on a failed write the ones written are put
        back. Returns the backups and each written file's path and sha1 (``None`` for the
        pages' edited copy when there is none: an undo needs it still missing)."""
        assignments = copy.deepcopy(wiki.assignments)
        assignments["assignments"] = {**assignments.get("assignments", {}), **plan.records}
        return write_pages(wiki, self.mover.pages, plan.items, plan.states,
                           [("assignments", self.mover.assignments.edited, assignments)])


Write = tuple[str, Path, dict[str, Any]]


def write_pages(wiki: Wiki, pages: Artifact, items: Mapping[str, dict[str, Any]],
                states: Mapping[str, dict[str, Any]], before: Sequence[Write] = ()
                ) -> tuple[dict[str, Path | None], dict[str, dict[str, str | None]]]:
    """Back up and write the files ``before`` (``(name, path, payload)``), then the pages'
    edited copy (when there is one) and step 8's own pages file with ``items`` and ``states``
    stored (``pages_payloads``); on a failed write the ones written are put back. Returns the
    backups and each written file's path and sha1 (``None`` for the pages' edited copy when
    there is none: an undo needs it still missing)."""
    original, edited = pages_payloads(wiki, items, states)
    writes = [*before, *([("pages_edited", pages.edited, edited)] if edited is not None else []),
              ("pages", pages.original, original)]
    backups = {name: backup_file(path) for name, path, _ in writes}
    done: list[tuple[str, Path]] = []
    try:
        for name, path, payload in writes:
            write_json_file(payload, path)
            done.append((name, path))
    except OSError:
        for name, path in done:
            restore_backup(path, backups[name])
        raise
    written: dict[str, dict[str, str | None]] = {
        name: {"path": str(path), "sha1": _sha1(path)} for name, path in done}
    if edited is None:
        written["pages_edited"] = {"path": str(pages.edited), "sha1": None}
    return backups, written


def changed_since(entry: Mapping[str, Any]) -> str | None:
    """Which file an undo of ``entry`` (a record with ``written`` and ``backups``) finds
    changed since it was written, in words (``None``: none)."""
    for name, file in entry["written"].items():
        path = Path(file["path"])
        now = _sha1(path) if path.is_file() else None
        if now != file["sha1"]:
            return (f"The file {path.name} ({name}) "
                    + ("was made" if file["sha1"] is None else "changed"))
    return None


def restore_written(entry: Mapping[str, Any]) -> None:
    """Put back every file ``entry`` wrote from its backup (a file it made is removed)."""
    for name, file in entry["written"].items():
        if file["sha1"] is not None:
            backup = entry["backups"][name]
            restore_backup(Path(file["path"]), Path(backup) if backup else None)


def _sha1(path: Path) -> str:
    """The sha1 of a file's bytes."""
    return hashlib.sha1(path.read_bytes()).hexdigest()
