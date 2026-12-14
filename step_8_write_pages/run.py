"""Step 8: write the wiki's pages (contract C9) from the plan, the claims and their pages.

How it works, in plain words: for every page of the reviewed plan (C7) the step collects the
claims assigned to it (C8; the claim records of C6, ``page_engine.model.inputs``) and asks
the ``write`` stage (Opus 5.5) for the whole page in one call: first the page's points (each
one thing the page says, with every claim behind it, ``points``: the same thing said in many
conversations is one point), then the article written from them, one
statement per point: readable Hebrew prose grounded in those claims, both sides wherever
members disagree, dates only where they help the reader decide, and Wikipedia-style links to
other pages and labels (``prompts``). Code then enforces what must not be left to the model
(``checks``): only the page's own claims are cited, only planned pages and labels are linked,
disputed claims are cited, every main claim is accounted for in a point or left out with a
reason, every point is said and no point is told
again and again (one second ask that names the problems and takes only the changes,
``second_ask``, then repair); the OKF front matter is
written in code (``front_matter``). A negative statement about a named entity that fewer
than two members reported never reaches the writer (``withhold`` in ``config.json``): code adds
it to its page's ``left_out`` with reason ``withheld`` and lists it in ``metadata.withheld``. The body keeps
its ``[^g-…]`` marks (short ids) only: step 11 renders
the references from the claims (a body stored with definitions keeps them until its text
changes; step 11 ignores them). The points and the claims left out are stored with the page:
an update starts from them.

Re-runs (C14) work per page. ``metadata.pages[page_id]`` keeps a fingerprint of the writer
(model + ``pages.prompt_version``), of the page's plan fields and of every claim record (by
short id), and
``input_fingerprint`` combines them (what happens to each page: ``page_engine.runs.planner``);
``facts`` keeps every claim record without its entity names, so a claim whose names alone
changed is no change for the page (task 115, ``inputs.names_only``):
- unchanged page -> its text is untouched, including a manual edit in the edited file (only
  code-owned front matter such as the breadcrumb or the labels is brought up to date);
- page not written yet, or a new writer -> full write;
- claims or plan fields changed -> one UPDATE call (stage ``update``) from the current
  EFFECTIVE page (owner edits and stored points included) that returns FIXES, never the page
  (task 98,
  ``update_prompt``, ``fixes``): they go to the fixes file (``fixes_file``, ``PAGE_FIXES_PATH``)
  as proposals, and no word of the model reaches the page until the owner accepts a fix in
  the review site (``fix_store``). What code does before the request IS stored at the run
  (``fix.base_page``: the marks of claims that left the page taken out, every sentence on a
  withheld claim deleted, the points tidied), with the stored state advanced for exactly
  those claims (``fixes_file.code_state``); the fixes are proposals against that page. A page
  whose fixes wait and that nothing changed for is not asked again (``waiting``). A page whose
  answer holds no fix, or whose fixes are all decided, is stored with its state advanced by
  what the ask covered (``fixes_file.finished_state``; never back past a move made since).
  Above ``pages.update.rewrite_changed_share`` a full rewrite (its waiting fixes are dropped
  and the moves made before it count as covered). A page a section move touched is asked
  about the move by step 9 (``step_9_review.embed``, the same request through the same
  engine); when its claims changed too, the first of the two steps to run asks it once about
  both. A page due only because of a move is not asked here: it keeps its stored item and
  state, stays movable and stays due for step 9;
- a page that only lost claims it never told (no mark, no move due; ``planner``, ``settle``) ->
  no call: code's changes are stored as for a waiting page (``code_only``);
- a page that left the plan, or has no claims any more, is dropped.
The step does not proofread: the Hebrew language edit runs after the placement check and the
owner's moves (``step_10_proofread.run``: it proposes edits the owner accepts into the EDITED
file). A page stored after
fixes carries its ``language_edits`` record over, so only the sentences that changed are
proofread on the next pass; a page written in full drops it (all its text is new).
Proofreading changes no fingerprint: it never makes a page due here.
The calls go through the provider's batch API (half price; results within minutes to about
an hour) when ``pages.batch`` is on and both stages' clients have one: every page's first
request in one batch per stage (the pages written in full first, then the updates), the
second asks of the written answers that failed their checks in a second round (an update has
none; ``step_8_write_pages.batch``). ``--sync``
(``run(use_batch=False)``) keeps one call per page, ``pages.concurrency`` at a time, for a
few pages wanted right away. Both routes send the same requests and check, ask again and fail
an answer the same way, and share the LLM disk
cache (an answer one route got is not asked again by the other). A page whose first answer
is unusable (or whose call or batch failed; an unusable second answer by edits keeps the first
answer instead) is listed in ``metadata.run.failed`` and keeps its old
text and state, so the next run asks for it again; there is no fallback from an update to a
full write. A batch the run did not see finish stops the run before anything is written; the
next run with the same requests picks it up (``LLMClient`` keeps its id under
``llm.batch_state_dir``) and takes every answer already fetched from the cache.
This module writes the pages in full (``write_texts``); asking for the updates' fixes,
storing the run and the estimate are the page engine's (``page_engine.runs.engine``:
``ask_updates``, ``store_pages``, ``estimate_run``), which other steps share.
The run is stored by ``run_guard.store_run``: under the fixes file's lock, then the pages'
locks, its asks go into the fixes file (read again there, so a decision the owner made
meanwhile stays) and then the pages through ``utils.reconcile`` once per run (front matter and
fingerprint are refresh keys, so a kept manual edit gets current front matter); a page whose
stored item or effective text changed while the run went on (an accept or a move in the review
site) is put back as it is stored now, the run storing nothing of its own for it and dropping
its ask, so it stays due. A crash costs nothing on the
re-run: prompts are deterministic and answers are in the LLM disk cache. Nothing is written
when nothing changed, unless an input file is newer than the output (the review tool's stale
notice then clears); the moves log is not one of them (a move makes step 9 due, not step 8).

After the run (not ``--estimate``) the asks it added to the fixes file are appended to its
record of asks per update (``PAGE_ASKS_PATH``, ``page_engine.runs.ask_record``), with the date
of the chat's latest message (``step_4_entities.changes.chat_until_of`` on the conversations,
found before any call; the run fails there with a clear error when it cannot). The Outline
tab's "Changed by the last update" reads it; the run's own files do not change for it.

    python -m step_8_write_pages.run [--sync] [--rebuild] [--only PAGE_ID ...] [--estimate]

Output: ``wiki_pages.json`` (C9) ``{pages: {page_id: {front_matter, body_md, points,
left_out, language_edits?, input_fingerprint}}, metadata: {sources, inputs, pages, as_of,
models, batch, config, git_commit, generated_at, run, summary, withheld}}``; ``points`` = ``[{kind,
statement, claims}]``, ``left_out`` = ``[{claim, reason}]`` (short ids); ``language_edits`` =
the last proofreading of the text (``step_10_proofread.proofreader``), carried over by an update;
``withheld`` = ``[{claim, page_id, entity_ids, supporter_count}]`` (ids and numbers only);
``batch`` = whether this run's calls went through the batch API;
``sources`` = the files read, by role (``claims``, ``entities``, ``audit``, ``plan``,
``assignments``).
"""

from __future__ import annotations

import argparse
from collections.abc import Collection, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from page_engine.fixes.ask import FixAsker
from page_engine.fixes.fixes_file import read_fixes
from page_engine.model.inputs import PAGES_CONFIG, UPDATE_CONFIG, WRITE_CONFIG, Corpus
from page_engine.model.text import PageText
from page_engine.runs.ask_record import AskRecord, recorded_asks
from page_engine.runs.engine import ask_updates, estimate_run, route, store_pages
from page_engine.runs.page_run import PageRun
from page_engine.runs.planner import CLAIMS, MOVES, WRITE, Job
from step_4_entities.changes import chat_until_of
from step_4_entities.match_judge import CALL_ERRORS
from step_5_same_complaint.claim_records import ClaimSources
from step_5_same_complaint.withhold import WITHHOLD_CONFIG
from step_8_write_pages.batch import BatchRounds
from step_8_write_pages.writer import PageWriter
from utils.json_io import read_json_if_present
from utils.llm_client import CacheSegment, LLMClient
from utils.logging_setup import setup_step_logging
from utils.paths import (
    PAGE_ASKS_PATH,
    PAGE_FIXES_PATH,
    SECTION_MOVES_PATH,
    STEP_8,
    WIKI_PAGES,
    Artifact,
    resolve_threads_path,
)
from utils.reconcile import load_previous
from utils.token_counters import AnthropicTokenCounter, TokenCounter


def write_texts(run: PageRun, writer: PageWriter, jobs: Sequence[Job], *, batch: bool
                ) -> dict[str, PageText]:
    """Write the pages of the ``write`` jobs ``jobs`` in full, through the batch API or one sync
    call per page, ``pages.concurrency`` at a time (a failed page is logged, goes to
    ``run.failed`` and keeps its old text, so the next run tries again)."""
    texts: dict[str, PageText] = {}
    failed: dict[str, str] = {}
    if batch:
        calls = {}
        for job in jobs:
            try:
                calls[job.page_id] = writer.write_call(job.context)
            except CALL_ERRORS as exc:
                failed[job.page_id] = repr(exc)
        texts, unanswered = BatchRounds(writer, run.logger).run(calls)
        failed.update(unanswered)
    else:
        with ThreadPoolExecutor(max_workers=PAGES_CONFIG["concurrency"]) as pool:
            futures = {job.page_id: pool.submit(writer.write, job.context) for job in jobs}
            for page_id, future in futures.items():
                try:
                    texts[page_id] = future.result()
                except CALL_ERRORS as exc:
                    failed[page_id] = repr(exc)
    for page_id, why in failed.items():
        run.logger.error(f"{page_id}: writing failed, old text kept: {why}")
    run.failed.update(failed)
    return texts


def run(
    *,
    sources: ClaimSources = ClaimSources(),
    plan_path: Path | None = None,
    assignments_path: Path | None = None,
    artifact: Artifact = WIKI_PAGES,
    only: Collection[str] | None = None,
    rebuild: bool = False,
    estimate: bool = False,
    use_batch: bool = True,
    llm: LLMClient | None = None,
    update_llm: LLMClient | None = None,
    count_tokens: TokenCounter | None = None,
    moves_path: Path = SECTION_MOVES_PATH,
    fixes_path: Path = PAGE_FIXES_PATH,
    threads_path: Path | None = None,
    asks_path: Path = PAGE_ASKS_PATH,
) -> dict[str, Any]:
    """Write, update or keep every planned page; see the module docstring.

    ``sources``: the files the claim records are joined from (default: the effective claims
    and entities and the audit); the plan and the assignments
    default to their effective (edited) files. ``only``: work on
    these page ids only (every other page stays as it is). ``rebuild``: write every page (in
    ``only``) in full; without ``only`` the edited file is backed up and replaced.
    ``estimate``: no writing call; returns the input tokens of every call the run would make
    and ``batch``, the route it would take. ``use_batch=False`` (``--sync``): one sync call per
    page; otherwise the batch API when ``pages.batch`` is on and both clients have one.
    ``llm`` / ``update_llm`` default to the ``pages.write`` / ``pages.update`` stages.
    ``moves_path`` / ``fixes_path``: the moves log (read for the moves a page asked about its
    claims is also asked about) and the fixes file. Returns the run counters
    (``write``, ``asked``, ``fixes``, ``kept``, ``waiting``, ``settled``, ``dropped``,
    ``no_claims``, ``failed``, ``skipped_claims``), ``summary``, ``batch``, ``written``, ``backup`` and
    ``review_waiting`` (pages whose fixes wait for the owner: the update run stops for them).
    ``threads_path`` (default: the effective conversations) dates the run's update, before any
    call; ``asks_path``: the record of the asks of each update (``page_engine.runs.ask_record``).
    """
    logger = setup_step_logging(STEP_8)
    corpus = Corpus.load(sources, plan_path, assignments_path)
    withheld = corpus.withheld_list()
    logger.info(f"Withheld from every page: {len(withheld)} claims (negative, about a named "
                f"entity, fewer than {WITHHOLD_CONFIG['min_supporters']} members) on "
                f"{len({w['page_id'] for w in withheld})} pages: "
                f"{[w['claim'] for w in withheld]}")
    if corpus.skipped:
        logger.warning(f"{len(corpus.skipped)} claims have no assignment record (run the "
                       "assignment step); they are on no page this run")
    llm = llm or LLMClient.for_stage(WRITE_CONFIG["stage"], logger=logger,
                                     max_tokens=WRITE_CONFIG["max_output_tokens"])
    update_llm = update_llm or LLMClient.for_stage(UPDATE_CONFIG["stage"], logger=logger,
                                                   max_tokens=UPDATE_CONFIG["max_output_tokens"])
    full_rebuild = rebuild and only is None
    previous = {} if full_rebuild else load_previous(artifact)
    edited = None if full_rebuild else read_json_if_present(artifact.edited)
    effective = (edited or previous).get("pages") or {}
    moves = (read_json_if_present(moves_path) or {}).get("moves") or []
    job = PageRun(corpus, previous, effective, model=llm.model, rebuild=rebuild, only=only,
                  logger=logger, fixes=read_fixes(fixes_path), moves=moves)
    job.plan()
    # Step 8 writes pages in full and asks the pages whose claims changed (a page a move
    # touched too is asked about both); the pages due only because of a move are step 9's.
    asked = {claimed.page_id for claimed in job.asked_for(CLAIMS)}
    due = [planned for planned in job.jobs if planned.mode == WRITE or planned.page_id in asked]
    left = [moved.page_id for moved in job.asked_for(MOVES) if moved.page_id not in asked]
    if left:
        logger.info(f"{len(left)} pages are due only because of a section move: step 9 asks "
                    f"them for fixes, not this step: {left}")
    batch = (use_batch and bool(PAGES_CONFIG["batch"]) and llm.supports_batch()
             and update_llm.supports_batch())
    writer = PageWriter(llm, corpus.plan, logger)
    asker = FixAsker(update_llm, logger)
    if estimate:

        def prompt_of(due: Job) -> tuple[str, list[CacheSegment]]:
            call = (writer.write_call(due.context) if due.mode == WRITE
                    else job.update_call(asker, due))
            return call.system, call.user

        return estimate_run(job, due, prompt_of,
                            count_tokens or AnthropicTokenCounter(llm.model), batch=batch)
    # Which update this run belongs to, known before anything is asked.
    chat_until = chat_until_of(threads_path or resolve_threads_path(), "step 8")
    logger.info(f"Pages: {len(due)} to write or ask for fixes, route: {route(batch)}")
    with recorded_asks(AskRecord(asks_path), chat_until, fixes_path):
        texts = write_texts(job, writer, [planned for planned in due if planned.mode == WRITE],
                            batch=batch)
        ask_updates(job, asker, job.asked_for(CLAIMS), batch=batch)
        result = store_pages(job, texts, artifact=artifact, previous=previous,
                             effective=effective, inputs=list(corpus.sources.values()),
                             rebuild=full_rebuild, fixes_path=fixes_path,
                             models={"write": llm.model, "update": update_llm.model},
                             batch=batch)
    return result


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Step 8: write the wiki pages (C9).")
    parser.add_argument("--rebuild", action="store_true",
                        help="write every page in full (after backing up the edited file)")
    parser.add_argument("--only", nargs="+", metavar="PAGE_ID", help="work on these pages only")
    parser.add_argument("--estimate", action="store_true",
                        help="count the input tokens of the calls a run would make; write nothing")
    parser.add_argument("--sync", action="store_true",
                        help="call the pages one by one instead of through the batch API")
    args = parser.parse_args(argv)
    run(rebuild=args.rebuild, only=args.only, estimate=args.estimate, use_batch=not args.sync)


if __name__ == "__main__":
    main()
