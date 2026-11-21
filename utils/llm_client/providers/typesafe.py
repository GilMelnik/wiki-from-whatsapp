"""TypeSafe "System One" classifier provider (the Jev models).

One request sends a ``state`` plus named, typed questions and returns one typed
answer per question (``POST https://api.typesafe.ai/v1/systemone``, via the
official ``typesafe-sdk``; the key is read from ``TYPESAFE_API_KEY``). Mapping of
the C4 question kinds:

- ``noul``   -> ``Noul(instructions=text)``; answer ``noul`` = P(yes).
- ``choice`` -> ``Choice(instructions=text, criteria={option: None, ...})``;
  answer ``probabilities`` per option (they sum to ~1).
- ``score``  -> ``Score(instructions=text, criteria=[level, ...])``; the API
  returns the expected position on the levels (0 .. last level), normalised
  here to 0..1.

Service limits: ``classifier.typesafe.max_request_tokens`` (64k) per request
(state + all questions) and ``max_question_tokens`` (32k) per question (state + that
question); a request over either is refused with HTTP 400 ``max_tokens_exceeded``.
``request_fit`` checks a request against both before it is sent, by an estimate from
characters (``classifier.typesafe.chars_per_token``: 1.15, a little below the 1.17 to 1.28
measured on Hebrew requests on 2026-11-21, so the estimate errs high). Up to 255 choice
options and 10 score levels; no batch endpoint, so many items are sent as concurrent
requests. Rate limits are per organisation; the SDK retries 429/5xx itself and honours
``retry-after``.
"""

from __future__ import annotations

import math
from typing import Sequence

from typesafe_sdk import (
    Choice,
    ChoiceAnswer,
    Noul,
    NoulAnswer,
    Score,
    ScoreAnswer,
    TypeSafeClient,
    TypeSafeError,
)

from utils.llm_client.models import Answer, ClassifierError, Question, RequestFit
from utils.llm_client.providers.base import ClassifierProvider
from utils.llm_client.settings import CLASSIFIER_CONFIG

LIMITS = CLASSIFIER_CONFIG["typesafe"]


class TypeSafeClassifierProvider(ClassifierProvider):
    name = "typesafe"

    def _create_client(self) -> TypeSafeClient:
        return TypeSafeClient(model=self.model)

    def classify(self, state: str, questions: Sequence[Question]) -> list[Answer]:
        try:
            response = self._get_client().system_one(
                state, {question.id: self._sdk_question(question) for question in questions}
            )
        except TypeSafeError as exc:
            raise ClassifierError(
                f"TypeSafe {self.model} request failed: {exc!r}"
            ) from exc
        self.logger.debug(
            f"TypeSafe {response.model}: input_tokens={response.usage.input_tokens}"
        )
        missing = [q.id for q in questions if q.id not in response.answers]
        if missing:
            # The SDK drops answer types it does not model; never pass that on
            # as a KeyError the caller cannot index or log.
            raise ClassifierError(
                f"TypeSafe {response.model} returned no answer for {missing}; "
                f"answered: {sorted(response.answers)}"
            )
        return [
            self._to_answer(question, response.answers[question.id])
            for question in questions
        ]

    def request_fit(self, state: str, questions: Sequence[Question]) -> RequestFit:
        """Each question (state + its text + its option texts) against
        ``max_question_tokens``, the whole request (state + every question) against
        ``max_request_tokens``; an estimate by characters, never a count. The answer names the
        fullest part."""

        def tokens(chars: int) -> int:
            return math.ceil(chars / LIMITS["chars_per_token"])

        sizes = [_chars(question) for question in questions]
        total = tokens(len(state) + sum(sizes))
        parts = [(f"question {question.id!r}", tokens(len(state) + size),
                  LIMITS["max_question_tokens"], "classifier.typesafe.max_question_tokens")
                 for question, size in zip(questions, sizes)]
        parts.append(("the whole request", total, LIMITS["max_request_tokens"],
                      "classifier.typesafe.max_request_tokens"))
        part, used, limit, key = max(parts, key=lambda entry: entry[1] / entry[2])
        return RequestFit(fits=used <= limit, part=part, tokens=used, limit=limit,
                          limit_key=key, request_tokens=total)

    @staticmethod
    def _sdk_question(question: Question) -> Noul | Choice | Score:
        options = question.options or ()
        if question.kind == "noul":
            return Noul(instructions=question.text)
        if question.kind == "choice":
            return Choice(
                instructions=question.text,
                criteria={option: None for option in options},
            )
        return Score(instructions=question.text, criteria=list(options))

    def _to_answer(
        self, question: Question, answer: NoulAnswer | ChoiceAnswer | ScoreAnswer
    ) -> Answer:
        if isinstance(answer, NoulAnswer):
            return Answer(question.id, answer.noul)
        if isinstance(answer, ChoiceAnswer):
            return Answer(question.id, dict(answer.probabilities))
        return Answer(question.id, self._normalised_score(question, answer.score))


def _chars(question: Question) -> int:
    """The characters of one question the service reads: its text and its option texts."""

    return len(question.text) + sum(len(option) for option in question.options or ())
