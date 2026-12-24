"""The readers through the project's LLM client; config section ``readers.api``. It costs money.

One ``LLMClient`` per distinct (model, effort) of the calls, each sending its calls as one
resumable batch (half price), or one after another when ``batch`` is off. Clients work side by
side, so one model's batch does not wait for another's.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import anthropic

from proposal_readers.panel import READERS_CONFIG
from proposal_readers.routes import Answer, Call, Route
from utils.llm_client import BatchRequest, CacheSegment, LLMClient
from utils.llm_client.ask import ask_json
from utils.llm_client.providers import PROVIDERS
from utils.model_prices import usage_usd, usd

NO_ANSWER = "no usable answer (the call failed, was refused or was cut off; see the LLM log)"


class ApiRoute(Route):
    """``batch``: ask by batch where the provider has it (``readers.api.batch`` off: never);
    ``client``: what builds a client; ``config``: the section ``readers.api``."""

    name = "api"
    paid = True

    def __init__(self, logger: logging.Logger, *, batch: bool = True,
                 client: Callable[..., LLMClient] = LLMClient,
                 config: Mapping[str, Any] = READERS_CONFIG["api"]) -> None:
        self.logger = logger
        self.config = config
        self.batch = (batch and config["batch"]
                      and PROVIDERS[config["provider"]].supports_batch)
        self._make = client
        self._clients: dict[tuple[str, str], LLMClient] = {}

    def _client(self, model: str, effort: str) -> LLMClient:
        if (model, effort) not in self._clients:
            self._clients[model, effort] = self._make(
                provider=self.config["provider"], model=model, thinking_param=effort,
                max_tokens=self.config["max_output_tokens"], logger=self.logger)
        return self._clients[model, effort]

    def ask(self, calls: Sequence[Call]) -> Iterator[Answer]:
        by_client: dict[tuple[str, str], list[Call]] = {}
        for call in calls:
            by_client.setdefault((call.reader.model, call.reader.effort), []).append(call)
        with ThreadPoolExecutor(len(by_client)) as pool:
            asked = [pool.submit(self._asked, self._client(*key), chosen)
                     for key, chosen in by_client.items()]
            for done in as_completed(asked):
                yield from done.result()

    def _asked(self, llm: LLMClient, calls: Sequence[Call]) -> list[Answer]:
        answers: list[Answer] = []
        for again in (False, True):
            chosen = [call for call in calls if call.again is again]
            # The disk cache holds the refused answer of a call asked again.
            llm.use_cache = not again
            for part in ([chosen] if self.batch else [[call] for call in chosen]):
                answers += self._part(llm, part) if part else []
        return answers

    def _part(self, llm: LLMClient, calls: Sequence[Call]) -> list[Answer]:
        """The answers of one batch, or of one sync call."""
        requests = [BatchRequest(call.id, [CacheSegment(call.system, cache=True)], call.user,
                                 task=f"readers:{call.id}", response_schema=dict(call.schema))
                    for call in calls]
        before, error = len(llm.usage), NO_ANSWER
        try:
            values = ask_json(llm, requests, batch=self.batch, logger=self.logger, resumable=True)
        except (anthropic.APIError, RuntimeError, ValueError, OSError) as exc:
            values, error = {}, repr(exc)
        used: dict[str, Counter[str]] = {call.id: Counter() for call in calls}
        for row in llm.usage[before:]:  # a sync call's rows name no request
            used[row["request_id"] or calls[0].id].update(
                {key: count for key, count in row.items() if key != "request_id"})
        return [Answer(call, values.get(call.id), "" if call.id in values else error,
                       dict(used[call.id])) for call in calls]

    def estimate(self, calls: Sequence[Call]) -> list[str]:
        settings = self.config["estimate"]
        per_item = settings["output_tokens_per_item"]
        lines, low_sum, high_sum = [], 0.0, 0.0
        for model in dict.fromkeys(call.reader.model for call in calls):
            chosen = [call for call in calls if call.reader.model == model]
            tokens = round(sum(call.chars for call in chosen) / settings["chars_per_token"])
            items = sum(call.items for call in chosen)
            low, high = items * per_item["low"], items * per_item["high"]
            low_usd, high_usd = (usd(model, tokens, output, batch=self.batch)
                                 for output in (low, high))
            low_sum, high_sum = low_sum + low_usd, high_sum + high_usd
            lines.append(f"{model}: {len(chosen)} calls, about {tokens} input tokens, {low} to "
                         f"{high} output tokens, ${low_usd:.2f} to ${high_usd:.2f}")
        return [*lines, f"in all {len(calls)} calls {'by batch' if self.batch else 'one by one'}, "
                        f"${low_sum:.2f} to ${high_sum:.2f}"]

    def spent(self, answers: Sequence[Answer]) -> list[str]:
        lines = []
        for model in dict.fromkeys(answer.call.reader.model for answer in answers):
            rows = [answer.usage for answer in answers if answer.call.reader.model == model]
            total: Counter[str] = Counter()
            for row in rows:
                total.update(row)
            lines.append(f"{model}: {len(rows)} calls, tokens {dict(total)}, "
                         f"${usage_usd(model, rows, batch=self.batch):.2f}")
        return lines
