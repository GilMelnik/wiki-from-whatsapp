"""The update run's estimates: the paid steps' estimate modes make no call and write nothing, the
prices come from config, and no test can build a real model client (the conftest guard)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from review_tool.steps import SERVED_STEPS
from step_3_extract.price import extract_price
from step_3_extract.prompt import EXTRACT_SYSTEM
from tests.assign_fixtures import FakeClassifier, Workspace
from tests.claim_fixtures import claim_records
from tests.placement_support import FakePlacer, place
from tests.test_extract_run import Corpus, FakeLLM, _message, answer_by_text
from tests.written_fixtures import WrittenWorkspace
from step_9_review.run import placement_usd
from update_run.estimate import Estimator, embedding_usd
from utils.config import section
from utils.embedder import embed_texts
from utils.llm_client import Classifier, LLMClient, Question
from utils.llm_client.ask import batch_route
from utils.model_prices import ESTIMATE_CONFIG, batch_price, usd
from utils.paths import STEP_3, STEP_4, STEP_7, STEP_8, STEP_9, STEP_10
from utils.token_counters import CharTokenCounter

STEPS = {step.key: step for step in SERVED_STEPS.steps}


def test_step_3_estimate_counts_the_calls_and_makes_none(tmp_path: Path) -> None:
    corpus = Corpus(tmp_path)
    llm = FakeLLM(answer_by_text)
    first = corpus.run(llm, estimate=True, count_tokens=CharTokenCounter())
    assert (first["model_calls"], first["update_calls"], first["written"]) == (2, 0, False)
    assert first["input_tokens"] > 0 and first["model"] == "fake-extract"
    assert llm.prompts == [] and not corpus.artifact.original.exists()
    corpus.run(FakeLLM(answer_by_text))
    corpus.threads["t-1"].append(_message("W9", "2024-01-07", "x", "alpha answers fast"))
    again = corpus.run(llm, estimate=True, count_tokens=CharTokenCounter())
    assert (again["model_calls"], again["update_calls"], again["changed_threads"]) == (1, 1, 1)
    assert llm.prompts == []


def test_step_6b_estimate_asks_nothing_and_bounds_the_proposals(tmp_path: Path) -> None:
    workspace = Workspace(tmp_path)
    workspace.run()
    before = workspace.artifact.original.stat().st_mtime_ns
    workspace.write_claims(claim_records(16))
    classifier = FakeClassifier()
    result = workspace.run(classifier, estimate=True)
    assert classifier.items == [] and result["written"] is False
    assert result["claims_asked"] == 4 and result["plan_changed"] is False
    assert result["proposal_calls_max"] == 1 and result["proposal_candidates_max"] >= 4
    assert workspace.artifact.original.stat().st_mtime_ns == before
    assert workspace.run()["full"] == 4  # the run asks what the estimate counted


def test_step_9_estimate_says_whether_a_call_is_due(tmp_path: Path) -> None:
    ws = WrittenWorkspace(tmp_path)
    placer = FakePlacer()
    first = place(ws.root, ws.artifact, ws.plan_path, placer, estimate=True)
    assert (first["calls"], first["pages_due"]) == (1, 4)  # four pages fit one request
    assert placer.requests == [] and not (ws.root / "placement.json").exists()
    place(ws.root, ws.artifact, ws.plan_path, placer)
    assert place(ws.root, ws.artifact, ws.plan_path, placer, estimate=True)["calls"] == 0
    assert len(placer.requests) == 1


# Step 3: the million input tokens of the two calls below (counted at the Hebrew ratio) less
# the system prompt counted with each call are the conversations; every call reads the
# instruction tokens (`extract_instruction_tokens`) from the prompt cache (0.1 of the input
# price); output is 0.85 times the conversations' tokens.
EXTRACT_CONVERSATIONS = 1_000_000 - 2 * CharTokenCounter(1.39)(EXTRACT_SYSTEM, "")
EXTRACT_OUTPUT = math.ceil(EXTRACT_CONVERSATIONS * 0.85)


def _results() -> dict[str, dict[str, Any]]:
    return {
        STEP_3: {"model": "claude-sonnet-5-5", "model_calls": 2, "update_calls": 1,
                 "input_tokens": 1_000_000, "batch_mode": True},
        STEP_7: {"claims_asked": 10, "plan_changed": False, "proposal_candidates_max": 3,
                        "proposal_calls_max": 1, "proposal_batch": False},
        STEP_8: {"estimate": [{"page": "a", "mode": "write", "input_tokens": 500_000},
                              {"page": "b", "mode": "update", "input_tokens": 500_000}],
                 "input_tokens": 1_000_000, "batch": False,
                 "modes": {"write": 1, "update": 1, "keep": 4}},
        STEP_9: {"calls": 2, "pages_due": 20, "input_tokens": 200_000, "batch": True,
                 "usd": placement_usd(2, 200_000, True),
                 "moves": {"estimate": [{"page": "c", "mode": "update", "reasons": ["moves"],
                                         "input_tokens": 100_000}],
                           "input_tokens": 100_000, "batch": True, "waiting": 0}},
        STEP_10: {"calls": 2, "batch": True, "estimate": [
            {"page": "a", "chars": 15_600, "new_sentences": 3},
            {"page": "b", "chars": 15_601, "new_sentences": 1}]},
    }


@pytest.mark.parametrize(("key", "calls", "usd"), [
    (STEP_3, 2, ((EXTRACT_CONVERSATIONS + 2 * 2990 * 0.1) * 2 + EXTRACT_OUTPUT * 10) / 1e6 * 0.5),
    # ten claims for the classifier and one proposal call (the propose stage, on Opus 5.5 since
    # the owner's change of 2026-12-12)
    (STEP_7, 1, 10 * 12200 * 0.042 / 1e6 + (30000 * 4 + 4000 * 20) / 1e6),
    # a page written in full (the write stage) and one updated (the update stage), both on
    # Opus 5.5
    (STEP_8, 2, (500_000 * 4 + 13000 * 20 + 500_000 * 8 + 6000 * 40) / 1e6),
    # two placement requests (Fable 5.2, batch), 6,000 output tokens each, and one page asked
    # for fixes about moves at the update stage's price (Opus 5.5, batch), as step 8 prices it
    (STEP_9, 3, (200_000 * 8 + 6000 * 2 * 40) / 1e6 * 0.5 + (100_000 * 8 + 6000 * 40) / 1e6 * 0.5),
    # two proofreading calls (Fable, batch): 10,000 and 10,001 input tokens at the Hebrew
    # 1.56 characters per token, 23,000 output tokens each
    (STEP_10, 2, ((10_000 + 10_001) * 8 + 2 * 23000 * 40) / 1e6 * 0.5),
])
def test_estimates_are_priced_from_config(key: str, calls: int, usd: float) -> None:
    seen: dict[str, Any] = {}

    def fake_run(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return _results()[key]

    estimate = Estimator(lambda step: fake_run)(STEPS[key])
    assert estimate.paid_calls == calls and estimate.usd == pytest.approx(usd)
    assert seen["estimate"] is True and estimate.line().startswith(estimate.what)
    if key not in (STEP_7, STEP_10):
        assert isinstance(seen["count_tokens"], CharTokenCounter)
    if key == STEP_3:
        assert seen["count_tokens"].chars_per_token == 1.39
    if key == STEP_9:
        assert seen["count_tokens"].chars_per_token == 1.56
        assert "20 pages" in estimate.what
        assert "; 1 pages asked for fixes about moves (100000 input tokens)" in estimate.what
        # the moves' requests are counted as step 8 counts its own
        assert seen["count_update_tokens"].chars_per_token == ESTIMATE_CONFIG["chars_per_token"]


def test_step_8_on_the_batch_route_is_priced_at_the_batch_discount() -> None:
    plain = _results()[STEP_8]
    prices = {batch: Estimator(lambda step: lambda **kwargs: {**plain, "batch": batch})(
        STEPS[STEP_8]) for batch in (False, True)}
    assert prices[True].usd == pytest.approx(prices[False].usd * 0.5)
    assert prices[True].counted.endswith(", batch price")
    assert "batch" not in prices[False].counted


def test_step_3_is_priced_as_the_api_reported_it() -> None:
    """Task 52's calibration (36 batch calls of the new split, Sonnet 5.5): 1.39 characters
    per token, the instruction tokens of every call read from the prompt cache; output 0.85
    times the conversations' tokens (measured at effort high on 11 conversations, 2026-11-12).
    The instructions were 2,170 tokens then; since the owner's wording of 2026-12-13 (claims
    that stand on their own) they are 2,990 (the line about dates included), counted by the API's counting endpoint."""
    assert {key: section("update")["estimate"][key] for key in (
        "extract_chars_per_token", "extract_instruction_tokens", "extract_output_ratio",
        "cache_read_price_factor")} == {"extract_chars_per_token": 1.39,
                                        "extract_instruction_tokens": 2990,
                                        "extract_output_ratio": 0.85,
                                        "cache_read_price_factor": 0.1}
    # Repeated instructions are almost free: about $0.36 for the 1,203 calls of the real input.
    assert extract_price("claude-sonnet-5-5", 1203, 0, 0, True).usd == pytest.approx(0.36, abs=0.005)
    price = extract_price("claude-sonnet-5-5", 36, 100_000, 90_000, True)
    assert (price.cached_tokens, price.output_tokens) == (36 * 2990, 76_500)
    assert price.usd == pytest.approx((100_000 + 36 * 2990 * 0.1) * 1e-6 + 76_500 * 5e-6)
    assert extract_price("claude-sonnet-5-5", 36, 100_000, 90_000, False).usd == pytest.approx(
        2 * price.usd)


def test_the_batch_price_is_the_plain_price_at_the_discount() -> None:
    plain = usd("claude-sonnet-5-5", 123_456, 7_890)
    assert usd("claude-sonnet-5-5", 123_456, 7_890, batch=False) == plain
    assert usd("claude-sonnet-5-5", 123_456, 7_890, batch=True) == plain * ESTIMATE_CONFIG[
        "batch_discount"] == batch_price(plain, True)
    assert batch_price(plain, False) == plain


def test_the_batch_route_needs_the_wish_and_a_batch_api() -> None:
    class Client:
        def __init__(self, batch: bool) -> None:
            self.batch = batch

        def supports_batch(self) -> bool:
            return self.batch

    assert batch_route(True, Client(True), "proofread") is True
    assert batch_route(True, Client(False), "proofread") is False
    assert batch_route(False, Client(True), "proofread") is False
    assert batch_route(True, None, "proofread") is True  # the stage's provider (Anthropic) batches
    assert batch_route(False, None, "proofread") is False


def test_step_4_estimate_shows_the_upper_end_of_its_range() -> None:
    stages = {"embed": {"calls": [3, 3]}, "screen": {"calls": [10, 50]},
              "judge": {"calls": [2, 6]}, "senses": {"calls": [0, 1]}}
    result = {"estimate": True, "stages": stages, "usd": [0.1, 0.4], "paid_calls": [2, 7],
              "batch": True}
    estimate = Estimator(lambda step: lambda **kwargs: result)(STEPS[STEP_4])
    assert (estimate.paid_calls, estimate.usd) == (7, 0.4)
    assert "2-6 judge calls" in estimate.what and "$0.10 to $0.40" in estimate.what


def test_unpaid_steps_have_no_estimate_and_embeddings_are_cheap() -> None:
    assert Estimator(lambda step: None)(STEPS["step_2_classify"]) is None
    assert CharTokenCounter(3.0)("ab", "cdef") == 2
    assert embedding_usd(["x" * 3000] * 737) == pytest.approx(737 * 1000 * 0.15 / 1e6)


def test_no_test_can_build_a_real_model_client(real_network_attempts: list[str]) -> None:
    with pytest.raises(RuntimeError, match="paid network call"):
        Classifier.for_stage("knowledge").classify("state", [Question("q", "noul", "Is it?")])
    with pytest.raises(RuntimeError, match="paid network call"):
        LLMClient.for_stage("extract").complete_json("system", "user")
    with pytest.raises(RuntimeError, match="paid network call"):
        embed_texts(["a text no cache has"], kind="similarity")
    assert {name.split(".")[-1] for name in real_network_attempts} >= {
        "TypeSafeClient", "Anthropic", "Client"}
    real_network_attempts.clear()
