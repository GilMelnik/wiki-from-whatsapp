"""What a planning run would send and roughly cost: ``python -m step_6_plan.run --estimate``.

No model call, nothing written. The prompt is the one the first planning call sends
(``step_6_plan.fit`` over the planning list, ``step_6_plan.claim_list``); its input tokens are
counted by the counting endpoint (free; the same count the step makes before every call).
How long the model's answer is cannot be known before, so output is a low and a high figure
per call (``plan.estimate.output_tokens_per_call``), priced with ``utils.model_prices.usd``
for the plan stage's model, both on the plain route and through the batch API
(``update.estimate.batch_discount``). A revision call (``plan.coverage.revise``) is priced like
the first call (its request holds the proposed plan and the findings too, so it reads somewhat
more); the ceiling is ``plan.max_model_calls`` such calls.

One coverage check (``step_6_plan.coverage``) is priced for an ASSUMED plan, since the real
one is not known before the call: ``plan.estimate.coverage_plan`` pages with descriptions and
scopes of that many characters (ids short, titles left out). Each claim of the fixed sample is
asked the shortlist question over that plan, then the page question over
``assign.shortlist.size`` of its scopes; the input tokens are the classifier's estimate from
characters (upper-leaning).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from step_5_same_complaint.claim_records import Record
from step_6_plan.claim_list import PlanningList
from step_6_plan.coverage import COVERAGE_CONFIG, Placer, claim_state, sample_claims
from step_6_plan.fit import fitted_prompt
from step_6_plan.model import PLAN_CONFIG
from step_6_plan.prompt import initial_request
from utils.llm_client import Classifier
from utils.model_prices import ESTIMATE_CONFIG, usd
from utils.token_counters import TokenCounter

OUTPUT_TOKENS = PLAN_CONFIG["estimate"]["output_tokens_per_call"]
COVERAGE_PLAN = PLAN_CONFIG["estimate"]["coverage_plan"]


def _dollars(span: list[float]) -> str:
    return f"${span[0]:.2f}-${span[1]:.2f}"


def _prices(model: str, tokens: int, outputs: list[int], factor: float) -> dict[str, Any]:
    """One call, a revision call and the ceiling, each ``[low, high]``, times ``factor``."""

    call = [round(factor * usd(model, tokens, out), 4) for out in outputs]
    return {"call": call, "revision": call if COVERAGE_CONFIG["revise"] else None,
            "ceiling": [round(PLAN_CONFIG["max_model_calls"] * end, 4) for end in call]}


def _price_line(prices: dict[str, Any]) -> str:
    revision = prices["revision"]
    return (f"one planning call {_dollars(prices['call'])}, a revision call "
            f"{_dollars(revision) if revision else 'none (plan.coverage.revise is off)'}, at most "
            f"{PLAN_CONFIG['max_model_calls']} calls {_dollars(prices['ceiling'])}")


def assumed_plan() -> dict[str, Any]:
    """The plan a coverage check is priced for (``plan.estimate.coverage_plan``)."""

    page = {"title_he": "", "description": "x" * COVERAGE_PLAN["description_chars"],
            "scope": "x" * COVERAGE_PLAN["scope_chars"]}
    return {"pages": {f"p{index}": page for index in range(COVERAGE_PLAN["pages"])}}


def coverage_requests(claims: Sequence[Record], classifier: Classifier) -> tuple[int, int | None]:
    """The requests one coverage check over ``assumed_plan`` sends for the fixed sample of
    ``claims``, and their input tokens by estimate (``None``: the classifier has no sizes)."""

    placer = Placer(assumed_plan(), classifier)
    questions = [placer.first_question, placer.second_standin()]
    requests = [(claim_state(claim), [question]) for claim in sample_claims(claims)
                for question in questions if question is not None]
    sizes = [classifier.request_fit(state, asked).request_tokens for state, asked in requests]
    return len(requests), None if None in sizes else sum(sizes)


def estimate_plan(planning: PlanningList, count_tokens: TokenCounter, model: str,
                  classifier: Classifier, *, would_call: bool, batch: bool,
                  logger: logging.Logger) -> dict[str, Any]:
    """The planning list's numbers, the first call's input tokens, the price ranges on both
    routes and what one coverage check of an assumed plan costs (see the module docstring).
    ``would_call``: a run would plan (no plan yet, or ``--rebuild``); ``batch``: the route it
    would take."""

    prompt = fitted_prompt(planning.claims)
    shown, total = len(prompt.shown), len(planning.claims)
    tokens = count_tokens(prompt.system, prompt.user(initial_request(shown, total)))
    outputs = [OUTPUT_TOKENS["low"], OUTPUT_TOKENS["high"]]
    sync = _prices(model, tokens, outputs, 1.0)
    batched = _prices(model, tokens, outputs, ESTIMATE_CONFIG["batch_discount"])
    requests, coverage_tokens = coverage_requests(planning.claims, classifier)
    coverage_usd = (None if coverage_tokens is None
                    else round(usd(classifier.model, coverage_tokens), 4))
    refusal = planning.refusal() if would_call else None
    if not would_call:
        status = "A run would make no model call: a plan exists (--rebuild plans again)."
    elif refusal:
        status = f"A run would refuse now: {refusal}"
    else:
        status = f"A run would plan now, through {'the batch API' if batch else 'plain calls'}."
    coverage_line = ("no estimate (the classifier's provider has no size limits)"
                     if coverage_usd is None else
                     f"about ${coverage_usd:.2f} ({requests} requests, about {coverage_tokens} "
                     f"input tokens by characters, an upper-leaning estimate; "
                     f"{classifier.model}) for an ASSUMED plan of {COVERAGE_PLAN['pages']} pages "
                     f"with descriptions of {COVERAGE_PLAN['description_chars']} and scopes of "
                     f"{COVERAGE_PLAN['scope_chars']} characters, titles not counted "
                     "(plan.estimate.coverage_plan; the real plan is not known before the call)")
    logger.info(
        f"Plan estimate ({model}): {total} claims in the list, {planning.withheld_left_out} "
        f"withheld claims left out, the prompt shows {shown}; {tokens} input tokens (counting "
        f"endpoint); plain calls: {_price_line(sync)}; batch API: {_price_line(batched)} "
        f"(output {outputs[0]}-{outputs[1]} tokens per call). One coverage check: "
        f"{coverage_line}. {status}"
    )
    return {"estimate": True, "written": False, "model_calls": 0, "model": model,
            "claim_count": total, "withheld_left_out": planning.withheld_left_out,
            "shown_claim_count": shown, "input_tokens": tokens, "output_tokens": outputs,
            "usd": sync, "usd_batch": batched, "batch": batch,
            "coverage_requests": requests, "coverage_input_tokens": coverage_tokens,
            "coverage_usd": coverage_usd,
            "max_model_calls": PLAN_CONFIG["max_model_calls"],
            "waiting_lists": planning.waiting_lists, "would_call": would_call,
            "refused": refusal is not None}
