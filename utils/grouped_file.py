"""A small JSON file of groups written by hand (``{"groups": [{"id", "title", "why", <items>}]}``):
read fresh on every call and checked against a pydantic model, its items' status written by a
tool, one change at a time, under the file's lock and after a backup.

The Plan tool's suggested moves (``review_tool.tools.plan.move_suggestions``) and step 9's
suggested section moves (``step_9_review.suggestions_file``) are such files. Each subclass names
its model (``MODEL``, the whole file), the key of a group's items (``ITEMS``), the words an
error starts with (``LEAD``), its error class (``ERROR``) and how one validation error reads
(``error_text``); a subclass whose writes run inside a lock its caller already holds gives a
re-entrant ``lock``. This module knows nothing about what an item is.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any, ClassVar, TypeVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from utils.file_lock import file_lock
from utils.json_io import read_json_file, read_json_if_present, write_json_file
from utils.reconcile import backup_file

T = TypeVar("T")
Raw = dict[str, Any]


def repeated(values: Sequence[T]) -> list[T]:
    """The values that occur more than once, each once, in the order they first occur."""
    return [value for value in dict.fromkeys(values) if values.count(value) > 1]


def plain_error_text(error: dict[str, Any]) -> str:
    """One pydantic error as ``<where>: <message>``; a validator's own error as it says it."""
    where = ", ".join(str(part) for part in error["loc"]) or "the file"
    if error["type"] == "value_error":
        return str(error["ctx"]["error"])
    return f"{where}: {error['msg']}"


class GroupBase(BaseModel):
    """What every group has; a subclass adds its list of items."""

    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1)
    title: str
    why: str


class GroupedFile:
    """The file at ``path`` (see the module docstring)."""

    MODEL: ClassVar[type[BaseModel]]
    ITEMS: ClassVar[str]
    LEAD: ClassVar[str]
    ERROR: ClassVar[type[ValueError]]
    error_text: ClassVar[Callable[[dict[str, Any]], str]] = staticmethod(plain_error_text)
    lock: ClassVar[Callable[[Path], AbstractContextManager[None]]] = staticmethod(file_lock)

    def __init__(self, path: Path) -> None:
        self.path = path

    def read(self) -> Any | None:
        """The file's JSON as it is (``None``: no file; ``ERROR`` when it is not JSON)."""
        try:
            return read_json_if_present(self.path)
        except ValueError as exc:
            raise self.ERROR(f"{self.LEAD} {exc}") from exc

    def checked(self, data: Any) -> BaseModel:
        """``data`` as the file's model (``ERROR`` saying why it is not one)."""
        try:
            return self.MODEL.model_validate(data)
        except ValidationError as exc:
            details = "; ".join(self.error_text(error) for error in exc.errors())
            raise self.ERROR(f"{self.LEAD} {details}.") from exc

    def groups(self) -> list[Any]:
        """Every group in file order (``[]`` without a file; ``ERROR`` when the file does not
        read as the model)."""
        data = self.read()
        return [] if data is None else self.checked(data).groups

    def change(self, matches: Callable[[Raw, Raw], bool], change: Callable[[Raw], bool]) -> int:
        """Apply ``change`` to every item that ``matches(group, item)`` picks, under the file's
        lock, and write the file (after a backup) when it says it changed something; returns
        how many it changed."""
        with self.lock(self.path):
            data = read_json_file(self.path)
            changed = sum(bool(change(item)) for group in data["groups"]
                          for item in group[self.ITEMS] if matches(group, item))
            if not changed:
                return 0
            backup_file(self.path)
            write_json_file(data, self.path)
        return changed
