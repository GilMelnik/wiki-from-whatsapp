"""The Outline tab's "Changed by the last update": the pages the last update asked, the fixes of
its asks (proposed and decided), and step 9's new suggested moves, from the records steps 8 and
9 keep (``page_engine.runs.ask_record``).
Synthetic pages; the update of the made-up chat until ``CHAT_UNTIL``; no model."""

from __future__ import annotations

from pathlib import Path

import pytest

from page_engine.fixes.fixes_file import FIXES
from tests.entities_fixtures import CHAT_UNTIL
from tests.fixes_support import MOVE, SHORTER, TOR, edit_fix, step_9_moves
from tests.last_update_support import write_update
from tests.placement_support import FakePlacer, finding, place
from tests.test_outline_tool import Setup


def updated(root: Path, day: str = CHAT_UNTIL, stamp: str = "20261212-1000") -> None:
    write_update(root / "update_state.json", stamp, ["n1"], day)


@pytest.fixture()
def setup(tmp_path: Path) -> Setup:
    """Step 9 asked clinics and costs about a move (one fix for clinics), in the update."""
    setup = Setup(tmp_path)
    setup.ws.move(MOVE)
    step_9_moves(setup.ws, {"clinics": [edit_fix(TOR, SHORTER)]})
    updated(tmp_path)
    return setup


def test_the_fixes_list_marks_the_pages_and_fixes_of_the_last_update(setup: Setup) -> None:
    listing = setup.get("/fixes")
    assert listing["last_update"] == {"chat_until": CHAT_UNTIL, "problem": None}
    (page,) = listing["pages"]
    assert (page["page_id"], page["update"], page["update_count"]) == ("clinics", ["asked"], 1)
    assert listing["updated"] == 1
    shown = setup.get("/fixes/page", page_id="clinics")
    assert [fix["update"] for fix in shown["fixes"]] == [["new"]]
    # decided, a fix of the last update is still one
    setup.post("/fixes/reject", {"page_id": "clinics", "fix_ids": None,
                                 "digest": shown["digest"]})
    after = setup.get("/fixes/page", page_id="clinics")
    assert after["fixes"][0]["status"] == "rejected" and after["fixes"][0]["update"] == ["new"]


def test_the_outline_marks_the_pages_the_last_update_asked(setup: Setup) -> None:
    answer = setup.get("/outline")
    assert {page["id"]: page["update"] for page in answer["pages"]} == {
        "agencies": [], "costs": ["asked"], "clinics": ["asked"], "hospital": []}
    assert answer["last_update"]["chat_until"] == CHAT_UNTIL


def test_a_suggested_move_of_the_last_update_is_new(tmp_path: Path) -> None:
    setup = Setup(tmp_path)
    place(setup.ws.root, setup.ws.artifact, setup.ws.plan_path,
          FakePlacer({"placement-1": [finding("S04.1", "costs")]}))
    updated(tmp_path)
    suggestions = setup.get("/outline")["suggestions"]
    items = [item for group in suggestions["groups"] for item in group["items"]]
    assert items and all(item["update"] == ["new"] for item in items)
    assert suggestions["updated"] == len(items)


def test_a_newer_update_marks_nothing_it_did_not_ask(setup: Setup) -> None:
    updated(setup.ws.root, "2027-02-28", "20270301-1000")
    listing = setup.get("/fixes")
    assert listing["updated"] == 0 and listing["pages"][0]["update"] == []
    assert setup.get("/fixes/page", page_id="clinics")["fixes"][0]["update"] == []


def test_without_an_update_nothing_is_marked(tmp_path: Path) -> None:
    setup = Setup(tmp_path)
    setup.ws.move(MOVE)
    step_9_moves(setup.ws, {"clinics": [edit_fix(TOR, SHORTER)]})
    listing = setup.get("/fixes")
    assert listing["last_update"] is None and listing["pages"][0]["update"] == []


def test_an_unreadable_record_says_so_and_marks_nothing(setup: Setup) -> None:
    setup.ws.step_record(9)["asks_path"].write_text("{not json", encoding="utf-8")
    listing = setup.get("/fixes")
    assert listing["last_update"]["problem"].startswith(
        "The record of what the last update asked cannot be read")
    assert listing["pages"][0]["update"] == []
    assert FIXES == "fixes"
