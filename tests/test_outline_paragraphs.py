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
