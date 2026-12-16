"""The refining call: one request per page, the article given and returned section by section.

The system text is the writer's rules (``page_engine.model.rules.SYSTEM_RULES``) followed by the
step's instructions, ``refine_rules.txt`` beside this module, byte for byte as the owner approved
them (2026-12-16; its final line break left out, as in the tests they were approved on). The
user text, as in the orchestrator's tests: the link catalogue (its own cache breakpoint, shared
by every page of a batch), the page's brief (``page_block``), the article as numbered sections
(``article_block``: section 0 is the opening; ``page_engine.fixes.refine.units``), its size in
words now and the target (``length_block``: ``refine.target_share`` of it, to the nearest 50),
the claims of every record of the page (``claims_block``) and the closing line. The answer
(``SCHEMA``) is ``{sections: [{section, note, body}], left_out: [{claim, reason, why}]}``.

``Refiner.run`` asks for the pages of one run with the ``refine`` stage client: one batch when
``batch`` and the provider has a batch API (half price; resumable: a run that died picks its
batch up), else one sync call per page. Each page's outcome holds its answer (``None``: no
usable answer, the page is sent again next time) and the token usage the provider reported for
it (a batch item's by its id, a sync call's as it came; an answer from the disk cache has none).
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import anthropic

from page_engine.fixes.refine import Unit
from page_engine.model.checks import prose_words
from page_engine.model.inputs import PageContext
from page_engine.model.points import REASONS
from page_engine.model.rules import (
    SYSTEM_RULES,
    TEXT,
    catalogue_segment,
    claims_block,
    object_schema,
    page_block,
)
from utils.config import section
from utils.llm_client import BatchRequest, CacheSegment, LLMClient, _flatten
from utils.llm_client.ask import ask_json

REFINE_CONFIG = section("refine")
RULES = (Path(__file__).parent / "refine_rules.txt").read_text(encoding="utf-8").rstrip("\n")
SYSTEM = SYSTEM_RULES + RULES
SCHEMA = object_schema({
    "sections": {"type": "array", "items": object_schema(
        {"section": {"type": "integer"}, "note": TEXT, "body": TEXT})},
    "left_out": {"type": "array", "items": object_schema(
        {"claim": TEXT, "reason": {"type": "string", "enum": list(REASONS)}, "why": TEXT})},
})
CLOSING = "Return the refined sections."
OPENING = "(the opening paragraph)"
CALL_ERRORS = (anthropic.APIError, RuntimeError, ValueError, OSError)


def article_block(parts: Sequence[Unit]) -> str:
    """The article as numbered sections (section 0: the opening paragraph)."""
    lines = ["<current_article>"]
    for unit in parts:
        lines += [f'<section number="{unit.number}" heading="{unit.heading or OPENING}">',
                  unit.text, "</section>"]
    return "\n".join([*lines, "</current_article>"])


def target_words(now: int) -> int:
    """The size to aim at for an article of ``now`` words."""
    return round(now * REFINE_CONFIG["target_share"] / 50) * 50


def length_block(now: int) -> str:
    return f"<length>{now} words now; target: about {target_words(now)} words</length>"


@dataclass(frozen=True)
class RefineJob:
    """One page to refine: its context and its body as the request shows it (after what
    needs no model, ``fix.base_page``) cut into its sections."""

    page_id: str
    context: PageContext
    body: str
    parts: list[Unit]

    @property
    def words(self) -> int:
        return prose_words(self.body)

    def request(self) -> BatchRequest:
        tail = "\n\n".join([page_block(self.context), article_block(self.parts),
                            length_block(self.words), claims_block(self.context.records),
                            CLOSING])
        return BatchRequest(self.page_id, SYSTEM,
                            [catalogue_segment(self.context), CacheSegment(tail)],
                            task=f"refine:{self.page_id}", response_schema=SCHEMA)

    def prompt_chars(self) -> int:
        """Characters of the request (system and user text)."""
        request = self.request()
        return len(request.system) + len(_flatten(request.user))


@dataclass(frozen=True)
class Asked:
    """One page's outcome: the answer (``None``: none usable) and the reported usage."""

    answer: dict[str, Any] | None
    usage: list[dict[str, Any]] = field(default_factory=list)
    error: str = ""


def usable(answer: Any) -> bool:
    """Whether an answer has the shape the schema asks for at its top."""
    return (isinstance(answer, dict) and isinstance(answer.get("sections"), list)
            and isinstance(answer.get("left_out"), list))


class Refiner:
    """Asks for the refined sections of the pages of one run (see the module docstring)."""

    def __init__(self, llm: LLMClient, logger: logging.Logger, *, batch: bool) -> None:
        self.llm = llm
        self.logger = logger
        self.batch = batch

    def run(self, jobs: Sequence[RefineJob]) -> dict[str, Asked]:
        """``{page_id: Asked}`` for every job."""
        if not jobs:
            return {}
        requests = [job.request() for job in jobs]
        self.logger.info(f"Refining {len(jobs)} pages ({self.llm.model}, "
                         f"{'one batch' if self.batch else 'one call per page'})")
        if self.batch:
            before = len(self.llm.usage)
            try:
                answers = ask_json(self.llm, requests, batch=True, logger=self.logger,
                                   resumable=True)
            except CALL_ERRORS as exc:
                self.logger.error(f"The refining batch did not finish ({exc!r}); nothing is "
                                  "stored and its pages are sent again next time (a batch "
                                  "already submitted is picked up)")
                return {job.page_id: Asked(None, error=repr(exc)) for job in jobs}
            rows = self.llm.usage[before:]
            return {job.page_id: Asked(answers.get(job.page_id),
                                       [row for row in rows if row["request_id"] == job.page_id])
                    for job in jobs}
        asked = {}
        for request in requests:
            before = len(self.llm.usage)
            answers = ask_json(self.llm, [request], batch=False, logger=self.logger)
            asked[request.request_id] = Asked(answers.get(request.request_id),
                                              list(self.llm.usage[before:]))
        return asked


def usage_totals(rows: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """The token counts of reported usage rows, summed."""
    keys = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens",
            "output_tokens")
    return {key: sum(int(row.get(key) or 0) for row in rows) for key in keys}
