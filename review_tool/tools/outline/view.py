"""The written wiki as an outline: every page of the plan in the plan's order, under its
categories, with its lead and its ``##`` / ``###`` units, the words and claims of each, and
whether the page can take part in a move (``Job.movable``: a page due for step 8's claims or a
full write cannot; moves to be asked about and fixes waiting do not count).

Built from one snapshot of the files (``page_engine.runs.page_files.Wiki``) and step 8's
decision per page (``PageFiles.runner``); the text is the EFFECTIVE page (the owner's
edited copy when there is one). Words are those a reader sees (``checks.prose_words``),
claims the distinct claims the text cites. A section's paragraphs are the blocks of its own
text (``page_engine.model.paragraphs``), each with the id a paragraph move names it by.
``asks``: what the last update asked of the pages (``last_asks.UpdateAsks``), read with the
same snapshot.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from page_engine.model.checks import cited_ids, prose_words, strip_definitions
from page_engine.model.paragraphs import own_blocks, own_end
from page_engine.model.sections import (
    Section,
    UnitRef,
    find_unit,
    lead_end,
    outline,
    subsections,
    unit_text,
)
from page_engine.runs.page_files import Wiki
from page_engine.runs.planner import Job
from review_tool.tools.outline.last_asks import UpdateAsks
from step_6_plan.model import find_node, iter_nodes


def counts(text: str) -> dict[str, int]:
    """The words a reader sees in ``text`` and the distinct claims it cites."""
    return {"words": prose_words(text), "claims": len(cited_ids(text))}


def _section(body: str, section: Section) -> dict[str, Any]:
    return {"level": section.level, "heading": section.heading, "parent": section.parent,
            "subsections": len(subsections(body, section)),
            **counts(unit_text(body, section))}


class OutlineView:
    """The outline of one snapshot (see the module docstring)."""

    def __init__(self, wiki: Wiki, jobs: Mapping[str, Job], asks: UpdateAsks = UpdateAsks()
                 ) -> None:
        self.wiki = wiki
        self.jobs = jobs
        self.plan = wiki.corpus.plan
        self.asks = asks

    def body(self, page_id: str) -> str | None:
        page = self.wiki.page(page_id)
        return None if page is None else strip_definitions(page["body_md"])

    def page_ids(self) -> list[str]:
        """The plan's pages in tree order."""
        return [node["id"] for node, _ in iter_nodes(self.plan["tree"])
                if node["id"] in self.plan["pages"]]

    def _page(self, page_id: str) -> dict[str, Any]:
        page = self.plan["pages"][page_id]
        path = [find_node(self.plan, node_id)[0]["title_he"] for node_id in page["path"]]
        job = self.jobs.get(page_id)
        body = self.body(page_id)
        entry = {"id": page_id, "title": page["title_he"], "path": path,
                 "written": body is not None, "due": job is not None and not job.movable,
                 "words": 0, "claims": 0, "lead": None, "sections": []}
        if body is None:
            return entry
        return {**entry, **counts(body), "lead": counts(body[:lead_end(body)]),
                "sections": [_section(body, section) for section in outline(body)]}

    def pages(self) -> list[dict[str, Any]]:
        return [self._page(page_id) for page_id in self.page_ids()]

    def unit(self, page_id: str, heading: str | None, parent: str | None) -> dict[str, Any]:
        """The text of one unit (``heading`` ``None``: the page's lead) as markdown, with its
        counts, its ``paragraphs`` (``{id, text, words, claims}``) and ``after`` (its text after
        its own text); ``KeyError`` for a page with no text, ``SectionError`` for a unit it
        lacks."""
        body = self.body(page_id)
        if body is None:
            raise KeyError(page_id)
        if heading is None:
            text = body[:lead_end(body)]
            return {"page_id": page_id, "heading": None, "parent": None, "level": 0,
                    "text": text, **counts(text), "paragraphs": [], "after": ""}
        section = find_unit(body, UnitRef(heading, parent))
        paragraphs = [{"id": block.id, "text": block.text, **counts(block.text)}
                      for block in own_blocks(body, section)]
        after = body[own_end(body, section):section.end].strip("\n")
        return {**_section(body, section), "page_id": page_id,
                "text": unit_text(body, section), "paragraphs": paragraphs,
                "after": after and after + "\n"}
