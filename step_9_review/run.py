"""Step 9: find and move misplaced sections. A run does two jobs, in this order: it embeds the
owner's section moves in the pages they touched (``step_9_review.embed``: the shared engine asks
those pages for fixes the owner accepts or rejects in the Outline tool; none touched: no call,
nothing written), then it runs the placement check: sections and paragraphs written on the wrong
page. After moving sections, the owner runs this step again (not step 8).

How the check works, in plain words: the pages are written one by one (step 8), each from the claims
assigned to it, so a group of claims assigned to the wrong page becomes a section or a
paragraph there. The model of stage ``placement.stage`` reads the plan (every written page's
title, description and scope), every page's headings, and an outline of some pages: their
sections and sub-sections with the first sentence of each paragraph (``outline``). It lists
the units and paragraphs that belong on another page by the two pages' scopes, with the target
page, a unit there to stand next to, a Hebrew heading for paragraphs, how sure it is and why
(``prompt``). Code checks every finding (``prompt.checked``) and keeps every one, usable or
not, with its problem, in the step's record. The usable findings of the pages a run checked
become the step's three groups of the Outline tool's suggestions file (``suggest``: one group
per certainty, replacing the step's earlier items about those pages; the hand-written groups
are never touched). The owner then decides in the review site's Outline tool, where code moves
a section or a paragraph with its references (``step_9_review.section_move``); no model
rewrites a page.

The pages a run sends go, in the plan's order, into requests of ``placement.pages_per_request``
pages; every request holds the whole plan and every page's headings. All requests of a run are
ONE resumable batch (half price) when the stage's provider has a batch API; ``--sync`` sends
them one by one. A request without a usable answer loses only its own pages: their claims are
not marked seen, so the next run sends them again (unless every claim such a page cites is also
cited on a page that was answered: then it is not due again).

Which pages are due: a page is sent when it cites a claim (a ``[^g-…]`` mark of its effective
body) that the step has not yet seen on any page; the record keeps every claim cited on a page
whose request was answered (``claims_seen``). A claim whose assignment the owner pinned by hand
(``manual: true`` in the effective assignments: a claim moved in the Plan tool or with a section)
counts as seen too: the owner chose its page, and the check is not paid to check that page for it
(the assignments are read for that only; they make no page due and the record not stale). So a
page is due when step 8 wrote it or an update brought it a new claim. A text that changed without a new claim (proofreading, a section or a
paragraph moved by code, which carries its claims to a page they were seen on before, a hand
fix) makes no page due, and neither does a change of the plan alone. A page that cites no claim
is never due. ``--rebuild`` sends every page. When nothing is due the step calls no model; it
writes nothing either, unless its record is older than the plan, the pages it read or the moves
log (then only ``metadata`` is refreshed, so the stale notice clears) or there is no record yet.
The record is written after the moves were embedded, so it is never older than the pages they
changed.

Findings are never lost between the two files: a run row says ``suggestions_written: true`` only
once its findings are in the Outline's suggestions file. The record is written first (with
``false``), then the suggestions, then the record again; a run that finds an earlier row without
``true`` (the file broke while the model read, or the process died between the writes) writes
that row's findings first, with no model call, also when nothing is due. A suggestions file that
cannot be read stops the run before any model call.

After the run (not ``--estimate``) the asks it added to the fixes file (the moves' fixes) and the
suggested moves it added to the suggestions file are appended to its record of each update
(``PLACEMENT_ASKS_PATH``, ``page_engine.runs.ask_record``), with the date of the chat's latest
message (``step_4_entities.changes.chat_until_of``, found before any call; the run fails there
with a clear error when it cannot). The Outline tab's "Changed by the last update" reads it.

    python -m step_9_review.run [--estimate] [--rebuild] [--sync]

``--estimate``: the requests and pages that are due, their input tokens (the free counting
endpoint; the update's estimate counts by characters) and their rough price, then the pages
the moves touched and the input tokens of their requests for fixes; no model call, nothing
written.

Output (contract C12, the placement record; replaces the old review's suggestions), one file
``PLACEMENT_PATH`` with no edited copy (the owner's decisions live with the Outline tool)::

    {"claims_seen": ["g-…", …],
     "findings": [{run, request, page_id, unit: {ref, heading, parent, level}, whole,
                   paragraphs: [n], blocks: ["p-…"], heading, target,
                   near: {ref, heading, parent, level} | null, certainty, reason, problem}],
     "runs": [{run, at, rebuild, batch, model, pages_due, suggestions_written,
               requests: [{request, pages, answered, findings, usable, failed}]}],
     "metadata": {stage, model, effort, config, git_commit, generated_at, sources: {plan,
                  pages}, summary: {runs, findings, usable, claims_seen}}}

Every run appends to ``runs`` and its findings to ``findings`` (a rebuild too: the record keeps
every finding of every run); ``problem`` is "" for a usable finding. ``paragraphs`` and
``blocks`` (the block ids of ``page_engine.model.paragraphs`` at the time of the run) are
empty for a whole unit; ``near`` is ``null`` when the model named no unit of the target page.
The file is written under its lock after a backup (``write_record``, which also writes a
record made by hand with given claims, findings and run rows; a hand-made row whose findings are
already in the suggestions file says ``suggestions_written: true``).
"""

from __future__ import annotations

import argparse
import logging
from collections.abc import Collection, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from typing import Any

from page_engine.model.checks import cited_ids, strip_definitions
from page_engine.runs.ask_record import AskRecord, recorded_asks
from page_engine.runs.page_files import PageFiles
from step_4_entities.changes import chat_until_of
from step_9_review.embed import MovesEmbed
from step_9_review.inputs import effective_pages, effective_plan
from step_9_review.outline import PLACEMENT_CONFIG, PlacementInput
from step_9_review.prompt import SCHEMA, SYSTEM, checked
from step_9_review.suggest import write_suggestions
from step_9_review.suggestions_file import SuggestionsFile
from utils.config import LLM_CONFIG
from utils.json_io import read_json_if_present
from utils.llm_client import BatchRequest, LLMClient
from utils.llm_client.ask import ask_json, batch_route
from utils.logging_setup import git_commit, setup_step_logging
from utils.model_prices import ESTIMATE_CONFIG, stage_model, usd
from utils.paths import (
    ASSIGNMENTS,
    PLACEMENT_ASKS_PATH,
    PLACEMENT_PATH,
    SECTION_SUGGESTIONS_PATH,
    STEP_9,
    WIKI_PAGES,
    Artifact,
    resolve,
    resolve_threads_path,
)
from utils.reconcile import guarded_write, not_older
from utils.timestamps import utc_now_z
from utils.token_counters import AnthropicTokenCounter, TokenCounter

STAGE = PLACEMENT_CONFIG["stage"]
WRITTEN = "suggestions_written"
NO_ANSWER = "no usable answer (the LLM failure log has the details)"


def placement_usd(calls: int, input_tokens: int, batch: bool) -> float:
    """The rough price of ``calls`` requests of ``input_tokens`` in all: output at the typical
    figure per request (``update.estimate.output_tokens_per_call.placement``)."""
    output = calls * ESTIMATE_CONFIG["output_tokens_per_call"]["placement"]
    return usd(stage_model(STAGE), input_tokens, output, batch=batch)


def request_id(index: int) -> str:
    return f"placement-{index + 1}"


class PlacementRun:
    """One run of the check over the effective wiki and the step's record."""

    def __init__(self, wiki: PlacementInput, record: Mapping[str, Any], *, rebuild: bool,
                 pinned: Collection[str] = ()) -> None:
        self.wiki = wiki
        self.record = record
        self.seen = set(record.get("claims_seen") or [])
        self.cited = {page_id: cited_ids(wiki.bodies[page_id]) for page_id in wiki.page_ids}
        known = self.seen | set(pinned)
        self.due = [page_id for page_id in wiki.page_ids
                    if rebuild or not set(self.cited[page_id]) <= known]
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
                          "model": model, "pages_due": len(self.due), WRITTEN: False,
                          "requests": rows}


def write_record(path: Path, *, claims_seen: Collection[str], findings: Sequence[Mapping[str, Any]],
                 runs: Sequence[Mapping[str, Any]], sources: Mapping[str, Path],
                 model: str | None = None) -> Path | None:
    """Write the step's record (the shape of the module docstring) with its metadata, under its
    lock after a backup; returns the backup (``None``: there was no file). ``model``: the
    stage's model by default. A run writes its record with it; so can a hand-made record."""
    findings = list(findings)
    payload = {"claims_seen": sorted(set(claims_seen)), "findings": findings, "runs": list(runs)}
    payload["metadata"] = {
        "stage": STAGE,
        "model": model or stage_model(STAGE),
        "effort": LLM_CONFIG["stages"][STAGE].get("thinking_param"),
        "config": PLACEMENT_CONFIG,
        "git_commit": git_commit(),
        "generated_at": utc_now_z(),
        "sources": {name: str(source) for name, source in sources.items()},
        "summary": {"runs": len(payload["runs"]), "findings": len(findings),
                    "usable": sum(1 for finding in findings if not finding["problem"]),
                    "claims_seen": len(payload["claims_seen"])},
    }
    return guarded_write(path, payload, backup=True)


class Writer:
    """Writes a run's record and its suggestions in the safe order (see the module docstring)."""

    def __init__(self, path: Path, suggestions_path: Path, pages_artifact: Artifact,
                 sources: Mapping[str, Path], model: str, logger: logging.Logger) -> None:
        self.path = path
        self.suggestions_path = suggestions_path
        self.pages_artifact = pages_artifact
        self.sources = sources
        self.model = model
        self.logger = logger

    def record(self, record: Mapping[str, Any]) -> Path | None:
        return write_record(self.path, claims_seen=record["claims_seen"],
                            findings=record["findings"], runs=record["runs"],
                            sources=self.sources, model=self.model)

    def suggestions(self, record: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
        """Write the findings of the run ``row`` into the suggestions file, then mark the row
        and write the record again."""
        pages, _ = effective_pages(self.pages_artifact)
        bodies = {page_id: strip_definitions(page["body_md"])
                  for page_id, page in (pages.get("pages") or {}).items()}
        findings = [finding for finding in record["findings"] if finding["run"] == row["run"]]
        checked_pages = [page_id for request in row["requests"] if request["answered"]
                         for page_id in request["pages"]]
        written = write_suggestions(self.suggestions_path, findings, checked_pages, bodies,
                                    self.logger)
        row[WRITTEN] = True
        self.record(record)
        return written

    def earlier(self, record: dict[str, Any]) -> int:
        """Write the findings of every earlier run whose row does not say they were written;
        returns how many runs."""
        pending = [row for row in record["runs"] if not row.get(WRITTEN)]
        for row in pending:
            self.logger.warning(f"The findings of run {row['run']} are not in the suggestions "
                                "file yet: writing them now (no model call)")
            self.suggestions(record, row)
        return len(pending)


def run(
    *,
    path: Path = PLACEMENT_PATH,
    suggestions_path: Path = SECTION_SUGGESTIONS_PATH,
    pages_artifact: Artifact = WIKI_PAGES,
    plan_path: Path | None = None,
    assignments_path: Path | None = None,
    rebuild: bool = False,
    estimate: bool = False,
    use_batch: bool = True,
    llm: LLMClient | None = None,
    count_tokens: TokenCounter | None = None,
    files: PageFiles | None = None,
    update_llm: LLMClient | None = None,
    count_update_tokens: TokenCounter | None = None,
    threads_path: Path | None = None,
    asks_path: Path = PLACEMENT_ASKS_PATH,
) -> dict[str, Any]:
    """Embed the moves, then check the pages that are due; see the module docstring.

    Inputs default to the effective pages, plan and assignments (read for the claims pinned
    by hand only). ``files``: the files the moves are embedded in (default: the pipeline's,
    with ``pages_artifact`` and ``plan_path``, and the write stage's model); ``update_llm``:
    the update stage's client (default: built when a page is to be asked). ``estimate``: no
    model call, nothing written; returns ``estimate`` (``request``, ``pages``,
    ``input_tokens``), ``calls``, ``pages_due``, ``input_tokens``, ``batch``, ``usd`` and
    ``moves`` (``MovesEmbed.estimate``: ``estimate``, ``input_tokens``, ``batch``,
    ``waiting``; ``count_update_tokens``: default the update model's counter).
    ``use_batch=False`` (``--sync``): one call per request. ``llm`` defaults to the stage's
    client, ``count_tokens`` (estimate only) to the free counting endpoint. Returns
    ``pages_due``, ``calls``, ``batch``, ``findings`` and ``usable`` (this run's), ``failed``
    (request numbers), ``written``, ``backup``, after model calls ``suggestions``
    (``suggest.write_suggestions``), ``moves`` (``{asked, fixes, failed, written, backup}``)
    and ``review_waiting``: the pages this run asked about moves whose fixes now wait for the
    owner (the update run stops for them). A suggestions file that cannot be read stops the run
    before any placement call (``SuggestionsError``). ``threads_path`` (default: the effective
    conversations) dates the run's update before any call; ``asks_path``: the record of the
    asks and suggested moves of each update (``page_engine.runs.ask_record``).
    """
    logger = setup_step_logging(STEP_9)
    files = files or PageFiles(pages=pages_artifact, plan_path=plan_path, logger=logger)
    embed = MovesEmbed(files, logger, update_llm=update_llm, use_batch=use_batch)
    # Which update this run belongs to, known before anything is asked (not for --estimate).
    recording: AbstractContextManager[None] = nullcontext()
    if not estimate:
        chat_until = chat_until_of(threads_path or resolve_threads_path(), "step 9")
        recording = recorded_asks(AskRecord(asks_path, suggestions=True), chat_until,
                                  files.fixes, suggestions_path=suggestions_path)
    with recording:
        moves = None if estimate else embed.run()
        pages, pages_path = effective_pages(pages_artifact)
        plan, plan_path = effective_plan(plan_path)
        sources = {"plan": plan_path, "pages": pages_path}
        record = read_json_if_present(path) or {"claims_seen": [], "findings": [], "runs": []}
        assignments = (read_json_if_present(assignments_path or resolve(ASSIGNMENTS)) or {})
        pinned = {sid for sid, entry in (assignments.get("assignments") or {}).items()
                  if entry.get("manual")}
        job = PlacementRun(PlacementInput(plan, pages.get("pages") or {}), record, rebuild=rebuild,
                           pinned=pinned)
        model = llm.model if llm is not None else stage_model(STAGE)
        batch = batch_route(use_batch, llm, STAGE)
        result: dict[str, Any] = {"pages_due": len(job.due), "calls": len(job.requests),
                                  "batch": batch, "model": model}
        if moves is not None:
            result.update(moves=moves[0], review_waiting=moves[1])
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
                    "written": False, "moves": embed.estimate(count_update_tokens)}
        writer = Writer(path, suggestions_path, pages_artifact, sources, model, logger)
        caught_up = writer.earlier(record)
        if not job.requests:
            moves_log = [files.moves] if files.moves.is_file() else []
            if not_older(path, [*sources.values(), *moves_log]):
                logger.info("No page is due and the record is current; no call")
                return {**result, "findings": 0, "usable": 0, "failed": [],
                        "written": bool(caught_up), "backup": None}
            logger.info("No page is due; the record is written again for its metadata (no call)")
            backup = writer.record(record)
            return {**result, "findings": 0, "usable": 0, "failed": [], "written": True,
                    "backup": str(backup) if backup else None}
        SuggestionsFile(suggestions_path).groups()  # one the step could not write: before paying
        llm = llm or LLMClient.for_stage(STAGE, logger=logger,
                                         max_tokens=PLACEMENT_CONFIG["max_output_tokens"])
        answers = ask_json(llm, job.batch_requests(), batch=batch, logger=logger, resumable=True)
        number = len(record["runs"]) + 1
        findings, row = job.outcome(answers, number, utc_now_z(), batch=batch, model=model)
        for request in row["requests"]:
            if request["failed"]:
                logger.warning(f"Request {request['request']} ({request['pages']}) failed and "
                               f"its pages are sent again next run: {request['failed']}")
        result.update(findings=len(findings),
                      usable=sum(1 for finding in findings if not finding["problem"]),
                      failed=[r["request"] for r in row["requests"] if r["failed"]])
        logger.info(f"Placement check: {len(job.requests)} requests, {result['findings']} "
                    f"findings ({result['usable']} usable), failed requests {result['failed']}")
        record = {"claims_seen": sorted(job.seen), "findings": [*record["findings"], *findings],
                  "runs": [*record["runs"], row]}
        backup = writer.record(record)
        suggestions = writer.suggestions(record, row)
        return {**result, "written": True, "backup": str(backup) if backup else None,
                "suggestions": suggestions}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Step 9: ask the pages the section moves touched for fixes, then check "
                    "which sections and paragraphs sit on the wrong page.")
    parser.add_argument("--estimate", action="store_true",
                        help="count the due requests and their price; no model call, nothing written")
    parser.add_argument("--rebuild", action="store_true", help="send every page")
    parser.add_argument("--sync", action="store_true",
                        help="call the requests one by one instead of through the batch API")
    args = parser.parse_args(argv)
    run(rebuild=args.rebuild, estimate=args.estimate, use_batch=not args.sync)


if __name__ == "__main__":
    main()
