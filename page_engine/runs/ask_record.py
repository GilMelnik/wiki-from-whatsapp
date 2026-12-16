"""What steps 8, 9 and 11 asked in each update: the record the Outline and Proofreading tabs'
"Changed by the last update" read (task 109b).

Each step keeps its own file (``PAGE_ASKS_PATH``, ``PLACEMENT_ASKS_PATH``,
``PROOFREAD_ASKS_PATH``), the shared ``step_4_entities.changes.ChangeRecord``; nothing about it
is written into the fixes file, the suggestions file or the moves log. Shape (2-space JSON)::

    {"runs": [{"at": "<utc time of the run, information only>",
               "chat_until": "<YYYY-MM-DD: the date of the chat's latest message>",
               "asks": {page_id: [ask number]},            # the asks this run added
               "suggestions": [[page_id, heading, parent, blocks | null]]}]}   # step 9 only

``asks`` are the numbers of the asks a run added to the fixes file (``fixes_file``: an ask of a
page is numbered from 1 and never removed, so a number names it for good): step 8's and step
9's fix asks (``kind`` ``FIXES``), step 11's language asks (``LANGUAGE``). ``suggestions`` are
the keys (``suggestions_file.item_key``) of the suggested moves step 9's run added to the
suggestions file. A run that added nothing is not recorded. The runs of the last update (every
run whose ``chat_until`` is the last update's, ``update_run.last_update``) together say what
that update asked: ``LastAsks``.

``asks_added`` and ``suggestions_added`` are pure: they compare the files before and after a run.
A step runs its work inside ``recorded_asks``, which reads the files when it starts and, when
the work ends without an error, appends what it added (after the step's own files are written;
a run that fails records nothing). ``--estimate`` does not enter it.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from page_engine.fixes.fixes_file import FIXES, LANGUAGE, read_fixes
from step_4_entities.changes import ChangeRecord
from utils.config import section
from utils.json_io import read_json_if_present

CHANGES_CONFIG = section("pages")["update_changes"]
ASKS = "asks"
SUGGESTIONS = "suggestions"


def _asks(payload: Mapping[str, Any], page_id: str, kind: str) -> list[int]:
    page = (payload.get("pages") or {}).get(page_id) or {}
    asks = page.get("asks") if kind == FIXES else (page.get(LANGUAGE) or {}).get("asks")
    return [ask["ask"] for ask in asks or []]


def asks_added(before: Mapping[str, Any], after: Mapping[str, Any], kind: str = FIXES
               ) -> dict[str, list[int]]:
    """``{page_id: [ask number]}``: the asks of ``kind`` the fixes file ``after`` holds and the
    fixes file ``before`` did not (pages and numbers sorted)."""

    added = {}
    for page_id in sorted((after.get("pages") or {})):
        known = set(_asks(before, page_id, kind))
        new = [number for number in _asks(after, page_id, kind) if number not in known]
        if new:
            added[page_id] = sorted(new)
    return added


def suggestion_key(item: Mapping[str, Any]) -> list[Any]:
    """A suggested move's key as the record stores it: ``[page_id, heading, parent, blocks]``
    (``suggestions_file.item_key``, in JSON)."""

    blocks = item.get("blocks")
    return [item["page_id"], item["heading"], item.get("parent"),
            None if blocks is None else list(blocks)]


def _keys(payload: Mapping[str, Any]) -> list[list[Any]]:
    return [suggestion_key(item)
            for group in payload.get("groups") or [] for item in group.get("items") or []]


def suggestions_added(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[list[Any]]:
    """The keys (``[page_id, heading, parent, blocks]``) of the suggested moves the suggestions
    file ``after`` holds and ``before`` did not, in ``after``'s order."""

    known = {repr(key) for key in _keys(before)}
    return [key for key in _keys(after) if repr(key) not in known]


class AskRecord(ChangeRecord):
    """One step's record of asks (see the module docstring); ``suggestions``: it records step
    9's suggestions too."""

    def __init__(self, path: Path, *, suggestions: bool = False) -> None:
        super().__init__(path, CHANGES_CONFIG["keep_updates"],
                         (ASKS, SUGGESTIONS) if suggestions else (ASKS,))

    def last(self, chat_until: str | None) -> LastAsks:
        """What the runs of the update ``chat_until`` asked (nothing for ``None``)."""

        return LastAsks(self.runs_of(chat_until) if chat_until else [])


@contextmanager
def recorded_asks(record: AskRecord, chat_until: str, fixes_path: Path, kind: str = FIXES,
                  suggestions_path: Path | None = None) -> Iterator[None]:
    """Run the block, then append to ``record`` the asks of ``kind`` it added to the fixes file
    (and the suggested moves it added to ``suggestions_path``) as a run of ``chat_until``."""

    fixes = read_fixes(fixes_path)
    suggestions = (read_json_if_present(suggestions_path) or {}) if suggestions_path else {}
    yield
    changes: dict[str, Any] = {ASKS: asks_added(fixes, read_fixes(fixes_path), kind)}
    if suggestions_path is not None:
        changes[SUGGESTIONS] = suggestions_added(suggestions,
                                                 read_json_if_present(suggestions_path) or {})
    record.append(changes, chat_until)


class LastAsks:
    """The asks (and suggestions) of the runs of one update, together."""

    def __init__(self, runs: Iterable[Mapping[str, Any]]) -> None:
        self.asks: set[tuple[str, int]] = set()
        self.suggestions: set[str] = set()
        for run in runs:
            for page_id, numbers in (run.get(ASKS) or {}).items():
                self.asks.update((page_id, number) for number in numbers)
            self.suggestions.update(repr(key) for key in run.get(SUGGESTIONS) or [])

    @property
    def pages(self) -> set[str]:
        """The pages asked."""

        return {page_id for page_id, _ in self.asks}

    def holds_ask(self, page_id: str, ask: int) -> bool:
        return (page_id, ask) in self.asks

    def holds_suggestion(self, item: Mapping[str, Any]) -> bool:
        """Whether the suggested move ``item`` (as stored) is one of these runs'."""

        return repr(suggestion_key(item)) in self.suggestions

    def union(self, other: LastAsks) -> LastAsks:
        """These asks and ``other``'s together (step 8's and step 9's)."""

        both = LastAsks([])
        both.asks = self.asks | other.asks
        both.suggestions = self.suggestions | other.suggestions
        return both
