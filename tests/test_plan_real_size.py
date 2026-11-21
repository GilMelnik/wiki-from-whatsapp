"""Step 6 at the real corpus's size, with fakes only (no model, classifier or endpoint is
called): a page list too long for the classifier is a validation error that drives the one
retry, a config no page list could fit is refused before any call, a revision request over
the input budget is skipped and the first plan kept, and the plan call goes through a
resumable batch of one request (or plain calls with ``--sync``)."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

from step_6_plan import coverage
from step_6_plan import run as plan_run
from step_6_plan.claim_list import PlanningRefused
from step_6_plan.model import PLAN_CONFIG, PlanError
from tests.claim_fixtures import claim_records, write_claim_inputs
from tests.plan_fixtures import PAGE_IDS, FakeClassifier, FakeLLM, make_proposal
from utils.llm_client import BatchRequest, LLMClient
from utils.paths import Artifact

LONG_SCOPE = "ש" * 10_000  # four of these are more than one classifier question takes


def _even_pick(state: str) -> dict[str, float]:
    page = PAGE_IDS[int(state.split("topic ")[1][0])]
    return {**{p: 0.0 for p in PAGE_IDS}, coverage.NONE: 0.0, page: 0.9}


def _too_long() -> dict[str, Any]:
    proposal = make_proposal()
    for page in proposal["pages"]:
        page["scope"] = LONG_SCOPE
    return proposal


class Setup:
    def __init__(self, root: Path) -> None:
        self.sources = write_claim_inputs(claim_records(), root)
        self.artifact = Artifact(root / "plan.json", root / "plan_edited.json")
        self.counted: list[str] = []

    def count(self, tokens: Callable[[str], int] = lambda user: 1000) -> Callable[[str, str], int]:
        def count_tokens(system: str, user: str) -> int:
            self.counted.append(user)
            return tokens(user)
        return count_tokens

    def run(self, llm: Any, *, tokens: Callable[[str], int] = lambda user: 1000,
            **kwargs: Any) -> dict[str, Any]:
        return plan_run.run(sources=self.sources, artifact=self.artifact, llm=llm,
                            classifier=FakeClassifier(_even_pick),
                            count_tokens=self.count(tokens), **kwargs)

    def plan(self) -> dict[str, Any]:
        return json.loads(self.artifact.edited.read_text(encoding="utf-8"))


@pytest.fixture
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Setup:
    for key, value in {"fold_below": 2, "typical_min": 3, "typical_max": 5, "split_above": 8}.items():
        monkeypatch.setitem(PLAN_CONFIG["page_claims"], key, value)
    return Setup(tmp_path)


def test_a_page_list_too_long_for_the_classifier_gets_the_retry_with_the_size(
    setup: Setup,
) -> None:
    llm = FakeLLM([_too_long(), make_proposal()])
    result = setup.run(llm)
    assert result["written"] and [call["task"] for call in llm.calls] == ["plan", "plan-retry"]
    retry = " ".join(llm.calls[1]["user"].split())
    assert "The page list is too long for the classifier" in retry
    assert "at most 32000 fit in one classifier question" in retry
    assert "Shorten the scopes, keeping what tells a page from its neighbours, or merge pages." in retry
    assert all(page["scope"] != LONG_SCOPE for page in setup.plan()["pages"].values())


def test_a_page_list_too_long_twice_is_a_plan_error_and_nothing_is_written(setup: Setup) -> None:
    llm = FakeLLM([_too_long(), _too_long()])
    with pytest.raises(PlanError, match="failed validation twice.*too long for the classifier"):
        setup.run(llm)
    assert len(llm.calls) == 2 and not setup.artifact.edited.exists()


def test_a_config_no_page_list_could_fit_is_refused_before_any_call(
    setup: Setup, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(PLAN_CONFIG, "scope_chars", 1000)  # 80 scopes of 1,000 characters
    llm = FakeLLM([make_proposal()])
    with pytest.raises(PlanningRefused, match=r"plan\.max_pages \(80\) scopes of "
                       r"plan\.scope_chars \(1000\).*classifier\.typesafe\.max_question_tokens "
                       r"\(32000\).*necessary condition only"):
        setup.run(llm)
    assert llm.calls == [] and setup.counted == [] and not setup.artifact.edited.exists()
    estimate = setup.run(llm, estimate=True)
    assert estimate["refused"] and not estimate["page_list_ceiling"]["fits"]
    assert estimate["page_list_ceiling"]["tokens"] > 80 * 1000 / 1.15
    assert llm.calls == []


def test_a_revision_request_over_the_input_budget_is_skipped_and_the_first_plan_kept(
    setup: Setup, caplog: pytest.LogCaptureFixture,
) -> None:
    def everything_on_agencies(state: str) -> dict[str, float]:
        return {**{p: 0.0 for p in PAGE_IDS}, coverage.NONE: 0.0, "agencies": 0.9}

    budget = PLAN_CONFIG["context_window_tokens"] - PLAN_CONFIG["max_output_tokens"]
    llm = FakeLLM([make_proposal()])
    with caplog.at_level(logging.WARNING):
        result = plan_run.run(
            sources=setup.sources, artifact=setup.artifact, llm=llm,
            classifier=FakeClassifier(everything_on_agencies),
            count_tokens=setup.count(
                lambda user: budget + 1 if "This is the structure you proposed" in user else 1000))
    assert [call["task"] for call in llm.calls] == ["plan"]  # the revision was never sent
    assert len(setup.counted) == 2 and result["written"] and result["model_calls"] == 1
    assert result["coverage"]["findings"] and "revision" not in result["coverage"]
    assert setup.plan()["metadata"]["input_tokens"] == [1000]
    assert any("Plan revision skipped, no call made" in r.message and str(budget + 1) in r.message
               for r in caplog.records)


class FakeBatchProvider:
    """Answers every request with a valid proposal; ``fail_polling`` makes the first poll fail
    after the submit (the run dies with the batch submitted)."""

    supports_batch = True

    def __init__(self) -> None:
        self.max_tokens = 0
        self.usage: list[dict] = []
        self.fail_polling = True
        self.batches: list[tuple[str | None, list[str]]] = []

    def generate_batch(self, requests: Sequence[BatchRequest], *, batch_id: str | None = None,
                       on_submit: Callable[[str], None] | None = None) -> dict:
        self.batches.append((batch_id, [request.request_id for request in requests]))
        if batch_id is None and on_submit is not None:
            on_submit("batch_1")
        if self.fail_polling:
            raise RuntimeError("the connection dropped while polling")
        return {request.request_id: (json.dumps(make_proposal()), False) for request in requests}


def test_the_plan_call_goes_through_a_resumable_batch_of_one_request(
    setup: Setup, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(PLAN_CONFIG, "batch", True)
    llm = LLMClient(provider="anthropic", model="claude-fable-5-2", cache_dir=tmp_path / "cache",
                    failure_log=tmp_path / "failures.jsonl",
                    max_tokens=PLAN_CONFIG["max_output_tokens"])
    provider = FakeBatchProvider()
    llm._provider = provider  # type: ignore[assignment]
    llm.batch_state_dir = tmp_path / "batches"
    with pytest.raises(RuntimeError, match="polling"):
        setup.run(llm)
    assert len(list((tmp_path / "batches").glob("*.json"))) == 1
    assert not setup.artifact.edited.exists()

    provider.fail_polling = False
    result = setup.run(llm)
    assert provider.batches == [(None, ["plan"]), ("batch_1", ["plan"])]  # picked up, not paid again
    assert result["written"] and result["model_calls"] == 1
    assert provider.max_tokens == PLAN_CONFIG["max_output_tokens"] == 128000
    meta = setup.plan()["metadata"]
    assert meta["batch"] is True and meta["input_tokens"] == [1000]
    assert not list((tmp_path / "batches").glob("*.json"))


def test_sync_keeps_plain_calls_even_with_batch_on(
    setup: Setup, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(PLAN_CONFIG, "batch", True)
    llm = FakeLLM([make_proposal()])  # plain calls only: it has no batch method at all
    result = setup.run(llm, use_batch=False)
    assert result["written"] and [call["task"] for call in llm.calls] == ["plan"]
    assert setup.plan()["metadata"]["batch"] is False

    seen: list[dict[str, Any]] = []
    monkeypatch.setattr(plan_run, "run", lambda **kwargs: seen.append(kwargs))
    plan_run.main(["--sync", "--estimate"])
    plan_run.main([])
    assert seen == [{"rebuild": False, "estimate": True, "use_batch": False},
                    {"rebuild": False, "estimate": False, "use_batch": True}]


def test_the_estimate_names_the_route_and_prices_both(
    setup: Setup, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(PLAN_CONFIG, "batch", True)

    class BatchCapable(FakeLLM):
        def supports_batch(self) -> bool:
            return True

    estimate = setup.run(BatchCapable([]), estimate=True)
    assert estimate["batch"] is True
    assert estimate["usd_batch"]["call"] == [round(end / 2, 4) for end in estimate["usd"]["call"]]
    assert setup.run(BatchCapable([]), estimate=True, use_batch=False)["batch"] is False
