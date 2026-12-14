"""The Withheld page shows what backs a claim through its group (task 113): a claim shown on its
own carries ``groups``, every group of the check that holds it, with the group's other claims
and where each stands. Synthetic claims, people and answers; no model."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.test_withheld_tool import Setup

LABEL = "did not return the deposit"  # the label ``Setup.answer`` gives every group


@pytest.fixture
def page(tmp_path: Path) -> Setup:
    return Setup(tmp_path)


def row(page: Setup, key: str) -> dict[str, Any]:
    """The "Still withheld" view's row of a claim."""

    return next(r for r in page.get("/withheld")["items"] if r["short_id"] == page.ids[key])


def partners(groups: list[dict[str, Any]], page: Setup) -> list[list[tuple[str, str]]]:
    """Per group, its other claims as (key, status)."""

    key_of = {short_id: key for key, short_id in page.ids.items()}
    return [[(key_of[c["short_id"]], c["status"]) for c in group["claims"]] for group in groups]


def test_a_kept_claim_shows_the_claim_its_group_would_release_it_with(page: Setup) -> None:
    # "a" (person 1) and "b" (person 2) make the same complaint; the owner kept "a" withheld
    page.answer("e0001", ["a", "b"])
    page.keep("a", True)
    a = row(page, "a")
    assert a["why"] == "kept"
    (group,) = a["groups"]
    assert list(group) == ["entity_id", "entity_name", "label", "people", "people_unmarked",
                           "claims"]
    assert (group["entity_id"], group["entity_name"], group["label"]) == (
        "e0001", "Agency One", LABEL)
    # without the mark two people back the group; with it, only "b"'s one
    assert (group["people"], group["people_unmarked"]) == (1, 2)
    (b,) = group["claims"]
    assert (b["short_id"], b["status"], b["supporter_count"], b["kept"]) == (
        page.ids["b"], "short", 1, False)
    assert b["text"] == "The deposit never came back." and "groups" not in b


def test_a_short_claim_shows_the_partner_kept_withheld(page: Setup) -> None:
    page.answer("e0001", ["a", "b"])
    page.keep("a", True)
    b = row(page, "b")
    assert b["why"] == "short"
    assert partners(b["groups"], page) == [[("a", "kept")]]
    assert b["groups"][0]["claims"][0]["kept"] is True


def test_a_same_person_claim_shows_the_partner_by_the_same_member(tmp_path: Path) -> None:
    page = Setup(tmp_path, more={"h": (["e0002"], [5])})
    page.answer("e0002", ["e", "h"])  # person 5 made the complaint twice
    e = row(page, "e")
    assert e["why"] == "same_person"
    (group,) = e["groups"]
    assert (group["people"], group["people_unmarked"]) == (1, 1)
    assert partners(e["groups"], page) == [[("h", "short")]]


def test_an_unmatched_claim_has_no_group(page: Setup) -> None:
    page.answer("e0001", ["a", "b"])
    c = row(page, "c")
    assert (c["why"], c["groups"]) == ("unmatched", [])
    assert row(page, "e")["groups"] == []  # the only complaint about its entity


def test_a_released_claim_shows_the_claim_that_backs_it(page: Setup) -> None:
    # "d" is backed by two people (1 and 4): the rule never withheld it, it publishes anyway
    page.answer("e0001", ["a", "d"])
    a = row(page, "a")
    assert (a["withheld"], a["why"]) == (False, None)
    assert partners(a["groups"], page) == [[("d", "published")]]
    assert a["groups"][0]["people"] == 2


def test_a_claim_in_groups_of_two_entities_gets_both(tmp_path: Path) -> None:
    page = Setup(tmp_path, more={"h": (["e0001", "e0002"], [8])})
    page.answer("e0001", ["a", "h"])
    page.answer("e0002", ["e", "h"])
    h = row(page, "h")
    assert [(g["entity_id"], g["entity_name"]) for g in h["groups"]] == [
        ("e0001", "Agency One"), ("e0002", "Clinic Two")]
    assert partners(h["groups"], page) == [[("a", "released")], [("e", "released")]]


def test_the_released_views_single_claims_carry_their_groups(page: Setup) -> None:
    page.answer("e0001", ["a", "b"])
    page.keep("a", True)
    page.release("b", True)
    released = page.get("/released")
    (b,) = released["by_you"]
    assert partners(b["groups"], page) == [[("a", "kept")]]
    # the groups of an entity keep their shape: the entity is the row's
    (group,) = released["entities"][0]["groups"]
    assert list(group) == ["label", "people", "people_unmarked", "claims"]
    assert all("groups" not in claim for claim in group["claims"])
