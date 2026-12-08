"""Store a section move (``step_8_write_pages.section_move``): the thin layer that writes it.

``SectionStore.store(request, accept_problems=False)`` takes the cross-process locks of every
file it writes, works the move out again on the files as they are now (``SectionMover.plan``),
refuses it when the result has a NEW step-8 problem (unless ``accept_problems``: the owner saw
the problems in the preview and takes them), backs up each file it changes
(``utils.reconcile.backup_file``) and writes, in this order:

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
put back from their backups. Each stored move is added to ``SECTION_MOVES_PATH``
(``{moves: [{at, request, cut, claims, others, accepted_problems, backups, reverse}]}``: ids,
headings and file names, no text of the pages). Undo is the reverse move (``reverse``: the
unit moved back to where it stood), or the backups by hand.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any

from step_8_write_pages.inputs import input_fingerprint
from step_8_write_pages.run import REFRESH_KEYS
from step_8_write_pages.section_move import MovePlan, MoveRefused, MoveRequest, SectionMover, Wiki
from utils.file_lock import file_lock
from utils.json_io import read_json_if_present, write_json_file
from utils.paths import SECTION_MOVES_PATH
from utils.reconcile import backup_file, merge_edited, restore_backup
from utils.timestamps import utc_now_z


def pages_payloads(wiki: Wiki, plan: MovePlan) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Step 8's pages file and the owner's edited copy (``None``: none) once ``plan`` is
    stored."""
    original = copy.deepcopy(wiki.previous)
    metadata = original.setdefault("metadata", {})
    for page_id, item in plan.items.items():
        original["pages"][page_id] = item
        metadata.setdefault("pages", {})[page_id] = plan.states[page_id]
        metadata.setdefault("inputs", {})[page_id] = input_fingerprint(plan.states[page_id])
    if wiki.edited is None:
        return original, None
    merged = merge_edited(wiki.previous["pages"], wiki.edited.get("pages") or {},
                          original["pages"], refresh_keys=REFRESH_KEYS)
    return original, {**original, "pages": merged.items}


class SectionStore:
    """Stores moves planned by ``mover`` (on its files) and keeps the list of moves."""

    def __init__(self, mover: SectionMover, moves_path: Path = SECTION_MOVES_PATH) -> None:
        self.mover = mover
        self.moves_path = moves_path
        self.logger = mover.logger

    @property
    def files(self) -> tuple[Path, ...]:
        return (self.mover.assignments.edited, self.mover.pages.edited,
                self.mover.pages.original, self.moves_path)

    @contextmanager
    def _locked(self) -> Iterator[None]:
        with ExitStack() as stack:
            for path in sorted({path.resolve() for path in self.files}):
                stack.enter_context(file_lock(path))
            yield

    def store(self, request: MoveRequest, *, accept_problems: bool = False) -> dict[str, Any]:
        """Store the move (see the module docstring); returns the plan's summary with the
        ``backups``. ``MoveRefused`` (nothing written) when it cannot be made or has new
        problems that were not accepted."""
        with self._locked():
            wiki = self.mover.load()
            plan = self.mover.plan(request, wiki)
            if plan.new_problems and not accept_problems:
                raise MoveRefused(
                    "The move would bring new problems to step 8's checks; look at them in the "
                    "preview and confirm to move anyway: "
                    + "; ".join(f"{pid}: {' / '.join(found)}"
                                for pid, found in plan.new_problems.items()))
            backups = self._write(wiki, plan)
            entry = {"at": utc_now_z(), "request": request.as_dict(), "cut": request.cut,
                     "claims": plan.claims, "others": plan.others,
                     "accepted_problems": plan.new_problems,
                     "backups": {name: str(path) if path else None
                                 for name, path in backups.items()},
                     "reverse": plan.reverse.as_dict() if plan.reverse else None}
            log = read_json_if_present(self.moves_path) or {"moves": []}
            log["moves"].append(entry)
            write_json_file(log, self.moves_path)
        self.logger.info(f"Moved {request.unit.describe()} from {request.source} to "
                         f"{request.target}{' (cut)' if request.cut else ''}: claims "
                         f"{plan.claims}, other pages refreshed {plan.others}, backups {backups}")
        return {**plan.summary(), "backups": entry["backups"]}

    def _write(self, wiki: Wiki, plan: MovePlan) -> dict[str, Path | None]:
        """Back up and write the three files; on a failed write the ones written are put
        back."""
        assignments = copy.deepcopy(wiki.assignments)
        assignments["assignments"] = {**assignments.get("assignments", {}), **plan.records}
        original, edited = pages_payloads(wiki, plan)
        artifact, pages = self.mover.assignments, self.mover.pages
        writes = [("assignments", artifact.edited, assignments),
                  *([("pages_edited", pages.edited, edited)] if edited is not None else []),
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
        return backups

