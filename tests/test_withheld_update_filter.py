"""The Withheld tab's "Changed by the last update": the badges of the claims the last update
brought and of the older claims whose state it changed, in both views, and the search by short
id. Synthetic claims, people, answers and update; no model."""

from __future__ import annotations

from pathlib import Path

import pytest

from step_5_same_complaint.changes import RELEASED, WITHHELD, CheckRecord, check_state
from step_5_same_complaint.claim_records import claim_backers, load_claim_records
from step_5_same_complaint.release import Marks, load_answers
from tests.last_update_support import write_update
from tests.test_withheld_tool import Setup
from utils.json_io import read_json_file, write_json_file

BEFORE, NOW = "2026-08-31", "2026-12-11"


class Updated(Setup):
    """Before the update the check released "a" and "b"; the update brought "g" (it rests on
    message n1); the check now groups "b" and "c": "c" is released by the update, "a" is
    withheld again."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        claim_id = {r["short_id"]: r["claim_id"] for r in load_claim_records(self.sources)}
        stored = read_json_file(self.sources.claims)
        for claim in stored["claims"]:
            new = claim["claim_id"] == claim_id[self.ids["g"]]
            claim["supporting_message_ids"] = ["n1"] if new else [f"m-{claim['claim_id'][-4:]}"]
        write_json_file(stored, self.sources.claims)
        ids = self.ids
        CheckRecord(self.changes).append(
            {RELEASED: sorted([ids["a"], ids["b"]]),
             WITHHELD: sorted([ids["c"], ids["e"], ids["f"]])}, BEFORE)
        write_update(self.state, "20261212-1000", ["n1", "n2"], NOW)
        self.answer("e0001", ["b", "c"])

    def badges(self, rows: list[dict]) -> dict[str, list[str]]:
        key_of = {short_id: key for key, short_id in self.ids.items()}
        return {key_of[row["short_id"]]: row["update"] for row in rows if row["update"]}


@pytest.fixture
def page(tmp_path: Path) -> Updated:
    return Updated(tmp_path)


def test_the_summary_names_the_update_and_counts_its_claims(page: Updated) -> None:
    summary = page.get("/summary")
    assert summary["last_update"] == {"chat_until": NOW, "problem": None}
    assert summary["counts"]["updated"] == 3


def test_the_still_withheld_view_badges_new_released_and_withheld_again(page: Updated) -> None:
    rows = page.get("/withheld")["items"]
    assert page.badges(rows) == {"g": ["new"], "c": ["released"], "a": ["withheld_again"]}
    by_key = {key: row for key, row in zip(page.ids, rows)}
    assert by_key["c"]["withheld"] is False  # released: the page shows it under the filter


def test_each_list_holds_one_kind_and_the_tabs_count_each_changed_claim_once(
        page: Updated) -> None:
    released = page.get("/released")
    assert set(released) == {"entities", "by_you"}  # no row of withheld claims
    (entity,) = released["entities"]
    (group,) = entity["groups"]
    assert page.badges(group["claims"]) == {"c": ["released"]}
    # the claims withheld again or new are withheld now: the "Still withheld" view's
    withheld_now = [row for row in page.get("/withheld")["items"] if row["withheld"]]
    assert page.badges(withheld_now) == {"a": ["withheld_again"], "g": ["new"]}
    summary = page.get("/summary")
    assert summary["tabs"] == {"released": {"all": 2, "updated": 1},
                               "withheld": {"all": 4, "updated": 2}}
    tabs = summary["tabs"]
    assert tabs["released"]["updated"] + tabs["withheld"]["updated"] == summary["counts"]["updated"]
    assert tabs["released"]["all"] + tabs["withheld"]["all"] == summary["counts"]["withheld"]


def test_a_hand_release_keeps_its_badge(page: Updated) -> None:
    page.release("a", True)
    released = page.get("/released")
    assert page.badges(released["by_you"]) == {"a": ["withheld_again"]}
    assert page.get("/summary")["tabs"]["released"]["updated"] == 2
    page.keep("c", True)
    assert page.badges(page.get("/withheld")["items"])["c"] == ["released"]
    # kept withheld, "c" counts as withheld now (and "b" with it: its group fell short), though
    # their group stays in the Released list
    assert page.get("/summary")["tabs"] == {"released": {"all": 1, "updated": 1},
                                            "withheld": {"all": 5, "updated": 2}}
    assert page.badges(page.get("/released")["entities"][0]["groups"][0]["claims"]) == {
        "c": ["released"]}


def test_without_an_update_nothing_is_badged(tmp_path: Path) -> None:
    page = Setup(tmp_path)
    page.answer("e0001", ["a", "b"])
    assert page.get("/summary")["last_update"] is None
    assert all(row["update"] == [] for row in page.get("/withheld")["items"])
    tabs = page.get("/summary")["tabs"]
    assert (tabs["released"]["updated"], tabs["withheld"]["updated"]) == (0, 0)


def test_without_a_run_before_the_update_only_its_own_claims_are_badged(tmp_path: Path) -> None:
    page = Updated(tmp_path)
    page.changes.unlink()
    assert page.badges(page.get("/withheld")["items"]) == {"g": ["new"]}


def test_a_newer_update_is_followed_without_a_restart(page: Updated) -> None:
    assert page.get("/summary")["last_update"] == {"chat_until": NOW, "problem": None}
    records = load_claim_records(page.sources)
    state = check_state(records, claim_backers(records, page.sources.audit),
                        load_answers(page.answers), Marks())
    CheckRecord(page.changes).append(state, NOW)  # step 5's run of this update
    write_update(page.state, "20270301-1000", ["k1"], "2027-02-28")
    summary = page.get("/summary")
    assert summary["last_update"] == {"chat_until": "2027-02-28", "problem": None}
    # the record's last run before 2027-02-28 is this update's: nothing changed since
    assert page.badges(page.get("/withheld")["items"]) == {}


def test_search_finds_a_claim_by_its_short_id(page: Updated) -> None:
    short_id = page.ids["c"]
    answer = page.get("/withheld", q=short_id)
    assert answer["by_id"] is True
    assert [row["short_id"] for row in answer["items"]] == [short_id]
    bare = page.get("/withheld", q=f"{short_id.removeprefix('g-').upper()}, {page.ids['f']}")
    assert [row["short_id"] for row in bare["items"]] == [short_id, page.ids["f"]]
    assert page.get("/withheld", q="deposit")["by_id"] is False
