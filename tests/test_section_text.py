"""The text work of a section move (``step_8_write_pages.sections``), on synthetic bodies."""

from __future__ import annotations

import pytest

from step_8_write_pages.sections import (
    Place,
    SectionError,
    UnitRef,
    find_unit,
    inserted,
    outline,
    shifted,
    strip_marks,
    subsections,
    unit_text,
    unlinked,
    without_unit,
)

BODY = ("פתיח.[^g-00000001]\n\n"
        "## א\n\nטקסט א.\n\n### א1\n\nטקסט א1.\n\n#### פרט\n\nעוד.\n\n### א2\n\nטקסט א2.\n\n"
        "## ב\n\nטקסט ב.\n\n```\n## לא כותרת\n```\n")
TARGET = "פתיח יעד.\n\n## ג\n\nטקסט ג.\n\n### ג1\n\nטקסט ג1.\n\n## ד\n\nטקסט ד.\n"


def test_outline_names_each_section_by_heading_and_parent() -> None:
    sections = outline(BODY)
    assert [(s.level, s.heading, s.parent) for s in sections] == [
        (2, "א", None), (3, "א1", "א"), (3, "א2", "א"), (2, "ב", None)]
    unit = find_unit(BODY, UnitRef("א"))
    assert [s.heading for s in subsections(BODY, unit)] == ["א1", "א2"]
    assert unit_text(BODY, find_unit(BODY, UnitRef("א1", "א"))) == (
        "### א1\n\nטקסט א1.\n\n#### פרט\n\nעוד.\n")
    assert "## לא כותרת" in unit_text(BODY, find_unit(BODY, UnitRef("ב")))  # code is text


def test_a_missing_or_doubled_section_is_refused() -> None:
    with pytest.raises(SectionError, match="no section"):
        find_unit(BODY, UnitRef("א1"))  # a ### is named with its ##
    with pytest.raises(SectionError, match="2 sections"):
        find_unit(BODY + "\n## ב\n\nעוד ב.\n", UnitRef("ב"))


def test_taking_a_unit_out_leaves_the_rest_as_written() -> None:
    assert without_unit(BODY, find_unit(BODY, UnitRef("א"))) == (
        "פתיח.[^g-00000001]\n\n## ב\n\nטקסט ב.\n\n```\n## לא כותרת\n```\n")
    assert without_unit(BODY, find_unit(BODY, UnitRef("א1", "א"))).startswith(
        "פתיח.[^g-00000001]\n\n## א\n\nטקסט א.\n\n### א2\n")


@pytest.mark.parametrize(("place", "expected", "level"), [
    (Place("first"), "פתיח יעד.\n\n## ס\n\nס.\n\n## ג", 2),
    (Place("last"), "טקסט ד.\n\n## ס\n\nס.\n", 2),
    (Place("after", "ג"), "טקסט ג1.\n\n## ס\n\nס.\n\n## ד", 2),
    (Place("after", "ג1", "ג"), "טקסט ג1.\n\n### ס\n\nס.\n\n## ד", 3),
    (Place("start_of", "ג"), "טקסט ג.\n\n### ס\n\nס.\n\n### ג1", 3),
    (Place("end_of", "ג"), "טקסט ג1.\n\n### ס\n\nס.\n\n## ד", 3),
])
def test_each_place_puts_the_unit_at_its_level(place: Place, expected: str, level: int) -> None:
    for unit in ("## ס\n\nס.\n", "### ס\n\nס.\n"):
        body, moved = inserted(TARGET, unit, int(unit.index(" ")), False, place)
        assert expected in body
        assert moved.startswith("#" * level + " ס")
        assert body.endswith("\n") and "\n\n\n" not in body


def test_a_section_with_sub_sections_cannot_become_one() -> None:
    unit = unit_text(BODY, find_unit(BODY, UnitRef("א")))
    with pytest.raises(SectionError, match="sub-sections"):
        inserted(TARGET, unit, 2, True, Place("end_of", "ג"))
    body, moved = inserted(TARGET, unit, 2, True, Place("last"))
    assert moved == unit and body.endswith(unit)
    with pytest.raises(SectionError, match="start or the end of a ## section"):
        inserted(TARGET, "### ס\n", 3, False, Place("end_of", "ג1", "ג"))


def test_headings_shift_together() -> None:
    assert shifted("### א\n\nטקסט.\n\n#### ב\n", -1) == "## א\n\nטקסט.\n\n### ב\n"
    assert shifted("## א\n```\n## קוד\n```\n", 1) == "### א\n```\n## קוד\n```\n"


def test_links_to_one_page_become_plain_text() -> None:
    text = "ראו [[costs|עלויות]], [[costs]], [[clinics|מרפאות]] ו[[label:costs|תווית]]."
    plain, count = unlinked(text, "costs", lambda link: "כותרת העלויות" if not link.text else None)
    assert plain == "ראו עלויות, כותרת העלויות, [[clinics|מרפאות]] ו[[label:costs|תווית]]."
    assert count == 2


def test_only_the_marks_of_the_moved_claims_go_every_word_stays() -> None:
    a, b = "[^g-0000000a]", "[^g-0000000b]"
    body = (f"פתיח.{a} רק המועבר.{b} סוף הפתיח.{a}\n\n"
            f"## א\n\nמשפט מעורב.{b}{a}\n\n"
            f"- פריט אחד.{b}\n- פריט שני.{a} ועוד.{b}\n\n"
            f"כתובת www.example.co.il ומייל info@example.com לפרטים.{b} סוף.\n\n"
            f"סימן רחוק מהנקודה {b}. ועוד משפט.{a}\n")
    out, changes = strip_marks(body, {"g-0000000b"})
    assert out == (f"פתיח.{a} רק המועבר. סוף הפתיח.{a}\n\n"
                   f"## א\n\nמשפט מעורב.{a}\n\n"
                   f"- פריט אחד.\n- פריט שני.{a} ועוד.\n\n"
                   "כתובת www.example.co.il ומייל info@example.com לפרטים. סוף.\n\n"
                   f"סימן רחוק מהנקודה. ועוד משפט.{a}\n")
    assert out.replace(a, "").split() == body.replace(a, "").replace(f" {b}", "").replace(
        b, "").split()  # the same words, in the same order
    assert [(c.before, c.after, c.unreferenced) for c in changes] == [
        (f"רק המועבר.{b}", "רק המועבר.", True),
        (f"משפט מעורב.{b}{a}", f"משפט מעורב.{a}", False),
        (f"פריט אחד.{b}", "פריט אחד.", True),
        (f"ועוד.{b}", "ועוד.", True),
        (f"כתובת www.example.co.il ומייל info@example.com לפרטים.{b}",
         "כתובת www.example.co.il ומייל info@example.com לפרטים.", True),
        (f"סימן רחוק מהנקודה {b}.", "סימן רחוק מהנקודה.", True),
    ]
