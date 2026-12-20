"""The engine that updates written pages by fixes: ask the ``update`` stage about the pages due,
store the proposals and the pages, and estimate what asking would cost.

- ``ask_updates(run, asker, jobs, batch=)`` asks for fixes to the pages of the ``update`` jobs
  ``jobs`` of ``run`` (a ``page_engine.runs.page_run.PageRun``): through the batch API (one
  resumable batch for the update client, ``page_engine.fixes.ask.ask_batch``) or one sync call
  per page, ``pages.concurrency`` at a time. The fixes of each page asked go to ``run.asks``; a
  page whose call or answer failed goes to ``run.failed`` and keeps its old text and state, so
  the next run asks it again (there is no fallback to a full write).
- ``store_pages(run, texts, ...)`` stores the run: the asks with what code did to each page
  before its request (``PageRun.record_asks``), then the pages file (``PageRun.payload``;
  ``texts``: the pages written in full) through ``page_engine.runs.run_guard.store_run``.
  Returns the run's counters with ``summary``, ``batch``, ``written``, ``backup`` and
  ``review_waiting`` (pages whose fixes wait for the owner: the update run stops for them).
  ``only`` (step 9): the run stores the items and states of these pages and nothing else;
  every other page, the pages that left the plan and the file's corpus-wide metadata stay as
  the pages file has them (as a move or an accept stores a page), and ``review_waiting``
  counts only the pages this run asked.
- ``estimate_run(run, jobs, prompt_of, count_tokens, batch=)``: the input tokens of the call of
  every job of ``jobs`` (``prompt_of(job)`` gives its ``(system, user)``), the pages due by
  reason (claims changed, moves), those whose fixes wait for the owner and those code settles
  with no call (``planner``, ``settle``: they only lost claims they never told); no model call,
  nothing written. ``route(batch)`` names the route of a run's calls.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from page_engine.fixes.ask import FixAsker, UpdateCall, ask_batch
from page_engine.fixes.fix import Fix
from page_engine.fixes.fixes_file import proposed, read_fixes
from page_engine.model.inputs import PAGES_CONFIG
from page_engine.model.text import PageText
from page_engine.runs.page_run import PageRun
from page_engine.runs.planner import CLAIMS, KEEP, MOVES, SETTLE, UPDATE, Job
from page_engine.runs.run_guard import store_run, with_current
from step_4_entities.match_judge import CALL_ERRORS
from utils.llm_client import CacheSegment, _flatten
from utils.paths import Artifact
from utils.token_counters import TokenCounter


def route(batch: bool) -> str:
    """The route of a run's calls, as the log names it."""
    return "the batch API (half price)" if batch else "one sync call per page"


def estimate_run(run: PageRun, jobs: Sequence[Job],
                 prompt_of: Callable[[Job], tuple[str, list[CacheSegment]]],
                 count_tokens: TokenCounter, *, batch: bool) -> dict[str, Any]:
    """Input tokens of the call of every job of ``jobs`` and the run's route (no call). The log
    line also names the pages that are due for fixes but are not among ``jobs``: another
    step asks them (step 8 asks for changed claims, step 9 for moves)."""
    rows = []
    for job in jobs:
        system, user = prompt_of(job)
        tokens = count_tokens(system, _flatten(user))
        rows.append({"page": job.page_id, "mode": job.mode, "reasons": job.reasons,
                     "claims": len(job.context.records), "input_tokens": tokens})
        run.logger.info(f"estimate {job.mode:6} {job.page_id} {job.reasons}: "
                        f"{len(job.context.records)} claims, {tokens} input tokens")
    total = sum(row["input_tokens"] for row in rows)
    reasons = Counter(reason for row in rows for reason in row["reasons"])
    waiting = [job.page_id for job in run.jobs if proposed(run.fixes, job.page_id)]
    settled = [job.page_id for job in run.jobs if job.mode == SETTLE]
    asked = {job.page_id for job in jobs}
    left = [job.page_id for job in run.jobs if job.mode == UPDATE and job.page_id not in asked]
    others = f"{len(left)} pages are due for fixes another step asks for {left}; " if left else ""
    run.logger.info(f"estimate: {len(rows)} calls, {total} input tokens; updates due for "
                    f"claims {reasons[CLAIMS]}, for moves {reasons[MOVES]}; {others}"
                    f"{len(waiting)} pages wait for the owner's decisions on their fixes; "
                    f"{len(settled)} pages code settles at the run with no call (free) {settled}; "
                    f"{sum(1 for job in run.jobs if job.mode == KEEP)} pages untouched; "
                    f"route: {route(batch)}")
    return {"estimate": rows, "input_tokens": total, "written": False, "batch": batch,
            "modes": dict(Counter(job.mode for job in run.jobs)),
            "reasons": dict(reasons), "waiting": len(waiting)}


def ask_updates(run: PageRun, asker: FixAsker, jobs: Sequence[Job], *, batch: bool) -> None:
    """Ask for fixes to the pages of ``jobs`` (see the module docstring)."""
    failed: dict[str, str] = {}
    if batch:
        calls = {}
        for job in jobs:
            try:
                calls[job.page_id] = run.update_call(asker, job)
            except CALL_ERRORS as exc:
                failed[job.page_id] = repr(exc)
        fixes, unanswered = ask_batch(asker, calls)
        run.asks.update({page_id: (calls[page_id], found) for page_id, found in fixes.items()})
        failed.update(unanswered)
    else:
        with ThreadPoolExecutor(max_workers=PAGES_CONFIG["concurrency"]) as pool:
            futures = {job.page_id: pool.submit(_ask, run, asker, job) for job in jobs}
            for page_id, future in futures.items():
                try:
                    run.asks[page_id] = future.result()
                except CALL_ERRORS as exc:
                    failed[page_id] = repr(exc)
    for page_id, why in failed.items():
        run.logger.error(f"{page_id}: asking for fixes failed, old text kept: {why}")
    run.failed.update(failed)


def _ask(run: PageRun, asker: FixAsker, job: Job) -> tuple[UpdateCall, list[Fix]]:
    call = run.update_call(asker, job)
    return call, asker.ask_fixes(call)


def store_pages(run: PageRun, texts: Mapping[str, PageText], *, artifact: Artifact,
                previous: Mapping[str, Any], effective: Mapping[str, Any],
                inputs: Collection[Path], rebuild: bool, fixes_path: Path,
                models: Mapping[str, str], batch: bool,
                only: Collection[str] | None = None) -> dict[str, Any]:
    """Store the run (see the module docstring). ``previous`` / ``effective``: the pages file
    and the effective pages the run started from; ``inputs``: the files compared with the
    pages file to find that nothing changed; ``rebuild``: replace the pages file (a full
    rebuild); ``models``: the ``write`` and ``update`` stages' models; ``only``: store these
    pages only."""
    logger = run.logger
    asks = run.record_asks(models["update"])
    payload = run.payload(texts, run.corpus.sources, models, batch=batch)
    counters = payload["metadata"]["run"]
    result = {**counters, "summary": payload["metadata"]["summary"], "batch": batch,
              "backup": None}
    if only is not None:
        payload = with_current(previous, only, payload)
    stored = store_run(
        artifact, payload, previous=previous, effective=effective, inputs=inputs,
        rebuild=rebuild, fixes_path=fixes_path,
        asks=lambda changed: {pid: ask for pid, ask in asks.items() if pid not in changed},
        rewritten=lambda changed: {
            pid: {move for touch in run.asked_again.get(pid, []) for move in touch.event.moves}
            for pid in texts if pid not in changed},
        corpus=run.corpus, logger=logger)
    if stored.written:
        logger.info(f"Pages written: {len(payload['pages'])} pages; run {counters}; "
                    f"backup {stored.report.backup}")
    else:
        logger.info(f"Pages unchanged ({len(payload['pages'])} pages); nothing written")
    backup = stored.report.backup if stored.report else None
    fixes = read_fixes(fixes_path)
    counted = (run.corpus.plan["pages"] if only is None
               else [page_id for page_id in run.asks if page_id not in stored.changed])
    waiting = sum(1 for page_id in counted
                  if proposed(fixes, page_id) and run.corpus.page_claims(page_id))
    return {**result, "written": stored.written, "backup": str(backup) if backup else None,
            "review_waiting": waiting}
