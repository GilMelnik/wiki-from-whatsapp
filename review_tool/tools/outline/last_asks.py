"""What the last update asked of the written pages, as the Outline and Proofreading tabs show it
(their filter "Changed by the last update", task 109b).

The last update is ``update_run.last_update``'s (named by the date of the chat's newest message);
what it asked comes from the records steps 8, 9 and 10 keep of their runs
(``page_engine.runs.ask_record``): the fix asks of steps 8 and 9 together (with step 9's new
suggested moves), and step 10's language asks. A record that cannot be read never takes a tab
down: nothing is marked, and ``problem`` says why (the line under the filter shows it).
"""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path
from typing import Any

from page_engine.fixes.fixes_file import FIXES, LANGUAGE
from page_engine.runs.ask_record import AskRecord, LastAsks
from update_run.last_update import LatestUpdate, latest_update
from utils.paths import PAGE_ASKS_PATH, PLACEMENT_ASKS_PATH, PROOFREAD_ASKS_PATH, UPDATE_STATE_PATH

logger = logging.getLogger(__name__)
# Why the last update changed an item (its ``update``): a proposal, a suggested move of its asks
# (``new``), a page it asked (``asked``).
NEW, ASKED = "new", "asked"
RECORD_PATHS = (PAGE_ASKS_PATH, PLACEMENT_ASKS_PATH, PROOFREAD_ASKS_PATH)


class UpdateAsks:
    """The last update and what it asked, by kind of proposal (``FIXES``, ``LANGUAGE``)."""

    def __init__(self, update: LatestUpdate = LatestUpdate(),
                 asks: dict[str, LastAsks] | None = None) -> None:
        self.update = update
        self.asks = asks or {}

    @classmethod
    def load(cls, state: Path = UPDATE_STATE_PATH, records: tuple[Path, Path, Path] = RECORD_PATHS
             ) -> UpdateAsks:
        """Read the driver's state and the three records (steps 8, 9 and 10, in this order)."""

        update = latest_update(state)
        page_asks, placement_asks, proofread_asks = records
        try:
            fixes = AskRecord(page_asks).last(update.chat_until).union(
                AskRecord(placement_asks, suggestions=True).last(update.chat_until))
            language = AskRecord(proofread_asks).last(update.chat_until)
        except (OSError, ValueError) as exc:
            problem = f"The record of what the last update asked cannot be read ({exc})"
            logger.warning(f"Changed by the last update: {problem}")
            return cls(replace(update, problem=problem))
        return cls(update, {FIXES: fixes, LANGUAGE: language})

    def of(self, kind: str) -> LastAsks:
        """What the last update asked of ``kind`` (nothing when unknown)."""

        return self.asks.get(kind) or LastAsks([])

    def proposal(self, page_id: str, proposal: dict[str, Any], kind: str) -> list[str]:
        """``["new"]`` when the proposal (a fix or a language edit) is of the last update's asks."""

        return [NEW] if self.of(kind).holds_ask(page_id, proposal["ask"]) else []

    def page(self, page_id: str, kind: str) -> list[str]:
        """``["asked"]`` when the last update asked the page (for proposals of ``kind``)."""

        return [ASKED] if page_id in self.of(kind).pages else []
