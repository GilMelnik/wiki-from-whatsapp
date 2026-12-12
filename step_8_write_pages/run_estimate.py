"""Step 8's estimate (``run --estimate``): the input tokens of every call a run would make,
the pages due by reason (claims changed, moves), those whose fixes wait for the owner and
those code settles with no call (``jobs``, ``settle``: they only lost claims they never told);
no model call, nothing written. And the route of a run's calls."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any

from page_engine.fixes.ask import FixAsker
from page_engine.fixes.fixes_file import proposed
from step_8_write_pages.jobs import KEEP, SETTLE
from step_8_write_pages.writer import PageWriter
from utils.llm_client import _flatten
from utils.token_counters import TokenCounter

if TYPE_CHECKING:
    from step_8_write_pages.run import PagesRun


def route(batch: bool) -> str:
    """The route of a run's calls, as the log names it."""
    return "the batch API (half price)" if batch else "one sync call per page"


def estimate_run(run: PagesRun, writer: PageWriter, asker: FixAsker,
                 count_tokens: TokenCounter, *, batch: bool) -> dict[str, Any]:
    """Input tokens of every call this run would make and its route (no writing call)."""
    rows = []
    for job in run.due():
        call = run.call(writer, asker, job)
        tokens = count_tokens(call.system, _flatten(call.user))
        rows.append({"page": job.page_id, "mode": job.mode, "reasons": job.reasons,
                     "claims": len(job.context.records), "input_tokens": tokens})
        run.logger.info(f"estimate {job.mode:6} {job.page_id} {job.reasons}: "
                        f"{len(job.context.records)} claims, {tokens} input tokens")
    total = sum(row["input_tokens"] for row in rows)
    reasons = Counter(reason for row in rows for reason in row["reasons"])
    waiting = [job.page_id for job in run.jobs if proposed(run.fixes, job.page_id)]
    settled = [job.page_id for job in run.jobs if job.mode == SETTLE]
    run.logger.info(f"estimate: {len(rows)} calls, {total} input tokens; updates due for "
                    f"claims {reasons['claims']}, for moves {reasons['moves']}; "
                    f"{len(waiting)} pages wait for the owner's decisions on their fixes; "
                    f"{len(settled)} pages code settles at the run with no call (free) {settled}; "
                    f"{sum(1 for job in run.jobs if job.mode == KEEP)} pages untouched; "
                    f"route: {route(batch)}")
    return {"estimate": rows, "input_tokens": total, "written": False, "batch": batch,
            "modes": dict(Counter(job.mode for job in run.jobs)),
            "reasons": dict(reasons), "waiting": len(waiting)}
