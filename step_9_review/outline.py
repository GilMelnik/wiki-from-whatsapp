"""What the placement check sends: the plan, every page's headings, and an outline of some pages.

The written pages are the plan's pages that have text in the effective pages file, in the plan
tree's order; each gets a number, ``P01``, ``P02`` … in that order. A page's UNITS are its
``##`` sections and ``###`` sub-sections (``step_8_write_pages.sections.outline``; the lead is
not a unit), each with a reference: ``S03.2`` for the second ``##`` of page 3, ``S03.2.1`` for
the first ``###`` under it. A unit's paragraphs are the blocks of its OWN text
(``step_8_write_pages.paragraphs.own_blocks``: the text under its heading before its first
sub-heading), numbered ``p1``, ``p2`` … in order, so a paragraph a finding names is a block id
the Outline tool can move. Text under a ``####`` heading counts in its unit's words but is not
listed as paragraphs (the written pages have no such headings).

Every request holds, in this order (``PlacementInput.user``):

- ``<plan>``: the plan tree, a category as ``category: <title>`` and each written page as
  ``P03 | <id> | <title>`` with its description and scope on the next two lines (white space
  folded), indented by depth;
- ``<headings>``: every written page's units, ``<ref> ## <heading>`` (``###`` for a
  sub-section), one ``<page number id>`` element per page;
- ``<outline>``: the request's own pages, each unit with its reference, heading, words (its own
  text; a section with sub-sections also with them) and the first sentence of each paragraph
  (``first_sentence``: a block made only of list items gives its first item and how many more;
  at most ``placement.sentence_words`` words; marks and links taken out);
- the line ``Return the findings.``.

The pages a run sends are cut, in the plan's order, into requests of
``placement.pages_per_request`` pages (``requests``).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from step_6_plan.model import iter_nodes
from step_8_write_pages.checks import plain, sentence_spans, strip_definitions
from step_8_write_pages.paragraphs import own_blocks, own_end
from step_8_write_pages.sections import TOP, outline, subsections
from utils.config import section

PLACEMENT_CONFIG = section("placement")
_MD_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
# Looser than utils.markdown.LIST_MARKER (no "+", any number of digits) and kept so: it
# shapes the placement check's requests, which must not change.
_ITEM = re.compile(r"^\s*(?:[-*]|\d+[.)])\s+")


@dataclass(frozen=True)
class Unit:
    """One section or sub-section of a written page, as the check shows it."""

    ref: str
    page_id: str
    level: int
    heading: str
    parent: str | None            # the ``##`` above a ``###`` (``None`` for a ``##``)
    words: int                    # its own words (a ``##`` without its sub-sections)
    blocks: tuple[str, ...]       # the ids of its own text's blocks: p1 is ``blocks[0]``
    firsts: tuple[str, ...]       # the first sentence of each of those blocks
    only_own: bool                # no heading of any level under it: its blocks are all its text


def flat(text: str) -> str:
    """``text`` without reference marks, wiki links or markdown links, white space folded."""
    return " ".join(_MD_LINK.sub(r"\1", plain(text)).split())


def first_sentence(block: str) -> str:
    """The first sentence of one paragraph (see the module docstring)."""
    lines = [line for line in block.split("\n") if line.strip()]
    items = [line for line in lines if _ITEM.match(line)]
    if items and len(items) == len(lines):
        first = flat(_ITEM.sub("", items[0]))
        more = f" (+{len(items) - 1} more list items)" if len(items) > 1 else ""
    else:
        text = flat(" ".join(lines))  # links out first: a dot in a link's address ends nothing
        spans = sentence_spans(text)
        first = text[spans[0][0]:spans[0][1]] if spans else text
        more = ""
    words = first.split()
    if len(words) > PLACEMENT_CONFIG["sentence_words"]:
        first = " ".join(words[:PLACEMENT_CONFIG["sentence_words"]]) + " …"
    return first + more


def units_of(page_id: str, number: int, body: str) -> list[Unit]:
    """The units of ``body`` in order, with their references (see the module docstring)."""
    units: list[Unit] = []
    top = sub = 0
    for unit in outline(body):
        if unit.level == TOP:
            top, sub = top + 1, 0
            ref = f"S{number:02d}.{top}"
            below = subsections(body, unit)
            own = body[unit.text_start:below[0].start if below else unit.end]
        else:
            sub += 1
            ref = f"S{number:02d}.{top}.{sub}"
            own = body[unit.text_start:unit.end]
        blocks = own_blocks(body, unit)
        units.append(Unit(ref, page_id, unit.level, unit.heading, unit.parent,
                          len(flat(own).split()), tuple(block.id for block in blocks),
                          tuple(first_sentence(block.text) for block in blocks),
                          own_end(body, unit) == unit.end))
    return units


class PlacementInput:
    """The written wiki as the check reads it (see the module docstring)."""

    def __init__(self, plan: Mapping[str, Any], pages: Mapping[str, Any]) -> None:
        self.plan = plan
        self.bodies: dict[str, str] = {}
        self.numbers: dict[str, int] = {}
        self.by_page: dict[str, list[Unit]] = {}
        self.units: dict[str, Unit] = {}
        lines: list[str] = []
        for node, ancestors in iter_nodes(plan["tree"]):
            indent = "  " * len(ancestors)
            page = plan["pages"].get(node["id"])
            if page is None:
                lines.append(f"{indent}category: {node['title_he']}")
                continue
            if node["id"] not in pages:
                continue
            page_id, number = node["id"], len(self.numbers) + 1
            self.numbers[page_id] = number
            self.bodies[page_id] = strip_definitions(pages[page_id]["body_md"])
            lines.append(f"{indent}P{number:02d} | {page_id} | {page['title_he']}\n"
                         f"{indent}  description: {' '.join(page['description'].split())}\n"
                         f"{indent}  scope: {' '.join(page['scope'].split())}")
            self.by_page[page_id] = units_of(page_id, number, self.bodies[page_id])
            self.units.update({unit.ref: unit for unit in self.by_page[page_id]})
        self.plan_text = "\n".join(lines)
        self.headings = "\n".join(
            f'<page number="P{self.numbers[page_id]:02d}" id="{page_id}">\n'
            + "".join(f"{unit.ref} {'#' * unit.level} {unit.heading}\n" for unit in units)
            + "</page>"
            for page_id, units in self.by_page.items())

    @property
    def page_ids(self) -> list[str]:
        """The written pages, in the plan's order."""
        return list(self.by_page)

    def requests(self, page_ids: Sequence[str]) -> list[tuple[str, ...]]:
        """``page_ids`` in the plan's order, cut into requests (see the module docstring)."""
        chosen = [page_id for page_id in self.by_page if page_id in set(page_ids)]
        size = PLACEMENT_CONFIG["pages_per_request"]
        return [tuple(chosen[start:start + size]) for start in range(0, len(chosen), size)]

    def page_outline(self, page_id: str) -> str:
        """One page of ``<outline>``: its units with their words and numbered paragraphs."""
        units = self.by_page[page_id]
        title = self.plan["pages"][page_id]["title_he"]
        lines = [f'<page number="P{self.numbers[page_id]:02d}" id="{page_id}" title="{title}" '
                 f'words="{sum(unit.words for unit in units)}">']
        for index, unit in enumerate(units):
            words = f"{unit.words} words"
            if unit.level == TOP:
                below = 0
                for later in units[index + 1:]:
                    if later.level == TOP:
                        break
                    below += later.words
                if below:
                    words += f"; {unit.words + below} with its sub-sections"
            lines.append(f"{unit.ref} {'#' * unit.level} {unit.heading} ({words})")
            lines.extend(f"  p{number} - {first}" for number, first in enumerate(unit.firsts, 1))
        lines.append("</page>")
        return "\n".join(lines)

    def user(self, page_ids: Sequence[str]) -> str:
        """The user message of the request for ``page_ids``."""
        pages = "\n\n".join(self.page_outline(page_id) for page_id in page_ids)
        return (f"<plan>\n{self.plan_text}\n</plan>\n\n<headings>\n{self.headings}\n</headings>\n\n"
                f"<outline>\n{pages}\n</outline>\n\nReturn the findings.")
