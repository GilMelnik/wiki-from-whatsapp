"""``review_tool.history.SessionHistory``: one session's undo, offered while the files are what
the newest change left; the Plan tool's and the Conversations tool's histories on it."""

from __future__ import annotations

from dataclasses import dataclass, replace

from review_tool.history import SessionHistory
from review_tool.tools.plan.history import PlanHistory
from review_tool.tools.plan.history import UndoEntry as PlanEntry
from review_tool.tools.threads.history import EditHistory
from review_tool.tools.threads.history import UndoEntry as ThreadsEntry


@dataclass(frozen=True)
class Entry:
    label: str
    after: int


def test_the_newest_entry_is_offered_while_the_files_are_what_it_left() -> None:
    history: SessionHistory[Entry] = SessionHistory(2, after=lambda entry: entry.after)
    for label, after in (("a", 1), ("b", 2), ("c", 3)):
        history.record(Entry(label, after))
    assert history.latest(3) == Entry("c", 3)
    history.pop()
    assert history.latest(2) == Entry("b", 2)  # "a" fell off: depth 2
    history.pop()
    assert history.latest(1) is None
    history.record(Entry("d", 4))
    assert history.latest(5) is None and history.latest(4) is None  # void, and forgotten


def test_restamp_gives_the_entry_before_the_state_the_undo_left() -> None:
    history = SessionHistory(5, after=lambda entry: entry.after,
                             restamp=lambda entry, now: replace(entry, after=now))
    history.record(Entry("a", 1))
    history.record(Entry("b", 2))
    history.pop(7)
    assert history.latest(7) == Entry("a", 7)


def test_the_two_tools_keep_their_own_rule() -> None:
    plan = PlanHistory(3)
    plan.record(PlanEntry("rename", None, "t", {"pages": {}}, "fp1"))
    assert plan.latest(({"pages": {}}, "fp1")) is not None
    assert plan.latest(({"pages": {}}, "fp2")) is None
    threads = EditHistory(3)
    threads.record(ThreadsEntry("split", "t1", "t", (), ("t2",), None))
    threads.record(ThreadsEntry("merge", "t2", "t", (), ("t3",), None))
    threads.pop(None)
    assert threads.latest(None) is not None
