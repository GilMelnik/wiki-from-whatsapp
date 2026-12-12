"""Undo for the conversations tool: the edits of this session, newest last.

An entry keeps what the edit replaced (the threads as they were) and the ids of the threads it
made, plus the stamp of the edited file right after it was saved. An entry is offered only
while the file is still exactly what the tool left: a step-1 run or any other outside write
makes the history void, so an undo never overwrites work done outside the tool.

The history is ``review_tool.history.SessionHistory``, owned by the tool, not the store, so it
survives the store's reloads.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from review_tool.fs import FileStamp
from review_tool.history import SessionHistory


@dataclass(frozen=True)
class UndoEntry:
    label: str
    focus: str
    at: str
    before: tuple[dict[str, Any], ...]
    after_ids: tuple[str, ...]
    stamp_after: FileStamp | None


class EditHistory(SessionHistory[UndoEntry]):
    """The edits of this session that can still be taken back (at most ``depth``), told by
    the edited file's stamp; after an undo the file (rewritten by it) holds what the entry
    before it left, so that entry takes the new stamp."""

    def __init__(self, depth: int) -> None:
        super().__init__(depth, after=lambda entry: entry.stamp_after,
                         restamp=lambda entry, now: replace(entry, stamp_after=now))
