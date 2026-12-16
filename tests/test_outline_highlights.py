"""The highlights of a move preview (``review_tool.tools.outline.highlights``) and the text
positions they are built on (``sections.mark_changes``, ``sections.arrival_span``,
``paragraphs.blocks_in``), on synthetic pages; no model."""

from __future__ import annotations

from pathlib import Path

import pytest

from page_engine.fixes.fix import FixMisfit, edited_body
from page_engine.model.paragraphs import blocks_in
from page_engine.model.sections import (
    Place,
    SentenceChange,
    arrival_span,
    inserted,
    mark_changes,
    strip_marks,
)
from review_tool.tools.outline.highlights import (
    ADDED,
    ARRIVES,
    BARE,
    CHANGED,
    CLOSE,
    CONTEXT,
    GONE,
    LEAVES,
    LOSES,
    OPEN,
    REMOVED,
    SAME,
    UNLINKED,
    marked_sentence,
    plain,
    wrapped,
)
from review_tool.tools.outline.fix_highlights import fix_passages
from tests.pages_fixtures import IDS
from tests.test_outline_paragraphs import PRICES, RUN, _move
from tests.test_outline_tool import CHOICE, Setup, _move as _section_move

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


# A proposed fix's passages (``fix_passages``): a made-up page of eight blocks.
PAGE = ("פתיח ראשון של הדף.\n\n"
        "פתיח שני של הדף.\n\n"
        "## סעיף [[costs|עלויות]]\n\n"
        "פסקה ראשונה בסעיף עם כמה מילים.[^g-00000001]\n\n"
        "פסקה שנייה בסעיף.\n\n"
        "### תת סעיף\n\n"
        "- פריט אחד\n- פריט שני\n\n"
        "פסקה בתת הסעיף.\n\n"
        "## סעיף אחרון\n\n"
        "פסקה אחרונה ראשונה.\n\n"
        "פסקה אחרונה של הדף.\n")
FIRST, SECOND = "פסקה ראשונה בסעיף עם כמה מילים.[^g-00000001]", "פסקה שנייה בסעיף."
LIST, SUB = "- פריט אחד\n- פריט שני", "פסקה בתת הסעיף."
SECTION, SUBSECTION = ["סעיף עלויות"], ["סעיף עלויות", "תת סעיף"]


def _blocks(text: str) -> list[str]:
    return [block.text for block in blocks_in(text, 0, len(text))]


def _drawn(edits: list[tuple[str, str]], body: str = PAGE) -> list[tuple[list[str], list[tuple[str, str]]]]:
    """The passages of a fix of ``edits`` as ``(where, [(kind, text)])``, the change marks
    written ``[-…]`` / ``[+…]``; each passage checked to read, marks out, as the page's blocks
    before the fix (what it adds left out) and after it (what it takes out left out)."""
    found = fix_passages(body, [{"old": old, "new": new} for old, new in edits],
                         lambda link: link.text)
    assert found["undrawn"] == []
    after = body
    for old, new in edits:
        after = after.replace(old, new)
    shown = []
    for passage in found["passages"]:
        text = "\n\n".join(part["text"] for part in passage["parts"])
        for version, page in ((plain(text, ADDED), body), (plain(text, REMOVED), after)):
            assert "\n\n".join(_blocks(version)) in "\n\n".join(_blocks(page))
        shown.append((passage["where"], [
            (part["kind"], part["text"].replace(f"{OPEN}{REMOVED}", "[-")
             .replace(f"{OPEN}{ADDED}", "[+").replace(CLOSE, "]")) for part in passage["parts"]]))
    return shown


def test_a_few_words_changed_show_their_whole_paragraph_and_one_around() -> None:
    assert _drawn([("כמה מילים", "מעט מילים")]) == [(SECTION, [
        (CONTEXT, "פתיח שני של הדף.\n\n## סעיף [[costs|עלויות]]"),
        (CHANGED, "פסקה ראשונה בסעיף עם [-כמה][+מעט] מילים.[^g-00000001]"),
        (CONTEXT, SECOND)])]


def test_a_sentence_added_at_a_paragraph_s_end() -> None:
    assert _drawn([(SECOND, SECOND + " משפט חדש.")]) == [(SECTION, [
        (CONTEXT, FIRST), (CHANGED, "פסקה שנייה בסעיף.[+ משפט חדש.]"),
        (CONTEXT, f"### תת סעיף\n\n{LIST}")])]


def test_a_new_paragraph_and_a_new_sub_section_with_its_heading() -> None:
    assert _drawn([(SECOND, SECOND + "\n\nפסקה חדשה.")])[0][1][1] == (CHANGED, "[+פסקה חדשה.]")
    new_sub = _drawn([(SUB, SUB + "\n\n### תת חדש\n\nטקסט חדש.")])
    assert new_sub == [(SECTION, [
        (CONTEXT, SUB), (CHANGED, "### [+תת חדש]\n\n[+טקסט חדש.]"),
        (CONTEXT, "## סעיף אחרון\n\nפסקה אחרונה ראשונה.")])]


def test_a_paragraph_and_a_whole_section_deleted() -> None:
    assert _drawn([(SECOND + "\n\n", "")]) == [(SECTION, [
        (CONTEXT, FIRST), (CHANGED, "[-פסקה שנייה בסעיף.]"), (CONTEXT, f"### תת סעיף\n\n{LIST}")])]
    assert _drawn([("\n\n## סעיף אחרון\n\nפסקה אחרונה ראשונה.\n\nפסקה אחרונה של הדף.", "")]) == [
        (["סעיף אחרון"], [(CONTEXT, SUB), (CHANGED, "## [-סעיף אחרון]\n\n[-פסקה אחרונה ראשונה.]"
                                                    "\n\n[-פסקה אחרונה של הדף.]")])]


def test_a_reworded_heading_stands_under_itself() -> None:
    assert _drawn([("### תת סעיף", "### תת סעיף חדש")]) == [(SUBSECTION, [
        (CONTEXT, SECOND), (CHANGED, "### תת סעיף[+ חדש]"), (CONTEXT, LIST)])]


def test_an_item_added_to_and_taken_from_a_list_and_a_list_as_context() -> None:
    assert _drawn([("- פריט שני", "- פריט שני\n- פריט שלישי")]) == [(SUBSECTION, [
        (CONTEXT, SECOND + "\n\n### תת סעיף"),
        (CHANGED, "- פריט אחד\n- פריט שני\n- [+פריט שלישי]"), (CONTEXT, SUB)])]
    assert _drawn([("- פריט אחד\n", "")])[0][1][1] == (CHANGED, "- [-פריט אחד]\n- פריט שני")
    assert _drawn([(SUB, "פסקה אחרת.")])[0][1][0] == (CONTEXT, LIST)


def test_one_edit_that_spans_two_paragraphs() -> None:
    assert _drawn([(f"{FIRST}\n\n{SECOND}", f"{FIRST} עוד.\n\nפסקה שנייה ושונה.")]) == [(SECTION, [
        (CONTEXT, "פתיח שני של הדף.\n\n## סעיף [[costs|עלויות]]"),
        (CHANGED, f"{FIRST}[+ עוד.]\n\nפסקה שנייה [-בסעיף.][+ושונה.]"),
        (CONTEXT, f"### תת סעיף\n\n{LIST}")])]
    joined = _drawn([(f"מילים.[^g-00000001]\n\n{SECOND}", "מילים.[^g-00000001] ועוד.")])
    # two paragraphs become one: they go whole, the new one comes whole
    assert joined[0][1][1] == (CHANGED, f"[-{FIRST}]\n\n[-{SECOND}]\n[+{FIRST} ועוד.]")


def test_the_first_and_the_last_paragraph_and_the_opening() -> None:
    assert _drawn([("פתיח ראשון", "פתיח ראשי")]) == [([], [
        (CHANGED, "פתיח [-ראשון][+ראשי] של הדף."), (CONTEXT, "פתיח שני של הדף.")])]
    assert _drawn([("פסקה אחרונה של הדף.", "סוף.")]) == [(["סעיף אחרון"], [
        (CONTEXT, "פסקה אחרונה ראשונה."), (CHANGED, "[-פסקה אחרונה של הדף.][+סוף.]")])]
    # a change under a heading at the page's start: the heading is its only context
    assert _drawn([("טקסט.", "טקסט אחר.")], "## כותרת\n\nטקסט.\n") == [(["כותרת"], [
        (CONTEXT, "## כותרת"), (CHANGED, "[-טקסט.][+טקסט אחר.]")])]


def test_a_new_section_stands_where_the_section_before_it_ends() -> None:
    assert _drawn([("פסקה אחרונה של הדף.", "פסקה אחרונה של הדף.\n\n## סעיף חדש\n\nטקסט.")]) == [
        (["סעיף אחרון"], [(CONTEXT, "פסקה אחרונה של הדף."),
                          (CHANGED, "## [+סעיף חדש]\n\n[+טקסט.]")])]


def test_edits_close_together_are_one_passage_and_far_apart_two_in_page_order() -> None:
    same = _drawn([("כמה", "מעט"), ("בסעיף עם", "בסעיף, עם")])
    assert len(same) == 1 and same[0][1][1] == (
        CHANGED, "פסקה ראשונה [-בסעיף][+בסעיף,] עם [-כמה][+מעט] מילים.[^g-00000001]")
    neighbours = _drawn([(SECOND, "פסקה שנייה."), ("כמה", "מעט")])
    assert [kind for kind, _ in neighbours[0][1]] == [CONTEXT, CHANGED, CONTEXT]
    assert len(neighbours) == 1 and "\n\n" in neighbours[0][1][1][1]
    # one's context is the other's changed paragraph, or one paragraph lies between them
    assert len(_drawn([(FIRST, "פסקה."), (LIST, "- פריט")])) == 1
    far = _drawn([("פסקה אחרונה של הדף.", "סוף."), ("פתיח ראשון", "פתיח ראשי")])
    assert [where for where, _ in far] == [[], ["סעיף אחרון"]]


def test_an_edit_that_cannot_be_drawn_is_left_for_the_fallback() -> None:
    edits = [{"old": "אין כזה", "new": "x"}, {"old": "פסקה", "new": "x"},
             {"old": SECOND, "new": SECOND}, {"old": "כמה מילים", "new": "מילים"},
             {"old": "מילים.", "new": "x"}]
    found = fix_passages(PAGE, edits, lambda link: None)
    assert found["undrawn"] == [{"old": "אין כזה", "new": "x", "found": False},
                                {"old": "פסקה", "new": "x", "found": False},
                                {"old": SECOND, "new": SECOND, "found": True},
                                {"old": "מילים.", "new": "x", "found": True}]
    assert len(found["passages"]) == 1
    marked = fix_passages(PAGE.replace("פתיח ראשון", f"פתיח {OPEN}"), edits[3:4], lambda link: None)
    assert marked == {"passages": [], "undrawn": [{"old": "כמה מילים", "new": "מילים", "found": True}]}


NEW_PARAGRAPH = ("מילים.[^g-00000001]", "מילים.[^g-00000001]\n\nפסקה חדשה.")


def test_two_edits_on_one_line_one_breaking_it_are_drawn_together_as_the_fix_applies_them() -> None:
    """An edit that changes a line break is drawn as whole lines; another edit the fix applies
    on the same line is drawn with it, never left undrawn for an overlap the fix does not see."""
    for edits in ([("כמה", "מעט"), NEW_PARAGRAPH], [NEW_PARAGRAPH, ("כמה", "מעט")]):
        assert _drawn(edits) == [(SECTION, [
            (CONTEXT, "פתיח שני של הדף.\n\n## סעיף [[costs|עלויות]]"),
            (CHANGED, "[-פסקה ראשונה בסעיף עם כמה מילים.[^g-00000001]]\n"
                      "[+פסקה ראשונה בסעיף עם מעט מילים.[^g-00000001]]\n\n[+פסקה חדשה.]"),
            (CONTEXT, SECOND)])]


@pytest.mark.parametrize("edits", [
    [("כמה", "מעט"), NEW_PARAGRAPH],
    [NEW_PARAGRAPH, ("כמה", "מעט")],
    [("כמה", "מעט"), ("בסעיף עם", "בסעיף, עם")],
    [("כמה מילים", "מילים"), ("מילים.", "x")],
    [(SECOND, "פסקה שנייה."), (f"{FIRST}\n\n{SECOND}", "פסקה.")],
])
def test_an_edit_is_drawn_exactly_when_the_fix_applies_it(edits: list[tuple[str, str]]) -> None:
    as_dicts = [{"old": old, "new": new} for old, new in edits]
    undrawn = fix_passages(PAGE, as_dicts, lambda link: None)["undrawn"]
    try:
        edited_body(PAGE, as_dicts)
    except FixMisfit as exc:
        assert exc.args[0] == "two of its edits touch the same text"
        assert undrawn and all(edit["found"] for edit in undrawn)
    else:
        assert undrawn == []
