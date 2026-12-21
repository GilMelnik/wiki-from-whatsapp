"""Step 7 checks the size of its largest classifier requests (request one: the shortlist
question and the labels; request two: the page question over the pages with the longest
scopes) before it asks anything, and its estimate reports the classifier requests it would
send with their estimated tokens and dollars. Synthetic plan and claims, fake classifier (sized
as TypeSafe sizes a request); no classifier or model is called."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from step_6_plan.coverage import claim_state, page_question, shortlist_question
from step_6_plan.model import sync_pages
from step_7_assign.asker import Asker
from step_7_assign.rules import label_question
from tests.assign_fixtures import FakeClassifier, Workspace, wide_plan
from tests.plan_fixtures import FakeLLM, make_plan
from utils.llm_client import Question
from utils.llm_client.settings import CLASSIFIER_CONFIG
from utils.model_prices import usd

CHARS_PER_TOKEN = CLASSIFIER_CONFIG["typesafe"]["chars_per_token"]


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    return Workspace(tmp_path)


def _with(plan: dict[str, Any], field: str, lengths: dict[str, int]) -> dict[str, Any]:
    for page_id, length in lengths.items():
        plan["pages"][page_id][field] = "ש" * length
    return sync_pages(plan)


def _refused(ws: Workspace) -> str:
    classifier, llm = FakeClassifier(), FakeLLM([])
    with pytest.raises(ValueError, match=r"Assignment refused before any classifier call") as refused:
        ws.run(classifier, llm)
    assert classifier.items == [] and llm.calls == [] and not ws.artifact.edited.exists()
    return str(refused.value)


def _tokens(state: str, questions: list[Question]) -> int:
    asked = sum(len(question.text) + sum(len(option) for option in question.options or ())
                for question in questions)
    return math.ceil((len(state) + asked) / CHARS_PER_TOKEN)


def test_a_small_plan_whose_page_question_is_too_long_is_refused(ws: Workspace) -> None:
    """No more pages than the shortlist: request one holds the page question with the scopes."""

    ws.write_plan(_with(make_plan(), "scope", {"agencies": 20_000, "costs": 15_000,
                                               "clinics": 12_000}))
    message = _refused(ws)
    assert "Its largest request one (the longest claim, the page question with every page's " \
           "title and scope, and the largest chunk of label questions)" in message
    assert "over classifier.typesafe.max_question_tokens (32000)" in message
    assert ("The longest scopes: agencies (20000 characters), costs (15000 characters), clinics "
            "(12000 characters), hospital (" in message)
    assert "request two" not in message


def test_a_shortlist_question_too_long_is_refused_naming_the_longest_descriptions(
    ws: Workspace,
) -> None:
    ws.write_plan(_with(wide_plan(), "description", {"agencies": 12_000, "costs": 11_000,
                                                     "clinics": 10_000, "extra-2": 9_000}))
    message = _refused(ws)
    assert "Its largest request one (the longest claim, the shortlist question with every " \
           "page's title and description, and the largest chunk of label questions)" in message
    assert ("Shorten the longest page descriptions or merge pages; with many labels, lower "
            "assign.max_label_questions. The longest descriptions: agencies (12000 characters), "
            "costs (11000 characters), clinics (10000 characters), extra-2 (9000 characters), "
            in message)
    assert "request two" not in message  # the scopes are short
    assert message.endswith("Edit the plan in the plan tool (python -m review_tool --tool plan).")


def test_a_page_question_over_the_longest_scopes_too_long_is_refused(ws: Workspace) -> None:
    ws.write_plan(_with(wide_plan(), "scope", {"agencies": 9_500, "costs": 9_500,
                                               "clinics": 9_500, "extra-1": 9_500}))
    message = _refused(ws)
    assert "Its largest request two (the longest claim and the page question over the 5 pages " \
           "with the longest scopes)" in message
    assert ("Shorten the longest scopes. The longest scopes: agencies (9500 characters), costs "
            "(9500 characters), clinics (9500 characters), extra-1 (9500 characters), " in message)
    assert "request one" not in message  # the shortlist question reads no scope


def test_long_scopes_spread_over_many_pages_are_not_refused(ws: Workspace) -> None:
    """Every scope together would not fit one question; the five longest do."""

    plan = _with(wide_plan(), "scope", {pid: 6_500 for pid in wide_plan()["pages"]})
    checks = Asker(plan, FakeClassifier()).size_checks(ws.claims())
    assert [check.name for check in checks] == ["request one", "request two"]
    assert all(check.fit.fits for check in checks)
    every_scope = page_question(plan, list(plan["pages"]))
    assert not FakeClassifier().request_fit(claim_state(ws.claims()[0]), [every_scope]).fits
    ws.write_plan(plan)
    assert ws.run()["written"]


def test_the_largest_requests_take_the_longest_claim_and_the_longest_scopes(
    ws: Workspace,
) -> None:
    plan = _with(wide_plan(), "scope", {"hospital": 900, "extra-2": 800})
    claims = ws.claims()
    claims[3]["claim_text"] = "a much longer claim text than any other synthetic claim"
    one, two = Asker(plan, FakeClassifier()).size_checks(claims)
    labels = [label_question(lid, label) for lid, label in plan["labels"].items()]
    state = claim_state(claims[3])
    assert one.fit.request_tokens == _tokens(state, [shortlist_question(plan), *labels])
    # the two long scopes and the fixture's three longer ones (not the shorter extra-1 scope)
    longest = ["hospital", "extra-2", "agencies", "clinics", "costs"]
    assert two.fit.request_tokens == _tokens(state, [page_question(plan, longest)])


def test_the_estimate_reports_the_size_checks_instead_of_refusing(ws: Workspace) -> None:
    ws.write_plan(_with(wide_plan(), "description", {"agencies": 40_000}))
    result = ws.run(estimate=True)
    assert result["refused"] and not ws.artifact.edited.exists()
    one, two = result["largest_requests"]
    assert (one["request"], one["fits"], one["limit"]) == ("request one", False, 32000)
    assert (two["request"], two["fits"]) == ("request two", True)


def test_the_estimate_prices_both_requests(ws: Workspace, caplog: pytest.LogCaptureFixture) -> None:
    plan = _with(wide_plan(), "scope", {"agencies": 400, "costs": 200})
    ws.write_plan(plan)
    classifier = FakeClassifier()
    with caplog.at_level("INFO"):
        result = ws.run(classifier, estimate=True)
    labels = [label_question(lid, label) for lid, label in plan["labels"].items()]
    mean = round(sum(len(page["scope"]) for page in plan["pages"].values()) / len(plan["pages"]))
    ids = list(plan["pages"])[:5]
    standin = page_question({"pages": {pid: {**plan["pages"][pid], "scope": "x" * mean}
                                       for pid in ids}}, ids)
    tokens = sum(_tokens(claim_state(claim), [shortlist_question(plan), *labels])
                 + _tokens(claim_state(claim), [standin]) for claim in ws.claims())
    assert result["claims_asked"] == 12
    assert result["classifier_requests"] == 24 and result["classifier_second_requests"] == 12
    assert result["classifier_cached"] == 0 and result["classifier_input_tokens"] == tokens
    assert result["classifier_usd"] == round(usd("jev-1.14.0", tokens), 4)
    assert [check["fits"] for check in result["largest_requests"]] == [True, True]
    assert classifier.items == [] and not ws.artifact.edited.exists()
    line = next(r.message for r in caplog.records if r.message.startswith("Assignment estimate"))
    assert ("12 of them are requests two, priced as the page question over 5 scopes of the "
            "plan's mean scope length, since a claim's shortlist is not known before asking"
            in line)
    assert "Largest requests: request one fits: about" in line


def test_a_small_plan_estimates_one_request_a_claim(ws: Workspace) -> None:
    result = ws.run(estimate=True)
    assert result["classifier_requests"] == 12 and result["classifier_second_requests"] == 0
    assert [check["request"] for check in result["largest_requests"]] == ["request one"]


def test_a_run_that_fits_asks_as_before(ws: Workspace) -> None:
    result = ws.run()
    assert result["written"] and result["full"] == 12
    assert json.loads(ws.artifact.edited.read_text(encoding="utf-8"))["assignments"]
