"""Coverage check: can a cheap classifier place claims from the page texts the plan gives it?

This measures the owner's requirement that "each claim could easily fit to one" page. A
fixed-seed sample of claims goes to the classifier stage ``plan.coverage.stage`` and is placed
the way step 7 places every claim (``Placer``, two steps):

1. the shortlist question (``shortlist_question``): one ``choice`` over EVERY page, each
   described by its id, title and one-sentence description, plus "none"; the
   ``assign.shortlist.size`` most probable pages ("none" does not count as one) are kept;
2. the page question (``page_question``): one ``choice`` over those pages only, most probable
   first, each described by its title and full scope, plus "none". Its probabilities decide.

A plan with no more pages than the shortlist size skips step 1: the page question over all
its pages is the one question. The report says how many claims got a confident page, how many
fell to "none", how the sample spreads over the pages (projected onto all claims), and which
pages fall outside the size guide ``plan.page_claims`` (too small to be a page, too large for
one). It is part of the run's report, not of the plan. Step 7 builds the real assignment on
``Placer`` and ``claim_state``.

The shortlist question lists every page, so a long page list can be more than the classifier
takes in one question (``Classifier.request_fit``, an estimate by characters).
``page_list_error`` words that for the planning model: a plan whose shortlist question does
not fit beside the longest claim is invalid (``step_6_plan.run``).
"""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from step_5_same_complaint.claim_records import Record
from step_6_plan.model import PLAN_CONFIG
from utils.config import section
from utils.llm_client import Answer, Classifier, Question, RequestFit

COVERAGE_CONFIG = PLAN_CONFIG["coverage"]
PAGE_CLAIMS = PLAN_CONFIG["page_claims"]
SHORTLIST = section("assign")["shortlist"]
NONE = COVERAGE_CONFIG["none_option"]
Requests = list[tuple[str, list[Question]]]


def page_question(plan: Mapping[str, Any], page_ids: Sequence[str]) -> Question:
    """One ``choice`` question over ``page_ids`` (in that order) plus "none", each page
    described by its title + scope."""

    pages = "\n".join(
        f"- {page_id}: {plan['pages'][page_id]['title_he']}. {plan['pages'][page_id]['scope']}"
        for page_id in page_ids
    )
    text = (
        "Which wiki page does this claim belong on? Each page below is described by its title "
        "and its scope, which says what belongs on the page and what does not. Answer "
        f'"{NONE}" only if no page\'s scope covers the claim.\n{pages}'
    )
    return Question("page", "choice", text, options=(*page_ids, NONE))


def shortlist_question(plan: Mapping[str, Any]) -> Question:
    """One ``choice`` question over every page of ``plan`` plus "none", each page described by
    its title + one-sentence description."""

    pages = "\n".join(
        f"- {page_id}: {page['title_he']}. {page['description']}"
        for page_id, page in plan["pages"].items()
    )
    text = (
        "Which wiki page does this claim belong on? Each page below is described by its title "
        f'and one sentence. Answer "{NONE}" only if no page covers the claim.\n{pages}'
    )
    return Question("page", "choice", text, options=(*plan["pages"], NONE))


def shortlist(probabilities: Mapping[str, float]) -> list[str]:
    """The ``assign.shortlist.size`` most probable pages of a shortlist answer, most probable
    first ("none" is never one of them)."""

    ranked = sorted((option for option in probabilities if option != NONE),
                    key=lambda option: -probabilities[option])
    return ranked[:SHORTLIST["size"]]


def claim_state(claim: Record) -> str:
    """The text a classifier reads about one claim: its text and the entities it names (no id,
    no date, no count)."""

    names = ", ".join(claim["entity_names"])
    return f"{claim['claim_text']}\n({names})" if names else claim["claim_text"]


def longest_state(claims: Iterable[Record]) -> str:
    """The longest ``claim_state`` of ``claims``: the claim that leaves the least room for the
    questions of a request."""

    return max((claim_state(claim) for claim in claims), key=len, default="")


def page_list_error(fit: RequestFit) -> str:
    """The validation error, worded for the planning model, of a plan whose shortlist question
    does not fit the classifier beside the longest claim."""

    return (
        f"The page list is too long for the classifier that assigns the claims: every page's "
        f"id, title and one-sentence description, with the longest claim, come to about "
        f"{fit.tokens} tokens by estimate, and at most {fit.limit} fit in one classifier "
        "question. Shorten the descriptions or merge pages."
    )


class Placer:
    """Places claims on one plan's pages in the two steps of the module docstring.

    ``first_question`` is what a claim is asked first (the shortlist question, or the page
    question over every page when the plan has no more pages than the shortlist size, so
    ``shortlisting`` is false); ``first_field`` is the page text it shows (``description`` or
    ``scope``). ``requests`` counts the classifier requests made, cached or not."""

    def __init__(self, plan: Mapping[str, Any], classifier: Classifier) -> None:
        self.plan = plan
        self.classifier = classifier
        self.shortlisting = len(plan["pages"]) > SHORTLIST["size"]
        self.first_question = (shortlist_question(plan) if self.shortlisting
                               else page_question(plan, list(plan["pages"])))
        self.first_field = "description" if self.shortlisting else "scope"
        self.requests = 0

    def second_standin(self) -> Question | None:
        """What a claim's second question is priced as before its shortlist is known: the page
        question over ``assign.shortlist.size`` pages whose scopes all have the plan's mean
        scope length; ``None`` when there is no second question."""

        if not self.shortlisting:
            return None
        pages = self.plan["pages"]
        mean = round(sum(len(page["scope"]) for page in pages.values()) / len(pages))
        ids = list(pages)[:SHORTLIST["size"]]
        return page_question({"pages": {pid: {**pages[pid], "scope": "x" * mean} for pid in ids}},
                             ids)

    def classify(self, items: Requests, task: str) -> list[list[Answer]]:
        self.requests += len(items)
        return self.classifier.classify_many(items, task=task) if items else []

    def decide(self, states: Sequence[str], first: Sequence[Mapping[str, float]],
               task: str) -> list[dict[str, float]]:
        """The deciding page probabilities of each claim (``states``) from its answer to
        ``first_question`` (``first``): that answer itself when it was the page question, else
        the page question over the claim's shortlist (one request per claim)."""

        if not self.shortlisting:
            return [dict(probabilities) for probabilities in first]
        items = [(state, [page_question(self.plan, shortlist(probabilities))])
                 for state, probabilities in zip(states, first)]
        return [answers[0].probabilities for answers in self.classify(items, task)]

    def place(self, claims: Sequence[Record], task: str) -> list[dict[str, float]]:
        """The deciding page probabilities of each of ``claims``, in order."""

        states = [claim_state(claim) for claim in claims]
        first = self.classify([(state, [self.first_question]) for state in states], task)
        return self.decide(states, [answers[0].probabilities for answers in first], task)


def sample_claims(claims: Sequence[Record]) -> list[Record]:
    """The fixed-seed sample (``plan.coverage.sample_size`` / ``seed``), in input order."""

    size = min(COVERAGE_CONFIG["sample_size"], len(claims))
    picked = set(random.Random(COVERAGE_CONFIG["seed"]).sample(range(len(claims)), size))
    return [claim for index, claim in enumerate(claims) if index in picked]


def summarize(
    plan: dict[str, Any], picks: Sequence[tuple[str, dict[str, float]]], total_claims: int
) -> dict[str, Any]:
    """The coverage numbers from ``(short_id, probabilities)`` answers of the sample.

    A claim is placed on its most probable option; it is "confident" when that option is a
    page with probability >= ``confident_probability``. Page counts use every claim whose top
    option is a page, confident or not. A page is small when its projected claim count is below
    ``plan.page_claims.fold_below``, large when above ``split_above`` (the size guide the
    planning prompt gives; the projection is an estimate from the sample, so a page near a
    limit may be on either side of it).
    """

    n = len(picks)
    tops = [(sid, max(probs, key=probs.__getitem__), max(probs.values())) for sid, probs in picks]
    confident = {
        sid for sid, top, p in tops if top != NONE and p >= COVERAGE_CONFIG["confident_probability"]
    }
    none_ids = [sid for sid, top, _ in tops if top == NONE]
    counts = Counter(top for _, top, _ in tops if top != NONE)
    page_counts = {page_id: counts.get(page_id, 0) for page_id in plan["pages"]}
    share = {page_id: count / n for page_id, count in page_counts.items()} if n else {}
    projected = {pid: round(s * total_claims) for pid, s in share.items()}
    return {
        "sample_size": n,
        "total_claims": total_claims,
        "confident_share": len(confident) / n if n else 0.0,
        "none_share": len(none_ids) / n if n else 0.0,
        "unsure_share": (n - len(confident) - len(none_ids)) / n if n else 0.0,
        "page_counts": page_counts,
        "projected_claims": projected,
        "small_pages": [pid for pid, size in projected.items() if size < PAGE_CLAIMS["fold_below"]],
        "large_pages": [pid for pid, size in projected.items() if size > PAGE_CLAIMS["split_above"]],
        "none_claims": none_ids,
        "unsure_claims": [sid for sid, top, _ in tops if top != NONE and sid not in confident],
    }


def coverage_check(
    plan: dict[str, Any], claims: Sequence[Record], classifier: Classifier
) -> dict[str, Any]:
    """Place the fixed sample of ``claims`` on ``plan``'s pages (``Placer``) and summarize it."""

    sample = sample_claims(claims)
    placed = Placer(plan, classifier).place(sample, "plan-coverage")
    picks = [(claim["short_id"], probabilities) for claim, probabilities in zip(sample, placed)]
    return summarize(plan, picks, len(claims))


def _unplaced_share(report: dict[str, Any]) -> float:
    return report["none_share"] + report["unsure_share"]


def named_claims(report: dict[str, Any]) -> list[str]:
    """The claims ``findings`` names: the sampled claims not placed confidently, when their
    share is above ``plan.coverage.max_unplaced_share`` (else none)."""

    if _unplaced_share(report) <= COVERAGE_CONFIG["max_unplaced_share"]:
        return []
    return [*report["none_claims"], *report["unsure_claims"]]


def findings(report: dict[str, Any], plan: dict[str, Any]) -> list[str]:
    """The problems worth one revision call, as sentences for the model (empty = none)."""

    found: list[str] = []
    unplaced = _unplaced_share(report)
    if named_claims(report):
        found.append(
            f"{unplaced:.0%} of the sample was not placed confidently: {report['none_share']:.0%} "
            f"fit no page (claims {', '.join(report['none_claims'])}) and "
            f"{report['unsure_share']:.0%} were uncertain (claims "
            f"{', '.join(report['unsure_claims'])})."
        )
    counts, projected = report["page_counts"], report["projected_claims"]
    found += [
        f"Page {pid!r} ({plan['pages'][pid]['title_he']}) attracted only {counts[pid]} of "
        f"{report['sample_size']} sampled claims (about {projected[pid]} of "
        f"{report['total_claims']}): too small for a page of its own (fewer than "
        f"{PAGE_CLAIMS['fold_below']}); make it a section of a neighbouring page."
        for pid in report["small_pages"]
    ]
    found += [
        f"Page {pid!r} ({plan['pages'][pid]['title_he']}) attracted {counts[pid]} of "
        f"{report['sample_size']} sampled claims (about {projected[pid]} of "
        f"{report['total_claims']}): likely too broad (more than {PAGE_CLAIMS['split_above']}); "
        "split it by sub-subject."
        for pid in report["large_pages"]
    ]
    return found
