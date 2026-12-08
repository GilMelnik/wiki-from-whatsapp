"""Step 9: the placement check, sections and paragraphs written on the wrong page.

How it works, in plain words: the pages are written one by one (step 8), each from the claims
assigned to it, so a group of claims assigned to the wrong page becomes a section or a
paragraph there. The model of stage ``placement.stage`` reads the plan (every written page's
title, description and scope), every page's headings, and an outline of some pages: their
sections and sub-sections with the first sentence of each paragraph (``outline``). It lists
the units and paragraphs that belong on another page by the two pages' scopes, with the target
page, a unit there to stand next to, a Hebrew heading for paragraphs, how sure it is and why
(``prompt``). Code checks every finding (``prompt.checked``) and keeps every one, usable or
not, with its problem. The owner then decides in the review site's Outline tool, where code
moves a section or a paragraph with its references (``step_8_write_pages.section_move``); no
model rewrites a page.

The pages a run sends go, in the plan's order, into requests of ``placement.pages_per_request``
pages; every request holds the whole plan and every page's headings. All requests of a run are
ONE resumable batch (half price) when the stage's provider has a batch API; ``--sync`` sends
them one by one. A request without a usable answer loses only its own pages: their claims are
not marked seen, so the next run sends them again.

Which pages are due: a page is sent when it cites a claim (a ``[^g-…]`` mark of its effective
body) that the step has not yet seen on any page; the record keeps every claim cited on a page
whose request was answered (``claims_seen``). So a page is due when step 8 wrote it or an update
brought it a new claim. A text that changed without a new claim (proofreading, a section or a
paragraph moved by code, which carries its claims to a page they were seen on before, a hand
fix) makes no page due, and neither does a change of the plan alone. ``--rebuild`` sends every
page. When nothing is due the step calls no model; it writes nothing either, unless its record
is older than the plan or the pages it read (then only ``metadata`` is refreshed, so the stale
notice clears) or there is no record yet.

    python -m step_9_review.run [--estimate] [--rebuild] [--sync]

``--estimate``: the requests and pages that are due, their input tokens (the free counting
endpoint; the update's estimate counts by characters) and their rough price; no model call,
nothing written.

Output (contract C12, the placement record; replaces the old review's suggestions), one file
``PLACEMENT_PATH`` with no edited copy (the owner's decisions live with the Outline tool)::

    {"claims_seen": ["g-…", …],
     "findings": [{run, request, page_id, unit: {ref, heading, parent, level}, whole,
                   paragraphs: [n], blocks: ["p-…"], heading, target,
                   near: {ref, heading, parent, level} | null, certainty, reason, problem}],
     "runs": [{run, at, rebuild, batch, model, pages_due,
               requests: [{request, pages, answered, findings, usable, failed}]}],
     "metadata": {stage, model, effort, config, git_commit, generated_at, sources: {plan,
                  pages}, summary: {runs, findings, usable, claims_seen}}}

Every run appends to ``runs`` and its findings to ``findings`` (a rebuild too: the record keeps
every finding of every run); ``problem`` is "" for a usable finding. ``paragraphs`` and
``blocks`` (the block ids of ``step_8_write_pages.paragraphs`` at the time of the run) are
empty for a whole unit; ``near`` is ``null`` when the model named no unit of the target page.
The file is written under its lock after a backup.
"""

from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from step_8_write_pages.checks import cited_ids
from step_9_review.inputs import batch_available, effective_pages, effective_plan
from step_9_review.outline import PLACEMENT_CONFIG, PlacementInput
from step_9_review.prompt import SCHEMA, SYSTEM, checked
from utils.config import LLM_CONFIG
from utils.json_io import read_json_if_present
from utils.llm_client import BatchRequest, LLMClient
from utils.llm_client.ask import ask_json
from utils.logging_setup import git_commit, setup_step_logging
from utils.model_prices import ESTIMATE_CONFIG, stage_model, usd
from utils.paths import PLACEMENT_PATH, STEP_9, WIKI_PAGES, Artifact
from utils.reconcile import guarded_write
from utils.timestamps import utc_now_z
from utils.token_counters import AnthropicTokenCounter, TokenCounter

STAGE = PLACEMENT_CONFIG["stage"]
NO_ANSWER = "no usable answer (the LLM failure log has the details)"


def placement_usd(calls: int, input_tokens: int, batch: bool) -> float:
    """The rough price of ``calls`` requests of ``input_tokens`` in all: output at the typical
    figure per request (``update.estimate.output_tokens_per_call.placement``)."""
    output = calls * ESTIMATE_CONFIG["output_tokens_per_call"]["placement"]
    cost = usd(stage_model(STAGE), input_tokens, output)
    return cost * ESTIMATE_CONFIG["batch_discount"] if batch else cost


def request_id(index: int) -> str:
    return f"placement-{index + 1}"


class PlacementRun:
    """One run of the check over the effective wiki and the step's record."""

    def __init__(self, wiki: PlacementInput, record: Mapping[str, Any], *, rebuild: bool) -> None:
        self.wiki = wiki
        self.record = record
        self.seen = set(record.get("claims_seen") or [])
        self.cited = {page_id: cited_ids(wiki.bodies[page_id]) for page_id in wiki.page_ids}
        self.due = [page_id for page_id in wiki.page_ids
                    if rebuild or not set(self.cited[page_id]) <= self.seen]
        self.requests = wiki.requests(self.due)
        self.rebuild = rebuild

    def batch_requests(self) -> list[BatchRequest]:
        return [BatchRequest(request_id(index), SYSTEM, self.wiki.user(pages),
                             task=f"placement:{index + 1}", response_schema=SCHEMA)
                for index, pages in enumerate(self.requests)]

    def estimate(self, count: TokenCounter) -> list[dict[str, Any]]:
        return [{"request": index + 1, "pages": list(pages),
                 "input_tokens": count(SYSTEM, self.wiki.user(pages))}
                for index, pages in enumerate(self.requests)]

    def outcome(self, answers: Mapping[str, Any], number: int, at: str, *, batch: bool,
                model: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """The findings of the answered requests and the run's row; the claims of the pages
        of every answered request join ``seen``."""
        findings: list[dict[str, Any]] = []
        rows = []
        for index, pages in enumerate(self.requests):
            row = {"request": index + 1, "pages": list(pages), "answered": False,
                   "findings": 0, "usable": 0, "failed": ""}
            answer = answers.get(request_id(index))
            try:
                found = None if answer is None else checked(self.wiki, pages, answer)
            except (KeyError, TypeError, AttributeError) as error:
                row["failed"] = f"the answer does not have the expected shape: {error!r}"
                found = None
            if found is None:
                row["failed"] = row["failed"] or NO_ANSWER
            else:
                findings += [{"run": number, "request": index + 1, **finding} for finding in found]
                self.seen.update(claim for page_id in pages for claim in self.cited[page_id])
                row.update(answered=True, findings=len(found),
                           usable=sum(1 for finding in found if not finding["problem"]))
            rows.append(row)
        return findings, {"run": number, "at": at, "rebuild": self.rebuild, "batch": batch,
                          "model": model, "pages_due": len(self.due), "requests": rows}


def _metadata(model: str, sources: Mapping[str, Path], payload: Mapping[str, Any]
              ) -> dict[str, Any]:
    findings = payload["findings"]
    return {
        "stage": STAGE,
        "model": model,
        "effort": LLM_CONFIG["stages"][STAGE].get("thinking_param"),
        "config": PLACEMENT_CONFIG,
        "git_commit": git_commit(),
        "generated_at": utc_now_z(),
        "sources": {name: str(path) for name, path in sources.items()},
        "summary": {"runs": len(payload["runs"]), "findings": len(findings),
                    "usable": sum(1 for finding in findings if not finding["problem"]),
                    "claims_seen": len(payload["claims_seen"])},
    }


def _current(path: Path, sources: Sequence[Path]) -> bool:
    """The record exists and is not older than anything the run read."""
    newest = max(source.stat().st_mtime_ns for source in sources)
    return path.is_file() and path.stat().st_mtime_ns >= newest


def run(
    *,
    path: Path = PLACEMENT_PATH,
    pages_artifact: Artifact = WIKI_PAGES,
    plan_path: Path | None = None,
    rebuild: bool = False,
    estimate: bool = False,
    use_batch: bool = True,
    llm: LLMClient | None = None,
    count_tokens: TokenCounter | None = None,
) -> dict[str, Any]:
    """Check the pages that are due; see the module docstring.

    Inputs default to the effective pages and plan. ``estimate``: no model call, nothing
    written; returns ``estimate`` (``request``, ``pages``, ``input_tokens``), ``calls``,
    ``pages_due``, ``input_tokens``, ``batch`` and ``usd``. ``use_batch=False`` (``--sync``):
    one call per request. ``llm`` defaults to the stage's client, ``count_tokens`` (estimate
    only) to the free counting endpoint. Returns ``pages_due``, ``calls``, ``batch``,
    ``findings`` and ``usable`` (this run's), ``failed`` (request numbers), ``written`` and
    ``backup``.
    """
    logger = setup_step_logging(STEP_9)
    pages, pages_path = effective_pages(pages_artifact)
    plan, plan_path = effective_plan(plan_path)
    sources = {"plan": plan_path, "pages": pages_path}
    record = read_json_if_present(path) or {"claims_seen": [], "findings": [], "runs": []}
    job = PlacementRun(PlacementInput(plan, pages.get("pages") or {}), record, rebuild=rebuild)
    model = llm.model if llm is not None else stage_model(STAGE)
    batch = use_batch and (llm.supports_batch() if llm is not None else batch_available(STAGE))
    result: dict[str, Any] = {"pages_due": len(job.due), "calls": len(job.requests),
                              "batch": batch, "model": model}
    logger.info(f"{len(job.due)} of {len(job.wiki.page_ids)} written pages cite a claim the check "
                f"has not seen{' (--rebuild: every page)' if rebuild else ''}: {job.due}; "
                f"{len(job.requests)} requests")
    if estimate:
        rows = job.estimate(count_tokens or AnthropicTokenCounter(model))
        tokens = sum(row["input_tokens"] for row in rows)
        price = placement_usd(len(rows), tokens, batch)
        logger.info(f"Placement estimate: {len(rows)} requests for {len(job.due)} pages, {tokens} "
                    f"input tokens, about ${price:.2f}{' at the batch price' if batch else ''}")
        return {**result, "estimate": rows, "input_tokens": tokens, "usd": price,
                "written": False}
    if not job.requests:
        if _current(path, list(sources.values())):
            logger.info("No page is due and the record is current; no call, nothing written")
            return {**result, "findings": 0, "usable": 0, "failed": [], "written": False,
                    "backup": None}
        payload = {key: record[key] for key in ("claims_seen", "findings", "runs")}
        logger.info("No page is due; the record is written again for its metadata (no call)")
    else:
        llm = llm or LLMClient.for_stage(STAGE, logger=logger,
                                         max_tokens=PLACEMENT_CONFIG["max_output_tokens"])
        answers = ask_json(llm, job.batch_requests(), batch=batch, logger=logger, resumable=True)
        number = len(record["runs"]) + 1
        findings, row = job.outcome(answers, number, utc_now_z(), batch=batch, model=model)
        for request in row["requests"]:
            if request["failed"]:
                logger.warning(f"Request {request['request']} ({request['pages']}) failed and "
                               f"its pages are sent again next run: {request['failed']}")
        payload = {"claims_seen": sorted(job.seen), "findings": [*record["findings"], *findings],
                   "runs": [*record["runs"], row]}
        result.update(findings=len(findings),
                      usable=sum(1 for finding in findings if not finding["problem"]),
                      failed=[r["request"] for r in row["requests"] if r["failed"]])
        logger.info(f"Placement check: {len(job.requests)} requests, {result['findings']} "
                    f"findings ({result['usable']} usable), failed requests {result['failed']}")
    backup = guarded_write(path, {**payload, "metadata": _metadata(model, sources, payload)},
                           backup=True)
    return {"findings": 0, "usable": 0, "failed": [], **result, "written": True,
            "backup": str(backup) if backup else None}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Step 9: check which sections and paragraphs sit on the wrong page.")
    parser.add_argument("--estimate", action="store_true",
                        help="count the due requests and their price; no model call, nothing written")
    parser.add_argument("--rebuild", action="store_true", help="send every page")
    parser.add_argument("--sync", action="store_true",
                        help="call the requests one by one instead of through the batch API")
    args = parser.parse_args(argv)
    run(rebuild=args.rebuild, estimate=args.estimate, use_batch=not args.sync)


if __name__ == "__main__":
    main()
