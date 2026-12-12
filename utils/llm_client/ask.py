"""Many JSON requests to one stage: as one batch, or one sync call after the other; and whether
a stage's calls take the batch route (``batch_route``), decided with or without a client."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from utils.config import LLM_CONFIG
from utils.llm_client.client import LLMClient
from utils.llm_client.models import BatchRequest
from utils.llm_client.providers import PROVIDERS


def batch_route(use_batch: bool, llm: LLMClient | None, stage: str) -> bool:
    """``use_batch`` when ``llm`` has a batch API, or without a client (an estimate must not
    need one) when the provider of ``stage`` has one."""
    return use_batch and (llm.supports_batch() if llm is not None
                          else PROVIDERS[LLM_CONFIG["stages"][stage]["provider"]].supports_batch)


def ask_json(llm: LLMClient, requests: Sequence[BatchRequest], *, batch: bool,
             logger: logging.Logger, resumable: bool = False) -> dict[str, Any]:
    """``{request id: parsed answer}``; a request without a usable answer is left out (and
    logged). ``batch``: one batch job (half price); otherwise one sync call per request, so
    that one failing call does not stop the others. A batch job that cannot be created,
    polled or fetched raises the provider's error. ``resumable``: see ``LLMClient``."""
    if batch:
        logger.info(f"{len(requests)} requests via the batch API")
        if resumable:
            return llm.complete_batch_json(requests, resumable=True)
        return llm.complete_batch_json(requests)
    answers: dict[str, Any] = {}
    for request in requests:
        try:
            answers[request.request_id] = llm.complete_json(
                request.system, request.user, task=request.task,
                response_schema=request.response_schema)
        # Provider errors have no common base class; one request must not stop the others.
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"The call of {request.request_id} failed: {exc!r}")
    return answers
