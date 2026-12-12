"""Step 9's suggestions for the Outline tool (``step_9_review.suggest``) on the synthetic sectioned
wiki with a fake model: the step's three groups after the hand-written ones, the item of each
kind of finding and its place, a finding already listed, a finding with a problem or no longer
on its page, a page checked again (its items replaced, the tool's keys kept for an unchanged
item), the lock and the backup, and a file that cannot be read. Nothing comes from real data."""

from __future__ import annotations

import copy
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

import step_9_review.suggestions_file as suggestions_file
from step_8_write_pages.paragraphs import own_blocks
from step_8_write_pages.sections import UnitRef, find_unit
from step_9_review.outline import PLACEMENT_CONFIG
from step_9_review.run import write_record
from step_9_review.suggest import place_of
from step_9_review.suggestions_file import SuggestionsError
from tests.pages_fixtures import IDS
from tests.placement_support import FakePlacer, finding, place
from tests.section_fixtures import SectionWorkspace, body_of
from utils.json_io import read_json_file, write_json_file

GROUPS = PLACEMENT_CONFIG["suggestion_groups"]
CHOICE = "בחירת סוכנות"   # S01.1, a ## with a ### (S01.1.1) under it
HAND = {"id": "ss-01", "title": "By hand", "why": "Written by hand.", "items": [
    {"page_id": "costs", "heading": "תשלומים", "parent": None, "target_page_id": "agencies",
     "note": "hand", "status": "dismissed"}]}


@pytest.fixture()
def ws(tmp_path: Path) -> SectionWorkspace:
    return SectionWorkspace(tmp_path)


def check(ws: SectionWorkspace, answers: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    return place(ws.root, ws.artifact, ws.plan_path, FakePlacer(answers))


def path(ws: SectionWorkspace) -> Path:
    return ws.root / "section_suggestions.json"


def groups(ws: SectionWorkspace) -> dict[str, list[dict[str, Any]]]:
    return {group["id"]: group["items"] for group in read_json_file(path(ws))["groups"]}


def choice_block(ws: SectionWorkspace) -> str:
    body = body_of("agencies")
    return own_blocks(body, find_unit(body, UnitRef(CHOICE)))[0].id


def test_the_three_groups_come_after_the_hand_written_ones_in_certainty_order(
        ws: SectionWorkspace) -> None:
    write_json_file({"groups": [HAND]}, path(ws))
    result = check(ws, {"placement-1": [
        finding("S03.2", "hospital", certainty="low", reason="Low."),
        finding("S04.1", "clinics", near="S03.1", reason="High."),
        finding("S01.1", "costs", whole=False, paragraphs=[1], heading="בחירה ועלויות",
                near="S02.1", certainty="medium", reason="Medium.")]})
    assert result["suggestions"]["items"] == 3
    data = read_json_file(path(ws))
    assert [group["id"] for group in data["groups"]] == [
        "ss-01", GROUPS["high"]["id"], GROUPS["medium"]["id"], GROUPS["low"]["id"]]
    assert data["groups"][0] == HAND
    for group, certainty in zip(data["groups"][1:], ("high", "medium", "low")):
        assert (group["title"], group["why"]) == (GROUPS[certainty]["title"],
                                                  GROUPS[certainty]["why"])
    by_id = groups(ws)
    assert by_id["placement-high"] == [{
        "page_id": "hospital", "heading": "לידה", "parent": None, "target_page_id": "clinics",
        "place": {"at": "after", "heading": "בדיקות", "parent": None}, "note": "High."}]
    assert by_id["placement-medium"] == [{
        "page_id": "agencies", "heading": CHOICE, "parent": None, "blocks": [choice_block(ws)],
        "new_heading": "בחירה ועלויות", "target_page_id": "costs",
        "place": {"at": "end_of", "heading": "מחירים", "parent": None}, "note": "Medium."}]
    assert by_id["placement-low"][0]["place"] == {"at": "last"}


def test_an_empty_group_is_left_out(ws: SectionWorkspace) -> None:
    check(ws, {"placement-1": [finding("S03.2", "hospital")]})
    assert list(groups(ws)) == ["placement-high"]


def test_the_place_of_a_finding() -> None:
    sub = {"ref": "S02.1.1", "heading": "תת", "parent": "אב", "level": 3}
    top = {"ref": "S02.1", "heading": "אב", "parent": None, "level": 2}
    whole, part = {"whole": True}, {"whole": False}
    assert place_of({**whole, "near": None}) == place_of({**part, "near": None}) == {"at": "last"}
    assert place_of({**whole, "near": top}) == {"at": "after", "heading": "אב", "parent": None}
    assert place_of({**whole, "near": sub}) == {"at": "after", "heading": "תת", "parent": "אב"}
    assert place_of({**part, "near": sub}) == {"at": "after", "heading": "תת", "parent": "אב"}
    assert place_of({**part, "near": top}) == {"at": "end_of", "heading": "אב", "parent": None}
    # a whole ## with sub-sections cannot become a ###: it goes after the ## of the hint
    assert place_of({**whole, "near": sub}, nested=True) == {"at": "after", "heading": "אב",
                                                             "parent": None}
    assert place_of({**whole, "near": {**sub, "parent": None}}, nested=True) == {"at": "last"}
    assert place_of({**whole, "near": top}, nested=True) == {"at": "after", "heading": "אב",
                                                             "parent": None}


def test_a_finding_already_listed_in_any_group_is_not_added(ws: SectionWorkspace) -> None:
    hand = copy.deepcopy(HAND)
    hand["items"].append({"page_id": "agencies", "heading": CHOICE, "parent": None,
                          "blocks": [choice_block(ws)], "new_heading": "ביד",
                          "target_page_id": "clinics"})
    write_json_file({"groups": [hand]}, path(ws))
    result = check(ws, {"placement-1": [
        finding("S02.2", "hospital"),  # the hand group lists this section
        finding("S01.1", "costs"),  # a paragraph of it is listed: no whole-section item
        finding("S01.1", "costs", whole=False, paragraphs=[1], heading="כותרת"),  # its block
        finding("S03.2", "hospital"),
        finding("S03.2", "agencies", certainty="low")]})  # listed by this run already
    assert (result["suggestions"]["items"], result["suggestions"]["left_out"]) == (
        1, {"already listed": 4})
    assert groups(ws)["ss-01"] == hand["items"]
    assert [item["heading"] for item in groups(ws)["placement-high"]] == ["תורים"]


def test_a_finding_with_a_problem_or_no_longer_on_its_page_makes_no_item(
        ws: SectionWorkspace, caplog: pytest.LogCaptureFixture) -> None:
    def moved_meanwhile(*args: Any, **kwargs: Any) -> dict[str, Any]:
        ws.edit_page("clinics", "## תורים", "## תורים ורופאים")  # while the model reads
        return {"placement-1": {"findings": [
            finding("S03.2", "hospital"), finding("S09.1", "costs"),
            finding("S01.1", "costs", whole=False, paragraphs=[1], heading="כותרת")]}}

    placer = FakePlacer()
    placer.complete_batch_json = moved_meanwhile  # type: ignore[method-assign]
    ws.edit_page("agencies", "משפט על הבחירה.", "משפט אחר על הבחירה.")  # its block changes...
    with caplog.at_level(logging.INFO, logger="step_9_review"):
        result = place(ws.root, ws.artifact, ws.plan_path, placer)
    # ...before the model reads it, so the finding names the new block: still on the page
    assert result["suggestions"]["left_out"] == {"not on the page now": 1,
                                                 "a problem in the finding": 1}
    assert [item["page_id"] for item in groups(ws)["placement-high"]] == ["agencies"]
    assert "findings left out: 2" in caplog.text and "not on the page now" in caplog.text


def test_a_paragraph_whose_blocks_left_its_page_makes_no_item(ws: SectionWorkspace) -> None:
    placer = FakePlacer()
    answer = {"placement-1": {"findings": [
        finding("S01.1", "costs", whole=False, paragraphs=[1], heading="כותרת")]}}

    def edited_meanwhile(*args: Any, **kwargs: Any) -> dict[str, Any]:
        ws.edit_page("agencies", "משפט על הבחירה.", "משפט שונה על הבחירה.")
        return answer

    placer.complete_batch_json = edited_meanwhile  # type: ignore[method-assign]
    result = place(ws.root, ws.artifact, ws.plan_path, placer)
    assert result["suggestions"]["left_out"] == {"not on the page now": 1}
    assert not path(ws).exists()  # nothing to write: no file is made


def test_a_page_checked_again_has_its_items_replaced_and_an_unchanged_item_keeps_its_status(
        ws: SectionWorkspace) -> None:
    write_json_file({"groups": [HAND]}, path(ws))
    check(ws, {"placement-1": [finding("S03.2", "hospital"), finding("S03.1", "hospital"),
                               finding("S02.1", "agencies", certainty="low")]})
    data = read_json_file(path(ws))
    first, second = data["groups"][1]["items"]
    first.update(status="moved", moved_to="agencies", moved_by=4)  # the tool's keys
    second["status"] = "dismissed"
    write_json_file(data, path(ws))
    ws.edit_page("clinics", "משפט על תורים.", f"משפט על תורים.[^{IDS[11]}]")  # clinics is due
    result = check(ws, {"placement-1": [finding("S03.2", "hospital", reason="Again."),
                                        finding("S03.1", "costs", certainty="medium")]})
    assert result["pages_due"] == 1
    after = groups(ws)
    assert after["ss-01"] == HAND["items"]
    (kept,) = after["placement-high"]  # «בדיקות» to hospital is not found again: gone
    assert (kept["heading"], kept["note"], kept["status"], kept["moved_to"], kept["moved_by"]) == (
        "תורים", "Again.", "moved", "agencies", 4)
    (other,) = after["placement-medium"]  # the same key (page, section): the owner's word stays
    assert (other["target_page_id"], other["status"]) == ("costs", "dismissed")
    assert [item["page_id"] for item in after["placement-low"]] == ["costs"]  # not checked: kept


def test_the_file_is_written_under_its_lock_after_a_backup(
        ws: SectionWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    write_json_file({"groups": [HAND]}, path(ws))
    events: list[str] = []

    @contextmanager
    def lock(target: Path, *args: Any, **kwargs: Any) -> Iterator[None]:
        events.append(f"lock {target.name}")
        yield
        events.append(f"unlock {target.name}")

    real_backup, real_write = suggestions_file.backup_file, suggestions_file.write_json_file
    monkeypatch.setattr(suggestions_file.SuggestionsFile, "lock", staticmethod(lock))
    monkeypatch.setattr(suggestions_file, "backup_file",
                        lambda target: events.append("backup") or real_backup(target))
    monkeypatch.setattr(suggestions_file, "write_json_file",
                        lambda data, target: events.append("write") or real_write(data, target))
    result = check(ws, {"placement-1": [finding("S03.2", "hospital")]})
    name = path(ws).name
    assert events == [f"lock {name}", "backup", "write", f"unlock {name}"]
    backup = Path(result["suggestions"]["backup"])
    assert read_json_file(backup) == {"groups": [HAND]}


def test_a_suggestions_file_that_cannot_be_read_stops_the_run_before_any_call(
        ws: SectionWorkspace) -> None:
    path(ws).write_text('{"groups": [{"id": "ss-01"}]}', encoding="utf-8")
    placer = FakePlacer()
    with pytest.raises(SuggestionsError, match="cannot be read"):
        place(ws.root, ws.artifact, ws.plan_path, placer)
    assert placer.requests == [] and not (ws.root / "placement.json").exists()


def test_findings_never_lost_when_the_file_breaks_while_the_model_reads(ws: SectionWorkspace) -> None:
    write_json_file({"groups": [HAND]}, path(ws))
    placer = FakePlacer()

    def broken_meanwhile(*args: Any, **kwargs: Any) -> dict[str, Any]:
        path(ws).write_text("{not json", encoding="utf-8")
        return {"placement-1": {"findings": [finding("S03.2", "hospital")]}}

    placer.complete_batch_json = broken_meanwhile  # type: ignore[method-assign]
    with pytest.raises(SuggestionsError, match="cannot be read"):
        place(ws.root, ws.artifact, ws.plan_path, placer)
    record = read_json_file(ws.root / "placement.json")  # the record was written first
    assert record["runs"][0]["suggestions_written"] is False and len(record["findings"]) == 1
    write_json_file({"groups": [HAND]}, path(ws))  # the owner repairs the file
    again = FakePlacer()
    result = place(ws.root, ws.artifact, ws.plan_path, again)
    assert again.requests == [] and result["calls"] == 0 and result["written"] is True
    assert [item["heading"] for item in groups(ws)["placement-high"]] == ["תורים"]
    assert read_json_file(ws.root / "placement.json")["runs"][0]["suggestions_written"] is True
    assert place(ws.root, ws.artifact, ws.plan_path, again)["written"] is False


def test_a_hand_made_row_says_whether_its_findings_are_written(ws: SectionWorkspace) -> None:
    hand_finding = {"run": 1, "request": 1, "page_id": "clinics",
                    "unit": {"ref": "S03.2", "heading": "תורים", "parent": None, "level": 2},
                    "whole": True, "paragraphs": [], "blocks": [], "heading": "",
                    "target": "hospital", "near": None, "certainty": "high", "reason": "Hand.",
                    "problem": ""}
    row = {"run": 1, "at": "2026-12-08T00:00:00Z", "rebuild": False, "batch": True,
           "model": "hand", "pages_due": 4, "requests": [
               {"request": 1, "pages": ["agencies", "costs", "clinics", "hospital"],
                "answered": True, "findings": 1, "usable": 1, "failed": ""}]}
    sources = {"plan": ws.plan_path, "pages": ws.artifact.original}
    record_path = ws.root / "placement.json"
    write_record(record_path, claims_seen=IDS[:11], findings=[hand_finding],
                 runs=[{**row, "suggestions_written": True}], sources=sources)
    placer = FakePlacer()
    assert place(ws.root, ws.artifact, ws.plan_path, placer)["calls"] == 0
    assert placer.requests == [] and not path(ws).exists()  # already written by hand: not again
    write_record(record_path, claims_seen=IDS[:11], findings=[hand_finding], runs=[row],
                 sources=sources)
    place(ws.root, ws.artifact, ws.plan_path, placer)
    assert [item["note"] for item in groups(ws)["placement-high"]] == ["Hand."]
    assert placer.requests == []


def test_a_section_and_its_sub_sections_are_one_when_listed(ws: SectionWorkspace) -> None:
    write_json_file({"groups": [{**HAND, "items": [
        {"page_id": "agencies", "heading": CHOICE, "target_page_id": "clinics"},  # the ##
        {"page_id": "clinics", "heading": "תורים", "target_page_id": "costs"}]}]}, path(ws))
    result = check(ws, {"placement-1": [finding("S01.1.1", "costs"),  # its ### under it
                                        finding("S04.1", "costs")]})
    assert result["suggestions"]["left_out"] == {"its ## or a ### under it is listed whole": 1}
    write_json_file({"groups": [{**HAND, "items": [
        {"page_id": "agencies", "heading": "שאלות לסוכנות", "parent": CHOICE,
         "target_page_id": "clinics"}]}]}, path(ws))  # the ### listed whole
    ws.edit_page("agencies", "משפט על הבחירה.", f"משפט על הבחירה.[^{IDS[11]}]")  # due again
    result = check(ws, {"placement-1": [finding("S01.1", "costs")]})
    assert result["suggestions"]["left_out"] == {"its ## or a ### under it is listed whole": 1}


def test_items_with_the_owner_s_decision_stay_when_a_page_is_checked_again(
        ws: SectionWorkspace) -> None:
    check(ws, {"placement-1": [finding("S03.2", "hospital"), finding("S03.1", "hospital"),
                               finding("S04.1", "clinics")]})
    data = read_json_file(path(ws))
    moved, dismissed, plain = data["groups"][0]["items"]
    moved.update(status="moved", moved_to="hospital", moved_by=1)
    dismissed["status"] = "dismissed"
    write_json_file(data, path(ws))
    ws.edit_page("clinics", "## תורים", "## תורים בעבר")  # as if the section had left
    result = place(ws.root, ws.artifact, ws.plan_path, FakePlacer(), rebuild=True)
    assert result["pages_due"] == 4
    items = groups(ws)["placement-high"]
    assert [(item["heading"], item.get("status")) for item in items] == [
        ("תורים", "moved"), ("בדיקות", "dismissed")]  # the plain item of hospital is gone


def test_a_whole_section_with_sub_sections_goes_after_the_section_above_the_hint(
        ws: SectionWorkspace) -> None:
    ws.edit_page("costs", "משפט על תשלומים.", "משפט על תשלומים.\n\n### פריסה\n\nמשפט על פריסה.")
    check(ws, {"placement-1": [finding("S01.1", "costs", near="S02.2.1"),
                               finding("S03.2", "costs", near="S02.2.1")]})
    by_heading = {item["heading"]: item["place"] for item in groups(ws)["placement-high"]}
    assert by_heading[CHOICE] == {"at": "after", "heading": "תשלומים", "parent": None}
    assert by_heading["תורים"] == {"at": "after", "heading": "פריסה", "parent": "תשלומים"}


def test_naming_every_paragraph_of_a_section_with_nothing_under_it_moves_the_section(
        ws: SectionWorkspace) -> None:
    result = check(ws, {"placement-1": [finding("S03.2", "hospital", whole=False, paragraphs=[1],
                                                heading="תורים בבית החולים")]})
    assert result["usable"] == 1 and result["suggestions"]["items"] == 1
    (item,) = groups(ws)["placement-high"]
    assert item["heading"] == "תורים" and "blocks" not in item and "new_heading" not in item
