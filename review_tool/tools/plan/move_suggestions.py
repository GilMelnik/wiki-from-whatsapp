"""Suggested moves: claims with a page suggested for each, written by hand into
``move_suggestions.json`` next to the assignments, that the owner reads in the Plan tool
("Suggested moves") and accepts or dismisses one claim at a time. Optional: without the file
there is nothing to show.

The file (2-space JSON)::

    {"groups": [
      {"id": "ms-01", "title": "short, English", "why": "a few sentences, English",
       "moves": [
         {"claim": "g-1a2b3c4d", "page_id": "some-page-id", "note": "optional, English"},
         {"claim": "g-5e6f7a8b", "page_id": null, "note": "why it should stay on no page"}
       ]}
    ]}

``claim`` is a claim's short id, listed once in the whole file; ``page_id`` a page of the plan,
or ``null`` for "leave it on no page" (shown with its note; nothing to accept; the view can
hide these). Whoever writes
the file writes everything except a move's ``"status": "dismissed"``, which only the tool
writes (and removes again on "restore"). A key the model does not know is refused, so a typo
never goes unnoticed.

What a move is now is worked out on every read, against the plan and the assignments of the
store (nothing else is stored): ``dismissed`` (the tool wrote it), ``unusable`` (the claim is
no longer among the claims or has no assignment yet, or the page is not in the plan, merges
followed), ``moved`` (the claim's record is pinned by hand with the suggested page as its
primary page; for "leave it on no page": pinned by hand off every page), ``placed`` (the record
is pinned by hand another way: the owner decided where the claim goes, whenever they did, so
there is nothing left to decide), else ``waiting``. Accepting a move is the tool's ordinary
claim move (``POST /assignments/edit`` with ``set_primary``), so its undo is the tool's undo;
an undo or an "unpin" of a hand placement makes the move wait again.

Endpoints, under ``/api/plan``:

- ``GET  /move-suggestions``  ``{file, exists, problem, waiting, groups: [{id, title, why,
  counts: {waiting, moved, placed, dismissed, unusable}, moves: [{claim, page_id, page, note, status,
  reason, row}]}]}``: ``page_id`` as written, ``page`` (``{id, title_he}``) the page it names in
  the plan now, ``reason`` why an unusable move cannot be used, ``row`` the claim as the claim
  lists show it (``AssignmentView.row``); ``problem``: why the file (or the assignments) cannot
  be read, with no groups
- ``POST /move-suggestions/{group_id}/{claim}/dismiss`` | ``restore``  → the listing again

Checking the file without the server (logs to the step 7 log)::

    python -m review_tool.tools.plan.move_suggestions [FILE]

Per group, how many moves wait, are moved, are of a claim placed by hand another way, are
dismissed or cannot be used, with the reason for
each that cannot (short ids and page ids only). Exit status 1 when the file cannot be read or a
move that is not dismissed cannot be used.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from review_tool.tools.plan.assignments import MANUAL, AssignmentsConflict
from review_tool.tools.plan.history import PlanHistory
from review_tool.tools.plan.store import ItemNotFound, PlanConflict, PlanStore
from review_tool.tools.plan.views import redirect_map
from step_5_same_complaint.claim_records import ClaimSources
from utils.json_io import read_json_file, read_json_if_present, write_json_file
from utils.logging_setup import setup_step_logging
from utils.paths import (
    ASSIGNMENTS,
    PLAN,
    PLAN_CHANGE_SETS_PATH,
    PLAN_COVERAGE_PATH,
    PLAN_MOVE_SUGGESTIONS_PATH,
    STEP_7,
)
from utils.reconcile import backup_file

logger = logging.getLogger(__name__)

WAITING, MOVED, PLACED, DISMISSED, UNUSABLE = "waiting", "moved", "placed", "dismissed", "unusable"
STATES = (WAITING, MOVED, PLACED, DISMISSED, UNUSABLE)
# Why a move that is already decided cannot be dismissed, by what it is now.
DECIDED = {DISMISSED: "was already dismissed", MOVED: "was already moved",
           PLACED: "is of a claim you already placed by hand"}
LEAD = "The suggested moves cannot be read:"


class Move(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim: str = Field(min_length=1)
    page_id: str | None
    note: str | None = None
    status: Literal["dismissed"] | None = None


class Group(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1)
    title: str
    why: str
    moves: list[Move] = Field(min_length=1)


def _repeated(values: Sequence[str]) -> list[str]:
    return [value for value in dict.fromkeys(values) if values.count(value) > 1]


class Suggestions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    groups: list[Group]

    @model_validator(mode="after")
    def _once(self) -> Suggestions:
        problems = [f"the group id {group_id} is used more than once"
                    for group_id in _repeated([group.id for group in self.groups])]
        problems += [f"the claim {claim} is listed more than once"
                     for claim in _repeated([move.claim for group in self.groups for move in group.moves])]
        if problems:
            raise ValueError("; ".join(problems))
        return self


class MoveSuggestionsError(ValueError):
    """The file cannot be read as suggested moves; ``args[0]`` says why, in English."""


def _place(loc: Sequence[Any]) -> str:
    """Where in the file an error is, in words ("group 1, move 2")."""

    words = []
    for previous, part in zip((None, *loc), loc):
        if isinstance(part, int):
            words.append(f"{'group' if previous == 'groups' else 'move'} {part + 1}")
        elif part not in ("groups", "moves"):
            words.append(f"the key {part!r}")
    return ", ".join(words) or "the file"


def _error_text(error: dict[str, Any]) -> str:
    loc = error["loc"]
    if error["type"] == "extra_forbidden":
        return f"{_place(loc[:-1])}: the key {loc[-1]!r} is not one the file may have"
    if error["type"] == "missing":
        return f"{_place(loc[:-1])}: the key {loc[-1]!r} is missing"
    if error["type"] == "value_error":
        return str(error["ctx"]["error"])
    return f"{_place(loc)}: {error['msg']}"


class MoveSuggestionsFile:
    """The file on disk; read fresh on every call (it is small and written by hand)."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def groups(self) -> list[Group]:
        """Every group in file order (``[]`` without a file; ``MoveSuggestionsError`` when the
        file does not read as suggested moves)."""

        try:
            data = read_json_if_present(self.path)
        except ValueError as exc:
            raise MoveSuggestionsError(f"{LEAD} {exc}") from exc
        if data is None:
            return []
        try:
            return Suggestions.model_validate(data).groups
        except ValidationError as exc:
            details = "; ".join(_error_text(error) for error in exc.errors())
            raise MoveSuggestionsError(f"{LEAD} {details}.") from exc

    def set_dismissed(self, group_id: str, claim: str, dismissed: bool) -> None:
        """Write (or remove) one move's ``status``, after backing the file up; nothing else
        changes. The caller has read the file as suggested moves and holds the lock."""

        data = read_json_file(self.path)
        group = next(raw for raw in data["groups"] if raw["id"] == group_id)
        move = next(raw for raw in group["moves"] if raw["claim"] == claim)
        if dismissed:
            move["status"] = DISMISSED
        else:
            move.pop("status", None)
        backup_file(self.path)
        write_json_file(data, self.path)
        logger.info(f"Suggested move {group_id} {claim}: {'dismissed' if dismissed else 'restored'}; "
                    f"saved {self.path}")


class MoveSuggestionDesk:
    """The suggested moves read against one store (built per request; the store is fresh, and
    locked for the writes)."""

    def __init__(self, store: PlanStore, file: MoveSuggestionsFile) -> None:
        self.store = store
        self.file = file
        self._redirects = redirect_map(store.plan)

    def _groups(self) -> list[Group]:
        try:
            return self.file.groups()
        except MoveSuggestionsError as exc:
            raise PlanConflict(exc.args[0]) from exc

    def _reason(self, move: Move, page_id: str | None) -> str | None:
        """Why the move cannot be used (``None``: it can)."""

        view = self.store.view
        if move.claim in view.new_claims:
            return ("The claim has no assignment yet (it is newer than the last assignment run); "
                    "run the assignment step first.")
        if move.claim not in view.records:
            return "The claim is no longer among the claims (deleted or re-extracted)."
        if move.page_id is not None and page_id not in self.store.plan["pages"]:
            return f"The page {move.page_id} is no longer in the plan."
        return None

    def _move(self, move: Move) -> dict[str, Any]:
        """One move as the view shows it, with what it is now."""

        view = self.store.view
        page_id = self._redirects.get(move.page_id, move.page_id) if move.page_id else None
        page = self.store.plan["pages"].get(page_id) if page_id else None
        reason = self._reason(move, page_id)
        record = view.records.get(move.claim)
        if move.status == DISMISSED:
            status = DISMISSED
        elif reason:
            status = UNUSABLE
        elif record.get(MANUAL):
            status = MOVED if record["pages"][:1] == ([page_id] if page_id else []) else PLACED
        else:
            status = WAITING
        return {"claim": move.claim, "page_id": move.page_id,
                "page": {"id": page_id, "title_he": page["title_he"]} if page else None,
                "note": move.note, "status": status, "reason": reason, "row": view.row(move.claim)}

    def _group(self, group: Group) -> dict[str, Any]:
        moves = [self._move(move) for move in group.moves]
        counts = {state: sum(1 for move in moves if move["status"] == state) for state in STATES}
        return {"id": group.id, "title": group.title, "why": group.why, "counts": counts,
                "moves": moves}

    def listing(self) -> dict[str, Any]:
        answer = {"file": str(self.file.path), "exists": self.file.path.is_file(), "problem": None,
                  "waiting": 0, "groups": []}
        try:
            groups = self.file.groups()
            if groups:
                self.store.view  # noqa: B018 - requires a usable assignments file
        except (MoveSuggestionsError, AssignmentsConflict) as exc:
            return {**answer, "problem": exc.args[0]}
        shown = [self._group(group) for group in groups]
        return {**answer, "waiting": sum(group["counts"][WAITING] for group in shown),
                "groups": shown}

    def decide(self, group_id: str, claim: str, dismiss: bool) -> dict[str, Any]:
        """Dismiss a move (one that waits or cannot be used), or restore a dismissed one;
        answers the listing again."""

        group = next((group for group in self._groups() if group.id == group_id), None)
        if group is None:
            raise ItemNotFound(f"There is no group of suggested moves with the id {group_id}.")
        move = next((move for move in group.moves if move.claim == claim), None)
        if move is None:
            raise ItemNotFound(f"The group {group_id} suggests no move for the claim {claim}.")
        status = self._move(move)["status"]
        if dismiss and status in DECIDED:
            raise PlanConflict(f"The suggested move of the claim {claim} {DECIDED[status]}, so "
                               "there is nothing to dismiss.")
        if not dismiss and status != DISMISSED:
            raise PlanConflict(f"The suggested move of the claim {claim} is not dismissed, so there "
                               "is nothing to restore.")
        self.file.set_dismissed(group_id, claim, dismiss)
        return self.listing()


# --------------------------------------------------------------------- validation command


def _report(group: dict[str, Any]) -> int:
    """Log one group's numbers and its unusable moves; answers how many of those are not
    dismissed."""

    counts = group["counts"]
    logger.info(f"{group['id']} {group['title']!r}: {counts[WAITING]} waiting, {counts[MOVED]} "
                f"moved, {counts[PLACED]} placed by hand another way, {counts[DISMISSED]} dismissed, "
                f"{counts[UNUSABLE]} cannot be used")
    for move in group["moves"]:
        if move["status"] == UNUSABLE:
            logger.warning(f"{group['id']} {move['claim']}: {move['reason']}")
    return counts[UNUSABLE]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check the suggested moves against the plan, the assignments and the claims.")
    parser.add_argument("file", nargs="?", type=Path, default=PLAN_MOVE_SUGGESTIONS_PATH,
                        help="the suggestions file (default: the one next to the assignments)")
    args = parser.parse_args(argv)
    setup_step_logging(STEP_7)
    if not args.file.is_file():
        logger.error(f"No suggested moves: {args.file} does not exist.")
        return 1
    try:
        store = PlanStore(PLAN.original, PLAN.edited, ClaimSources(), ASSIGNMENTS.original,
                          ASSIGNMENTS.edited, PLAN_COVERAGE_PATH, PlanHistory(), PLAN_CHANGE_SETS_PATH)
    except (OSError, ValueError) as exc:
        logger.error(f"The plan cannot be read: {exc}")
        return 1
    listing = MoveSuggestionDesk(store, MoveSuggestionsFile(args.file)).listing()
    if listing["problem"]:
        logger.error(listing["problem"])
        return 1
    logger.info(f"Checking {len(listing['groups'])} groups of suggested moves in {args.file}: "
                f"{listing['waiting']} moves waiting")
    unusable = sum(_report(group) for group in listing["groups"])
    if unusable:
        logger.error(f"{unusable} suggested moves cannot be used; fix or dismiss them.")
        return 1
    logger.info("Every suggested move can be used.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
