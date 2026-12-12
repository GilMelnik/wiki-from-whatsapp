"""The page writer's prompts: the call that writes a page in full, and what every call shares.

Transport: JSON through the provider's structured output (``complete_json`` with a schema).
Long Hebrew markdown inside JSON is safe there: decoding is constrained to the schema, so
quotes such as the one in an abbreviation are always escaped, a truncated answer is never
cached and never parsed as a page, and the fields (points, left_out, body, questions,
related) need no hand-written parser. The order of the schema is
the order of the work: first the page's points (each one thing the page says, with every
claim behind it, ``page_engine.model.points``) and the claims left out, then the body
written from them (one statement per point), then the questions about it. The model writes
no summary: the page's summary is its lead, taken in code
(``page_engine.model.front_matter.lead_summary``).
The second ask of an answer that fails its checks is in ``step_8_write_pages.second_ask``.

What every call shares (the rules, the catalogue, the page's brief and claims) is
``page_engine.model.rules``. The update call (fixes to a written page, never the page again)
adds its own part to the same rules: ``step_8_write_pages.update_prompt``.

Layout for prompt caching: the system prompt (rules, identical for every page) is cached
automatically; the link catalogue (identical for every page of a run) is the first user
segment with its own breakpoint; the page's own material follows. The "as of" date comes
from the data, never the clock, so a prompt is reproducible and a re-run after a crash is
served from the LLM disk cache.
"""

from __future__ import annotations

from page_engine.model.inputs import PageContext
from page_engine.model.rules import (
    POINTS_PROPERTIES,
    SYSTEM_RULES,
    TEXT,
    catalogue_segment,
    claims_block,
    object_schema,
    page_block,
)
from utils.llm_client import CacheSegment

_POINTS_OUTPUT = """\
- `points`: the page's points, in the order the article presents them; each has `kind`, \
`statement` (the point in one short Hebrew sentence, no marks, no links) and `claims` (the \
ids of ALL its claims).
- `left_out`: one `{claim, reason}` for each main claim that is in no point (usually few or \
none)."""

_WRITE_OUTPUT = """

## What you return
A JSON object:
""" + _POINTS_OUTPUT + """
- `body`: the article (markdown, rules above), one statement per point.
- `questions`: 5-10 questions in Hebrew that a reader may ask and this page answers.
- `related`: pages of <catalogue> most closely related to this one (up to 6), each with a \
`relation` in snake_case English, e.g. `see_also`, `prerequisite`, `next_step`, `part_of`, \
`alternative`, `detail_of`."""

WRITE_SYSTEM = SYSTEM_RULES + _WRITE_OUTPUT

_RELATED = {"type": "array", "items": {
    "type": "object",
    "properties": {"page_id": TEXT, "relation": TEXT},
    "required": ["page_id", "relation"],
    "additionalProperties": False,
}}
_ANSWER = {"body": TEXT, "questions": {"type": "array", "items": TEXT}, "related": _RELATED}
WRITE_SCHEMA = object_schema({**POINTS_PROPERTIES, **_ANSWER})


def write_prompt(context: PageContext) -> tuple[str, list[CacheSegment]]:
    """``(system, user)`` of a full write."""
    tail = f"{page_block(context)}\n\n{claims_block(context.records)}\n\nWrite the article."
    return WRITE_SYSTEM, [catalogue_segment(context), CacheSegment(tail)]
