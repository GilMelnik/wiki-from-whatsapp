"""Suggested section moves: sections the placement check found to fit another page better,
written by hand into ``section_suggestions.json`` beside the pages (``SECTION_SUGGESTIONS_PATH``),
shown as marks in the Outline tool. Optional: without the file there is nothing to show.

The file (2-space JSON)::

    {"groups": [
      {"id": "ss-01", "title": "short, English", "why": "a few sentences, English",
       "items": [
         {"page_id": "some-page", "heading": "<the section's heading, exact text>",
          "parent": null, "target_page_id": "other-page",
          "place": {"at": "after", "heading": "<a ## of the target>", "parent": null},
          "note": "optional, English"}
       ]}
    ]}

An item names one unit of a page: ``heading`` is its heading as written and ``parent`` the
``##`` it is under when it is a ``###`` (``null`` or left out for a ``##``); a unit is listed
once in the whole file. ``place`` is optional (``step_8_write_pages.sections.Place``: ``at``
first | last | after | start_of | end_of, with ``heading`` / ``parent`` for the three last).
Whoever writes the file writes everything except ``status`` / ``moved_to``, which only the
tool writes: ``"dismissed"`` when the owner dismisses the item (removed again on "restore"),
``"moved"`` with ``moved_to`` (the page it went to) when a stored move took that unit off its
page, whichever page the owner chose (removed again when that move is undone). Every change
is read, made and written under the file's lock. A key the tool does not know is refused.

What an item is now, worked out on every read against the outline: ``dismissed`` and
``moved`` as stored; ``unusable`` (the page or the target is not in the plan, or the page has
no such unit now), else ``waiting``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from step_8_write_pages.sections import PLACES, SectionError, UnitRef, find_unit
from utils.file_lock import file_lock
from utils.json_io import read_json_file, read_json_if_present, write_json_file
from utils.reconcile import backup_file

logger = logging.getLogger(__name__)

WAITING, MOVED, DISMISSED, UNUSABLE = "waiting", "moved", "dismissed", "unusable"
STATES = (WAITING, MOVED, DISMISSED, UNUSABLE)
LEAD = "The suggested section moves cannot be read:"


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
    target_page_id: str = Field(min_length=1)
    place: PlaceModel | None = None
    note: str | None = None
    status: Literal["dismissed", "moved"] | None = None
    moved_to: str | None = None

    @property
    def key(self) -> tuple[str, str, str | None]:
        return self.page_id, self.heading, self.parent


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
        found += [f"the section «{heading}» of {page_id} is listed more than once"
                  for page_id, heading, _ in _repeated(
                      [item.key for group in self.groups for item in group.items])]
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

    def find(self, page_id: str, heading: str, parent: str | None) -> Item | None:
        key = (page_id, heading, parent)
        return next((item for group in self.groups() for item in group.items if item.key == key),
                    None)

    def _change(self, key: tuple[str, str, str | None], change: Callable[[dict[str, Any]], bool]
                ) -> bool:
        """Apply ``change`` to the item named ``key`` under the file's lock, and write the file
        (after a backup) when it says it changed something; returns whether it did."""
        with file_lock(self.path):
            data = read_json_file(self.path)
            changed = [change(item) for group in data["groups"] for item in group["items"]
                       if (item["page_id"], item["heading"], item.get("parent")) == key]
            if not any(changed):
                return False
            backup_file(self.path)
            write_json_file(data, self.path)
        return True

    def set_status(self, page_id: str, heading: str, parent: str | None, status: str | None,
                   moved_to: str | None = None) -> None:
        """Write (or remove, ``status`` ``None``) one item's ``status`` and ``moved_to``. The
        caller has checked that the item exists."""

        def change(item: dict[str, Any]) -> bool:
            item.pop("status", None)
            item.pop("moved_to", None)
            item.update({key: value for key, value in (("status", status), ("moved_to", moved_to))
                         if value is not None})
            return True

        self._change((page_id, heading, parent), change)
        logger.info(f"Suggested section move of «{heading}» on {page_id}: "
                    f"{status or 'restored'}; saved {self.path}")

    def unmark_moved(self, page_id: str, heading: str, parent: str | None, moved_to: str) -> bool:
        """Set the item back to waiting when a move to ``moved_to`` had marked it moved (the
        move was undone); returns whether it did."""

        def change(item: dict[str, Any]) -> bool:
            if item.get("status") != MOVED or item.get("moved_to") != moved_to:
                return False
            item.pop("status")
            item.pop("moved_to")
            return True

        done = self.find(page_id, heading, parent) is not None and self._change(
            (page_id, heading, parent), change)
        if done:
            logger.info(f"Suggested section move of «{heading}» on {page_id}: waiting again "
                        "(its move was undone)")
        return done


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
        find_unit(body, UnitRef(item.heading, item.parent))
    except SectionError as exc:
        return UNUSABLE, f"Not on the page now: {exc.args[0]}."
    return WAITING, None
