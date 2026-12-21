"""A written page's model-owned text: as the writer answers it, as it is stored, and its numbers.

``PageText`` is what a write returns (``step_8_write_pages.writer``): the body with its
``[^g-…]`` marks, the questions, ``related``, the page's points and the claims left out
(``page_engine.model.points``) and the run report. ``current_text`` reads the same parts back
from a stored C9 page (the body without footnote definitions, ``related`` as the model answers
it), as an update, a move, an accept and the review site read them. ``text_report`` gives the
numbers of a page's stored text that a run report holds.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from page_engine.model.checks import (
    AnswerRules,
    prose_words,
    statements,
    strip_definitions,
    uncited_required,
)
from page_engine.model.inputs import MAIN, PageContext
from page_engine.model.points import LeftOut, Point, point_report
from utils.wiki_links import find_wiki_links


@dataclass
class PageText:
    """A written page's model-owned parts (see the module docstring)."""

    body: str
    questions: list[str]
    related: list[dict[str, str]]
    points: list[Point] = field(default_factory=list)
    left_out: list[LeftOut] = field(default_factory=list)
    report: dict[str, Any] = field(default_factory=dict)


def current_text(page: Mapping[str, Any]) -> dict[str, Any]:
    """The model-owned parts of a stored C9 page, as an update (and a move) reads them."""
    front_matter = page["front_matter"]
    return {
        "body": strip_definitions(page["body_md"]),
        "questions": list(front_matter.get("questions", [])),
        "related": [{"page_id": r["slug"], "relation": r["relation"]}
                    for r in front_matter.get("related", [])],
        "points": list(page.get("points", [])),
        "left_out": list(page.get("left_out", [])),
    }


def text_report(answer: Mapping[str, Any], rules: AnswerRules, context: PageContext
                ) -> dict[str, Any]:
    """The numbers of a page's stored text (``body``, ``points``, ``left_out`` of
    ``answer``) in its run report: points by kind, claims left out, statements, marks,
    uncited disputed claims, links, words and the page's claims."""
    body = answer["body"]
    return {
        **point_report(answer["points"], answer["left_out"], statements(body), rules.main_ids),
        "uncited_required": uncited_required(body, rules),
        "links": len(find_wiki_links(body)),
        "words": prose_words(body),
        "main_claims": sum(1 for r in context.records if r["role"] == MAIN),
        "claims": len(context.records),
    }
