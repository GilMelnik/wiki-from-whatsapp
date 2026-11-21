"""Step 7 checks the size of its largest classifier request before it asks anything, and its
estimate reports the classifier requests it would send with their estimated tokens and
dollars. Synthetic plan and claims, fake classifier (sized as TypeSafe sizes a request); no
classifier or model is called."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from step_6_plan.coverage import claim_state, page_question
from step_7_assign.asker import largest_request
from step_7_assign.rules import label_question
from tests.assign_fixtures import FakeClassifier, Workspace
from tests.plan_fixtures import FakeLLM, make_plan
from utils.llm_client.settings import CLASSIFIER_CONFIG
from utils.model_prices import usd

CHARS_PER_TOKEN = CLASSIFIER_CONFIG["typesafe"]["chars_per_token"]


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    return Workspace(tmp_path)


def _long_scopes(ws: Workspace) -> None:
    plan = make_plan()
    for length, page_id in ((20_000, "agencies"), (15_000, "costs"), (12_000, "clinics")):
        plan["pages"][page_id]["scope"] = "ש" * length
    ws.write_plan(plan)


def test_a_page_question_too_long_is_refused_before_any_classifier_call(ws: Workspace) -> None:
    _long_scopes(ws)
    classifier, llm = FakeClassifier(), FakeLLM([])
    with pytest.raises(ValueError, match=r"Assignment refused before any classifier call") as refused:
        ws.run(classifier, llm)
    message = str(refused.value)
    assert "over classifier.typesafe.max_question_tokens (32000)" in message
    assert ("agencies (20000 characters), costs (15000 characters), clinics (12000 characters)"
            in message)
    assert "hospital" not in message.split("longest first:")[1]
    assert classifier.items == [] and llm.calls == [] and not ws.artifact.edited.exists()


def test_the_estimate_reports_the_size_check_instead_of_refusing(ws: Workspace) -> None:
    _long_scopes(ws)
    result = ws.run(estimate=True)
    assert result["refused"] and not result["largest_request"]["fits"]
    assert result["largest_request"]["limit"] == 32000 and not ws.artifact.edited.exists()


def test_the_estimate_reports_classifier_tokens_and_dollars(ws: Workspace) -> None:
    classifier = FakeClassifier()
    result = ws.run(classifier, estimate=True)
    plan = ws.plan()
    questions = [page_question(plan), *(label_question(lid, label)
                                        for lid, label in plan["labels"].items())]
    asked = sum(len(question.text) + sum(len(option) for option in question.options or ())
                for question in questions)
    tokens = sum(math.ceil((len(claim_state(claim)) + asked) / CHARS_PER_TOKEN)
                 for claim in ws.claims())
    assert result["claims_asked"] == result["classifier_requests"] == 12
    assert result["classifier_cached"] == 0 and result["classifier_input_tokens"] == tokens
    assert result["classifier_usd"] == round(usd("jev-1.14.0", tokens), 4)
    assert result["largest_request"]["fits"] and not result["refused"]
    assert classifier.items == [] and not ws.artifact.edited.exists()


def test_the_largest_request_is_the_longest_claim_with_the_page_and_label_questions(
    ws: Workspace,
) -> None:
    plan = ws.plan()
    claims = ws.claims()
    claims[3]["claim_text"] = "a much longer claim text than any other synthetic claim"
    state, questions = largest_request(plan, claims)
    assert state == claim_state(claims[3])
    assert [question.id for question in questions] == ["page", "label:usa", "label:georgia"]


def test_a_run_that_fits_asks_as_before(ws: Workspace) -> None:
    result = ws.run()
    assert result["written"] and result["full"] == 12
    assert json.loads(ws.artifact.edited.read_text(encoding="utf-8"))["assignments"]
