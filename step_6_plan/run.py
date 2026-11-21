"""Step 6: let the planning model propose the wiki's structure from the claims (contract C7).

How it works, in plain words: the model configured for stage ``plan.stage`` (Fable 5.2) reads
the claim records (C6, ``step_5_same_complaint.claim_records``) without the claims withheld from
the wiki now (``step_6_plan.claim_list``), one compact line each (or, when they do not fit
``plan.max_input_tokens``, a sample of them: ``step_6_plan.fit``), and proposes a tree of
content: an abstraction layer on top (for example the phases of the process), categories
below it, and pages as the leaves (sized by ``plan.page_claims``, at most ``plan.max_pages``
of them, which the prompt states), each with a short scope (about ``plan.scope_chars``
characters) that says what belongs on it and what does not, plus labels that cut across pages
(for example by country). The answer is validated (``step_6_plan.model``), and so is the size
of its page list: the classifier that assigns the claims reads every page's title and scope in
one question, so a page question that does not fit beside the longest claim of the list
(``Classifier.request_fit``, an estimate) is a validation error too. On failure the model gets
ONE retry with the errors. A coverage check (``step_6_plan.coverage``) then asks the cheap
classifier to place a fixed sample of claims using only titles and scopes; if it finds real
problems, the model gets ONE revision call, kept only when it is valid and does not lower the
confident share. At most ``plan.max_model_calls`` model calls per run.

Nothing is paid for that a free check could refuse: before the first call a run refuses when
no page list the prompt allows (``plan.max_pages`` scopes of ``plan.scope_chars`` characters)
could fit the classifier (``coverage.ceiling_fit``). The prompt's token count is checked with
the counting endpoint before each call: a first prompt that would not fit the context window
(minus ``plan.max_output_tokens``) fails with a clear message instead of being truncated; a
revision request that would not fit is skipped with a warning and the first plan is kept.

The calls go through the batch API (half price; the answer comes within minutes to about an
hour) when ``plan.batch`` is on and the plan stage's client has one: each call (plan, retry,
revision) is one resumable batch of one request, so an interrupted run picks its batch up
again (``LLMClient``; the answers are in the disk cache either way). ``--sync``
(``run(use_batch=False)``) keeps plain calls. ``metadata.batch`` records the route.

A plan is curated, not derived: the owner edits it (``step_6_plan.operations``, the plan
review tool). So a normal run on an existing plan makes NO model call and writes nothing: it
validates the plan and reports how many claim records are not among the plan's
``planned_claims`` (the claims newer than it, and the ones withheld when it was planned; step
7 assigns them all). Only ``run(rebuild=True)`` / ``--rebuild`` plans again, after backing up
the edited plan. A run that would plan refuses, before any model call, while an entity list
still waits for the same-complaint check (step 5): the owner reviews the Withheld page first.
``--estimate`` (``step_6_plan.estimate``) reports what a planning run would send and cost; no
model call, nothing written.

    python -m step_6_plan.run [--rebuild] [--estimate] [--sync]

Output: ``wiki_plan.json`` == ``wiki_plan_edited.json`` after a planning run (C7, see
``step_6_plan.model``) and ``coverage_report.json`` (the coverage numbers of that run).
"""

from __future__ import annotations

import argparse
import json
import logging
from collections.abc import Sequence
from typing import Any

from step_5_same_complaint.claim_records import ClaimSources, Record, load_claim_records
from step_6_plan.claim_list import PlanningList, PlanningRefused
from step_6_plan.coverage import (
    COVERAGE_CONFIG,
    ceiling_fit,
    ceiling_refusal,
    coverage_check,
    findings,
    longest_state,
    named_claims,
    page_list_error,
    page_question,
)
from step_6_plan.estimate import estimate_plan
from step_6_plan.fit import fitted_prompt
from step_6_plan.model import PLAN_CONFIG, PlanError, validation_errors
from step_6_plan.prompt import (
    PROPOSAL_SCHEMA,
    initial_request,
    plan_from_proposal,
    retry_request,
    revision_request,
)
from utils.config import LLM_CONFIG
from utils.json_io import write_json_file
from utils.llm_client import BatchRequest, Classifier, LLMClient
from utils.llm_client.ask import ask_json
from utils.logging_setup import git_commit, setup_step_logging
from utils.model_prices import stage_model
from utils.paths import PLAN, PLAN_COVERAGE_PATH, STEP_6, Artifact, resolve, resolve_claims_path
from utils.reconcile import guarded_write
from utils.timestamps import utc_now
from utils.token_counters import AnthropicTokenCounter, TokenCounter


class Planner:
    """The model calls of one planning run over a fixed list of claims (the prompt lists all of
    them or a sample that fits ``plan.max_input_tokens``). ``classifier`` sizes each answer's
    page question; ``batch``: send each call as a resumable batch of one request."""

    def __init__(
        self,
        claims: Sequence[Record],
        llm: LLMClient,
        count_tokens: TokenCounter,
        classifier: Classifier,
        logger: logging.Logger,
        *,
        batch: bool,
    ) -> None:
        self.claims = claims
        self.short_ids = {claim["short_id"] for claim in claims}
        self.llm = llm
        self.count_tokens = count_tokens
        self.classifier = classifier
        self.longest_state = longest_state(claims)
        self.logger = logger
        self.batch = batch
        self.budget = PLAN_CONFIG["context_window_tokens"] - PLAN_CONFIG["max_output_tokens"]
        self.prompt = fitted_prompt(claims)
        self.shown_count = len(self.prompt.shown)
        self.input_tokens: list[int] = []
        logger.info(
            f"Plan prompt: {self.shown_count} of {len(claims)} claims listed; about "
            f"{self.prompt.estimated_tokens} input tokens by characters (plan.max_input_tokens "
            f"{PLAN_CONFIG['max_input_tokens']})"
        )

    @property
    def calls_left(self) -> int:
        return PLAN_CONFIG["max_model_calls"] - len(self.input_tokens)

    def _counted(self, request: str) -> tuple[str, int]:
        """The user message for ``request`` and its input tokens (counting endpoint)."""

        user = self.prompt.user(request)
        return user, self.count_tokens(self.prompt.system, user)

    def _call(self, user: str, tokens: int, task: str) -> dict[str, Any]:
        """One model call, plain or as a resumable batch of one request."""

        self.input_tokens.append(tokens)
        route = "through the batch API" if self.batch else "plain call"
        self.logger.info(f"Plan {task}: {tokens} input tokens; calling {self.llm.model} ({route})")
        if not self.batch:
            return self.llm.complete_json(
                self.prompt.system, user, task=task, response_schema=PROPOSAL_SCHEMA
            )
        request = BatchRequest(task, self.prompt.system, user, task=task,
                               response_schema=PROPOSAL_SCHEMA)
        answers = ask_json(self.llm, [request], batch=True, logger=self.logger, resumable=True)
        if task not in answers:
            raise RuntimeError(
                f"The plan's {task} call through the batch API gave no usable answer "
                "(unparseable, refused or cut off at plan.max_output_tokens; see the LLM log "
                "and its failure log). Nothing was written."
            )
        return answers[task]

    def _ask(self, request: str, task: str) -> dict[str, Any]:
        if self.calls_left <= 0:
            raise RuntimeError(f"plan.max_model_calls ({PLAN_CONFIG['max_model_calls']}) used up")
        user, tokens = self._counted(request)
        if tokens > self.budget:
            raise ValueError(
                f"The planning prompt has {tokens} input tokens ({self.shown_count} of "
                f"{len(self.claims)} claims listed); with plan.max_output_tokens="
                f"{PLAN_CONFIG['max_output_tokens']} it does not fit plan.context_window_tokens="
                f"{PLAN_CONFIG['context_window_tokens']}. Nothing was sent. The list was fitted "
                f"to plan.max_input_tokens={PLAN_CONFIG['max_input_tokens']} by characters "
                f"(plan.chars_per_token={PLAN_CONFIG['chars_per_token']}): lower one of them."
            )
        return self._call(user, tokens, task)

    def _checked(self, raw: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
        """The answer as a plan and every problem with it, the page question's size beside the
        longest claim of the list included."""

        plan, errors = plan_from_proposal(raw, self.short_ids)
        fit = self.classifier.request_fit(self.longest_state, [page_question(plan)])
        return plan, errors if fit.fits else [*errors, page_list_error(fit)]

    def propose(self) -> dict[str, Any]:
        """A fresh, valid plan (one retry with the validation errors), else ``PlanError``."""

        raw = self._ask(initial_request(self.shown_count, len(self.claims)), "plan")
        plan, errors = self._checked(raw)
        if errors and self.calls_left > 0:
            self.logger.warning(f"Plan failed validation ({len(errors)} problems); retrying: {errors}")
            raw = self._ask(
                retry_request(self.shown_count, len(self.claims), raw, errors), "plan-retry"
            )
            plan, errors = self._checked(raw)
        if errors:
            raise PlanError(["the planning model's answer failed validation twice", *errors])
        return plan

    def revise(self, plan: dict[str, Any], report: dict[str, Any]) -> dict[str, Any] | None:
        """One revision call fed with the coverage report's findings (and the lines of the
        claims they name that the list does not show); ``None`` if no call is left, the
        request does not fit the input budget (no call is made) or the revised plan is invalid
        (the caller keeps the plan it has)."""

        if self.calls_left <= 0:
            self.logger.info("Plan revision skipped: no model call left")
            return None
        named = set(named_claims(report)) - {claim["short_id"] for claim in self.prompt.shown}
        unlisted = [claim for claim in self.claims if claim["short_id"] in named]
        request = revision_request(plan, report["sample_size"], report["findings"], unlisted)
        user, tokens = self._counted(request)
        if tokens > self.budget:
            self.logger.warning(
                f"Plan revision skipped, no call made: its request has {tokens} input tokens, "
                f"more than the {self.budget} that fit (plan.context_window_tokens "
                f"{PLAN_CONFIG['context_window_tokens']} - plan.max_output_tokens "
                f"{PLAN_CONFIG['max_output_tokens']}); the first plan is kept. Lower "
                "plan.max_input_tokens to leave the revision more room."
            )
            return None
        revised, errors = self._checked(self._call(user, tokens, "plan-revise"))
        if errors:
            self.logger.warning(f"Revised plan is invalid; keeping the first plan: {errors}")
            return None
        return revised


def _coverage_line(report: dict[str, Any]) -> str:
    return (
        f"confident {report['confident_share']:.0%}, none {report['none_share']:.0%}, "
        f"unsure {report['unsure_share']:.0%} of {report['sample_size']}; "
        f"small pages {report['small_pages']}, large pages {report['large_pages']}"
    )


def _plan_and_check(planner: Planner) -> tuple[dict[str, Any], dict[str, Any]]:
    """Propose, check coverage and revise at most once; returns ``(plan, coverage report)``."""

    claims, classifier = planner.claims, planner.classifier
    plan = planner.propose()
    report = coverage_check(plan, claims, classifier)
    report["findings"] = findings(report, plan)
    planner.logger.info(f"Coverage: {_coverage_line(report)}")
    if not (report["findings"] and COVERAGE_CONFIG["revise"]):
        return plan, report
    revised = planner.revise(plan, report)
    if revised is None:
        return plan, report
    revised_report = coverage_check(revised, claims, classifier)
    revised_report["findings"] = findings(revised_report, revised)
    planner.logger.info(f"Coverage after revision: {_coverage_line(revised_report)}")
    if revised_report["confident_share"] < report["confident_share"]:
        planner.logger.warning("The revision lowered the confident share; keeping the first plan")
        return plan, {**report, "revision": {"kept": False, "revised_plan": revised,
                                             "revised_report": revised_report}}
    return revised, {**revised_report, "revision": {"kept": True, "first_plan": plan,
                                                    "first_report": report}}


def run(
    *,
    sources: ClaimSources = ClaimSources(),
    artifact: Artifact = PLAN,
    rebuild: bool = False,
    estimate: bool = False,
    use_batch: bool = True,
    llm: LLMClient | None = None,
    classifier: Classifier | None = None,
    count_tokens: TokenCounter | None = None,
) -> dict[str, Any]:
    """Plan the wiki if there is no plan yet (or on ``rebuild``); otherwise only check it.

    ``sources``: the files the claim records are joined from (default: the effective claims
    and entities, the audit and the manual contradictions), with the same-complaint answers
    and marks that decide what is withheld. ``llm``, ``classifier`` and ``count_tokens``
    default to the configured stages. Returns ``written``, ``model_calls``, ``page_count``,
    ``label_count``, ``plan_path`` and, after a planning run, ``input_tokens``, ``coverage``
    (the report) and ``backup``; after a check run, ``unplanned_claims`` (claim records not
    among the plan's ``planned_claims``). ``estimate``: no model call, nothing written; returns
    ``step_6_plan.estimate.estimate_plan``'s numbers. ``use_batch=False`` (``--sync``): plain
    calls; otherwise the batch API when ``plan.batch`` is on and the client has one. A
    planning run raises ``PlanningRefused`` before any model call while an entity list waits
    for the same-complaint check, or when no page list the prompt allows could fit the
    classifier (``coverage.ceiling_refusal``).
    """

    logger = setup_step_logging(STEP_6)
    records = load_claim_records(sources)
    current = resolve(artifact)
    would_call = rebuild or not current.is_file()
    if not would_call and not estimate:
        plan = json.loads(current.read_text(encoding="utf-8"))
        errors = validation_errors(plan)
        if errors:
            raise PlanError([f"{current} is not a valid C7 plan; fix it in the plan review "
                             "tool, or plan again with --rebuild (backs it up first)", *errors])
        planned = set(plan["metadata"].get("planned_claims") or [])
        unplanned = sum(1 for claim in records if claim["short_id"] not in planned)
        logger.info(
            f"Plan {current}: {len(plan['pages'])} pages, {len(plan['labels'])} labels; kept "
            f"as is (curated; --rebuild to plan again). {unplanned} of {len(records)} claims "
            "were not in the planner's list: newer than the plan, or withheld when it was made."
        )
        return {"written": False, "model_calls": 0, "page_count": len(plan["pages"]),
                "label_count": len(plan["labels"]), "unplanned_claims": unplanned,
                "plan_path": str(current)}

    planning = PlanningList.load(records, sources)
    llm = llm or LLMClient.for_stage(
        PLAN_CONFIG["stage"], max_tokens=PLAN_CONFIG["max_output_tokens"], logger=logger
    )
    batch = use_batch and bool(PLAN_CONFIG["batch"]) and llm.supports_batch()
    classifier = classifier or Classifier.for_stage(COVERAGE_CONFIG["stage"], logger=logger)
    if estimate:
        model = stage_model(PLAN_CONFIG["stage"])
        return estimate_plan(planning, count_tokens or AnthropicTokenCounter(model), model,
                             classifier, would_call=would_call, batch=batch, logger=logger)
    claims = planning.claims
    refusal = planning.refusal() or ceiling_refusal(ceiling_fit(claims, classifier))
    if refusal:
        raise PlanningRefused(refusal)
    logger.info(f"Planning list: {len(claims)} of {len(records)} claims; "
                f"{planning.withheld_left_out} withheld from the wiki are left out; route: "
                f"{'the batch API' if batch else 'plain calls'}")
    planner = Planner(claims, llm, count_tokens or AnthropicTokenCounter(llm.model), classifier,
                      logger, batch=batch)
    plan, report = _plan_and_check(planner)
    plan["metadata"] = {
        **plan["metadata"],
        "source": str(sources.claims or resolve_claims_path()),
        "stage": PLAN_CONFIG["stage"],
        "prompt_version": PLAN_CONFIG["prompt_version"],
        "model": llm.model,
        "effort": LLM_CONFIG["stages"][PLAN_CONFIG["stage"]].get("thinking_param"),
        "generated_at": utc_now(),
        "git_commit": git_commit(),
        "config": PLAN_CONFIG,
        "claim_count": len(claims),
        "withheld_left_out": planning.withheld_left_out,
        "shown_claim_count": planner.shown_count,
        "sample_seed": PLAN_CONFIG["sample_seed"],
        "planned_claims": sorted(planner.short_ids),
        "model_calls": len(planner.input_tokens),
        "input_tokens": planner.input_tokens,
        "batch": batch,
        "retired_ids": [],
    }
    backup = guarded_write(artifact.edited, plan, backup=True)
    guarded_write(artifact.original, plan, backup=rebuild)
    run_meta = {key: plan["metadata"][key] for key in ("generated_at", "git_commit", "model")}
    write_json_file({**report, "metadata": run_meta}, PLAN_COVERAGE_PATH)
    logger.info(
        f"Plan written: {len(plan['pages'])} pages, {len(plan['labels'])} labels, "
        f"{len(planner.input_tokens)} model calls (input tokens {planner.input_tokens}); "
        f"coverage {_coverage_line(report)}; backup {backup}"
    )
    return {"written": True, "model_calls": len(planner.input_tokens),
            "page_count": len(plan["pages"]), "label_count": len(plan["labels"]),
            "plan_path": str(artifact.edited), "input_tokens": planner.input_tokens,
            "coverage": report, "backup": str(backup) if backup else None}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Step 6: plan the wiki structure (C7).")
    parser.add_argument("--rebuild", action="store_true",
                        help="plan again with the model (backs up the edited plan first)")
    parser.add_argument("--estimate", action="store_true",
                        help="count the planning prompt's tokens and price a planning run; no "
                             "model call, nothing written")
    parser.add_argument("--sync", action="store_true",
                        help="plain calls instead of the batch API (when plan.batch is on)")
    args = parser.parse_args(argv)
    run(rebuild=args.rebuild, estimate=args.estimate, use_batch=not args.sync)


if __name__ == "__main__":
    main()
