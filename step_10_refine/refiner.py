"""Step 10's call (task 125): one request per page, the article TIGHTENED BY SMALL EDITS.

The system text (``SYSTEM``) is the head in ``system_head.txt`` beside this module (its two
places filled with the wiki's two rules for its Hebrew, ``page_engine.model.rules.
HEBREW_WRITING_RULES`` and ``HEBREW_FIXED_SPELLINGS``; its final line break left out), a blank
line, the rules in ``tighten_rules.txt`` beside it, and two closing lines: the kinds of
``refine.kinds`` with their texts, and the ``why``. Both files are the owner's approved wording
(2026-12-18), byte for byte. The whole text is printed by

    python -c "from step_10_refine.refiner import SYSTEM; print(SYSTEM)"

The user text is the article alone, ``<article>\\n{body}\\n</article>``: the page's body after
what needs no model (``fix.base_page``), the body the edits are judged on
(``step_10_refine.tighten``). The call gets no claims, no link catalogue and no length. The
answer (``SCHEMA``) is ``{edits: [{old, new, kind, why}]}``, ``kind`` one of ``refine.kinds``.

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

from page_engine.fixes.language import EDIT_KEYS
from page_engine.model.checks import prose_words
from page_engine.model.inputs import PageContext
from page_engine.model.rules import (
    HEBREW_FIXED_SPELLINGS,
    HEBREW_WRITING_RULES,
    TEXT,
    object_schema,
)
from utils.config import section
from utils.llm_client import BatchRequest, LLMClient
from utils.llm_client.ask import ask_json

REFINE_CONFIG = section("refine")
KINDS: Mapping[str, str] = REFINE_CONFIG["kinds"]
_HERE = Path(__file__).parent
HEAD = (_HERE / "system_head.txt").read_text(encoding="utf-8").rstrip("\n").format(
    HEBREW_WRITING_RULES=HEBREW_WRITING_RULES, HEBREW_FIXED_SPELLINGS=HEBREW_FIXED_SPELLINGS)
RULES = (_HERE / "tighten_rules.txt").read_text(encoding="utf-8")
SYSTEM = (HEAD + "\n\n" + RULES
          + "- kind: one of " + ", ".join(f"`{kind}` ({text})" for kind, text in KINDS.items())
          + ";\n- why: one short sentence in English.")
SCHEMA = object_schema({"edits": {"type": "array", "items": object_schema({
    key: {"type": "string", "enum": list(KINDS)} if key == "kind" else TEXT
    for key in EDIT_KEYS})}})
CALL_ERRORS = (anthropic.APIError, RuntimeError, ValueError, OSError)


def user_message(body: str) -> str:
    return f"<article>\n{body}\n</article>"


@dataclass(frozen=True)
class RefineJob:
    """One page to tighten: its context and its body as the request shows it (after what
    needs no model, ``fix.base_page``)."""

    page_id: str
    context: PageContext
    body: str

    @property
    def words(self) -> int:
        return prose_words(self.body)

    def request(self) -> BatchRequest:
        return BatchRequest(self.page_id, SYSTEM, user_message(self.body),
                            task=f"refine:{self.page_id}", response_schema=SCHEMA)

    def prompt_chars(self) -> int:
        """Characters of the request (system and user text)."""
        return len(SYSTEM) + len(user_message(self.body))


@dataclass(frozen=True)
class Asked:
    """One page's outcome: the answer (``None``: none usable) and the reported usage."""

    answer: dict[str, Any] | None
    usage: list[dict[str, Any]] = field(default_factory=list)
    error: str = ""


def usable(answer: Any) -> bool:
    """Whether an answer has the shape the schema asks for at its top."""
    return isinstance(answer, dict) and isinstance(answer.get("edits"), list)


class Refiner:
    """Asks for the tightening edits of the pages of one run (see the module docstring)."""

    def __init__(self, llm: LLMClient, logger: logging.Logger, *, batch: bool) -> None:
        self.llm = llm
        self.logger = logger
        self.batch = batch

    def run(self, jobs: Sequence[RefineJob]) -> dict[str, Asked]:
        """``{page_id: Asked}`` for every job."""
        if not jobs:
            return {}
        requests = [job.request() for job in jobs]
        self.logger.info(f"Tightening {len(jobs)} pages ({self.llm.model}, "
                         f"{'one batch' if self.batch else 'one call per page'})")
        if self.batch:
            before = len(self.llm.usage)
            try:
                answers = ask_json(self.llm, requests, batch=True, logger=self.logger,
                                   resumable=True)
            except CALL_ERRORS as exc:
                self.logger.error(f"The tightening batch did not finish ({exc!r}); nothing is "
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
