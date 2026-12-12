"""Step 8's batch route: every page's call of a run in one batch per client and round.

The requests are the sync route's (``PageWriter.write_call`` / ``update_call``: same prompts,
schema, output limit and stage); only the way they are sent differs. In plain words:

- An update asks for fixes (``PageWriter.fixes_of`` reads its answer) and has no second ask:
  it is in round 1 only. An answer that holds no list of fixes fails its page.

- Round 1: every due page's first request goes out, one batch for the ``write`` stage and one
  for the ``update`` stage (two clients). An answer the disk cache holds is not sent again
  (the cache key is the sync call's, so either route reuses the other's answers).
- Each answer is checked as the sync route checks it (``PageWriter.checked``,
  ``retry_problems``). An answer with problems gets ONE second ask naming them
  (``step_8_write_pages.second_ask``: by edits, or the whole answer again when its body was
  empty): those go out together as round 2, again one batch per stage, each with its own
  schema. A first answer that is unusable (no body, no points / left_out lists), and a page
  of either round with no answer (no parseable answer, a refusal), fails its page, as a sync
  call that raises does. A second answer is read as the sync route reads it
  (``PageWriter.finish_second``: an unusable answer by edits keeps the first answer). Then
  ``PageWriter.finish`` repairs and records what is still wrong.
- A truncated answer is the client's business, as on the sync route: it is sent again with
  a larger window (``LLMClient.complete_batch_json``) up to the same ceiling.
- A failed page never loses another page's text: ``BatchRounds.run`` returns the pages
  written and, apart, the pages that failed with the reason.

Every batch is resumable (``LLMClient`` keeps its id under ``llm.batch_state_dir``). A batch
that cannot be sent, polled or fetched (or ended with requests that never ran) is not one
page's failure: the run stops with ``RuntimeError`` and writes nothing, so a ``--rebuild``
never replaces the pages with what one dropped connection left. Nothing is lost: the next run
with the same requests picks the batch up instead of paying for it again (or sends only the
requests that never ran), and every answer already fetched comes from the disk cache.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from typing import Any

from page_engine.model.text import PageText
from step_4_entities.match_judge import CALL_ERRORS
from step_8_write_pages.second_ask import SecondAsk, second_ask
from step_8_write_pages.fixes import Fix
from step_8_write_pages.writer import PageCall, PageWriter, UpdateCall
from utils.llm_client import BatchRequest, CacheSegment
from utils.llm_client.ask import ask_json

NO_ANSWER = "no usable answer from the batch (unparseable, refused or cut off; see the LLM log)"
# One round's requests by page: the call, the user segments and the response schema.
Requests = Mapping[str, tuple[PageCall | UpdateCall, list[CacheSegment], dict[str, Any]]]


class BatchRounds:
    """The batch rounds of one run (see the module docstring)."""

    def __init__(self, writer: PageWriter, logger: logging.Logger) -> None:
        self.writer = writer
        self.logger = logger
        self.failed: dict[str, str] = {}

    def run(self, calls: Mapping[str, PageCall | UpdateCall]
            ) -> tuple[dict[str, PageText], dict[str, list[Fix]], dict[str, str]]:
        """``({page_id: PageText}, {page_id: its fixes}, {page_id: why it failed})`` for every
        page of ``calls`` (a ``PageCall`` writes the page, an ``UpdateCall`` asks for fixes)."""
        texts: dict[str, PageText] = {}
        fixes: dict[str, list[Fix]] = {}
        firsts = self._round(1, {page_id: (call, call.user, call.schema)
                                 for page_id, call in calls.items()})
        asks: dict[str, SecondAsk] = {}
        for page_id, raw in firsts.items():
            call = calls[page_id]
            if isinstance(call, UpdateCall):
                try:
                    fixes[page_id] = self.writer.fixes_of(call, raw)
                except ValueError as exc:
                    self.failed[page_id] = repr(exc)
                continue
            try:
                answer = self.writer.checked(call, raw)
            except ValueError as exc:
                self.failed[page_id] = repr(exc)
                continue
            first = self.writer.retry_problems(call, answer)
            if first:
                asks[page_id] = second_ask(call.user, call.schema, answer, first)
            else:
                self._finish(texts, page_id, lambda: self.writer.finish(call, answer))
        seconds = self._round(2, {page_id: (calls[page_id], ask.user, ask.schema)
                                  for page_id, ask in asks.items()})
        for page_id, raw in seconds.items():
            self._finish(texts, page_id, lambda: self.writer.finish_second(
                calls[page_id], asks[page_id], raw))
        self.logger.info(f"Pages via the batch API: {len(calls)} pages, {len(asks)} asked again "
                         f"in round 2, {len(texts)} written, {len(fixes)} asked for fixes, "
                         f"{len(self.failed)} failed")
        return texts, fixes, self.failed

    def _finish(self, texts: dict[str, PageText], page_id: str,
                finish: Callable[[], PageText]) -> None:
        try:
            texts[page_id] = finish()
        except CALL_ERRORS as exc:
            self.failed[page_id] = repr(exc)

    def _round(self, number: int, prompts: Requests) -> dict[str, Any]:
        """The answers of one round as the model gave them, by page; the pages without one go
        to ``failed``."""
        by_client: dict[int, list[str]] = {}
        for page_id, (call, _, _) in prompts.items():
            by_client.setdefault(id(call.llm), []).append(page_id)
        answers: dict[str, Any] = {}
        kind = "first answers" if number == 1 else "second asks"
        for page_ids in by_client.values():
            llm = prompts[page_ids[0]][0].llm
            requests = []
            for page_id in page_ids:
                call, user, schema = prompts[page_id]
                requests.append(BatchRequest(page_id, call.system, user, task=call.task,
                                             response_schema=schema))
            cached = sum(1 for request in requests if llm.cached_json(request) is not None)
            self.logger.info(f"Pages, round {number} ({kind}), {llm.model}: {len(requests)} "
                             f"requests, {cached} from the cache, {len(requests) - cached} "
                             "through the batch API")
            try:
                raw = ask_json(llm, requests, batch=True, logger=self.logger, resumable=True)
            except CALL_ERRORS as exc:
                raise RuntimeError(
                    f"Pages, round {number}: the batch of {len(requests)} requests ({llm.model}) "
                    f"did not finish ({exc!r}); nothing was written. Run again: a batch already "
                    "submitted is picked up, answered requests are cached.") from exc
            for page_id in page_ids:
                if page_id in raw:
                    answers[page_id] = raw[page_id]
                else:
                    self.failed[page_id] = NO_ANSWER
        return answers
