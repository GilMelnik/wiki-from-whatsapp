"""Step 7's classifier requests: the questions of one plan, asked for many claims at once.

Each claim is asked the page question (``step_6_plan.coverage.page_question``: every page's id,
title and scope in one ``choice`` question) and its label questions, at most
``assign.max_label_questions`` of them per request, so a claim with more labels to answer
gets more requests (only the first holds the page question). Screening for new or re-scoped
pages asks one yes/no question per page, in chunks of the same size.

The classifier takes a limited size per question and per request (``Classifier.request_fit``,
an estimate by characters). The largest request a run can send is the longest claim with the
page question and the largest chunk of label questions (``largest_request``); a run checks it
before anything is sent and refuses with ``size_refusal``'s message when it does not fit.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Any

from step_5_same_complaint.claim_records import Record as Claim
from step_6_plan.coverage import claim_state, longest_state, page_question
from step_6_plan.model import PLAN_CONFIG
from step_7_assign.rules import ASSIGN_CONFIG, item_id, kept, label_question, screen_question
from utils.llm_client import Classifier, Question, RequestFit

Requests = list[tuple[str, list[Question]]]


def _chunks(items: Sequence[Question], size: int) -> list[Sequence[Question]]:
    return [items[start:start + size] for start in range(0, len(items), size)] or [()]


def largest_request(plan: Mapping[str, Any], claims: Iterable[Claim]) -> tuple[str, list[Question]]:
    """The largest request a run over ``plan`` can send: the longest claim state with the page
    question and the chunk of label questions with the most characters."""

    labels = [label_question(lid, label) for lid, label in plan["labels"].items()]
    chunk = max(_chunks(labels, ASSIGN_CONFIG["max_label_questions"]),
                key=lambda questions: sum(len(question.text) for question in questions))
    return longest_state(claims), [page_question(dict(plan)), *chunk]


def size_refusal(fit: RequestFit, plan: Mapping[str, Any]) -> str | None:
    """Why the largest request (``largest_request``) cannot be sent, with what to change;
    ``None`` when it fits."""

    if fit.fits:
        return None
    longest = sorted(((len(page["scope"]), pid) for pid, page in plan["pages"].items()
                      if len(page["scope"]) > PLAN_CONFIG["scope_chars"]), reverse=True)
    scopes = (", ".join(f"{pid} ({length} characters)" for length, pid in longest)
              if longest else f"none is over plan.scope_chars ({PLAN_CONFIG['scope_chars']})")
    return (
        f"Assignment refused before any classifier call: its largest request (the longest "
        f"claim, the page question and the largest chunk of label questions) comes to about "
        f"{fit.tokens} tokens by estimate in {fit.part}, over {fit.limit_key} ({fit.limit}). "
        f"The page question lists all {len(plan['pages'])} pages with their scopes: shorten "
        "the longest scopes or merge pages in the plan tool (python -m review_tool --tool "
        f"plan); with many labels, lower assign.max_label_questions. Scopes longer than "
        f"plan.scope_chars, longest first: {scopes}."
    )


class Asker:
    """The classifier questions of one plan, asked for many claims at once."""

    def __init__(self, plan: Mapping[str, Any], classifier: Classifier) -> None:
        self.plan = plan
        self.classifier = classifier
        self.page_question = page_question(dict(plan))
        self.label_questions = {lid: label_question(lid, label)
                                for lid, label in plan["labels"].items()}
        self.requests = 0

    def _classify(self, items: Requests, task: str) -> list[list[Any]]:
        self.requests += len(items)
        return self.classifier.classify_many(items, task=task) if items else []

    def items(self, claims: Mapping[str, Claim], page_ids: Collection[str],
              labels: Mapping[str, Sequence[str]]) -> tuple[Requests, list[str]]:
        """The requests ``ask`` sends for these arguments, and the short id each one is for."""

        items: Requests = []
        owners: list[str] = []
        for short_id, claim in claims.items():
            wanted = [self.label_questions[lid] for lid in labels.get(short_id, ())]
            for index, chunk in enumerate(_chunks(wanted, ASSIGN_CONFIG["max_label_questions"])):
                questions = [*([self.page_question] if index == 0 and short_id in page_ids else []),
                             *chunk]
                if questions:
                    items.append((claim_state(claim), questions))
                    owners.append(short_id)
        return items, owners

    def ask(self, claims: Mapping[str, Claim], page_ids: Collection[str],
            labels: Mapping[str, Sequence[str]]) -> dict[str, dict[str, Any]]:
        """Ask the page question of the claims in ``page_ids`` and the label questions in
        ``labels[short_id]``; returns ``{short_id: {"p"?: kept page probs, "label_p": {...}}}``
        (``label_p`` holds every asked label, below the floor as 0.0 so it can be removed)."""

        items, owners = self.items(claims, page_ids, labels)
        results: dict[str, dict[str, Any]] = {}
        for short_id, (_, questions), answers in zip(owners, items, self._classify(items, "assign")):
            result = results.setdefault(short_id, {"label_p": {}})
            for question, answer in zip(questions, answers):
                if question is self.page_question:
                    result["p"] = kept(answer.probabilities, self.plan["pages"])
                else:
                    result["label_p"][item_id(question)] = answer.probabilities
        return results

    def screen(self, claims: Mapping[str, Claim], page_ids: Sequence[str]) -> set[str]:
        """The claims that might belong on one of ``page_ids`` (a yes/no question per page)."""

        questions = [screen_question(pid, self.plan["pages"][pid]) for pid in page_ids]
        chunks = _chunks(questions, ASSIGN_CONFIG["max_label_questions"])
        pairs = [(sid, list(chunk)) for sid in claims for chunk in chunks]
        answers = self._classify([(claim_state(claims[sid]), qs) for sid, qs in pairs],
                                 "assign-screen")
        floor = ASSIGN_CONFIG["screen_probability"]
        return {sid for (sid, _), answer in zip(pairs, answers)
                if any(a.probabilities >= floor for a in answer)}
