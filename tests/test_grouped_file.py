"""``utils.grouped_file``: the hand-written grouped files' shared reading, checking and status
writing, and the two files built on it (the Plan tool's suggested moves, step 9's suggested
section moves). Synthetic data only."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import BaseModel, ConfigDict, Field

from review_tool.locks import artifact_lock
from review_tool.tools.plan.move_suggestions import MoveSuggestionsError, MoveSuggestionsFile
from step_9_review.suggestions_file import SuggestionsError, SuggestionsFile
from utils.grouped_file import GroupBase, GroupedFile, Raw, repeated
from utils.json_io import read_json_file, write_json_file
from utils.paths import BACKUPS_DIR


class Thing(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    status: str | None = None


class Group(GroupBase):
    things: list[Thing] = Field(min_length=1)


class Things(BaseModel):
    model_config = ConfigDict(extra="forbid")
    groups: list[Group]


class ThingsError(ValueError):
    pass


class ThingsFile(GroupedFile):
    MODEL = Things
    ITEMS = "things"
    LEAD = "The things cannot be read:"
    ERROR = ThingsError


def _group(group_id: str, *names: str) -> Raw:
    return {"id": group_id, "title": "T", "why": "W", "things": [{"name": n} for n in names]}


def test_repeated_lists_each_repeated_value_once_in_first_order() -> None:
    assert repeated(["b", "a", "b", "c", "a", "b"]) == ["b", "a"] and repeated([1, 2]) == []


def test_groups_without_a_file_with_bad_json_and_with_a_bad_shape(tmp_path: Path) -> None:
    file = ThingsFile(tmp_path / "things.json")
    assert file.groups() == []
    file.path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ThingsError, match="^The things cannot be read: "):
        file.groups()
    write_json_file({"groups": [{**_group("g1", "x"), "extra": 1}]}, file.path)
    with pytest.raises(ThingsError) as caught:
        file.groups()
    assert caught.value.args[0] == ("The things cannot be read: groups, 0, extra: Extra inputs "
                                    "are not permitted.")
    write_json_file({"groups": [_group("g1", "x", "y")]}, file.path)
    assert [thing.name for thing in file.groups()[0].things] == ["x", "y"]


def test_change_writes_after_a_backup_only_when_something_changed(tmp_path: Path) -> None:
    file = ThingsFile(tmp_path / "things.json")
    write_json_file({"groups": [_group("g1", "x"), _group("g2", "x", "y")]}, file.path)
    before = sorted(BACKUPS_DIR.glob("things_*.json")) if BACKUPS_DIR.is_dir() else []

    def dismiss(thing: Raw) -> bool:
        thing["status"] = "dismissed"
        return True

    assert file.change(lambda group, thing: group["id"] == "g2" and thing["name"] == "x",
                       dismiss) == 1
    assert read_json_file(file.path)["groups"][1]["things"][0] == {"name": "x",
                                                                   "status": "dismissed"}
    assert read_json_file(file.path)["groups"][0]["things"][0] == {"name": "x"}
    assert len(sorted(BACKUPS_DIR.glob("things_*.json"))) == len(before) + 1
    stamp = file.path.stat().st_mtime_ns
    assert file.change(lambda group, thing: False, dismiss) == 0
    assert file.path.stat().st_mtime_ns == stamp


def test_the_two_files_keep_their_own_error_words(tmp_path: Path) -> None:
    moves, sections = MoveSuggestionsFile(tmp_path / "m.json"), SuggestionsFile(tmp_path / "s.json")
    write_json_file({"groups": [{"id": "g", "title": "T", "why": "W",
                                 "moves": [{"claim": "c", "page_id": None, "typo": 1}]}]}, moves.path)
    with pytest.raises(MoveSuggestionsError) as caught:
        moves.groups()
    assert caught.value.args[0] == ("The suggested moves cannot be read: group 1, move 1: the key "
                                    "'typo' is not one the file may have.")
    write_json_file({"groups": [{"id": "g", "title": "T", "why": "W", "items": []}]}, sections.path)
    with pytest.raises(SuggestionsError) as caught_sections:
        sections.groups()
    assert caught_sections.value.args[0].startswith(
        "The suggested section moves cannot be read: groups, 0, items: ")


def test_the_plan_file_takes_its_lock_and_may_be_written_inside_it(tmp_path: Path) -> None:
    file = MoveSuggestionsFile(tmp_path / "moves.json")
    group = {"id": "g", "title": "T", "why": "W", "moves": [{"claim": "c", "page_id": "p"}]}
    write_json_file({"groups": [group]}, file.path)
    file.set_dismissed("g", "c", True)
    assert (tmp_path / "moves.json.lock").is_file()  # the file's own lock was taken
    with artifact_lock(file.path, timeout=0.1):  # as the plan store holds it: no wait
        file.set_dismissed("g", "c", False)
    assert json.loads(file.path.read_text(encoding="utf-8")) == {"groups": [group]}
