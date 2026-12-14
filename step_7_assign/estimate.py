"""Step 7's ``--estimate`` report: the counts of ``AssignmentRun.estimate`` with the size
checks of the largest requests (``Asker.size_checks``), and the one log line that says them in
plain words: the mode a page change is followed in, what is counted exactly and what is an
upper bound."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Any

from step_6_plan.coverage import SHORTLIST
from step_7_assign.asker import SizeCheck
from step_7_assign.rules import ALL, UNPLACED

MODE_WORDS = {
    UNPLACED: "after a plan change the run asks again only the claims on no page",
    ALL: "after a plan change the run asks again every claim the change may move and screens "
         "the others",
}


def _price(tokens: int | None, dollars: float | None, model: str) -> str:
    if tokens is None:
        return "no size estimate (the classifier's provider has no size limits)"
    return (f"about {tokens} input tokens, about ${dollars:.2f} ({model}; by characters, an "
            "upper-leaning estimate)")


def _log(result: Mapping[str, Any], model: str, refusal: str | None,
         logger: logging.Logger) -> None:
    second, screens = result["classifier_second_requests"], result["classifier_screen_requests"]
    seconds = (f"; {second} of them are requests two, priced as the page question over "
               f"{SHORTLIST['size']} scopes of the plan's mean scope length, since a claim's "
               "shortlist is not known before asking (not looked up in the cache)"
               if second else "")
    screening = f"; {screens} of them are screening requests" if screens else ""
    bound = (f"; upper bound, if the screen let every screened claim in: "
             f"{result['upper_bound_requests']} more requests for their page question (not "
             "looked up in the cache), "
             f"{_price(result['upper_bound_input_tokens'], result['upper_bound_usd'], model)}"
             if result["claims_screened"] else "")
    sizes = [f"{check['request']} {'fits' if check['fits'] else 'does NOT fit'}: about "
             f"{check['tokens']} of {check['limit']} tokens by estimate ({check['part']})"
             for check in result["largest_requests"] if check["tokens"] is not None]
    size = refusal or (f"Largest requests: {'; '.join(sizes)}." if sizes
                       else "The classifier has no size limits.")
    mode = result["after_plan_change"]
    logger.info(
        f"Assignment estimate ({MODE_WORDS[mode]}: mode {mode!r}): "
        f"{result['claims_asked']} claims asked in full, {result['claims_page_asked']} asked "
        f"their page again, {result['claims_screened']} screened for new or re-scoped pages; "
        f"{result['classifier_requests']} classifier requests to send "
        f"({result['classifier_cached']} answered by the cache{seconds}{screening}), "
        f"{_price(result['classifier_input_tokens'], result['classifier_usd'], model)}{bound}; "
        f"at most {result['proposal_calls_max']} proposal calls"
        f"{' by batch' if result['proposal_batch'] else ''} for "
        f"{result['proposal_candidates_max']} candidates. {size}"
    )


def report(counts: Mapping[str, Any], checks: Sequence[SizeCheck], refusal: str | None,
           model: str, logger: logging.Logger) -> dict[str, Any]:
    """``counts`` with ``refused`` and ``largest_requests`` (one ``{request, fits, tokens,
    limit, part}`` per check), logged in one line."""

    result = {**counts, "refused": refusal is not None,
              "largest_requests": [{"request": check.name, "fits": check.fit.fits,
                                    "tokens": check.fit.tokens, "limit": check.fit.limit,
                                    "part": check.fit.part} for check in checks]}
    _log(result, model, refusal, logger)
    return result
