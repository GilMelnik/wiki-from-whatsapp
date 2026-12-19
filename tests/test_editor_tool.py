"""The Editor page of the review server (task 127b): the list of pages, one page as sections
with the claim of every mark and its history, the check of a new body (nothing stored), the
save guarded by the page's digest and by the warnings seen, restore, the store's undo, the write
guard and a locked file; and a waiting proposal the save left unfit, shown by the Outline and
the Proofreading tool as any proposal that no longer fits. Synthetic pages
(``tests.editor_support``); no model."""

from __future__ import annotations

from functools import partial
from pathlib import Path
from typing import Any

import pytest

from page_engine.runs import editor_store
from review_tool.tools.outline.highlights import ADDED, OPEN, REMOVED
from tests.editor_support import CHECKS, TOR, EditorSetup
from tests.pages_fixtures import IDS
from tests.review_tool_support import locked_elsewhere
from utils.file_lock import file_lock, file_locks

NEW_TOR = "משפט חדש על התורים בעיר."


@pytest.fixture()
def setup(tmp_path: Path) -> EditorSetup:
    return EditorSetup(tmp_path)


def save(setup: EditorSetup, page: dict[str, Any], status: int = 200, **body: Any) -> Any:
    return setup.post("/save", {"page_id": page["page_id"], "digest": page["digest"], **body},
                      status)


def test_the_list_holds_every_written_page(setup: EditorSetup) -> None:
    listing = setup.get("/pages")
    assert [page["page_id"] for page in listing["pages"]] == [
        "agencies", "costs", "clinics", "hospital"]
    clinics = listing["pages"][2]
    assert clinics["saves"] == 0 and clinics["waiting"] == 0 and clinics["editable"]
    assert clinics["words"] > 0 and clinics["title"] == listing["titles"]["clinics"]
    assert listing["last_accept"] is None


def test_a_page_is_its_sections_with_the_claim_of_every_mark(setup: EditorSetup) -> None:
    page = setup.get("/page", page_id="clinics")
    assert "".join(section["text"] for section in page["sections"]) == setup.body("clinics")
    assert [section["heading"] for section in page["sections"]] == ["", "בדיקות", "תורים"]
    assert page["sections"][2]["text"].startswith("## תורים")
    assert [page["claims"][sid]["number"] for sid in (IDS[2], IDS[6], IDS[10])] == [1, 2, 3]
    claim = page["claims"][IDS[10]]
    assert claim["statement"] and claim["last"] and claim["role"] == "main"
    assert page["editable"] and page["why_not"] is None and page["history"] == []
    setup.get("/page", 404, page_id="nowhere")


def test_the_check_draws_the_change_and_stores_nothing(setup: EditorSetup) -> None:
    page = setup.get("/page", page_id="clinics")
    files = setup.files_now()
    body = setup.replaced("clinics", TOR, "משפט על תורים.")
    answer = setup.post("/check", {"page_id": "clinics", "body": body,
                                   "digest": page["digest"]})
    assert setup.files_now() == files
    # a sentence that only lost its mark is not typed
    assert answer["refused"] == [] and answer["warnings"] == [] and answer["sentences"] == 0
    [passage] = answer["passages"]
    changed = "".join(part["text"] for part in passage["parts"] if part["kind"] == "changed")
    assert f"{OPEN}{REMOVED}" in changed and passage["where"] == ["תורים"]
    [leaving] = answer["leaving"]
    assert leaving["claim"] == IDS[10] and leaving["statement"]
    refused = setup.post("/check", {"page_id": "clinics", "body": ""})
    assert refused["refused"] and refused["passages"] == []
    setup.post("/check", {"page_id": "clinics"}, 409)


def test_a_save_with_warnings_waits_for_the_owner_to_see_them(setup: EditorSetup) -> None:
    page = setup.get("/page", page_id="clinics")
    body = setup.replaced("clinics", CHECKS, "משפט על בדיקות.")
    check = setup.post("/check", {"page_id": "clinics", "body": body})
    [warning] = check["warnings"]
    assert "must stay cited" in warning["text"]
    refused = save(setup, page, 409, body=body)
    assert "warnings" in refused["detail"]
    answer = save(setup, page, body=body, note="the dispute is told elsewhere",
                  warnings_digest=check["warnings_digest"])
    assert answer["result"]["save"] == "clinics:E1" and answer["result"]["warnings"] == [warning]
    assert answer["list"]["pages"][2]["saves"] == 1
    assert answer["list"]["last_accept"]["fixes"] == ["clinics:E1"]
    [entry] = answer["page"]["history"]
    assert entry["note"] == "the dispute is told elsewhere" and entry["restorable"]
    assert entry["claims"][0]["claim"] == IDS[6]
    assert f"{OPEN}{REMOVED}" in "".join(part["text"] for passage in entry["passages"]
                                         for part in passage["parts"])
    # the screen loaded before the save is stale now
    assert "changed since" in save(setup, page, 409, body=body)["detail"]
    save(setup, {**page, "digest": None}, 422, body=body)


def test_restore_and_undo_through_the_routes(setup: EditorSetup) -> None:
    page = setup.get("/page", page_id="clinics")
    first = save(setup, page, body=setup.replaced("clinics", TOR, NEW_TOR))["page"]
    second = save(setup, first, body=setup.replaced("clinics", "פתיח על", "פתיח קצר על"))["page"]
    old = second["history"][1]
    assert old["id"] == "clinics:E1" and old["restorable"]
    check = setup.post("/check", {"page_id": "clinics", "restores": old["id"]})
    assert check["refused"] == [] and check["leaving"] == []
    [back] = check["returning"]
    assert back["claim"] == IDS[10] and back["mark"] == "back" and back["statement"]
    added = "".join(part["text"] for passage in check["passages"] for part in passage["parts"])
    assert f"{OPEN}{ADDED}" in added
    restored = save(setup, second, restores=old["id"])
    assert TOR in setup.body("clinics") and restored["result"]["save"] == "clinics:E3"
    assert restored["page"]["history"][0]["restores"] == old["id"]
    assert not restored["page"]["history"][2]["restorable"]  # its text is the page's again
    undone = setup.post("/undo", {"id": restored["list"]["last_accept"]["id"]})
    assert NEW_TOR in setup.body("clinics") and undone["result"]["undone"]
    assert undone["page"]["history"][0]["status"] == "undone"
    assert "undone" in undone["page"]["history"][0]["why_not"]
    assert undone["list"]["last_accept"]["fixes"] == ["clinics:E2"]  # the one before it
    setup.post("/undo", {"id": 1}, 409)


def test_a_restore_of_a_changed_text_shows_the_change_to_retype(setup: EditorSetup) -> None:
    page = setup.get("/page", page_id="clinics")
    first = save(setup, page, body=setup.replaced("clinics", TOR, NEW_TOR))["page"]
    later = save(setup, first, body=setup.replaced("clinics", NEW_TOR, "משפט אחר."))["page"]
    old = later["history"][1]
    assert not old["restorable"] and "changed since" in old["why_not"] and old["alone"]
    assert later["history"][0]["alone"] is False
    drawn = "".join(part["text"] for passage in old["passages"] for part in passage["parts"])
    assert f"{OPEN}{REMOVED}" in drawn and f"{OPEN}{ADDED}" in drawn
    assert "changed since" in setup.post("/check", {"page_id": "clinics",
                                                    "restores": old["id"]}, 409)["detail"]


def test_a_save_waits_while_a_step_rewrites_the_pages_or_another_process_holds_them(
        setup: EditorSetup, monkeypatch: pytest.MonkeyPatch) -> None:
    page = setup.get("/page", page_id="clinics")
    body = setup.replaced("clinics", TOR, NEW_TOR)
    monkeypatch.setattr(setup.runner, "outside_step",
                        lambda: {"step": "nowhere", "title": "Step 8", "produces": "pages"})
    assert "Step 8" in save(setup, page, 423, body=body)["detail"]
    setup.post("/check", {"page_id": "clinics", "body": body}, 423)  # every POST waits
    assert setup.get("/page", page_id="clinics")["digest"] == page["digest"]
    monkeypatch.undo()
    monkeypatch.setattr(editor_store, "file_locks",
                        partial(file_locks, lock=partial(file_lock, timeout=0.2)))
    with locked_elsewhere(setup.ws.fixes_path):
        assert "another process" in save(setup, page, 423, body=body)["detail"]
    assert setup.saves("clinics") == []
    save(setup, page, body=body)


def test_the_other_tools_show_a_proposal_the_save_left_unfit_as_any_unfit_one(
        setup: EditorSetup) -> None:
    setup.waiting_proposals()
    assert setup.get("/pages")["pages"][2]["waiting"] == 3
    page = setup.get("/page", page_id="clinics")
    body = setup.replaced("clinics", TOR, f"{NEW_TOR}[^{IDS[10]}]")
    stopped = setup.post("/check", {"page_id": "clinics", "body": body})["stopped"]
    assert [(item["id"], item["tab"]) for item in stopped] == [
        ("clinics:1.1", "Outline › Fixes"), ("clinics:R1.1", "Outline › Refining"),
        ("clinics:L1.1", "Proofreading")]
    assert save(setup, page, body=body)["result"]["stopped"] == stopped
    [fix] = setup.get("/fixes/page", tool="outline", page_id="clinics")["fixes"]
    assert fix["status"] == "proposed" and not fix["acceptable"]
    assert "not in the page" in fix["problem"]
    [edit] = setup.get("/edits/page", tool="proofreading", page_id="clinics")["fixes"]
    assert edit["status"] == "proposed" and not edit["acceptable"] and edit["problem"]
    [section] = setup.get("/refine/page", tool="outline", page_id="clinics")["fixes"]
    assert section["status"] == "proposed" and not section["acceptable"]
    # the owner's save is no proposal of either tool, and their undo does not offer it
    assert setup.get("/fixes", tool="outline")["last_accept"] is None
    assert setup.get("/edits", tool="proofreading")["last_accept"] is None
    assert setup.get("/refine", tool="outline")["last_accept"] is None
