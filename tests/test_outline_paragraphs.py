"""The Outline page's paragraph moves and paragraph suggestions (``review_tool.tools.outline``)
on synthetic pages (``tests.section_fixtures``); no model."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from review_tool.tools.outline.suggestions import SuggestionsError, SuggestionsFile
from step_8_write_pages.paragraphs import block_id
from tests.pages_fixtures import IDS
from tests.test_outline_tool import CHOICE, Setup
from utils.json_io import read_json_file, write_json_file

PRICES = "מחירים"
OLD = f"משפט על מחירים.[^{IDS[5]}] הזכרה של סוכנות.[^{IDS[4]}]\n"
LIST = f"- פריט אחד.[^{IDS[9]}]\n- פריט שני."
NEW = OLD + f"\nהמחיר כולל:\n\n{LIST}\n\nסוף המחירים.\n"
RUN = [block_id("המחיר כולל:"), block_id(LIST)]


@pytest.fixture()
def setup(tmp_path: Path) -> Setup:
    setup = Setup(tmp_path)
    setup.ws.edit_page("costs", OLD, NEW)
    return setup


def _move(blocks: list[str], heading: str = "מה כלול", target: str = "clinics",
          **more: Any) -> dict[str, Any]:
    return {"source": "costs", "heading": PRICES, "parent": None, "target": target,
            "place": {"at": "last"}, "paragraph": {"blocks": blocks, "heading": heading}, **more}


def _item(blocks: list[str] | None = None, **more: Any) -> dict[str, Any]:
    item = {"page_id": "costs", "heading": PRICES, "target_page_id": "clinics", **more}
    return item if blocks is None else {**item, "blocks": blocks, "new_heading": "מה כלול"}


def _write(setup: Setup, *items: dict[str, Any]) -> None:
    write_json_file({"groups": [{"id": "ss-01", "title": "t", "why": "w", "items": list(items)}]},
                    setup.suggestions)


def test_a_section_lists_its_paragraphs_with_their_ids(setup: Setup) -> None:
    unit = setup.get("/unit", page_id="costs", heading=PRICES)
    assert [p["id"] for p in unit["paragraphs"]] == [
        block_id(OLD.strip()), *RUN, block_id("סוף המחירים.")]
    assert unit["paragraphs"][2] == {"id": RUN[1], "text": LIST, "words": 6, "claims": 1}
    assert unit["after"] == ""
    agencies = setup.get("/unit", page_id="agencies", heading=CHOICE)
    assert agencies["after"] == f"### שאלות לסוכנות\n\nמשפט על שאלות.[^{IDS[8]}]\n"
    assert setup.get("/unit", page_id="agencies")["paragraphs"] == []


def test_preview_move_and_undo_of_a_paragraph(setup: Setup) -> None:
    before = setup.ws.files(log=False)
    preview = setup.post("/preview", _move(RUN))
    assert preview["unit"].startswith("## מה כלול\n\nהמחיר כולל:")
    stored = setup.post("/move", _move(RUN, digest=preview["digest"]))
    clinics = next(p for p in setup.get("/outline")["pages"] if p["id"] == "clinics")
    assert clinics["sections"][-1]["heading"] == "מה כלול"
    last = setup.get("/outline")["last_move"]
    assert last["request"]["paragraph"] == {"blocks": RUN, "heading": "מה כלול"}
    setup.post("/undo", {"id": stored["id"]})
    assert setup.ws.files(log=False) == before


def test_a_refused_paragraph_move_says_why(setup: Setup) -> None:
    assert "a #" in setup.post("/preview", _move(RUN, heading="## א"), status=409)["detail"]
    assert "needs a heading" in setup.post("/preview", _move(RUN, heading=" "), status=409)["detail"]
    detail = setup.post("/preview", _move(RUN, heading="בדיקות"), status=409)["detail"]
    assert "already has a section «בדיקות»" in detail
    digest = setup.post("/preview", _move(RUN))["digest"]
    setup.ws.edit_page("costs", "המחיר כולל:", "המחיר כולל גם:")
    detail = setup.post("/move", _move(RUN, digest=digest), status=409)["detail"]
    assert "does not hold that paragraph as it reads now" in detail


def test_a_paragraph_suggestion_waits_marks_its_section_and_follows_the_move(setup: Setup) -> None:
    _write(setup, _item(RUN, note="n"), _item([block_id("סוף המחירים.")], target_page_id="hospital"))
    answer = setup.get("/outline")
    assert answer["suggestions"]["counts"]["waiting"] == 2
    costs = next(p for p in answer["pages"] if p["id"] == "costs")
    marks = costs["sections"][0]["marks"]
    assert [(m["blocks"], m["new_heading"], m["note"]) for m in marks] == [
        (RUN, "מה כלול", "n"), ([block_id("סוף המחירים.")], "מה כלול", None)]
    # dismiss and restore name the paragraph
    unit = {"page_id": "costs", "heading": PRICES}
    setup.post("/suggestions/dismiss", {**unit, "blocks": RUN})
    setup.post("/suggestions/dismiss", unit, status=404)  # no whole-section item
    assert setup.get("/outline")["suggestions"]["counts"]["dismissed"] == 1
    setup.post("/suggestions/restore", {**unit, "blocks": RUN})
    # moved under another heading and to another page: still the suggested paragraph
    digest = setup.post("/preview", _move(RUN, heading="אחר", target="hospital"))["digest"]
    stored = setup.post("/move", _move(RUN, heading="אחר", target="hospital", digest=digest))
    items = read_json_file(setup.suggestions)["groups"][0]["items"]
    assert (items[0]["status"], items[0]["moved_to"]) == ("moved", "hospital")
    assert "status" not in items[1]
    setup.post("/undo", {"id": stored["id"]})
    assert "status" not in read_json_file(setup.suggestions)["groups"][0]["items"][0]
    assert setup.get("/outline")["suggestions"]["counts"]["waiting"] == 2


def test_a_paragraph_changed_since_its_suggestion_is_unusable(setup: Setup) -> None:
    _write(setup, _item(RUN))
    setup.ws.edit_page("costs", "- פריט שני.", "- פריט שני, מתוקן.")
    item = setup.get("/outline")["suggestions"]["groups"][0]["items"][0]
    assert item["state"] == "unusable" and "does not hold that paragraph" in item["reason"]


def test_a_whole_section_suggestions_file_still_loads(setup: Setup) -> None:
    _write(setup, {"page_id": "agencies", "heading": CHOICE, "parent": None,
                   "target_page_id": "clinics", "place": {"at": "after", "heading": "בדיקות",
                                                          "parent": None}, "note": "n"})
    group = setup.get("/outline")["suggestions"]["groups"][0]
    assert group["items"][0]["state"] == "waiting" and group["items"][0]["blocks"] is None


@pytest.mark.parametrize(("items", "why"), [
    ([_item(), _item(RUN)], "whole-section item and paragraph items"),
    ([_item(RUN), _item(RUN[1:])], f"block {RUN[1]} .* is in more than one item"),
    ([{**_item(RUN), "new_heading": None}], "blocks without a new_heading"),
    ([{**_item(), "new_heading": "כותרת"}], "a new_heading without blocks"),
    ([{**_item(RUN), "new_heading": "## כותרת"}], "has a # in it"),
    ([_item(RUN), _item(RUN)], "listed more than once"),
])
def test_a_paragraph_item_that_cannot_be_is_refused(tmp_path: Path, items: list[dict[str, Any]],
                                                    why: str) -> None:
    path = tmp_path / "suggestions.json"
    write_json_file({"groups": [{"id": "g", "title": "t", "why": "w", "items": items}]}, path)
    with pytest.raises(SuggestionsError, match=why):
        SuggestionsFile(path).groups()


@pytest.mark.parametrize(("new_heading", "why"), [
    ("​‏﻿", "at least one letter or digit"), ("א ב", "a line break"),
])
def test_a_suggested_heading_with_nothing_to_read_or_two_lines_is_refused(
        tmp_path: Path, new_heading: str, why: str) -> None:
    path = tmp_path / "suggestions.json"
    write_json_file({"groups": [{"id": "g", "title": "t", "why": "w", "items": [
        {**_item(RUN), "new_heading": new_heading}]}]}, path)
    with pytest.raises(SuggestionsError, match=why):
        SuggestionsFile(path).groups()


def _store(setup: Setup, body: dict[str, Any]) -> dict[str, Any]:
    digest = setup.post("/preview", body)["digest"]
    return setup.post("/move", {**body, "digest": digest})


def _items(setup: Setup) -> list[dict[str, Any]]:
    return setup.get("/outline")["suggestions"]["groups"][0]["items"]


def test_a_sibling_that_loses_a_mark_to_a_move_keeps_its_suggestion(setup: Setup) -> None:
    # both paragraphs cite claim 9; moving the first takes 9's mark out of the second
    setup.ws.edit_page("costs", "סוף המחירים.", f"סוף המחירים.[^{IDS[9]}]")
    last = [block_id(f"סוף המחירים.[^{IDS[9]}]")]
    assert last == [block_id("סוף המחירים.")]
    _write(setup, _item(RUN), _item(last, target_page_id="hospital"))
    _store(setup, _move(RUN))
    assert [item["state"] for item in _items(setup)] == ["moved", "waiting"]
    stored = _store(setup, _move(last, heading="סוף", target="hospital"))
    assert stored["unit"] == "## סוף\n\nסוף המחירים.\n"
    assert [item["state"] for item in _items(setup)] == ["moved", "moved"]


def test_a_larger_move_marks_every_suggestion_it_carried_and_its_undo_only_those(
        setup: Setup) -> None:
    setup.ws.edit_page("costs", "סוף המחירים.", "סוף המחירים.\n\nפסקה אחרונה.")
    opening = [block_id(OLD.strip())]
    _write(setup, _item(RUN), _item(opening, target_page_id="hospital"))
    first = _store(setup, _move(opening, heading="פתיחה", target="hospital"))
    # the suggested run and the paragraph after it, to another page
    second = _store(setup, _move([*RUN, block_id("סוף המחירים.")], target="agencies"))
    stored = read_json_file(setup.suggestions)["groups"][0]["items"]
    assert [(i["status"], i["moved_to"], i["moved_by"]) for i in stored] == [
        ("moved", "agencies", second["id"]), ("moved", "hospital", first["id"])]
    setup.post("/undo", {"id": second["id"]})
    assert [item["state"] for item in _items(setup)] == ["waiting", "moved"]
    # the whole section carries its paragraph items
    whole = _store(setup, {"source": "costs", "heading": PRICES, "parent": None,
                           "target": "clinics", "place": {"at": "last"}})
    assert [item["moved_by"] for item in _items(setup)] == [whole["id"], first["id"]]
    setup.post("/undo", {"id": whole["id"]})
    assert [item["state"] for item in _items(setup)] == ["waiting", "moved"]


def test_a_section_moved_whole_carries_the_items_of_its_sub_sections(setup: Setup) -> None:
    _write(setup, {"page_id": "agencies", "heading": "שאלות לסוכנות", "parent": CHOICE,
                   "target_page_id": "hospital"})
    _store(setup, {"source": "agencies", "heading": CHOICE, "parent": None, "target": "costs",
                   "place": {"at": "last"}})
    assert (_items(setup)[0]["state"], _items(setup)[0]["moved_to"]) == ("moved", "costs")


def test_a_suggestion_part_of_which_was_moved_says_so(setup: Setup) -> None:
    _write(setup, _item(RUN))
    _store(setup, _move(RUN[:1]))
    item = _items(setup)[0]
    assert item["state"] == "unusable" and item["reason"].startswith("Part of it was moved: 1 of its 2")


def test_an_item_marked_moved_before_moved_by_is_set_back_by_its_undo(setup: Setup) -> None:
    stored = _store(setup, _move(RUN))
    _write(setup, _item(RUN, status="moved", moved_to="clinics"),
           _item([block_id("סוף המחירים.")], status="moved", moved_to="clinics"))
    setup.post("/undo", {"id": stored["id"]})
    assert [item["state"] for item in _items(setup)] == ["waiting", "moved"]
