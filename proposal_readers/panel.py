"""The panel of readers of a kind of proposal, from ``config.json`` (section ``readers``)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from utils.config import section

READERS_CONFIG = section("readers")
# The letter of each reader in its review files (reader 1: A). The owner's rule is about three
# readers ("all three sound", "exactly two sound"), so a panel has exactly these.
LETTERS = ("A", "B", "C")


class StageError(Exception):
    """A command of the readers' stage cannot go on; ``args[0]`` says why, by ids and counts
    (never page or claim text)."""


@dataclass(frozen=True)
class Reader:
    """One reader: its place in the panel and the model that reads."""

    number: int
    model: str
    effort: str

    @property
    def name(self) -> str:
        """The reader's name in a reviews file (``page_engine.fixes.reviews_file``)."""
        return f"reader-{self.number}"

    @property
    def letter(self) -> str:
        return LETTERS[self.number - 1]


def panel_of(entries: Sequence[Mapping[str, Any]]) -> list[Reader]:
    """The readers of a panel as ``config.json`` and a round's ``round.json`` list it."""
    if len(entries) != len(LETTERS):
        raise StageError(f"a panel has {len(LETTERS)} readers (the owner's rule counts three), "
                         f"not {len(entries)}")
    return [Reader(number, entry["model"], entry["effort"])
            for number, entry in enumerate(entries, start=1)]
