"""Step 9's first job: embed the owner's section moves in the pages they touched.

A move (``step_9_review.section_move``) carries a unit's text, claims and points by code; the
page it arrived at and the page it left may then need their text tidied around it. The shared
page engine (``page_engine.runs.engine``) asks the ``update`` stage for FIXES to those pages,
proposals the owner accepts or rejects in the Outline tool; nothing the model says reaches a
page until then. Step 8 asks the pages whose claims changed; this module asks the pages a move
touched, with the same request (``PageRun.update_call``), so an ask is the same whoever asks.

The TOUCHED pages are those the moves log makes due and no ask has covered yet
(``moves_due.due`` over ``fixes_file.asked_moves``). None: nothing is read further, no call is
made and nothing is written. Otherwise the files are read as one snapshot (``PageFiles``), the
run is planned over the touched pages only, with the WRITE stage's model (the writer step 8
runs with: any other model makes every page look as if its writer changed, and nothing would
be asked), and its ``update`` jobs due for moves (``PagePlanner.asked_for(MOVES)``) are asked:
through the batch API when ``pages.batch`` is on and the update stage's client has one, else
one sync call per page. A page whose claims changed too is asked about both (it is in both
steps' lists; step 8 then finds it waiting). A touched page step 8 must write in full (its
writer changed, or more than ``pages.update.rewrite_changed_share`` of its claims) is not
asked: it is kept as stored, and step 8's full write counts its moves as covered.

The asks and the asked pages are stored by the engine (``store_pages`` with ``only``): the
fixes file's lock first, then the pages' locks, as step 8 stores; only the items and states of
the pages of this run change (what code does before a request, ``fix.base_page``, is stored
with the page). Every other page, the pages that left the plan and the pages file's
corpus-wide metadata (``as_of``, ``withheld``, ``run``, ``models``…) stay as they are, and the
pages file is written only when one of those items or states changed (no input file makes it
"newer": that is step 8's business).
"""

from __future__ import annotations

import logging
from typing import Any

from page_engine.fixes.ask import FixAsker
from page_engine.fixes.fixes_file import asked_moves, read_fixes
from page_engine.fixes.moves_due import due
from page_engine.model.inputs import PAGES_CONFIG, UPDATE_CONFIG
from page_engine.runs.engine import ask_updates, estimate_run, route, store_pages
from page_engine.runs.page_files import PageFiles, Wiki
from page_engine.runs.page_run import PageRun
from page_engine.runs.planner import MOVES, WRITE, Job
from utils.json_io import read_json_if_present
from utils.llm_client import CacheSegment, LLMClient
from utils.token_counters import AnthropicTokenCounter, TokenCounter

# What the run's result says when no page is touched (no call, nothing written).
NOTHING_ASKED: dict[str, Any] = {"asked": 0, "fixes": 0, "failed": {}, "written": False,
                                 "backup": None}


class MovesEmbed:
    """Asks the pages the owner's moves touched for fixes (see the module docstring).
    ``files``: the pages' files (their ``model`` must be the write stage's); ``update_llm``:
    the update stage's client (default: built from the config when a page is touched)."""

    def __init__(self, files: PageFiles, logger: logging.Logger, *,
                 update_llm: LLMClient | None = None, use_batch: bool = True) -> None:
        self.files = files
        self.logger = logger
        self._update_llm = update_llm
        self.use_batch = use_batch

    def touched(self) -> set[str]:
        """The pages a move touched that were not asked about it yet."""
        moves = (read_json_if_present(self.files.moves) or {}).get("moves") or []
        return set(due(moves, asked_moves(read_fixes(self.files.fixes))))

    @property
    def update_llm(self) -> LLMClient:
        if self._update_llm is None:
            self._update_llm = LLMClient.for_stage(
                UPDATE_CONFIG["stage"], logger=self.logger,
                max_tokens=UPDATE_CONFIG["max_output_tokens"])
        return self._update_llm

    def batch(self) -> bool:
        return (self.use_batch and bool(PAGES_CONFIG["batch"])
                and self.update_llm.supports_batch())

    def _plan(self) -> tuple[PageRun, Wiki, list[Job]] | None:
        """The run over the touched pages and its jobs to ask; ``None`` when no page is
        touched."""
        touched = self.touched()
        if not touched:
            self.logger.info("No page waits to be asked about a section move")
            return None
        wiki = self.files.load()
        run, jobs = self.files.runner(wiki, wiki.corpus, only=touched)
        written = sorted(page_id for page_id, job in jobs.items() if job.mode == WRITE)
        if written:
            self.logger.warning(f"Step 8 is to write these pages in full (their claims or their "
                                f"writer changed); not asked about their moves here: {written}")
        asked = run.asked_for(MOVES)
        self.logger.info(f"Pages a section move touched: {sorted(touched)}; "
                         f"{len(asked)} to ask for fixes")
        return run, wiki, asked

    def estimate(self, count_tokens: TokenCounter | None = None) -> dict[str, Any]:
        """The input tokens of every request the run would send (no call, nothing written):
        ``estimate`` (rows as step 8's estimate has them), ``input_tokens``, ``batch`` and
        ``waiting`` (touched pages whose fixes wait for the owner); ``count_tokens``: default
        the update model's counter."""
        planned = self._plan()
        if planned is None:
            return {"estimate": [], "input_tokens": 0, "batch": False, "waiting": 0}
        run, _, asked = planned
        asker = FixAsker(self.update_llm, self.logger)

        def prompt_of(job: Job) -> tuple[str, list[CacheSegment]]:
            call = run.update_call(asker, job)
            return call.system, call.user

        found = estimate_run(run, asked, prompt_of,
                             count_tokens or AnthropicTokenCounter(self.update_llm.model),
                             batch=self.batch())
        return {key: found[key] for key in ("estimate", "input_tokens", "batch", "waiting")}

    def run(self) -> tuple[dict[str, Any], int]:
        """Ask and store; returns ``{asked, fixes, failed, written, backup}`` and how many
        pages this run asked whose fixes now wait for the owner."""
        planned = self._plan()
        if planned is None or not planned[2]:
            return dict(NOTHING_ASKED), 0
        run, wiki, asked = planned
        batch = self.batch()
        self.logger.info(f"Asking {len(asked)} pages for fixes about the moves, route: "
                         f"{route(batch)}")
        ask_updates(run, FixAsker(self.update_llm, self.logger), asked, batch=batch)
        stored = store_pages(
            run, {}, artifact=self.files.pages, previous=wiki.previous,
            effective=wiki.effective, inputs=(), rebuild=False, fixes_path=self.files.fixes,
            models={"write": self.files.model, "update": self.update_llm.model}, batch=batch,
            only=[job.page_id for job in run.jobs])
        result = {"asked": stored.get("asked", 0), "fixes": stored.get("fixes", 0),
                  "failed": stored["failed"], "written": stored["written"],
                  "backup": stored["backup"]}
        self.logger.info(f"Moves embedded: {result}; {stored['review_waiting']} pages asked "
                         "now wait for the owner's decisions on their fixes")
        return result, stored["review_waiting"]
