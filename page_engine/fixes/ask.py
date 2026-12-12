"""Ask the ``update`` stage for FIXES to written pages (task 98): one sync call per page, or every
page's request in one batch.

The update call never returns the page: ``FixAsker.update_call`` prepares the request of an
``update_prompt.UpdateRequest`` and ``FixAsker.fixes_of`` reads its answer as a list of fixes
(``page_engine.fixes.fix``), each a proposal the owner accepts or rejects
(``page_engine.fixes.fixes_file``). There is no second ask for an update: what the model
returns is checked, stored and shown; a claim the answer does not account for stays due. An
answer that holds no list of fixes fails its page.

A call is prepared first and then completed: one sync call (``FixAsker.ask_fixes``), or with
every page's call in one batch (``ask_batch``). Both routes read an answer with ``fixes_of``,
so they send the same requests and treat the same answer the same way.

``batch_round`` sends one round of requests (any ``Call``: the update's, or the writer's in
``step_8_write_pages.batch``) as one batch per client. An answer the disk cache holds is not
sent again (the cache key is the sync call's, so either route reuses the other's answers); a
truncated answer is the client's business, as on the sync route (``LLMClient.
complete_batch_json`` sends it again with a larger window up to the same ceiling). A page with
no answer (no parseable answer, a refusal) goes to ``failed``. Every batch is resumable
(``LLMClient`` keeps its id under ``llm.batch_state_dir``). A batch that cannot be sent,
polled or fetched (or ended with requests that never ran) is not one page's failure: the round
raises ``RuntimeError`` and the run writes nothing. Nothing is lost: the next run with the same
requests picks the batch up instead of paying for it again (or sends only the requests that
never ran), and every answer already fetched comes from the disk cache.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from page_engine.fixes.fix import Fix, fix_from
from page_engine.fixes.update_prompt import UPDATE_SCHEMA, UpdateRequest, update_prompt
from page_engine.model.inputs import PageContext
from step_4_entities.match_judge import CALL_ERRORS
from utils.llm_client import BatchRequest, CacheSegment, LLMClient
from utils.llm_client.ask import ask_json

NO_ANSWER = "no usable answer from the batch (unparseable, refused or cut off; see the LLM log)"


class Call(Protocol):
    """A page's request to a model: the client, the system prompt and the task name."""

    llm: LLMClient
    system: str
    task: str


# One round's requests by page: the call, the user segments and the response schema.
Requests = Mapping[str, tuple[Call, list[CacheSegment], dict[str, Any]]]


@dataclass(frozen=True)
class UpdateCall:
    """One page's request for fixes (``update_prompt``) and what it was built from."""

    llm: LLMClient
    system: str
    user: list[CacheSegment]
    schema: dict[str, Any]
    context: PageContext
    task: str
    request: UpdateRequest


class FixAsker:
    """Asks for fixes to pages with the ``update`` stage's client."""

    def __init__(self, update_llm: LLMClient, logger: logging.Logger) -> None:
        self.update_llm = update_llm
        self.logger = logger

    def update_call(self, context: PageContext, request: UpdateRequest) -> UpdateCall:
        """The call that asks for fixes to the page (stage ``update``)."""
        system, user = update_prompt(context, request)
        return UpdateCall(self.update_llm, system, user, UPDATE_SCHEMA, context,
                          task=f"update:{context.page_id}", request=request)

    def ask_fixes(self, call: UpdateCall) -> list[Fix]:
        """The fixes of ``call`` by one sync call (a call error or an unusable answer
        raises)."""
        raw = call.llm.complete_json(call.system, call.user, task=call.task,
                                     response_schema=call.schema)
        return self.fixes_of(call, raw)

    def fixes_of(self, call: UpdateCall, raw: Any) -> list[Fix]:
        """The fixes of the answer ``raw`` (``ValueError`` when it has no list of fixes; a
        fix that is not one is logged and left out)."""
        if not isinstance(raw, dict) or not isinstance(raw.get("fixes"), list):
            raise ValueError(f"{call.task}: the model's answer has no list of fixes: "
                             f"{str(raw)[:200]}")
        fixes = [fix_from(item) for item in raw["fixes"]]
        if None in fixes:
            self.logger.warning(f"{call.task}: {fixes.count(None)} of {len(fixes)} fixes are "
                                "not fixes and are left out")
        return [fix for fix in fixes if fix is not None]


def batch_round(number: int, prompts: Requests, logger: logging.Logger,
                failed: dict[str, str]) -> dict[str, Any]:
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
        logger.info(f"Pages, round {number} ({kind}), {llm.model}: {len(requests)} "
                    f"requests, {cached} from the cache, {len(requests) - cached} "
                    "through the batch API")
        try:
            raw = ask_json(llm, requests, batch=True, logger=logger, resumable=True)
        except CALL_ERRORS as exc:
            raise RuntimeError(
                f"Pages, round {number}: the batch of {len(requests)} requests ({llm.model}) "
                f"did not finish ({exc!r}); nothing was written. Run again: a batch already "
                "submitted is picked up, answered requests are cached.") from exc
        for page_id in page_ids:
            if page_id in raw:
                answers[page_id] = raw[page_id]
            else:
                failed[page_id] = NO_ANSWER
    return answers


def ask_batch(asker: FixAsker, calls: Mapping[str, UpdateCall]
              ) -> tuple[dict[str, list[Fix]], dict[str, str]]:
    """``({page_id: its fixes}, {page_id: why it failed})`` for every page of ``calls``, all
    asked in one batch round (an update has no second ask)."""
    fixes: dict[str, list[Fix]] = {}
    failed: dict[str, str] = {}
    answers = batch_round(1, {page_id: (call, call.user, call.schema)
                              for page_id, call in calls.items()}, asker.logger, failed)
    for page_id, raw in answers.items():
        try:
            fixes[page_id] = asker.fixes_of(calls[page_id], raw)
        except ValueError as exc:
            failed[page_id] = repr(exc)
    asker.logger.info(f"Fixes via the batch API: {len(calls)} pages, {len(fixes)} asked for "
                      f"fixes, {len(failed)} failed")
    return fixes, failed
