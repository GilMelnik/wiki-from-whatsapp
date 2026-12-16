"""The Fixes routes of the Outline page (task 98, phase 2): the list, one page's fixes checked
on the page as it stands, accept / reject (one fix, or all) guarded by the page's digest, and
undo of the last accept. Synthetic pages (``tests.section_fixtures``); no model."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from page_engine.fixes.fixes_file import read_fixes
from review_tool.tools.outline.highlights import ADDED, CHANGED, CLOSE, CONTEXT, OPEN
from tests.pages_fixtures import IDS
from tests.test_outline_tool import Setup
from tests.fixes_support import MOVE, SHORTER, TOR, edit_fix, step_9_moves

LATER = f"משפט על תורים, מאוחר יותר.[^{IDS[10]}]"


@pytest.fixture()
def setup(tmp_path: Path) -> Setup:
    """The Outline over a workspace where «תשלומים» moved from costs to clinics, and step 9
    proposed two fixes for clinics (they touch the same sentence: once one is accepted, the
    other no longer fits)."""
    setup = Setup(tmp_path)
    setup.ws.move(MOVE)
    step_9_moves(setup.ws, {"clinics": [edit_fix(TOR, SHORTER), edit_fix(TOR, LATER)]})
    return setup


def decide(setup: Setup, route: str, page: dict[str, Any], fix_ids: list[str] | None = None,
           status: int = 200) -> Any:
    return setup.post(f"/fixes/{route}", {"page_id": page["page_id"], "fix_ids": fix_ids,
                                          "digest": page["digest"]}, status)


def test_no_fixes_file_is_an_empty_list(tmp_path: Path) -> None:
    setup = Setup(tmp_path)
    answer = setup.get("/fixes")
    assert answer["exists"] is False and answer["pages"] == [] and answer["pages_waiting"] == 0
    assert answer["counts"] == {"proposed": 0, "accepted": 0, "rejected": 0}
    setup.get("/fixes/page", 404, page_id="clinics")


def test_the_list_and_a_page_show_each_fix_checked_where_it_stands(setup: Setup) -> None:
    listing = setup.get("/fixes")
    assert listing["exists"] and listing["pages_waiting"] == 1 and listing["last_accept"] is None
    assert listing["pages"] == [{"page_id": "clinics", "title": listing["pages"][0]["title"],
                                 "proposed": 2, "accepted": 0, "rejected": 0, "done": False,
                                 "update": [], "update_count": 0,
                                 "reviews": {"sound": 0, "suggestion": 0, "fault": 0,
                                             "unreviewed": 2}}]
    page = setup.get("/fixes/page", page_id="clinics")
    assert page["code"] == {"stripped": [], "withheld": [], "deleted": 0, "orphaned": []}
    assert page["new_claims"] == []
    first, second = page["fixes"]
    assert first["id"] == "clinics:1.1" and first["kind"] == "pointer" and first["why"]
    assert first["acceptable"] and first["problem"] == ""
    [passage] = first["passages"]
    assert first["undrawn"] == []
    # the changed paragraph in full, the paragraph and heading before it and the section after
    assert passage == {"where": ["תורים"], "parts": [
        {"kind": CONTEXT, "text": f"משפט על בדיקות.[^{IDS[6]}]\n\n## תורים"},
        {"kind": CHANGED, "text": f"משפט {OPEN}{ADDED}קצר {CLOSE}על תורים.[^{IDS[10]}]"},
        {"kind": CONTEXT, "text": f"## תשלומים\n\nמשפט על תשלומים.[^{IDS[9]}]"}]}
    # words put in only: nothing is taken out
    assert second["passages"][0]["parts"][1]["text"] == (
        f"משפט על תורים{OPEN}{ADDED}, מאוחר יותר{CLOSE}.[^{IDS[10]}]")
    # a move to the page does not make it "due" in the outline: it can still take a move
    pages = {p["id"]: p for p in setup.get("/outline")["pages"]}
    assert pages["clinics"]["due"] is False


def test_accept_one_then_the_other_no_longer_fits_and_undo_puts_it_back(setup: Setup) -> None:
    page = setup.get("/fixes/page", page_id="clinics")
    body = setup.ws.pages()["pages"]["clinics"]["body_md"]
    answer = decide(setup, "accept", page, ["clinics:1.1"])
    assert answer["result"]["accepted"] == ["clinics:1.1"] and answer["result"]["accept"] == 1
    assert SHORTER in setup.ws.pages()["pages"]["clinics"]["body_md"]
    after = answer["page"]
    assert [fix["status"] for fix in after["fixes"]] == ["accepted", "proposed"]
    assert not after["fixes"][1]["acceptable"] and "not in the page" in after["fixes"][1]["problem"]
    # a decided fix is shown by its edits as proposed; one whose text left the page by fallback
    assert after["fixes"][0]["passages"] == [] and after["fixes"][0]["undrawn"] == []
    assert after["fixes"][1]["passages"] == [] and after["fixes"][1]["undrawn"] == [
        {"old": TOR, "new": LATER, "found": False}]
    assert answer["list"]["last_accept"]["fixes"] == ["clinics:1.1"]
    assert answer["list"]["pages"][0]["accepted"] == 1
    # the screen loaded before the accept is stale: its decision is refused
    stale = decide(setup, "reject", page, ["clinics:1.2"], status=409)
    assert "changed since this screen was loaded" in stale["detail"]
    undone = setup.post("/fixes/undo", {"id": 1})
    assert undone["result"]["undone"] and undone["list"]["last_accept"] is None
    assert [fix["status"] for fix in undone["page"]["fixes"]] == ["proposed", "proposed"]
    assert setup.ws.pages()["pages"]["clinics"]["body_md"] == body


def test_reject_all_decides_the_page_and_a_decision_needs_the_digest(setup: Setup) -> None:
    page = setup.get("/fixes/page", page_id="clinics")
    setup.post("/fixes/reject", {"page_id": "clinics", "fix_ids": None}, 422)
    answer = decide(setup, "reject", page)
    assert answer["result"] == {"rejected": ["clinics:1.1", "clinics:1.2"], "finished": True}
    assert answer["list"]["pages_waiting"] == 0 and answer["list"]["pages"][0]["done"]
    assert {fix["status"] for fix in read_fixes(setup.ws.fixes_path)["pages"]["clinics"]["fixes"]} == {
        "rejected"}
    decide(setup, "accept", answer["page"], status=409)  # nothing proposed: nothing to accept


def test_accept_all_reports_the_fix_that_cannot_go_through(setup: Setup) -> None:
    page = setup.get("/fixes/page", page_id="clinics")
    answer = decide(setup, "accept", page)
    assert answer["result"]["accepted"] == ["clinics:1.1"]
    assert list(answer["result"]["refused"]) == ["clinics:1.2"]
    setup.post("/fixes/undo", {"id": 7}, 409)
