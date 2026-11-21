"""Warnings the plan tool shows about a valid plan (synthetic C7)."""

from __future__ import annotations

import pytest

from review_tool.tools.plan.checks import plan_warnings
from step_6_plan import operations as ops
from step_6_plan.model import PLAN_CONFIG
from tests.claim_fixtures import claim_records
from tests.plan_fixtures import make_plan

CLAIMS = {claim["short_id"]: claim for claim in claim_records()}


def codes(plan: dict) -> dict[str, list[list[str]]]:
    found: dict[str, list[list[str]]] = {}
    for warning in plan_warnings(plan, claims=CLAIMS, sizes=None):
        assert warning["text"]
        found.setdefault(warning["code"], []).append(warning["ids"])
    return found


def test_a_label_that_repeats_a_page_is_flagged() -> None:
    plan = ops.rename(make_plan(), "clinics", "מרפאות בגאורגיה").plan
    assert codes(plan)["label_like_page"] == [["georgia", "clinics"]]
    plan = ops.edit(make_plan(), "costs", {"aliases": {"he": ["ארצות הברית"], "en": []}}).plan
    assert codes(plan)["label_like_page"] == [["usa", "costs"]]
    plan = ops.rename(make_plan(), "usa", "ארצות הברית (כיעד)").plan
    plan = ops.rename(plan, "costs", "עלויות בארצות הברית").plan
    assert codes(plan)["label_like_page"] == [["usa", "costs"]]


def test_same_titles_empty_categories_and_lonely_kinds() -> None:
    plan = ops.rename(make_plan(), "georgia", "כותרת costs").plan
    plan = ops.edit(plan, "georgia", {"kind": "region"}).plan
    plan = ops.add_node(plan, "spare", title_he="ריק", parent_id="before").plan
    found = codes(plan)
    assert found["same_title"] == [["costs", "georgia"]]
    assert found["empty_category"] == [["spare"]]
    assert sorted(found["single_label_kind"]) == [["georgia"], ["usa"]]


def test_pages_without_known_examples() -> None:
    assert codes(make_plan())["no_examples"] == [["hospital"]]
    assert plan_warnings(make_plan(), claims={}, sizes=None)[0]["ids"] == ["agencies"]


def test_a_full_page_budget_is_flagged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(PLAN_CONFIG, "max_pages", 4)
    assert codes(make_plan())["page_budget"] == [[]]


def _page_list(plan: dict) -> list[dict]:
    return [warning for warning in plan_warnings(plan, claims=CLAIMS, sizes=None)
            if warning["code"].startswith("page_list")]


def test_the_page_list_size_shows_only_when_nearly_full_or_over() -> None:
    plan = make_plan()
    assert _page_list(plan) == []  # comfortable room
    plan["pages"]["costs"]["scope"] = "ש" * 34_000  # about 29,600 of 32,000 tokens: over 90%
    nearly, = _page_list(plan)
    assert nearly["code"] == "page_list_nearly_full" and nearly["tone"] == "info"
    assert "of the 32000 tokens the classifier takes" in nearly["text"]
    assert "Step 7" not in nearly["text"]
    plan["pages"]["clinics"]["scope"] = "ש" * 10_000
    over, = _page_list(plan)
    assert over["code"] == "page_list_too_long" and over["tone"] == "warning"
    assert "Step 7 will refuse to run" in over["text"] and over["ids"] == []
    without_claims = plan_warnings(plan, claims=None, sizes=None)  # no longest claim to measure
    assert not any(warning["code"].startswith("page_list") for warning in without_claims)
