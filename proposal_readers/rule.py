"""The owner's rule on the readers' verdicts, and a round's readings under it.

Three readers judge every item. All three ``sound``: ``KEEP``, it passes. Exactly two: ``MINE``,
the orchestrator reads it and it passes only when he also calls it sound. Fewer: ``WAIT``, it
does not pass. What becomes of an item that does not pass is the kind's
(``proposal_readers.kind.Kind.decision``), not the rule's.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from page_engine.fixes.reviews_file import SOUND, VERDICTS
from proposal_readers.panel import LETTERS, StageError
from proposal_readers.round import Round

KEEP, MINE, WAIT = "keep", "mine", "wait"
# Where the orchestrator's files of the items of a status are: (folder, the files' letter).
OWN_FILES = {MINE: ("mine", "M"), WAIT: ("wait", "W")}


def outcome_of(reviews: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """One item's three reviews (by reader) as its outcome under the rule. A review holds a
    ``suggestion`` only when the kind's readers write one."""
    sound = sum(1 for review in reviews.values() if review["verdict"] == SOUND)
    status = KEEP if sound == len(LETTERS) else MINE if sound == len(LETTERS) - 1 else WAIT
    return {"verdicts": {name: review["verdict"] for name, review in reviews.items()},
            "notes": {name: review["note"].strip() for name, review in reviews.items()
                      if review["note"].strip()},
            "suggestions": {name: review["suggestion"] for name, review in reviews.items()
                            if review.get("suggestion") and review["verdict"] != SOUND},
            "status": status}


def own_answers(stage: Round) -> dict[str, dict[str, Any]]:
    """The orchestrator's answers of a round (``mine/M<nn>.json``, ``wait/W<nn>.json``: ``{item
    id: verdict}`` or ``{item id: {"verdict", "note", "pick"}}``) as ``{item id: {verdict, note,
    pick}}`` (``pick`` ``None``: he named none)."""
    found: dict[str, dict[str, Any]] = {}
    for name, letter in OWN_FILES.values():
        for path in sorted((stage.folder / name).glob(f"{letter}*.json")):
            for item_id, value in stage.read(path).items():
                given = {"verdict": value} if isinstance(value, str) else value
                if given.get("verdict") not in VERDICTS or item_id not in stage.items:
                    raise StageError(f"{path.name}: {item_id}: an answer names an item of the "
                                     f"round and a verdict of {', '.join(VERDICTS)}")
                found[item_id] = {"verdict": given["verdict"], "note": given.get("note", ""),
                                  "pick": given.get("pick")}
    return found


@dataclass(frozen=True)
class Readings:
    """A round as read: its ``items``, each one's ``outcome`` (``collect``) and the
    orchestrator's ``own`` answers."""

    items: dict[str, dict[str, Any]]
    outcome: dict[str, dict[str, Any]]
    own: dict[str, dict[str, Any]]

    @classmethod
    def of(cls, stage: Round) -> Readings:
        return cls(stage.items, stage.read(stage.outcome_path), own_answers(stage))

    @property
    def kept(self) -> set[str]:
        """The items the rule passes."""
        return {item_id for item_id, entry in self.outcome.items()
                if entry["status"] == KEEP
                or entry["status"] == MINE and self.own.get(item_id, {}).get("verdict") == SOUND}

    def require_complete(self) -> None:
        """``StageError`` when an item has no outcome or a two-sound item no verdict of the
        orchestrator."""
        without = [item_id for item_id in self.items if item_id not in self.outcome]
        if without:
            raise StageError(f"{len(without)} items have no outcome (read and collect them "
                             f"first): {without[:6]}")
        unread = [item_id for item_id, entry in self.outcome.items()
                  if entry["status"] == MINE and item_id not in self.own]
        if unread:
            raise StageError(f"{len(unread)} two-sound items have no verdict of the "
                             f"orchestrator: {unread[:6]}")
