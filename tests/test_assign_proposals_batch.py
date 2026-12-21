"""Step 7's proposal calls by the batch route (``assign.proposals.batch``): the same requests as
the direct route, one batch job per chunk so that a later chunk sees what the earlier ones
proposed, nothing written when a call fails, and the estimates at the batch price. Made-up
claims and answers only."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from review_tool.steps import SERVED_STEPS
from step_7_assign.proposals import PROPOSALS_CONFIG
from step_7_assign.run import run
from tests.assign_fixtures import FakeClassifier, Workspace
from tests.plan_fixtures import FakeLLM, short_id_of
from tests.test_assign import _proposal, _unplaced_odd
from update_run.estimate import Estimator
from utils.llm_client import BatchRequest
from utils.model_prices import ESTIMATE_CONFIG, stage_model, usd
from utils.paths import STEP_7

ODD = [short_id_of(n) for n in (1, 3, 5, 7, 9, 11)]  # the claims _unplaced_odd leaves unplaced


class BatchFakeLLM(FakeLLM):
    """``FakeLLM`` with a batch API: each job answers its requests from the queue in order and
    is recorded (request ids, resumable); ``error`` makes a job fail as a whole."""

    def __init__(self, answers: Sequence[dict[str, Any] | None]) -> None:
        super().__init__([])
        self.answers = list(answers)
        self.jobs: list[tuple[list[str], bool]] = []
        self.error: Exception | None = None

    def supports_batch(self) -> bool:
        return True

    def complete_batch_json(self, requests: Sequence[BatchRequest], *,
                            resumable: bool = False) -> dict[str, Any]:
        if self.error is not None:
            raise self.error
        self.jobs.append(([r.request_id for r in requests], resumable))
        answers = {}
        for r in requests:
            self.calls.append({"system": r.system, "user": r.user, "task": r.task,
                               "schema": r.response_schema})
            answer = self.answers.pop(0)
            if answer is not None:  # None: no parseable answer, left out as the client does
                answers[r.request_id] = answer
        return answers


def _first() -> dict[str, Any]:
    return {"proposals": [_proposal("page", "עמוד חדש", [short_id_of(1), short_id_of(3)])]}


def _second() -> dict[str, Any]:
    return {"proposals": [_proposal("label", "תווית אחרת", [short_id_of(7), short_id_of(9)])]}


def test_the_batch_route_sends_the_requests_of_the_direct_route(tmp_path: Path) -> None:
    direct_llm, batch_llm = FakeLLM([_first()]), BatchFakeLLM([_first()])
    direct = Workspace(tmp_path / "direct").run(FakeClassifier(page=_unplaced_odd), direct_llm)
    ws = Workspace(tmp_path / "batch")
    batched = ws.run(FakeClassifier(page=_unplaced_odd), batch_llm)
    assert batch_llm.calls == direct_llm.calls and len(batch_llm.calls) == 1
    assert batch_llm.calls[0]["task"] == "assign-propose"
    assert batch_llm.jobs == [(["propose-1"], True)]  # one resumable job
    assert (direct["proposal_batch"], batched["proposal_batch"]) == (False, True)
    assert batched["proposal_calls"] == 1
    assert ws.edited()["metadata"]["run"]["proposal_batch"] is True
    assert [p["title_he"] for p in ws.edited()["proposals"]] == ["עמוד חדש"]


def test_a_later_chunk_sees_what_the_earlier_chunk_proposed(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(PROPOSALS_CONFIG, "max_claims_per_call", 3)
    llm = BatchFakeLLM([_first(), _second()])
    ws = Workspace(tmp_path)
    result = ws.run(FakeClassifier(page=_unplaced_odd), llm)
    assert llm.jobs == [(["propose-1"], True), (["propose-2"], True)]  # one job per chunk
    first, second = (call["user"] for call in llm.calls)
    assert "עמוד חדש" not in first and "עמוד חדש" in second
    assert short_id_of(1) in first and short_id_of(7) not in first
    assert short_id_of(7) in second and short_id_of(1) not in second
    assert result["proposal_calls"] == 2
    assert [p["title_he"] for p in ws.edited()["proposals"]] == ["עמוד חדש", "תווית אחרת"]


def test_with_the_setting_off_the_calls_go_direct(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(PROPOSALS_CONFIG, "batch", False)
    llm = BatchFakeLLM([_first()])  # FakeLLM.complete_json answers from the same queue
    result = Workspace(tmp_path).run(FakeClassifier(page=_unplaced_odd), llm)
    assert llm.jobs == [] and len(llm.calls) == 1 and llm.answers == []
    assert result["proposal_batch"] is False and result["proposal_calls"] == 1


@pytest.mark.parametrize("failure", ["job", "no answer"])
def test_a_failed_batch_writes_nothing(tmp_path: Path, failure: str) -> None:
    llm = BatchFakeLLM([None])
    if failure == "job":
        llm.error = RuntimeError("the batch could not be fetched")
    ws = Workspace(tmp_path)
    with pytest.raises(RuntimeError, match="nothing was written"):
        ws.run(FakeClassifier(page=_unplaced_odd), llm)
    assert not ws.artifact.edited.exists() and not ws.artifact.original.exists()


def test_a_failed_second_chunk_writes_nothing_either(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(PROPOSALS_CONFIG, "max_claims_per_call", 3)
    ws = Workspace(tmp_path)
    with pytest.raises(RuntimeError, match="proposal call 2 of 2 got no usable answer"):
        ws.run(FakeClassifier(page=_unplaced_odd), BatchFakeLLM([_first(), None]))
    assert not ws.artifact.edited.exists()


def test_an_answer_without_proposals_marks_its_claims_as_shown(tmp_path: Path) -> None:
    ws = Workspace(tmp_path)
    result = ws.run(FakeClassifier(page=_unplaced_odd), BatchFakeLLM([{"unexpected": []}]))
    payload = ws.edited()
    assert result["proposal_calls"] == 1 and payload["proposals"] == []
    assert sorted(payload["metadata"]["considered"]) == sorted(ODD)


def test_step_7_estimate_says_whether_the_proposal_calls_go_by_batch(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ws = Workspace(tmp_path)

    def estimate(llm: Any) -> dict[str, Any]:
        return run(sources=ws.sources, plan_path=ws.plan_path, artifact=ws.artifact,
                   classifier=FakeClassifier(page=_unplaced_odd), llm=llm, estimate=True)

    # Without a client the stage's provider (Anthropic) decides: it has a batch API.
    assert estimate(None)["proposal_batch"] is True
    assert estimate(BatchFakeLLM([]))["proposal_batch"] is True
    assert estimate(FakeLLM([]))["proposal_batch"] is False
    monkeypatch.setitem(PROPOSALS_CONFIG, "batch", False)
    assert estimate(None)["proposal_batch"] is False
    assert not ws.artifact.edited.exists()


def test_the_update_estimate_prices_batch_proposal_calls_at_the_discount() -> None:
    step = next(step for step in SERVED_STEPS.steps if step.key == STEP_7)
    result = {"claims_asked": 10, "plan_changed": False, "proposal_candidates_max": 700,
              "proposal_calls_max": 3}
    prices = {batch: Estimator(lambda _: lambda **kwargs: {**result, "proposal_batch": batch})(
        step) for batch in (False, True)}
    one_call = usd(stage_model(PROPOSALS_CONFIG["stage"]), ESTIMATE_CONFIG["proposal_input_tokens"],
                   ESTIMATE_CONFIG["output_tokens_per_call"]["propose"])
    saved = 3 * one_call * (1 - ESTIMATE_CONFIG["batch_discount"])
    assert prices[False].usd - prices[True].usd == pytest.approx(saved)
    assert prices[True].counted.endswith(", batch price")
    assert "batch" not in prices[False].counted
