"""The Plan tab's "Changed by the last update": where the claims of the last update went (the
pages and labels that got one, the unplaced ones), the "New" badge on every claim row, the
narrowed claim lists, and the proposals that name such a claim. The claims, plan and
assignments of ``test_plan_tool_conversation`` (made up); the update brought m25 and m40, the
messages claims 5 and 0 rest on."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.last_update_support import write_update
from tests.plan_fixtures import short_id_of
from tests.test_plan_tool_conversation import ConversationSetup

NOW = "2026-12-11"


@pytest.fixture
def setup(tmp_path: Path) -> ConversationSetup:
    made = ConversationSetup(tmp_path)
    write_update(tmp_path / "update_state.json", "20261212-1000", ["m25", "m40"], NOW)
    return made


def test_the_overview_says_where_the_claims_of_the_update_went(setup: ConversationSetup) -> None:
    overview = setup.get("/plan")
    assert overview["last_update"] == {"chat_until": NOW, "problem": None}
    update = overview["assignments"]["update"]
    new = {short_id_of(0), short_id_of(5)}
    records = setup.assignments()["assignments"]
    expected: dict[str, int] = {}
    for sid in new:
        for page in records[sid]["pages"]:
            expected[page] = expected.get(page, 0) + 1
    assert update["claims"] == 2 and update["pages"] == expected
    assert update["unplaced"] == sum(1 for sid in new if not records[sid]["pages"])


def test_every_claim_row_says_new_and_a_list_narrows_to_them(setup: ConversationSetup) -> None:
    page = next(iter(setup.get("/plan")["assignments"]["update"]["pages"]))
    full = setup.claims(scope="page", id=page)
    new = {short_id_of(0), short_id_of(5)}
    assert new & {row["short_id"] for row in full["items"]}
    assert all(row["update"] == (["new"] if row["short_id"] in new else []) for row in full["items"])
    narrowed = setup.claims(scope="page", id=page, updated="true")
    assert {row["short_id"] for row in narrowed["items"]} <= new
    assert narrowed["total"] == setup.get("/plan")["assignments"]["update"]["pages"][page]
    assert narrowed["counts"]["all"] == narrowed["total"]


def test_a_proposal_says_how_many_claims_of_the_update_it_names(setup: ConversationSetup) -> None:
    new = {short_id_of(0), short_id_of(5)}
    items = setup.get("/proposals")["items"]
    assert items
    for proposal in items:
        count = len(new & set(proposal["claims"]))
        assert proposal["update_count"] == count
        assert proposal["update"] == (["new_claims"] if count else [])
    pending = sum(1 for p in items if p["status"] == "pending" and p["update_count"])
    assert setup.get("/plan")["assignments"]["update"]["proposals"] == pending


def test_without_an_update_nothing_is_new(tmp_path: Path) -> None:
    setup = ConversationSetup(tmp_path)
    overview = setup.get("/plan")
    assert overview["last_update"] is None
    assert overview["assignments"]["update"]["claims"] == 0
    assert all(row["update"] == [] for row in setup.claims(scope="unplaced")["items"])
    assert setup.claims(scope="unplaced", updated="true")["items"] == []


def test_a_new_update_is_followed_without_a_restart(setup: ConversationSetup) -> None:
    assert setup.get("/plan")["assignments"]["update"]["claims"] == 2
    write_update(setup.root / "update_state.json", "20270301-1000", ["m02"], "2027-02-28")
    overview = setup.get("/plan")
    assert overview["last_update"]["chat_until"] == "2027-02-28"
    assert overview["assignments"]["update"]["claims"] == 1
