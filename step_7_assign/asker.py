"""Step 7's classifier requests: the questions of one plan, asked for many claims at once.

A claim whose page is asked is placed in the two steps of ``step_6_plan.coverage.Placer``, the
same placement as the plan's coverage check:

- request one: the shortlist question (every page's id, title and one-sentence description,
  plus "none") and the claim's label questions, at most ``assign.max_label_questions`` of them
  per request, so a claim with more labels to answer gets more requests (only the first holds
  the shortlist question; the labels do not depend on the shortlist);
- request two: the page question (title + full scope, plus "none") over the
  ``assign.shortlist.size`` pages the first answer found most probable, most probable first.
  Its probabilities decide (``step_7_assign.rules.decide_pages``).

A plan with no more pages than the shortlist size asks the page question over all its pages in
request one, and there is no request two. A claim asked only labels gets request one without a
page question. Screening for new or re-scoped pages asks one yes/no question per page, in
chunks of ``assign.max_label_questions``. ``Asker.estimate`` counts and prices what ``ask``
and ``screen`` would send for a run's ``Questions``, asking nothing.

The classifier takes a limited size per question and per request (``Classifier.request_fit``,
an estimate by characters). ``Asker.size_checks`` measures the largest request of each kind a
run can send: request one with the longest claim, the first question and the largest chunk of
label questions; request two with the longest claim and the page question over the
``shortlist.size`` pages with the longest scopes. A run checks them before anything is sent and
refuses with ``size_refusal``'s message, which names the page texts to shorten, when one does
not fit.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from step_5_same_complaint.claim_records import Record as Claim
from step_6_plan.coverage import (
    SHORTLIST,
    Placer,
    Requests,
    claim_state,
    longest_state,
    page_question,
)
from step_7_assign.rules import ASSIGN_CONFIG, item_id, kept, label_question, screen_question
from utils.llm_client import Classifier, Question, RequestFit

@dataclass(frozen=True)
class SizeCheck:
    """The largest request of one kind (``name``: "request one" / "request two"; ``holds``:
    what it holds) against the classifier's limits, and what to shorten when it does not fit
    (``advice``, naming the longest page texts by id and length)."""

    name: str
    holds: str
    fit: RequestFit
    advice: str


@dataclass(frozen=True)
class Questions:
    """What a run asks of which claims (short ids), before screening: ``full``: every
    question; ``page_only``: the page again; ``labels``: short id -> the label ids asked;
    ``screened``: the claims screened for ``screen_pages`` (those the screen lets in are
    asked the page again too)."""

    full: set[str]
    page_only: set[str]
    labels: dict[str, list[str]]
    screened: list[str]
    screen_pages: tuple[str, ...]


def _chunks(items: Sequence[Question], size: int) -> list[Sequence[Question]]:
    return [items[start:start + size] for start in range(0, len(items), size)] or [()]


def _longest(plan: Mapping[str, Any], field: str) -> list[tuple[str, int]]:
    """The ``assign.shortlist.size`` pages with the longest ``field``, longest first, as
    ``(page_id, characters)``."""

    lengths = [(pid, len(page[field])) for pid, page in plan["pages"].items()]
    return sorted(lengths, key=lambda item: -item[1])[:SHORTLIST["size"]]


def _listed(longest: Iterable[tuple[str, int]]) -> str:
    return ", ".join(f"{pid} ({length} characters)" for pid, length in longest)


def size_refusal(checks: Iterable[SizeCheck]) -> str | None:
    """Why a run cannot send its largest requests (``Asker.size_checks``), with what to
    shorten; ``None`` when they all fit."""

    over = [check for check in checks if not check.fit.fits]
    if not over:
        return None
    found = " ".join(
        f"Its largest {check.name} ({check.holds}) comes to about {check.fit.tokens} tokens by "
        f"estimate in {check.fit.part}, over {check.fit.limit_key} ({check.fit.limit}). "
        f"{check.advice}"
        for check in over
    )
    return (f"Assignment refused before any classifier call. {found} Edit the plan in the plan "
            "tool (python -m review_tool --tool plan).")


class Asker(Placer):
    """The classifier questions of one plan, asked for many claims at once."""

    def __init__(self, plan: Mapping[str, Any], classifier: Classifier) -> None:
        super().__init__(plan, classifier)
        self.label_questions = {lid: label_question(lid, label)
                                for lid, label in plan["labels"].items()}

    def size_checks(self, claims: Iterable[Claim]) -> list[SizeCheck]:
        """Request one and (when the plan shortlists) request two at their largest, with the
        longest of ``claims``; see the module docstring."""

        state = longest_state(claims)
        chunk = max(_chunks(list(self.label_questions.values()),
                            ASSIGN_CONFIG["max_label_questions"]),
                    key=lambda questions: sum(len(question.text) for question in questions))
        first = "shortlist" if self.shortlisting else "page"
        checks = [SizeCheck(
            "request one",
            f"the longest claim, the {first} question with every page's title and "
            f"{self.first_field}, and the largest chunk of label questions",
            self.classifier.request_fit(state, [self.first_question, *chunk]),
            f"Shorten the longest page {self.first_field}s or merge pages; with many labels, "
            f"lower assign.max_label_questions. The longest {self.first_field}s: "
            f"{_listed(_longest(self.plan, self.first_field))}.",
        )]
        if self.shortlisting:
            longest = _longest(self.plan, "scope")
            checks.append(SizeCheck(
                "request two",
                f"the longest claim and the page question over the {len(longest)} pages with "
                "the longest scopes",
                self.classifier.request_fit(
                    state, [page_question(self.plan, [pid for pid, _ in longest])]),
                f"Shorten the longest scopes. The longest scopes: {_listed(longest)}.",
            ))
        return checks

    def items(self, claims: Mapping[str, Claim], page_ids: Collection[str],
              labels: Mapping[str, Sequence[str]]) -> tuple[Requests, list[str]]:
        """The first requests ``ask`` sends for these arguments (request one, in label
        chunks), and the short id each one is for."""

        items: Requests = []
        owners: list[str] = []
        for short_id, claim in claims.items():
            wanted = [self.label_questions[lid] for lid in labels.get(short_id, ())]
            for index, chunk in enumerate(_chunks(wanted, ASSIGN_CONFIG["max_label_questions"])):
                first = [self.first_question] if index == 0 and short_id in page_ids else []
                questions = [*first, *chunk]
                if questions:
                    items.append((claim_state(claim), questions))
                    owners.append(short_id)
        return items, owners

    def ask(self, claims: Mapping[str, Claim], page_ids: Collection[str],
            labels: Mapping[str, Sequence[str]]) -> dict[str, dict[str, Any]]:
        """Place the claims in ``page_ids`` (both steps) and ask the label questions in
        ``labels[short_id]``; returns ``{short_id: {"p"?: kept page probs of the deciding
        question, "label_p": {...}}}`` (``label_p`` holds every asked label, below the floor
        as 0.0 so it can be removed)."""

        items, owners = self.items(claims, page_ids, labels)
        results: dict[str, dict[str, Any]] = {}
        first: dict[str, Mapping[str, float]] = {}
        for short_id, (_, questions), answers in zip(owners, items, self.classify(items, "assign")):
            result = results.setdefault(short_id, {"label_p": {}})
            for question, answer in zip(questions, answers):
                if question is self.first_question:
                    first[short_id] = answer.probabilities
                else:
                    result["label_p"][item_id(question)] = answer.probabilities
        states = [claim_state(claims[short_id]) for short_id in first]
        for short_id, probabilities in zip(first, self.decide(states, list(first.values()),
                                                              "assign")):
            results[short_id]["p"] = kept(probabilities, self.plan["pages"])
        return results

    def screen_items(self, claims: Mapping[str, Claim], page_ids: Sequence[str]
                     ) -> tuple[Requests, list[str]]:
        """The screening requests ``screen`` sends (a yes/no question per page, in chunks),
        and the short id each one is for."""

        questions = [screen_question(pid, self.plan["pages"][pid]) for pid in page_ids]
        chunks = _chunks(questions, ASSIGN_CONFIG["max_label_questions"])
        owners = [sid for sid in claims for _ in chunks]
        items: Requests = [(claim_state(claims[sid]), list(chunk)) for sid in claims for chunk in chunks]
        return items, owners

    def screen(self, claims: Mapping[str, Claim], page_ids: Sequence[str]) -> set[str]:
        """The claims that might belong on one of ``page_ids`` (a yes/no question per page)."""

        items, owners = self.screen_items(claims, page_ids)
        answers = self.classify(items, "assign-screen")
        floor = ASSIGN_CONFIG["screen_probability"]
        return {sid for sid, answer in zip(owners, answers)
                if any(a.probabilities >= floor for a in answer)}

    def _tokens(self, items: Requests) -> int | None:
        """The estimated input tokens of ``items`` (``None``: the provider has no size limits)."""

        sizes = [self.classifier.request_fit(state, questions).request_tokens
                 for state, questions in items]
        return None if None in sizes else sum(sizes)

    def _unsent(self, items: Requests) -> Requests:
        return [(state, questions) for state, questions in items
                if self.classifier.cached(state, questions) is None]

    def estimate(self, claims: Mapping[str, Claim], work: Questions) -> dict[str, Any]:
        """The requests ``ask`` and ``screen`` would send for ``work``, asking nothing.

        Counted exactly: request one of every claim in ``work`` (the questions ``ask`` sends),
        the screening requests, less those the disk cache answers, and one request two per
        claim whose page is asked (``second_standin``: its shortlist is not known before
        asking, so it is not looked up in the cache). The upper-bound part: a request one with
        the first question and a request two for every screened claim, as if the screen let
        every one in (not looked up in the cache). Input tokens are the classifier's estimate
        by characters (``Classifier.request_fit``, upper-leaning)."""

        asked = {sid: claims[sid] for sid in claims
                 if sid in work.full or sid in work.page_only or sid in work.labels}
        first, _ = self.items(asked, work.full | work.page_only, work.labels)
        screens, _ = self.screen_items({sid: claims[sid] for sid in work.screened},
                                       work.screen_pages)
        unsent_first, unsent_screens = self._unsent(first), self._unsent(screens)
        standin = self.second_standin()
        placed = [sid for sid in asked if sid in work.full or sid in work.page_only]
        second = [] if standin is None else [(claim_state(claims[sid]), [standin]) for sid in placed]
        bound, _ = self.items({sid: claims[sid] for sid in work.screened}, work.screened, {})
        bound_second = ([] if standin is None else
                        [(claim_state(claims[sid]), [standin]) for sid in work.screened])
        return {"requests": len(unsent_first) + len(second) + len(unsent_screens),
                "second_requests": len(second), "screen_requests": len(unsent_screens),
                "cached": len(first) + len(screens) - len(unsent_first) - len(unsent_screens),
                "input_tokens": self._tokens([*unsent_first, *second, *unsent_screens]),
                "bound_requests": len(bound) + len(bound_second),
                "bound_input_tokens": self._tokens([*bound, *bound_second])}
