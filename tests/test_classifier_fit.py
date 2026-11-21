"""Whether a classifier request fits the provider's size limits (``Classifier.request_fit``):
the TypeSafe estimate by characters against the per-question and per-request limits, and a
provider without limits that always fits. Nothing is sent anywhere."""

from __future__ import annotations

import logging
import math
from pathlib import Path

import pytest

from utils.llm_client import Classifier, Question
from utils.llm_client.providers.anthropic import AnthropicClassifierProvider
from utils.llm_client.providers.typesafe import TypeSafeClassifierProvider
from utils.llm_client.settings import CLASSIFIER_CONFIG

LIMITS = CLASSIFIER_CONFIG["typesafe"]
LOGGER = logging.getLogger("test_classifier_fit")


def _tokens(chars: int) -> int:
    return math.ceil(chars / LIMITS["chars_per_token"])


def test_the_configured_limits_are_the_measured_ones() -> None:
    assert (LIMITS["max_question_tokens"], LIMITS["max_request_tokens"]) == (32000, 64000)
    assert LIMITS["chars_per_token"] == 1.15


def test_a_question_counts_the_state_its_text_and_its_options() -> None:
    provider = TypeSafeClassifierProvider("jev-test", LOGGER)
    question = Question("page", "choice", "q" * 100, ("aa", "bbb"))
    fit = provider.request_fit("s" * 50, [question])
    assert fit.fits and fit.request_tokens == _tokens(50 + 100 + 5)
    assert fit.part == "question 'page'" and fit.tokens == _tokens(155)
    assert (fit.limit, fit.limit_key) == (32000, "classifier.typesafe.max_question_tokens")


def test_one_question_over_its_limit_does_not_fit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(LIMITS, "max_question_tokens", 100)
    provider = TypeSafeClassifierProvider("jev-test", LOGGER)
    small, large = Question("a", "noul", "x" * 10), Question("b", "noul", "x" * 200)
    fit = provider.request_fit("state", [small, large])
    assert not fit.fits and fit.part == "question 'b'" and fit.tokens == _tokens(205)
    assert provider.request_fit("state", [small]).fits


def test_many_questions_together_over_the_request_limit_do_not_fit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(LIMITS, "max_request_tokens", 300)
    questions = [Question(f"q{n}", "noul", "x" * 100) for n in range(4)]
    fit = TypeSafeClassifierProvider("jev-test", LOGGER).request_fit("s" * 30, questions)
    assert not fit.fits and fit.part == "the whole request"
    assert fit.tokens == fit.request_tokens == _tokens(30 + 400)
    assert fit.limit_key == "classifier.typesafe.max_request_tokens"


def test_a_provider_without_limits_always_fits() -> None:
    fit = AnthropicClassifierProvider("claude-haiku-5-5", LOGGER).request_fit(
        "x" * 10**6, [Question("q", "noul", "x" * 10**6)])
    assert fit.fits and fit.tokens is fit.limit is fit.request_tokens is None


def test_the_classifier_asks_its_provider_and_sends_nothing(tmp_path: Path) -> None:
    classifier = Classifier("typesafe", "jev-test", cache_dir=tmp_path / "cache",
                            failure_log=tmp_path / "failures.jsonl")
    fit = classifier.request_fit("state", [Question("q", "noul", "text")])
    assert fit.fits and fit.request_tokens == _tokens(len("state") + len("text"))
    assert classifier._provider._client is None
