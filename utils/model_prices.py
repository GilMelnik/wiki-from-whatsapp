"""Rough dollar prices of model calls, without calling any paid endpoint.

Prices are ``update.estimate.usd_per_million_tokens`` per model (``usd``), times
``update.estimate.batch_discount`` on the batch route (``batch_price``); ``stage_model`` is
the model a stage of ``llm.stages`` uses. The update's estimates (``update_run.estimate``),
the price of an extraction (``step_3_extract.price``) and of the placement check
(``step_9_review.run.placement_usd``) are built on them. ``usage_usd`` prices the usage a
provider reported for real calls (``LLMClient.usage``): input written to the prompt cache at the
input price, input read from it at ``cache_read_price_factor`` of it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from utils.config import LLM_CONFIG, section

ESTIMATE_CONFIG = section("update")["estimate"]


def batch_price(cost: float, batch: bool) -> float:
    """``cost`` at the batch API's discount when ``batch``."""
    return cost * ESTIMATE_CONFIG["batch_discount"] if batch else cost


def usd(model: str, input_tokens: float, output_tokens: float = 0.0, *,
        batch: bool = False) -> float:
    prices = ESTIMATE_CONFIG["usd_per_million_tokens"]
    if model not in prices:
        raise KeyError(
            f"update.estimate.usd_per_million_tokens has no price for {model!r}; add it "
            f"(known: {sorted(prices)})"
        )
    price = prices[model]
    return batch_price((input_tokens * price["input"] + output_tokens * price["output"]) / 1_000_000,
                       batch)


def stage_model(stage: str) -> str:
    return LLM_CONFIG["stages"][stage]["model"]


def usage_usd(model: str, usage: Iterable[Mapping[str, Any]], *, batch: bool) -> float:
    """The price of the calls whose reported ``usage`` rows (``LLMClient.usage``) are given."""
    rows = list(usage)
    read = sum(row.get("cache_read_input_tokens", 0) for row in rows)
    fresh = sum(row.get("input_tokens", 0) + row.get("cache_creation_input_tokens", 0)
                for row in rows)
    return usd(model, fresh + read * ESTIMATE_CONFIG["cache_read_price_factor"],
               sum(row.get("output_tokens", 0) for row in rows), batch=batch)
