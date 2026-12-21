"""Step 8's batch route for the pages written in full: every page's call of a run in one batch
per round (``page_engine.fixes.ask.batch_round``; the update calls are asked by
``page_engine.fixes.ask.ask_batch``).

The requests are the sync route's (``PageWriter.write_call``: same prompts, schema, output
limit and stage); only the way they are sent differs. In plain words:

- Round 1: every page's first request goes out in one batch for the ``write`` stage. An answer
  the disk cache holds is not sent again (the cache key is the sync call's, so either route
  reuses the other's answers).
- Each answer is checked as the sync route checks it (``PageWriter.checked``,
  ``retry_problems``). An answer with problems gets ONE second ask naming them
  (``step_8_write_pages.second_ask``: by edits, or the whole answer again when its body was
  empty): those go out together as round 2, again one batch, each with its own schema. A first
  answer that is unusable (no body, no points / left_out lists), and a page of either round
  with no answer (no parseable answer, a refusal), fails its page, as a sync call that raises
  does. A second answer is read as the sync route reads it (``PageWriter.finish_second``: an
  unusable answer by edits keeps the first answer). Then ``PageWriter.finish`` repairs and
  records what is still wrong.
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

from page_engine.fixes.ask import batch_round
from page_engine.model.text import PageText
from step_4_entities.match_judge import CALL_ERRORS
from step_8_write_pages.second_ask import SecondAsk, second_ask
from step_8_write_pages.writer import PageCall, PageWriter


class BatchRounds:
    """The batch rounds of one run (see the module docstring)."""

    def __init__(self, writer: PageWriter, logger: logging.Logger) -> None:
        self.writer = writer
        self.logger = logger
        self.failed: dict[str, str] = {}

    def run(self, calls: Mapping[str, PageCall]) -> tuple[dict[str, PageText], dict[str, str]]:
        """``({page_id: PageText}, {page_id: why it failed})`` for every page of ``calls``."""
        texts: dict[str, PageText] = {}
        firsts = batch_round(1, {page_id: (call, call.user, call.schema)
                                 for page_id, call in calls.items()}, self.logger, self.failed)
        asks: dict[str, SecondAsk] = {}
        for page_id, raw in firsts.items():
            call = calls[page_id]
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
        seconds = batch_round(2, {page_id: (calls[page_id], ask.user, ask.schema)
                                  for page_id, ask in asks.items()}, self.logger, self.failed)
        for page_id, raw in seconds.items():
            self._finish(texts, page_id, lambda: self.writer.finish_second(
                calls[page_id], asks[page_id], raw))
        self.logger.info(f"Pages via the batch API: {len(calls)} pages, {len(asks)} asked again "
                         f"in round 2, {len(texts)} written, {len(self.failed)} failed")
        return texts, self.failed

    def _finish(self, texts: dict[str, PageText], page_id: str,
                finish: Callable[[], PageText]) -> None:
        try:
            texts[page_id] = finish()
        except CALL_ERRORS as exc:
            self.failed[page_id] = repr(exc)
