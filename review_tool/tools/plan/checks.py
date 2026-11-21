"""Warnings about a valid plan: things the C7 rules allow but the owner probably wants to fix.

Each warning is ``{code, ids, text, tone}`` with an English sentence that names the items by
title and says what to do; ``tone`` is ``warning``, or ``info`` for a page a little outside the
usual size that may well be right. They are advice; nothing is refused because of them here.

The page list's size: the assignment (step 7) first sends every page's title and one-sentence
description in one classifier question (the shortlist question), then the full scopes of the
few closest pages, and refuses to run when its largest requests do not fit the classifier's
limits (``step_7_assign.asker.Asker.size_checks``, an estimate by characters). The same checks
are shown here, for the request fullest against its limit: nothing while there is room,
``info`` once it fills ``plan.review.page_list_nearly_full`` of the limit, ``warning`` (step 7
will refuse) when it is over; the text names the longest descriptions or scopes.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Collection, Mapping
from typing import Any

from review_tool.tools.plan.sizes import FOLD, GUIDE, LARGE, SMALL, SPLIT
from step_5_same_complaint.claim_records import Record
from step_6_plan.model import PLAN_CONFIG, iter_nodes
from step_6_plan.operation_requests import quote
from step_7_assign.asker import Asker
from step_7_assign.rules import ASSIGN_CONFIG
from utils.llm_client import Classifier

_PARENTHESIZED = re.compile(r"\([^)]*\)")
_NOT_A_LETTER = re.compile(r"[^\w\s]")


def _core(title: str) -> str:
    """A title without parenthesized remarks and punctuation, spaces collapsed."""

    return " ".join(_NOT_A_LETTER.sub(" ", _PARENTHESIZED.sub(" ", title)).split())


def _label_like_page(plan: dict[str, Any]) -> list[dict[str, Any]]:
    """A label whose title is a page's title, part of it, or one of its Hebrew aliases: the
    same subject would live in two places (e.g. a country label next to that country's page)."""

    found = []
    for label_id, label in plan["labels"].items():
        core = _core(label["title_he"])
        if len(core) < 2:
            continue
        for page_id, page in plan["pages"].items():
            aliases = {_core(alias) for alias in page["aliases"]["he"]}
            if core in _core(page["title_he"]) or core in aliases:
                found.append({
                    "code": "label_like_page",
                    "ids": [label_id, page_id],
                    "text": f"The label {quote(label['title_he'])} overlaps the page "
                            f"{quote(page['title_he'])}: the same subject would appear in two "
                            "places. You can delete the label, merge it into another label or "
                            "sharpen its description.",
                })
                break
    return found


def _same_titles(plan: dict[str, Any]) -> list[dict[str, Any]]:
    by_title: dict[str, list[str]] = defaultdict(list)
    for node, _ in iter_nodes(plan["tree"]):
        by_title[_core(node["title_he"])].append(node["id"])
    for label_id, label in plan["labels"].items():
        by_title[_core(label["title_he"])].append(label_id)
    return [
        {"code": "same_title", "ids": ids,
         "text": f"{len(ids)} items are called {quote(title)}: they are hard to tell apart in "
                 "the navigation and in the assignment."}
        for title, ids in by_title.items() if len(ids) > 1
    ]


def _empty_categories(plan: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {"code": "empty_category", "ids": [node["id"]],
         "text": f"The category {quote(node['title_he'])} has no pages; the site will skip it. "
                 "Move a page into it or delete it."}
        for node, _ in iter_nodes(plan["tree"])
        if node["id"] not in plan["pages"]
        and not any(n["id"] in plan["pages"] for n, _ in iter_nodes(node["children"]))
    ]


def _lonely_kinds(plan: dict[str, Any]) -> list[dict[str, Any]]:
    kinds: dict[str, list[str]] = defaultdict(list)
    for label_id, label in plan["labels"].items():
        kinds[label["kind"]].append(label_id)
    return [
        {"code": "single_label_kind", "ids": ids,
         "text": f"The label kind {kind} has only one label "
                 f"({quote(plan['labels'][ids[0]]['title_he'])}). Maybe it belongs to another kind."}
        for kind, ids in kinds.items() if len(ids) == 1
    ]


def _pages_without_examples(plan: dict[str, Any], short_ids: set[str] | None) -> list[dict[str, Any]]:
    found = []
    for page_id, page in plan["pages"].items():
        examples = page["example_claims"]
        known = examples if short_ids is None else [s for s in examples if s in short_ids]
        if not known:
            found.append({
                "code": "no_examples",
                "ids": [page_id],
                "text": f"The page {quote(page['title_he'])} has no example claims"
                        + ("" if not examples else " that still exist")
                        + ": it is hard to check whether its scope says what you meant.",
            })
    return found


def _budget(plan: dict[str, Any]) -> list[dict[str, Any]]:
    left = PLAN_CONFIG["max_pages"] - len(plan["pages"])
    if left > 0:
        return []
    return [{"code": "page_budget", "ids": [],
             "text": f"The plan has reached the maximum number of pages ({PLAN_CONFIG['max_pages']}): "
                     "a new page or a split first needs another page merged or deleted."}]


def _page_list_size(plan: dict[str, Any], claims: Collection[Record] | None) -> list[dict[str, Any]]:
    """Step 7's largest requests against the classifier's limit (see the module docstring);
    nothing without claim records (no longest claim to measure with)."""

    if not claims:
        return []
    checks = [check for check in
              Asker(plan, Classifier.for_stage(ASSIGN_CONFIG["stage"])).size_checks(claims)
              if check.fit.tokens is not None and check.fit.limit is not None]
    if not checks:
        return []
    check = max(checks, key=lambda found: found.fit.tokens / found.fit.limit)
    fit = check.fit
    request = (f"the assignment's largest {check.name} ({check.holds}) comes to about "
               f"{fit.tokens} of the {fit.limit} tokens the classifier takes ({fit.limit_key}), "
               "by estimate with the longest claim")
    if not fit.fits:
        return [{"code": "page_list_too_long", "ids": [], "tone": "warning",
                 "text": f"The page list is too long for the classifier: {request}. Step 7 will "
                         f"refuse to run. {check.advice}"}]
    if fit.tokens < fit.limit * PLAN_CONFIG["review"]["page_list_nearly_full"]:
        return []
    return [{"code": "page_list_nearly_full", "ids": [], "tone": "info",
             "text": f"The page list is nearly as long as the classifier takes: {request}. A new "
                     "page or a longer text may push it over, and then step 7 refuses to run. "
                     f"{check.advice}"}]


_SIZE_ADVICE = {
    FOLD: ("warning", f"fewer than {GUIDE['fold_below']}: the size guide makes a subject this small "
                      "a section of a neighbouring page. Merge it into the page it belongs with, or "
                      "widen its scope."),
    SMALL: ("info", f"under the usual {GUIDE['typical_min']} to {GUIDE['typical_max']}. Fine if the "
                    "subject is this narrow; otherwise widen its scope or merge it into a "
                    "neighbouring page."),
    LARGE: ("info", f"over the usual {GUIDE['typical_min']} to {GUIDE['typical_max']}. Fine if it is "
                    "one subject; split it if it covers several."),
    SPLIT: ("warning", f"more than {GUIDE['split_above']}: the size guide says to split it by "
                       "sub-subject."),
}


def _sizes(plan: dict[str, Any], sizes: Mapping[str, Mapping[str, Any]] | None) -> list[dict[str, Any]]:
    """A page outside the size guide, by its exact count of claims (``sizes.page_sizes``)."""

    if sizes is None:
        return []
    found = []
    for page_id, size in sizes.items():
        if size["flag"] is None:
            continue
        tone, advice = _SIZE_ADVICE[size["flag"]]
        found.append({"code": f"{size['flag']}_page", "ids": [page_id], "tone": tone,
                      "text": f"The page {quote(plan['pages'][page_id]['title_he'])} is the main "
                              f"page of {size['claims']} claims, {advice}"})
    return found


def plan_warnings(
    plan: dict[str, Any],
    *,
    claims: Mapping[str, Record] | None,
    sizes: Mapping[str, Mapping[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Every warning about ``plan``. ``claims`` = the claim records by short id (``None`` when
    there are no claim records yet); ``sizes`` = ``sizes.page_sizes`` (``None`` before step 7
    has run)."""

    short_ids = set(claims) if claims is not None else None
    found = [
        *_budget(plan),
        *_label_like_page(plan),
        *_same_titles(plan),
        *_empty_categories(plan),
        *_lonely_kinds(plan),
        *_pages_without_examples(plan, short_ids),
    ]
    return [*({"tone": "warning", **warning} for warning in found),
            *_page_list_size(plan, claims.values() if claims is not None else None),
            *_sizes(plan, sizes)]
