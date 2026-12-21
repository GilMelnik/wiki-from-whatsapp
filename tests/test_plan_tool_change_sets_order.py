"""The plan tool's "Proposed changes" read in order: each pending set shown on the plan the
earlier pending sets leave, while applying stays strict (only what fits the plan now), with
the earlier sets a set waits for; skipped and non-fitting earlier sets are passed over
(synthetic C7 plans only)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from step_6_plan import model
from tests.plan_fixtures import make_plan
from tests.test_plan_tool_change_sets import SPLIT, SetsSetup, cards, change_set
from utils.json_io import write_json_file

ORIGINAL = "מה שייך לעמוד costs ומה לא."
FIRST = "עלויות ההליך, בלי נסיעות."
SECOND = "עלויות ההליך עצמו, בלי נסיעות ובלי מלונות."
# cs-02 rewrites the scope cs-01 writes and makes a page; cs-03 moves that page.
CS_01 = change_set("cs-01", [{"op": "edit", "item_id": "costs", "changes": {"scope": FIRST}}],
                   expects={"pages": {"costs": {"scope": ORIGINAL}}})
CS_02 = change_set("cs-02", [{**SPLIT, "original_scope": SECOND}],
                   expects={"pages": {"costs": {"scope": FIRST}}})
CS_03 = change_set("cs-03", [{"op": "move", "item_id": "costs-travel", "parent_id": "medical",
                              "position": 0}])
UNRELATED = change_set("cs-u", [{"op": "edit", "item_id": "hospital", "changes": {"description": "אחר"}}])


@pytest.fixture
def setup(tmp_path: Path) -> SetsSetup:
    return SetsSetup(tmp_path)


def order(listing: dict[str, Any]) -> dict[str, tuple[Any, Any, list[str]]]:
    return {item["id"]: (item["fits"], item["fits_now"], [w["id"] for w in item["waits_for"]])
            for item in listing["items"]}


def test_a_chain_previews_in_order_and_applies_only_in_order(setup: SetsSetup) -> None:
    setup.write_sets(CS_01, UNRELATED, CS_02, CS_03)
    assert order(setup.get("/change-sets")) == {
        "cs-01": (True, True, []), "cs-u": (True, True, []),
        "cs-02": (True, False, ["cs-01"]), "cs-03": (True, False, ["cs-01", "cs-02"])}

    second = setup.get("/change-sets/cs-02")
    assert (second["fits"], second["fits_now"], second["problems"], second["mismatches"]) == (True, False, [], [])
    assert second["waits_for"] == [{"id": "cs-01", "title": "Change cs-01"}]
    assert [one["id"] for one in second["shown_after"]] == ["cs-01", "cs-u"]
    costs = cards(second)["costs"]
    assert (costs["before"]["scope"], costs["after"]["scope"]) == (FIRST, SECOND)  # not ORIGINAL
    assert cards(second)["costs-travel"]["status"] == "new"
    assert list(cards(second)) == ["costs-travel", "costs"]  # cs-u's hospital is not mixed in
    third = setup.get("/change-sets/cs-03")
    travel = cards(third)["costs-travel"]
    assert third["fits"] is True and travel["changed"] == ["place"]
    assert (travel["place_before"], travel["place_after"]) == (["לפני", "בחירה"], ["במהלך", "רפואי"])

    before = setup.plan_bytes()
    refused = setup.post("/change-sets/cs-02/apply", status=409)["detail"]
    assert "Apply first: cs-01" in refused and "edited since" not in refused
    assert setup.plan_bytes() == before and setup.statuses()["cs-02"] == "pending"
    assert setup.get("/plan")["undo"] is None

    setup.post("/change-sets/cs-01/apply")
    assert order(setup.get("/change-sets")) == {
        "cs-01": (None, None, []), "cs-u": (True, True, []),
        "cs-02": (True, True, []), "cs-03": (True, False, ["cs-02"])}
    assert [one["id"] for one in setup.get("/change-sets/cs-02")["shown_after"]] == ["cs-u"]
    setup.post("/change-sets/cs-02/apply")
    assert order(setup.get("/change-sets"))["cs-03"] == (True, True, [])
    assert setup.saved()["pages"]["costs"]["scope"] == SECOND


def test_a_skipped_set_is_passed_over_and_the_next_shows_the_real_conflict(setup: SetsSetup) -> None:
    setup.write_sets(CS_01, CS_02, CS_03)
    setup.post("/change-sets/cs-01/skip")
    skipped = setup.get("/change-sets/cs-01")
    assert (skipped["fits"], skipped["fits_now"], skipped["shown_after"]) == (True, True, [])
    second = setup.get("/change-sets/cs-02")
    assert (second["fits"], second["fits_now"], second["waits_for"], second["shown_after"]) == (
        False, False, [], [])
    assert second["mismatches"][0]["expected"] == FIRST and second["mismatches"][0]["now"] == ORIGINAL
    assert "it was edited since" in second["problems"][0]
    third = setup.get("/change-sets/cs-03")
    assert third["fits"] is False and third["problems"][0].startswith("Step 1 of 1")
    assert order(setup.get("/change-sets"))["cs-03"] == (False, False, [])
    assert "edited since" in setup.post("/change-sets/cs-02/apply", status=409)["detail"]


def test_an_earlier_set_that_does_not_fit_is_passed_over(setup: SetsSetup) -> None:
    broken = change_set("cs-00", [{"op": "rename", "item_id": "costs", "title_he": "עלויות"}],
                        expects={"pages": {"costs": {"title_he": "כותרת אחרת"}}})
    # Written against the plan now: cs-01 changes the scope it expects, so it fits only now.
    early = change_set("cs-e", [{"op": "edit", "item_id": "costs", "changes": {"description": "ק"}}],
                       expects={"pages": {"costs": {"scope": ORIGINAL}}})
    setup.write_sets(broken, CS_01, early, CS_02)
    assert order(setup.get("/change-sets")) == {
        "cs-00": (False, False, []), "cs-01": (True, True, []), "cs-e": (False, True, []),
        "cs-02": (True, False, ["cs-01"])}
    assert [one["id"] for one in setup.get("/change-sets/cs-02")["shown_after"]] == ["cs-01"]
    setup.post("/change-sets/cs-e/apply")  # it fits the plan now, so it can be applied
    assert setup.statuses()["cs-e"] == "applied"


def test_a_dependency_no_footprint_shows_is_still_named(setup: SetsSetup,
                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    """A page budget full now: the new page fits only after the delete, which names no id the
    new page's set names; every earlier pending set is named rather than none."""

    monkeypatch.setitem(model.PLAN_CONFIG, "max_pages", 4)
    add = {"op": "add_page", "page_id": "visas", "parent_id": "choosing", "title_he": "ויזות",
           "description": "ויזות", "scope": "ויזות ואשרות."}
    setup.write_sets(change_set("cs-01", [{"op": "delete", "item_id": "hospital"}]),
                     change_set("cs-02", [{"op": "edit", "item_id": "agencies",
                                           "changes": {"description": "אחר"}}]),
                     change_set("cs-03", [add]))
    assert order(setup.get("/change-sets"))["cs-03"] == (True, False, ["cs-01", "cs-02"])


def test_an_invalid_plan_lists_the_sets_without_an_order(setup: SetsSetup) -> None:
    plan = make_plan()
    del plan["pages"]["costs"]["scope"]
    write_json_file(plan, setup.original)
    setup.write_sets(CS_01, CS_02)
    assert order(setup.get("/change-sets")) == {"cs-01": (None, None, []), "cs-02": (None, None, [])}
