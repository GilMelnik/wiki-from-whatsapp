"""A paragraph of a written page's section, and what a move takes off the source page.

Pure text work beside ``step_8_write_pages.sections``. A unit's OWN TEXT is the text under its
heading line before the next heading line of any level (its first ``###`` or ``####``), or
before its end. Its BLOCKS are the pieces of that text between BLANK lines: lines that are
empty or hold only white space (outside a fenced code block; inside one no line separates).
A block's text runs from the start of its first non-blank line (that line's indentation kept)
to the end of its last non-blank line (trailing spaces kept, the newline not), its lines as
written in between.

A block is named by its ID (``block_id``): ``p-`` and the first 16 hex digits of the sha1 of
its text with its reference marks taken out as a move takes them out (``sections.
without_marks``), so a block keeps its id when a move elsewhere takes one of its marks. Read the
ids from the Outline tool's ``GET /api/outline/unit`` or make them with ``block_id`` over
``own_blocks``; do not work them out by hand. A PARAGRAPH is one block, or a run of
neighbouring blocks of one unit's own text (a sentence that introduces a list, with the list),
named by its blocks' ids in order. It is found only when the unit's own text holds blocks with
those ids next to each other, in that order, exactly once; so a request can never take a
paragraph whose words differ from the ones it was made for. Its marks may differ; what a move
then does with them is in its plan, whose digest the owner previewed and the store checks.

A paragraph that moves gets a heading (``Paragraph.heading``): one line of plain text, trimmed,
with at least one letter or digit, without ``#``, a reference mark or a wiki link
(``checked_heading``). On the target it is a new
unit with that heading over the paragraph's blocks as written; where it goes and at which level
is the ``Place`` of a unit move. ``taken`` is what any move takes off the source, a unit or a
paragraph: the text as it arrives, its level, its heading and the source body without it.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from step_8_write_pages.checks import CITATION
from step_8_write_pages.sections import (
    TOP,
    Section,
    SectionError,
    heading_lines,
    joined,
    subsections,
    unit_text,
    without_marks,
    without_unit,
)
from utils.markdown import FENCE_OPEN

_ID_PREFIX = "p-"
_ID_DIGITS = 16


def block_id(text: str) -> str:
    """The id of a block whose text is ``text``: the sha1 of the text without its reference
    marks (see the module docstring)."""
    words = without_marks(text, CITATION.findall(text))
    return _ID_PREFIX + hashlib.sha1(words.encode("utf-8")).hexdigest()[:_ID_DIGITS]


def checked_heading(text: str) -> str:
    """``text`` trimmed, when it can be a heading (``SectionError`` saying why otherwise)."""
    heading = text.strip()
    if not any(char.isalnum() for char in heading):
        raise SectionError("the paragraph needs a heading with at least one letter or digit: "
                           "type one")
    for found, why in ((len(heading.splitlines()) > 1, "a line break"),
                       ("#" in heading, "a #"),
                       ("[^" in heading, "a reference mark"),
                       ("[[" in heading or "]]" in heading, "a wiki link")):
        if found:
            raise SectionError(f"the heading «{heading}» has {why} in it: a heading is one line "
                               "of plain text")
    return heading


@dataclass(frozen=True)
class Paragraph:
    """The blocks a move takes (their ids, in order; see the module docstring) and the
    heading they get on the target (trimmed and checked when made)."""

    blocks: tuple[str, ...]
    heading: str

    def __post_init__(self) -> None:
        if not self.blocks:
            raise SectionError("name at least one paragraph to move")
        object.__setattr__(self, "blocks", tuple(self.blocks))
        object.__setattr__(self, "heading", checked_heading(self.heading))


@dataclass(frozen=True)
class Block:
    """One block of a unit's own text: where it starts and ends in the body, and its text."""

    start: int
    end: int
    text: str

    @property
    def id(self) -> str:
        return block_id(self.text)


def own_end(body: str, unit: Section) -> int:
    """Where the unit's own text ends: at its next heading line of any level, or its end."""
    return next((start for _, start, _, _ in heading_lines(body)
                 if unit.text_start <= start < unit.end), unit.end)


def own_blocks(body: str, unit: Section) -> list[Block]:
    """The blocks of the unit's own text, in order."""
    return blocks_in(body, unit.text_start, own_end(body, unit))


def blocks_in(body: str, begin: int, finish: int) -> list[Block]:
    """The blocks of ``body[begin:finish]`` (cut at blank lines outside code fences, as a
    unit's own text is), in order; ``begin`` is at the start of a line."""
    found: list[Block] = []
    offset, start, end, fenced = begin, None, None, False
    for line in body[begin:finish].splitlines(keepends=True):
        if FENCE_OPEN.match(line):
            fenced = not fenced
        if line.strip() or fenced:
            start = offset if start is None else start
            end = offset + len(line.rstrip("\n"))
        elif start is not None:
            found.append(Block(start, end, body[start:end]))
            start = None
        offset += len(line)
    if start is not None:
        found.append(Block(start, end, body[start:end]))
    return found


def find_run(body: str, unit: Section, blocks: tuple[str, ...]) -> tuple[int, int]:
    """Where the paragraph named by ``blocks`` starts and ends in ``body`` (``SectionError``
    saying what to do when the unit's own text does not hold it exactly once)."""
    own = own_blocks(body, unit)
    ids, size = [block.id for block in own], len(blocks)
    where = f"the own text of {unit.ref.describe()} (before its first sub-heading)"
    if not set(blocks) <= set(ids):
        raise SectionError(f"{where} does not hold that paragraph as it reads now: the page "
                           "changed since, or the paragraph is not in that section; read the "
                           "section again")
    found = [index for index in range(len(ids) - size + 1) if tuple(ids[index:index + size]) == blocks]
    if not found:
        raise SectionError(f"the paragraphs named are not next to each other, in that order, in "
                           f"{where}: move them one at a time")
    if len(found) > 1:
        raise SectionError(f"{where} holds that text {len(found)} times: edit one first")
    first = found[0]
    if size == len(own) and own_end(body, unit) == unit.end:
        raise SectionError(f"the paragraph is all the text of {unit.ref.describe()}: the "
                           "section would be left with a heading and nothing under it; move "
                           "the whole section instead")
    return own[first].start, own[first + size - 1].end


@dataclass(frozen=True)
class Taken:
    """What a move takes off the source: the text as it arrives on the target (a unit's text
    as written; a paragraph's blocks under its new ``##`` heading), the level of its own
    heading, whether it has sub-sections, its heading, and the source body without it."""

    text: str
    level: int
    has_subsections: bool
    heading: str
    rest: str


def taken(body: str, unit: Section, paragraph: Paragraph | None) -> Taken:
    """What a move of ``unit`` (``paragraph`` ``None``) or of one paragraph of its own text
    takes off ``body``."""
    if paragraph is None:
        return Taken(unit_text(body, unit), unit.level, bool(subsections(body, unit)),
                     unit.heading, without_unit(body, unit))
    start, end = find_run(body, unit, paragraph.blocks)
    return Taken(f"{'#' * TOP} {paragraph.heading}\n\n{body[start:end]}\n", TOP, False,
                 paragraph.heading, joined(body[:start], "", body[end:]))
