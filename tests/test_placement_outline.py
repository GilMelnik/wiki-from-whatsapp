"""Step 9, what the placement check sends (``step_9_review.outline``): the units of a page with
their references, words and numbered paragraphs, the plan and headings every request holds, and
the cut of the pages into requests. Synthetic pages only."""

from __future__ import annotations

from typing import Any

import pytest

from step_8_write_pages.paragraphs import block_id
from step_9_review.outline import PLACEMENT_CONFIG, PlacementInput, first_sentence, units_of
from tests.plan_fixtures import make_plan

BODY = (
    "פתיח של הדף.[^g-00000001]\n\n"
    "## סעיף ראשון\n\n"
    "משפט ראשון של [[costs|עלויות]].[^g-00000002] משפט שני.\n\n"
    "- פריט אחד\n- פריט שני\n- פריט שלישי\n\n"
    "### תת סעיף\n\n"
    "טקסט של תת הסעיף בחמש מילים.\n\n"
    "## סעיף שני\n\n"
    "רק פסקה אחת כאן.\n"
)


def test_a_page_s_units_carry_references_words_and_numbered_paragraphs() -> None:
    first, sub, second = units_of("agencies", 3, BODY)
    assert [(u.ref, u.level, u.heading, u.parent) for u in (first, sub, second)] == [
        ("S03.1", 2, "סעיף ראשון", None), ("S03.1.1", 3, "תת סעיף", "סעיף ראשון"),
        ("S03.2", 2, "סעיף שני", None)]
    # its own words only (a list's marks count): the sub-section's words are not the section's
    assert (first.words, sub.words, second.words) == (15, 6, 4)
    assert first.blocks == (block_id("משפט ראשון של [[costs|עלויות]].[^g-00000002] משפט שני."),
                            block_id("- פריט אחד\n- פריט שני\n- פריט שלישי"))
    assert first.firsts == ("משפט ראשון של עלויות.", "פריט אחד (+2 more list items)")
    assert second.firsts == ("רק פסקה אחת כאן.",)


def test_a_long_first_sentence_is_cut(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(PLACEMENT_CONFIG, "sentence_words", 3)
    assert first_sentence("אחת שתיים שלוש ארבע חמש. ועוד.") == "אחת שתיים שלוש …"
    assert first_sentence("ראו [טקסט](https://example.org) כאן.") == "ראו טקסט כאן."


def _pages(*page_ids: str) -> dict[str, Any]:
    bodies = {"agencies": BODY, "costs": "פתיח.\n\n## מחירים\n\nמשפט על מחירים.\n",
              "clinics": "פתיח בלי סעיפים.\n", "hospital": "## לידה\n\nמשפט.\n"}
    return {page_id: {"body_md": bodies[page_id]} for page_id in page_ids}


def test_every_request_holds_the_whole_plan_every_heading_and_its_own_pages() -> None:
    wiki = PlacementInput(make_plan(), _pages("hospital", "agencies", "costs"))  # no clinics
    assert wiki.page_ids == ["agencies", "costs", "hospital"]  # the plan's order
    assert wiki.numbers == {"agencies": 1, "costs": 2, "hospital": 3}
    assert wiki.plan_text.split("\n")[:5] == [
        "category: לפני", "  category: בחירה", "    P01 | agencies | כותרת agencies",
        "      description: תיאור agencies", "      scope: מה שייך לעמוד agencies ומה לא."]
    assert "clinics" not in wiki.plan_text  # a page without text is not in the plan sent
    assert wiki.headings.split("\n")[:5] == [
        '<page number="P01" id="agencies">', "S01.1 ## סעיף ראשון", "S01.1.1 ### תת סעיף",
        "S01.2 ## סעיף שני", "</page>"]
    assert '<page number="P03" id="hospital">\nS03.1 ## לידה\n</page>' in wiki.headings
    user = wiki.user(("costs",))
    assert user.startswith(f"<plan>\n{wiki.plan_text}\n</plan>\n\n<headings>\n{wiki.headings}\n"
                           "</headings>\n\n<outline>\n")
    assert user.endswith("</outline>\n\nReturn the findings.")
    outline = user.split("<outline>\n")[1]
    assert outline.startswith('<page number="P02" id="costs" title="כותרת costs" words="3">\n'
                              "S02.1 ## מחירים (3 words)\n  p1 - משפט על מחירים.\n</page>")
    assert "P01" not in outline and "P03" not in outline


def test_a_section_shows_its_words_with_its_sub_sections() -> None:
    wiki = PlacementInput(make_plan(), _pages("agencies"))
    assert wiki.page_outline("agencies").split("\n") == [
        '<page number="P01" id="agencies" title="כותרת agencies" words="25">',
        "S01.1 ## סעיף ראשון (15 words; 21 with its sub-sections)",
        "  p1 - משפט ראשון של עלויות.",
        "  p2 - פריט אחד (+2 more list items)",
        "S01.1.1 ### תת סעיף (6 words)",
        "  p1 - טקסט של תת הסעיף בחמש מילים.",
        "S01.2 ## סעיף שני (4 words)",
        "  p1 - רק פסקה אחת כאן.",
        "</page>"]


def test_the_pages_are_cut_into_requests_in_the_plan_s_order(monkeypatch: pytest.MonkeyPatch) -> None:
    wiki = PlacementInput(make_plan(), _pages("agencies", "costs", "clinics", "hospital"))
    assert wiki.requests(["hospital", "agencies"]) == [("agencies", "hospital")]
    monkeypatch.setitem(PLACEMENT_CONFIG, "pages_per_request", 3)
    assert wiki.requests(wiki.page_ids) == [("agencies", "costs", "clinics"), ("hospital",)]
    assert wiki.requests([]) == []
