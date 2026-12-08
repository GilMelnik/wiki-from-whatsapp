"""Suggested section moves: sections, or paragraphs of sections, the placement check found to
fit another page better, written by hand into ``section_suggestions.json`` beside the pages
(``SECTION_SUGGESTIONS_PATH``), shown as marks in the Outline tool. Optional: without the file
there is nothing to show.

The file (2-space JSON)::

    {"groups": [
      {"id": "ss-01", "title": "short, English", "why": "a few sentences, English",
       "items": [
         {"page_id": "some-page", "heading": "<the section's heading, exact text>",
          "parent": null, "target_page_id": "other-page",
          "place": {"at": "after", "heading": "<a ## of the target>", "parent": null},
          "note": "optional, English"},
         {"page_id": "some-page", "heading": "<the section's heading, exact text>",
          "parent": null, "blocks": ["p-0123456789abcdef", "p-fedcba9876543210"],
          "new_heading": "<the recommended heading, Hebrew>",
          "target_page_id": "other-page", "place": {"at": "last"},
          "note": "optional, English"}
       ]}
    ]}

An item names one unit of a page: ``heading`` is its heading as written and ``parent`` the
``##`` it is under when it is a ``###`` (``null`` or left out for a ``##``). Without
``blocks`` it suggests moving the whole unit. With ``blocks`` it suggests moving one PARAGRAPH
of the unit's own text (the text under its heading before its first sub-heading): the ids of
one block, or of a run of neighbouring blocks in order (a sentence that introduces a list, then
the list), as ``step_8_write_pages.paragraphs`` names them: ``p-`` and the first 16 hex digits
of the sha1 of the block's UTF-8 text as written (``paragraphs.block_id``; the Outline tool's
``GET /api/outline/unit`` lists each block of a section with its id). Such an item also carries
``new_heading``, the heading the paragraph gets on the target (one line of plain text: no
``#``, reference mark, wiki link or line break); the owner sees it prefilled and may reword it.
``new_heading`` without ``blocks`` is refused (a unit keeps its heading). A unit has either one
whole-unit item or paragraph items, and a block is in at most one item.

``place`` is optional (``step_8_write_pages.sections.Place``: ``at`` first | last | after |
start_of | end_of, with ``heading`` / ``parent`` for the three last; a paragraph arrives as a
section without sub-sections, so every place is open to it). Whoever writes the file writes
everything except ``status`` / ``moved_to``, which only the tool writes: ``"dismissed"`` when
the owner dismisses the item (removed again on "restore"), ``"moved"`` with ``moved_to`` (the
page it went to) when a stored move took that unit, or exactly that paragraph, off its page,
whichever page and heading the owner chose (removed again when that move is undone). Every
change is read, made and written under the file's lock. A key the tool does not know is
refused.

What an item is now, worked out on every read against the outline: ``dismissed`` and
``moved`` as stored; ``unusable`` (the page or the target is not in the plan, the page has no
such unit now, or, for a paragraph, the unit's own text does not hold those blocks next to each
other exactly once, or they are all of its text), else ``waiting``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from step_8_write_pages.paragraphs import checked_heading, find_run
from step_8_write_pages.sections import PLACES, SectionError, UnitRef, find_unit
from utils.file_lock import file_lock
from utils.json_io import read_json_file, read_json_if_present, write_json_file
from utils.reconcile import backup_file

logger = logging.getLogger(__name__)

WAITING, MOVED, DISMISSED, UNUSABLE = "waiting", "moved", "dismissed", "unusable"
STATES = (WAITING, MOVED, DISMISSED, UNUSABLE)
LEAD = "The suggested section moves cannot be read:"
# An item by page id, unit heading, unit parent and its paragraph's block ids (None: the unit).
Key = tuple[str, str, str | None, tuple[str, ...] | None]


def item_key(item: dict[str, Any]) -> Key:
    """The key of an item as stored in the file."""
    blocks = item.get("blocks")
    return (item["page_id"], item["heading"], item.get("parent"),
            None if blocks is None else tuple(blocks))


class PlaceModel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    at: Literal[PLACES]
    heading: str | None = None
    parent: str | None = None


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page_id: str = Field(min_length=1)
    heading: str = Field(min_length=1)
    parent: str | None = None
    blocks: list[str] | None = Field(default=None, min_length=1)
    new_heading: str | None = None
    target_page_id: str = Field(min_length=1)
    place: PlaceModel | None = None
    note: str | None = None
    status: Literal["dismissed", "moved"] | None = None
    moved_to: str | None = None

    @field_validator("new_heading")
    @classmethod
    def _heading(cls, value: str | None) -> str | None:
        return None if value is None else checked_heading(value)

    @model_validator(mode="after")
    def _paragraph(self) -> Item:
        if (self.blocks is None) != (self.new_heading is None):
            raise ValueError(f"the item for «{self.heading}» of {self.page_id} has "
                             + ("blocks without a new_heading" if self.new_heading is None
                                else "a new_heading without blocks"))
        return self

    @property
    def key(self) -> Key:
        return item_key(self.model_dump())


class Group(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1)
    title: str
    why: str
    items: list[Item] = Field(min_length=1)


def _repeated(values: Sequence[Any]) -> list[Any]:
    return [value for value in dict.fromkeys(values) if values.count(value) > 1]


class Suggestions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    groups: list[Group]

    @model_validator(mode="after")
    def _once(self) -> Suggestions:
        found = [f"the group id {group_id} is used more than once"
                 for group_id in _repeated([group.id for group in self.groups])]
        items = [item for group in self.groups for item in group.items]
        found += [f"the section «{heading}» of {page_id} is listed more than once"
                  for page_id, heading, _, _ in _repeated([item.key for item in items])]
        whole = {item.key[:3] for item in items if item.blocks is None}
        parted = {item.key[:3] for item in items if item.blocks is not None}
        found += [f"the section «{heading}» of {page_id} has a whole-section item and paragraph "
                  "items: keep one kind"
                  for page_id, heading, parent in dict.fromkeys(item.key[:3] for item in items)
                  if (page_id, heading, parent) in whole & parted]
        found += [f"the paragraph block {block} of «{heading}» on {page_id} is in more than one item"
                  for page_id, heading, _, block in _repeated(
                      [(*item.key[:3], block) for item in items for block in item.blocks or ()])]
        if found:
            raise ValueError("; ".join(found))
        return self


class SuggestionsError(ValueError):
    """The file cannot be read as suggested section moves; ``args[0]`` says why."""


def _error_text(error: dict[str, Any]) -> str:
    where = ", ".join(str(part) for part in error["loc"]) or "the file"
    if error["type"] == "value_error":
        return str(error["ctx"]["error"])
    return f"{where}: {error['msg']}"


class SuggestionsFile:
    """The file on disk; read fresh on every call (it is small and written by hand)."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def groups(self) -> list[Group]:
        try:
            data = read_json_if_present(self.path)
        except ValueError as exc:
            raise SuggestionsError(f"{LEAD} {exc}") from exc
        if data is None:
            return []
        try:
            return Suggestions.model_validate(data).groups
        except ValidationError as exc:
            details = "; ".join(_error_text(error) for error in exc.errors())
            raise SuggestionsError(f"{LEAD} {details}.") from exc

    def find(self, key: Key) -> Item | None:
        return next((item for group in self.groups() for item in group.items if item.key == key),
                    None)

    def _change(self, key: Key, change: Callable[[dict[str, Any]], bool]) -> bool:
        """Apply ``change`` to the item named ``key`` under the file's lock, and write the file
        (after a backup) when it says it changed something; returns whether it did."""
        with file_lock(self.path):
            data = read_json_file(self.path)
            changed = [change(item) for group in data["groups"] for item in group["items"]
                       if item_key(item) == key]
            if not any(changed):
                return False
            backup_file(self.path)
            write_json_file(data, self.path)
        return True

    def set_status(self, key: Key, status: str | None, moved_to: str | None = None) -> None:
        """Write (or remove, ``status`` ``None``) one item's ``status`` and ``moved_to``. The
        caller has checked that the item exists."""

        def change(item: dict[str, Any]) -> bool:
            item.pop("status", None)
            item.pop("moved_to", None)
            item.update({name: value for name, value in (("status", status), ("moved_to", moved_to))
                         if value is not None})
            return True

        self._change(key, change)
        logger.info(f"Suggested move of {_described(key)}: {status or 'restored'}; "
                    f"saved {self.path}")

    def unmark_moved(self, key: Key, moved_to: str) -> bool:
        """Set the item back to waiting when a move to ``moved_to`` had marked it moved (the
        move was undone); returns whether it did."""

        def change(item: dict[str, Any]) -> bool:
            if item.get("status") != MOVED or item.get("moved_to") != moved_to:
                return False
            item.pop("status")
            item.pop("moved_to")
            return True

        done = self.find(key) is not None and self._change(key, change)
        if done:
            logger.info(f"Suggested move of {_described(key)}: waiting again (its move was "
                        "undone)")
        return done


def _described(key: Key) -> str:
    page_id, heading, _, blocks = key
    return (f"«{heading}» on {page_id}" if blocks is None
            else f"a paragraph ({len(blocks)} block(s)) of «{heading}» on {page_id}")


def item_state(item: Item, plan: dict[str, Any], bodies: dict[str, str | None]) -> tuple[str, str | None]:
    """``(state, reason)`` of an item now (see the module docstring)."""
    if item.status is not None:
        return item.status, None
    for page_id in (item.page_id, item.target_page_id):
        if page_id not in plan["pages"]:
            return UNUSABLE, f"The page {page_id} is not in the plan (any more)."
    body = bodies.get(item.page_id)
    if body is None:
        return UNUSABLE, f"The page {item.page_id} has no text yet."
    try:
        unit = find_unit(body, UnitRef(item.heading, item.parent))
        if item.blocks is not None:
            find_run(body, unit, tuple(item.blocks))
    except SectionError as exc:
        return UNUSABLE, f"Not on the page now: {exc.args[0]}."
    return WAITING, None
