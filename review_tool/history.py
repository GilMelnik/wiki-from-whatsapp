"""One session's undo for a review tool: the changes made since the server started, newest last.

Each entry keeps what its tool needs to take the change back and what the stored files were
right after it (``after(entry)``: content, a fingerprint or a file stamp). The newest entry is
offered only while the files are still exactly that (``latest(now)``): a pipeline run or any
other outside write makes the whole history void, so an undo never overwrites work done
outside the tool. A tool whose undo leaves the files in a state the entry before cannot
recognise by itself (a file stamp changes on every write) gives ``restamp``: after an undo,
``pop(now)`` makes that entry's ``after`` the state now.

The history is owned by the tool, not its store, so it survives the store's reloads.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Generic, TypeVar

E = TypeVar("E")


class SessionHistory(Generic[E]):
    """The changes of this session that can still be taken back (at most ``depth``)."""

    def __init__(self, depth: int, after: Callable[[E], Any],
                 restamp: Callable[[E, Any], E] | None = None) -> None:
        self.depth = depth
        self._after = after
        self._restamp = restamp
        self._entries: list[E] = []

    def record(self, entry: E) -> None:
        self._entries = [*self._entries, entry][-self.depth:]

    def latest(self, now: Any) -> E | None:
        """The newest change, while the files are still ``now`` what it left; otherwise the
        history no longer applies and is forgotten."""
        if self._entries and self._after(self._entries[-1]) != now:
            self._entries = []
        return self._entries[-1] if self._entries else None

    def pop(self, now: Any = None) -> None:
        """Drop the newest entry after it was undone (with ``restamp``: the entry before it
        now left the files as ``now``)."""
        self._entries.pop()
        if self._restamp is not None and self._entries:
            self._entries[-1] = self._restamp(self._entries[-1], now)
