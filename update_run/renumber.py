"""One-time move of the data folder to the step numbers of 2026-12-16 (task 119).

    python -m update_run.renumber [--dry-run]

Proofreading became step 11 (it was step 10) and the site step 12 (it was step 11), so that
the refine step can be step 10. A step's id is its data folder's name, so the data written
before the change sits under the old names. The command:

- renames ``data/step_10_proofread`` to ``data/step_11_proofread`` and ``data/step_11_site`` to
  ``data/step_12_site``, and each folder's log files with it (``<folder>.log`` and its rotated
  ``.log.N``). A rename keeps every file's time, so no artifact turns stale by it;
- rewrites the update driver's state (``update_run.state``): the old ids among the keys of
  ``update.steps`` and in ``update.stopped.step`` / ``update.failed.step``, and the old ids and
  titles in the stop's message and the failure's error. An update stopped before proofreading
  goes on with step 9, then the steps after it under their new ids.

Nothing else: not ``data/shared`` (the backups, the caches), not ``data/updates`` (the reports
are the history of past runs), not the lease file (``utils.step_lease``: its content is read
only while an update holds it). The review site keeps no step id on disk.

It refuses (exit code 2, nothing changed) while an update holds the lease, while the review
server runs a job, or when an old folder and its new folder both exist. A second run finds
nothing to do. ``--dry-run`` logs what it would rename and rewrite and changes nothing.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from review_tool.steps import SERVED_STEPS
from update_run.server import ReviewServerCheck
from update_run.state import UpdateState
from utils.config import DATA_DIR
from utils.logging_setup import setup_step_logging
from utils.paths import STEP_11, STEP_12, UPDATE_LEASE_PATH, UPDATE_RUN, UPDATE_STATE_PATH
from utils.step_lease import LeaseHeld, StepLease

DONE, REFUSED = 0, 2
# The ids (and data folder names) the two steps had before task 119, with their titles then.
OLD_STEPS = {
    "step_10_proofread": (STEP_11, "Step 10 · Proofread the Hebrew"),
    "step_11_site": (STEP_12, "Step 11 · Build the site"),
}
# The parts of the update whose ``step`` names a step, with the text field that may name it too.
STEP_RECORDS = (("stopped", "message"), ("failed", "error"))


class Refused(RuntimeError):
    """The move cannot be made now; nothing was changed."""


@dataclass(frozen=True)
class Rename:
    old: Path
    new: Path


def renamed_text(text: str) -> str:
    """``text`` with every old step id and old step title replaced by the new one."""
    for old_id, (new_id, old_title) in OLD_STEPS.items():
        text = text.replace(old_id, new_id).replace(old_title, SERVED_STEPS.step(new_id).spec.title)
    return text


def renamed_update(update: dict[str, Any]) -> list[str]:
    """Rewrite the old step ids and titles in ``update`` (the state's current update) in place;
    one line per change. Refuses when a step is recorded under both its old and its new id."""
    steps = update.get("steps") or {}
    both = [old for old, (new, _) in OLD_STEPS.items() if old in steps and new in steps]
    if both:
        raise Refused(f"the update's state records {both} under the old and the new id; "
                      "decide by hand which record stays")
    changes = [f"update.steps: {key} -> {OLD_STEPS[key][0]}" for key in steps if key in OLD_STEPS]
    if changes:  # the same order, the old keys under their new names
        update["steps"] = {OLD_STEPS[key][0] if key in OLD_STEPS else key: record
                           for key, record in steps.items()}
    for part, text_field in STEP_RECORDS:
        record = update.get(part) or {}
        for field in ("step", text_field):
            value = record.get(field)
            new = renamed_text(value) if isinstance(value, str) else value
            if new != value:
                record[field] = new
                changes.append(f"update.{part}.{field}: " + (f"{value} -> {new}" if field == "step"
                                                             else "the old step ids and titles replaced"))
    return changes


class Renumbering:
    """The move of one data folder (``data_dir``) and its update state."""

    def __init__(
        self,
        data_dir: Path = DATA_DIR,
        *,
        state_path: Path = UPDATE_STATE_PATH,
        lease_path: Path = UPDATE_LEASE_PATH,
        server_check: Callable[[], str | None] | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.data_dir = data_dir
        self.state_path = state_path
        self.lease = StepLease(lease_path)
        self.server_check = server_check or ReviewServerCheck()
        self.logger = logger or logging.getLogger(__name__)

    def run(self, *, dry_run: bool) -> int:
        try:
            if dry_run:
                holder = self.lease.current()
                if holder is not None:
                    raise LeaseHeld(f"an update is running (step {holder.get('step')})")
                return self._move(dry_run=True)
            with self.lease.hold():
                return self._move(dry_run=False)
        except (Refused, LeaseHeld) as exc:
            self.logger.error(f"Refused: {exc}. Nothing was changed.")
            return REFUSED

    def folders(self) -> list[Rename]:
        """The data folders still under an old name (each with no folder under its new name)."""
        renames = []
        for old_id, (new_id, _) in OLD_STEPS.items():
            rename = Rename(self.data_dir / old_id, self.data_dir / new_id)
            if not rename.old.exists():
                continue
            if rename.new.exists():
                raise Refused(f"both {rename.old} and {rename.new} exist; merge them by hand")
            renames.append(rename)
        return renames

    def _move(self, *, dry_run: bool) -> int:
        refusal = self.server_check()
        if refusal is not None:
            raise Refused(f"not now: {refusal}")
        folders = self.folders()
        state = UpdateState.load(self.state_path)
        changes = renamed_update(state.update) if state.update is not None else []
        verb = "Would" if dry_run else "Will"
        for rename in folders:
            logs = sorted(path.name for path in rename.old.glob(f"{rename.old.name}.log*"))
            self.logger.info(f"{verb} rename {rename.old} -> {rename.new} (log files: {logs})")
        for change in changes:
            self.logger.info(f"{verb} rewrite {self.state_path.name}: {change}")
        if not folders and not changes:
            self.logger.info("Nothing to do: the data folder already has the new step numbers.")
            return DONE
        if dry_run:
            self.logger.info("Dry run: nothing was changed.")
            return DONE
        for rename in folders:
            rename.old.rename(rename.new)
            for log in sorted(rename.new.glob(f"{rename.old.name}.log*")):
                log.rename(log.with_name(rename.new.name + log.name[len(rename.old.name):]))
        if changes:
            state.save()
        self.logger.info(f"Done: {len(folders)} folders renamed, {len(changes)} changes to the "
                         "update's state.")
        return DONE


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m update_run.renumber",
        description="Move the data folder to the new step numbers (proofread 11, site 12).",
    )
    parser.add_argument("--dry-run", action="store_true", help="say what would change; change nothing")
    args = parser.parse_args(argv)
    logger = setup_step_logging(UPDATE_RUN)
    logger.info(f"Renumber the data folder {DATA_DIR}{' - dry run' if args.dry_run else ''}")
    return Renumbering(logger=logger).run(dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
