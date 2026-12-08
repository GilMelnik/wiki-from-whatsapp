"""The text work of a paragraph move (``step_8_write_pages.paragraphs``), on synthetic bodies."""

from __future__ import annotations

import hashlib

import pytest

from step_8_write_pages.paragraphs import (
    Paragraph,
    block_id,
    checked_heading,
    find_run,
    own_blocks,
    taken,
)
from step_8_write_pages.sections import (
    Place,
    SectionError,
    UnitRef,
    find_unit,
    inserted,
    strip_marks,
    unit_text,
)

BODY = ("פתיח.\n\n"
        "## א\n\nפסקה ראשונה.[^g-0000000a]\nשורה שנייה שלה.\n\nלפני הרשימה:\n\n"
        "- פריט אחד.[^g-0000000b]\n- פריט שני.\n\n```\nקוד\n\nעוד קוד\n```\n\n"
        "### א1\n\nטקסט א1.\n\n"
        "## ב\n\nרק פסקה אחת.\n\n"
        "## ג\n\nפסקה של ג.\n\n#### פרט\n\nעוד.\n")


def _ids(heading: str, parent: str | None = None) -> list[str]:
    return [block.id for block in own_blocks(BODY, find_unit(BODY, UnitRef(heading, parent)))]


def test_a_units_own_text_is_cut_into_blocks_at_empty_lines() -> None:
    unit = find_unit(BODY, UnitRef("א"))
    texts = [block.text for block in own_blocks(BODY, unit)]
    assert texts == ["פסקה ראשונה.[^g-0000000a]\nשורה שנייה שלה.", "לפני הרשימה:",
                     "- פריט אחד.[^g-0000000b]\n- פריט שני.", "```\nקוד\n\nעוד קוד\n```"]
    assert all(BODY[block.start:block.end] == block.text for block in own_blocks(BODY, unit))
    # the own text ends at the first sub-heading of any level
    assert [block.text for block in own_blocks(BODY, find_unit(BODY, UnitRef("ג")))] == [
        "פסקה של ג."]
    assert [block.text for block in own_blocks(BODY, find_unit(BODY, UnitRef("א1", "א")))] == [
        "טקסט א1."]


def test_a_block_is_named_by_the_sha1_of_its_words() -> None:
    text = "לפני הרשימה:"
    assert block_id(text) == "p-" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]
    assert _ids("א")[1] == block_id(text)
    assert block_id(text + " ") != block_id(text)
    assert block_id("לפני הרשימה.") != block_id(text)
    # the marks are not part of the id: it stays when a move takes some of them out
    a, b = "[^g-0000000a]", "[^g-0000000b]"
    marked = f"משפט.{a}{b} ועוד אחד {b}. ושלישי.{a}"
    assert block_id(marked) == block_id("משפט. ועוד אחד. ושלישי.")
    for gone in ({"g-0000000a"}, {"g-0000000b"}):
        assert block_id(strip_marks(marked, gone)[0]) == block_id(marked)


def test_a_run_of_blocks_is_found_only_as_written_next_to_each_other() -> None:
    unit = find_unit(BODY, UnitRef("א"))
    ids = _ids("א")
    start, end = find_run(BODY, unit, (ids[1], ids[2]))
    assert BODY[start:end] == "לפני הרשימה:\n\n- פריט אחד.[^g-0000000b]\n- פריט שני."
    changed = BODY.replace("פריט שני.", "פריט שני, מתוקן.")
    with pytest.raises(SectionError, match="does not hold that paragraph as it reads now"):
        find_run(changed, find_unit(changed, UnitRef("א")), (ids[1], ids[2]))
    with pytest.raises(SectionError, match="not next to each other"):
        find_run(BODY, unit, (ids[0], ids[2]))
    with pytest.raises(SectionError, match="not next to each other"):
        find_run(BODY, unit, (ids[2], ids[1]))
    with pytest.raises(SectionError, match="does not hold"):  # a block of a sub-section
        find_run(BODY, unit, (_ids("א1", "א")[0],))
    doubled = BODY.replace("## ב\n\nרק פסקה אחת.", "## ב\n\nרק פסקה אחת.\n\nרק פסקה אחת.")
    with pytest.raises(SectionError, match="holds that text 2 times"):
        find_run(doubled, find_unit(doubled, UnitRef("ב")), (_ids("ב")[0],))


def test_a_paragraph_that_is_all_of_a_units_text_is_refused() -> None:
    with pytest.raises(SectionError, match="move the whole section instead"):
        find_run(BODY, find_unit(BODY, UnitRef("ב")), tuple(_ids("ב")))
    # all of the own text, with a sub-section (or a #### heading) still under the heading
    assert find_run(BODY, find_unit(BODY, UnitRef("א")), tuple(_ids("א")))
    assert find_run(BODY, find_unit(BODY, UnitRef("ג")), tuple(_ids("ג")))


@pytest.mark.parametrize(("heading", "why"), [
    ("  ", "needs a heading"), ("\u200b\u200f\ufeff", "at least one letter or digit"),
    ("\u200f - \u200f", "at least one letter or digit"),
    ("שורה\nשנייה", "line break"), ("שורה\u2028שנייה", "line break"),
    ("שורה\u2029שנייה", "line break"), ("שורה\x85שנייה", "line break"),
    ("שורה\x0bשנייה", "line break"), ("שורה\x0cשנייה", "line break"),
    ("שורה\x1cשנייה", "line break"), ("שורה\x1eשנייה", "line break"), ("## כותרת", "a #"),
    ("כותרת[^g-0000000a]", "reference mark"), ("ראו [[costs|עלויות]]", "wiki link"),
])
def test_a_heading_is_one_line_of_plain_text(heading: str, why: str) -> None:
    with pytest.raises(SectionError, match=why):
        checked_heading(heading)
    with pytest.raises(SectionError, match=why):
        Paragraph(("p-0",), heading)


def test_what_a_paragraph_move_takes_and_where_it_arrives() -> None:
    unit = find_unit(BODY, UnitRef("א"))
    ids = _ids("א")
    paragraph = Paragraph((ids[1], ids[2]), "  מה ברשימה  ")
    assert paragraph.heading == "מה ברשימה"
    part = taken(BODY, unit, paragraph)
    assert part.text == "## מה ברשימה\n\nלפני הרשימה:\n\n- פריט אחד.[^g-0000000b]\n- פריט שני.\n"
    assert (part.level, part.has_subsections, part.heading) == (2, False, "מה ברשימה")
    assert part.rest == BODY.replace(
        "לפני הרשימה:\n\n- פריט אחד.[^g-0000000b]\n- פריט שני.\n\n", "")
    target = "פתיח יעד.\n\n## ד\n\nטקסט ד.\n"
    body, moved = inserted(target, part.text, part.level, part.has_subsections,
                           Place("end_of", "ד"))
    assert moved.startswith("### מה ברשימה\n\nלפני הרשימה:")
    assert body == target + "\n" + moved
    # a unit move takes what it always took
    whole = taken(BODY, unit, None)
    assert whole.text == unit_text(BODY, unit) and whole.has_subsections and whole.heading == "א"
