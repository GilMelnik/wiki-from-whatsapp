"""The highlights of a move preview (``review_tool.tools.outline.highlights``) and the text
positions they are built on (``sections.mark_changes``, ``sections.arrival_span``,
``paragraphs.blocks_in``), on synthetic pages; no model."""

from __future__ import annotations

from pathlib import Path

import pytest

from review_tool.tools.outline.highlights import (
    ARRIVES,
    OPEN,
    BARE,
    CHANGED,
    GONE,
    LEAVES,
    LOSES,
    SAME,
    UNLINKED,
    marked_sentence,
    plain,
    wrapped,
)
from step_8_write_pages.paragraphs import blocks_in
from step_8_write_pages.sections import Place, SentenceChange, arrival_span, inserted, mark_changes, strip_marks
from tests.pages_fixtures import IDS
from tests.test_outline_paragraphs import PRICES, RUN, _move
from tests.test_outline_tool import CHOICE, Setup
from tests.test_outline_tool import _move as _section_move

TARGET = "פתיח יעד.\n\n## ג\n\nטקסט ג.\n\n### ג1\n\nטקסט ג1.\n\n## ד\n\nטקסט ד.\n"
MARKED = ("פתיח.[^g-00000001] שני.[^g-00000002]\n\n"
          "- פריט.[^g-00000002][^g-00000003] ועוד.\n"
          "> ציטוט.[^g-00000002]\n")


def mark(claim: int) -> str:
    return f"[^{IDS[claim]}]"


def test_each_sentence_that_loses_a_mark_is_found_where_it_stands() -> None:
    changes = mark_changes(MARKED, {"g-00000002"})
    assert [MARKED[start:end] for start, end, _ in changes] == [
        "שני.[^g-00000002]", "פריט.[^g-00000002][^g-00000003]", "> ציטוט.[^g-00000002]"]
    assert [change.before for _, _, change in changes] == [MARKED[s:e] for s, e, _ in changes]
    assert [change for _, _, change in changes] == strip_marks(MARKED, {"g-00000002"})[1]


@pytest.mark.parametrize("place", [
    Place("first"), Place("last"), Place("after", "ג"), Place("after", "ג1", "ג"),
    Place("start_of", "ד"), Place("end_of", "ג")], ids=lambda place: f"{place.at}-{place.heading}")
def test_the_arrival_span_is_where_the_moved_text_reads(place: Place) -> None:
    body, moved = inserted(TARGET, "### נכנס\n\nטקסט חדש.\n", 3, False, place)
    start, end = arrival_span(TARGET, moved, place)
    assert body[start:end] == moved.strip("\n")
    assert body[end] == "\n"


def test_blocks_are_cut_at_blank_lines() -> None:
    assert [block.text for block in blocks_in(TARGET, 0, len(TARGET))][:3] == [
        "פתיח יעד.", "## ג", "טקסט ג."]


def test_a_section_move_marks_what_leaves_what_arrives_and_the_sentences_that_change(
        tmp_path: Path) -> None:
    setup = Setup(tmp_path)
    preview = setup.post("/preview", _section_move())
    source, target = preview["highlights"]["agencies"], preview["highlights"]["clinics"]
    assert [part["kind"] for part in source] == [CHANGED, LEAVES, SAME, CHANGED]
    lead, leaves, _, summary = (part["text"] for part in source)
    # the lead's second sentence is left without a mark; the summary's keeps one of its two
    assert lead == f"פתיח על סוכנויות.{mark(0)} " + wrapped(BARE, "עוד על הבחירה." + wrapped(GONE, mark(4)))
    assert summary == wrapped(LOSES, "סיכום של הבחירה והפתיח." + wrapped(GONE, mark(4)) + mark(0))
    assert leaves.startswith(f"## {CHOICE}\n\n") and leaves.endswith(f"משפט על שאלות.{mark(8)}")
    assert [part["kind"] for part in target][-1] == ARRIVES
    arrives = target[-1]["text"]
    assert "ראו גם " + wrapped(UNLINKED, "מרפאות") + " ו[[costs|עלויות]]" in arrives
    assert plain(arrives) == preview["unit"].strip("\n")
    assert plain("\n\n".join(part["text"] for part in target)) + "\n" == (
        preview["pages"]["clinics"]["after"])


def test_a_paragraph_move_marks_its_run_and_its_new_heading_at_its_place(tmp_path: Path) -> None:
    setup = Setup(tmp_path)
    setup.ws.edit_page("costs", f"משפט על מחירים.[^{IDS[5]}] הזכרה של סוכנות.[^{IDS[4]}]\n",
                       f"משפט על מחירים.[^{IDS[5]}] הזכרה של סוכנות.[^{IDS[4]}]\n"
                       f"\nהמחיר כולל:\n\n- פריט אחד.[^{IDS[9]}]\n- פריט שני.\n\nסוף המחירים.\n")
    body = _move(RUN, heading="מה כלול", place={"at": "end_of", "heading": "בדיקות"})
    preview = setup.post("/preview", body)
    source, target = preview["highlights"]["costs"], preview["highlights"]["clinics"]
    kinds = [part["kind"] for part in source]
    assert kinds.count(LEAVES) == 1
    leaves = source[kinds.index(LEAVES)]
    assert leaves["text"] == f"המחיר כולל:\n\n- פריט אחד.[^{IDS[9]}]\n- פריט שני."
    assert source[kinds.index(LEAVES) - 2]["text"] == f"## {PRICES}"
    assert source[kinds.index(LEAVES) + 1]["text"] == "סוף המחירים."
    names = [part["text"] for part in target]
    arrives = names.index(next(part["text"] for part in target if part["kind"] == ARRIVES))
    assert names[arrives].startswith("### מה כלול\n\nהמחיר כולל:")
    assert names[arrives - 2:arrives] == ["## בדיקות", f"משפט על בדיקות.[^{IDS[6]}]"]
    assert names[arrives + 1] == "## תורים"


@pytest.mark.parametrize("line", [
    "## כותרת.[^g-00000002]", "#### כותרת.[^g-00000002]", "- פריט.[^g-00000002]",
    "> - פריט.[^g-00000002]", "1. פריט.[^g-00000002]"])
def test_a_line_s_heading_list_or_quote_marker_stays_outside_the_change(line: str) -> None:
    lead, _, rest = line.partition(" ")
    if lead == ">":
        lead, rest = "> -", rest.removeprefix("- ")
    change = SentenceChange(line, "", True)
    marked = marked_sentence(line, change, {"g-00000002"}, line_start=True)
    assert marked == f"{lead} " + wrapped(BARE, rest.removesuffix("[^g-00000002]")
                                          + wrapped(GONE, "[^g-00000002]"))
    # in the middle of a line nothing is a marker
    assert marked_sentence("- א.[^g-00000002]", change, {"g-00000002"}, line_start=False).startswith(
        wrapped(BARE, "- א.")[:3])


def test_a_heading_that_cites_a_moved_claim_stays_a_heading(tmp_path: Path) -> None:
    setup = Setup(tmp_path)
    setup.ws.edit_page("agencies", "## סיכום\n", f"## סיכום{mark(4)}\n")
    source = setup.post("/preview", _section_move())["highlights"]["agencies"]
    heading = next(part["text"] for part in source if plain(part["text"]).startswith("## סיכום"))
    assert heading == "## " + wrapped(BARE, "סיכום" + wrapped(GONE, mark(4)))


def test_a_page_that_holds_the_mark_characters_gets_no_highlights(tmp_path: Path) -> None:
    setup = Setup(tmp_path)
    setup.ws.edit_page("agencies", "פתיח על סוכנויות.", f"פתיח {OPEN}Bעל סוכנויות.")
    preview = setup.post("/preview", _section_move())
    assert preview["highlights"] is None and preview["digest"]
