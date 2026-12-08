"""Step 9, the code check of an answer (``step_9_review.prompt.checked``): every finding is kept,
resolved against the wiki, with the problem that keeps it from being a suggestion; and the
instructions and schema sent. Synthetic pages only."""

from __future__ import annotations

from typing import Any

import pytest

from step_9_review.outline import PLACEMENT_CONFIG, PlacementInput
from step_9_review.prompt import SCHEMA, SYSTEM, checked
from tests.placement_support import finding
from tests.plan_fixtures import make_plan

AGENCIES = (
    "פתיח.\n\n"
    "## סעיף ראשון\n\n"
    "פסקה אחת.\n\n"
    "פסקה שתיים.\n\n"
    "פסקה שלוש.\n\n"
    "### תת סעיף\n\n"
    "טקסט.\n"
)
COSTS = "פתיח.\n\n## מחירים\n\nמשפט על מחירים.\n\n## תשלומים\n\nמשפט על תשלומים.\n"
REQUEST = ("agencies",)


@pytest.fixture()
def wiki() -> PlacementInput:
    return PlacementInput(make_plan(), {"agencies": {"body_md": AGENCIES},
                                        "costs": {"body_md": COSTS}})


def one(wiki: PlacementInput, answer: dict[str, Any]) -> dict[str, Any]:
    (found,) = checked(wiki, REQUEST, {"findings": [answer]})
    return found


@pytest.mark.parametrize(("answer", "problem"), [
    (finding("S09.1", "costs"), "unknown unit"),
    (finding("S02.1", "agencies"), "the unit is not on a page of this request"),
    (finding("S01.1", "nowhere"), "unknown target page"),
    (finding("S01.1", "clinics"), "unknown target page"),  # planned, but not written
    (finding("S01.1", "agencies"), "the target is the unit's own page"),
    (finding("S01.1", "costs", whole=False, paragraphs=[4], heading="כותרת"),
     "a paragraph number the unit does not have"),
    (finding("S01.1", "costs", whole=False, paragraphs=[0], heading="כותרת"),
     "a paragraph number the unit does not have"),
    (finding("S01.1", "costs", whole=False, heading="כותרת"), "no paragraph named"),
    (finding("S01.1", "costs", whole=False, paragraphs=[1, 3], heading="כותרת"),
     "the paragraphs named are not next to each other"),
])
def test_a_finding_that_cannot_be_a_suggestion_says_why(
        wiki: PlacementInput, answer: dict[str, Any], problem: str) -> None:
    found = one(wiki, answer)
    assert found["problem"] == problem and found["blocks"] == []
    assert found["target"] == answer["target"] and found["reason"] == answer["reason"]


@pytest.mark.parametrize("heading", ["", "  ", "## כותרת", "כותרת [^g-00000001]", "ראו [[costs]]",
                                     "שתי\nשורות"])
def test_a_paragraph_finding_needs_a_heading_that_can_be_one(wiki: PlacementInput, heading: str) -> None:
    found = one(wiki, finding("S01.1", "costs", whole=False, paragraphs=[2], heading=heading))
    assert found["problem"].startswith("the heading cannot be used: ")
    assert found["blocks"] == []


def test_a_usable_paragraph_finding_names_its_blocks_and_its_heading(wiki: PlacementInput) -> None:
    unit = wiki.units["S01.1"]
    found = one(wiki, finding("S01.1", "costs", whole=False, paragraphs=[3, 2],
                              heading=" כותרת חדשה ", near="S02.2", certainty="low"))
    assert found == {
        "page_id": "agencies",
        "unit": {"ref": "S01.1", "heading": "סעיף ראשון", "parent": None, "level": 2},
        "whole": False, "paragraphs": [2, 3], "blocks": [unit.blocks[1], unit.blocks[2]],
        "heading": "כותרת חדשה", "target": "costs",
        "near": {"ref": "S02.2", "heading": "תשלומים", "parent": None, "level": 2},
        "certainty": "low", "reason": "Its subject is the other page's.", "problem": ""}


def test_a_usable_whole_finding_names_no_paragraph(wiki: PlacementInput) -> None:
    found = one(wiki, finding("S01.1.1", "costs", paragraphs=[1], heading="לא בשימוש",
                              near="S01.2"))
    assert found["problem"] == "" and found["whole"] is True
    assert (found["paragraphs"], found["blocks"], found["heading"]) == ([], [], "")
    assert found["unit"] == {"ref": "S01.1.1", "heading": "תת סעיף", "parent": "סעיף ראשון",
                             "level": 3}
    assert found["near"] is None  # S01.2 is not a unit of the target page


def test_an_answer_keeps_at_most_the_configured_findings(
        wiki: PlacementInput, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(PLACEMENT_CONFIG, "max_findings", 2)
    answer = {"findings": [finding("S01.1", "costs"), finding("S01.1.1", "costs"),
                           finding("S09.9", "costs")]}
    assert [f["unit"]["ref"] for f in checked(wiki, REQUEST, answer)] == ["S01.1", "S01.1.1"]


def test_the_instructions_and_the_schema() -> None:
    assert '"NEW"' not in SYSTEM and "new_page" not in SYSTEM
    assert f"at most {PLACEMENT_CONFIG['max_findings']} for this request" in SYSTEM
    assert ("- `heading`: when `whole` is false, a short Hebrew heading (two to six words) for "
            "those paragraphs on the page they belong on, which says what they are about and "
            "opens with a Hebrew word; otherwise an empty string.\n- `target`:") in SYSTEM
    assert SYSTEM.endswith("Refer to pages by id and to units by reference; write no Hebrew.")
    item = SCHEMA["properties"]["findings"]["items"]
    assert list(item["properties"]) == ["unit", "whole", "paragraphs", "heading", "target",
                                        "near", "certainty", "reason"]
    assert item["properties"]["certainty"]["enum"] == ["high", "medium", "low"]


def test_every_paragraph_of_a_unit_with_nothing_under_it_is_the_whole_unit(
        wiki: PlacementInput) -> None:
    (found,) = checked(wiki, ("costs",), {"findings": [
        finding("S02.1", "agencies", whole=False, paragraphs=[1], heading="כותרת")]})
    assert (found["whole"], found["paragraphs"], found["blocks"], found["heading"],
            found["problem"]) == (True, [], [], "", "")
    # a unit with a ### under it: all of its own paragraphs are not all of its text
    found = one(wiki, finding("S01.1", "costs", whole=False, paragraphs=[1, 2, 3], heading="כותרת"))
    assert found["whole"] is False and len(found["blocks"]) == 3 and found["problem"] == ""
