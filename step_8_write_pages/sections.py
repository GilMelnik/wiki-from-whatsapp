"""A written page's sections as text: the outline, one unit taken out, a unit put in.

Pure text work, no corpus and no file (``step_8_write_pages.section_move`` does the move with
the claims and the checks). A page body is its lead (the text before the first heading), then
``##`` sections, each with its own text and its ``###`` sub-sections. A UNIT is a ``##``
section with its sub-sections, or a single ``###`` sub-section; it is named by its heading's
exact text and, for a ``###``, the ``##`` it is under (``UnitRef``). A heading inside a fenced
code block is text. ``####`` and lower headings are text of the unit they are in.

Where a unit goes on the target (``Place``): ``first`` (after the lead, before the first
heading) or ``last`` (the end of the page), or ``after`` a named unit, all three as a ``##``
when the named unit is a ``##``; ``after`` a named ``###``, ``start_of`` or ``end_of`` a named
``##`` (right after its own text, or after its last sub-section) as a ``###``. A unit's
headings move together: a ``###`` that becomes a ``##`` takes its ``####`` with it as ``###``.
A ``##`` with sub-sections cannot become a ``###`` (the outline has two levels).

Removing and inserting keep the unit's text exactly as written and join the pieces with one
empty line (``joined``). ``strip_marks`` takes claims out of the text left on a page: it
removes their marks only, every word stays, and reports each sentence that lost a mark, and
whether it is left with none. ``unlinked`` turns the wiki links of a text to one page into
plain text. One paragraph of a unit's own text, and what any move takes off the source page:
``step_8_write_pages.paragraphs``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection
from dataclasses import dataclass

from step_8_write_pages.checks import CITATION
from utils.wiki_links import WikiLink, replace_wiki_links

TOP, SUB = 2, 3
FIRST, LAST, AFTER, START_OF, END_OF = "first", "last", "after", "start_of", "end_of"
PLACES = (FIRST, LAST, AFTER, START_OF, END_OF)
_HEADING = re.compile(r"^(#{2,6})[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$")
FENCE = re.compile(r"^ {0,3}(?:```|~~~)")
_LIST_MARK = re.compile(r"[ \t]*(?:[-*+]|\d{1,9}[.)])[ \t]+")  # matched at a line's start
# A run of marks with the punctuation right after it: where a sentence's references end.
_MARK_GROUP = re.compile(rf"(?:{CITATION.pattern})+[.!?,;:)\]»\"']*")
_SPACED_MARK = re.compile(rf"([ \t]*){CITATION.pattern}")


class SectionError(ValueError):
    """A unit or place that the page does not have, or a move the outline cannot hold;
    ``args[0]`` says why in English."""


@dataclass(frozen=True)
class UnitRef:
    """A unit by its heading's exact text and, for a ``###``, its ``##``'s text."""

    heading: str
    parent: str | None = None

    def describe(self) -> str:
        return f"«{self.heading}»" + (f" (under «{self.parent}»)" if self.parent else "")


@dataclass(frozen=True)
class Place:
    """Where a unit goes on the target (see the module docstring); ``heading`` / ``parent``
    name the unit ``after``, ``start_of`` and ``end_of`` refer to."""

    at: str
    heading: str | None = None
    parent: str | None = None

    def __post_init__(self) -> None:
        if self.at not in PLACES:
            raise SectionError(f"unknown place {self.at!r}; use one of {', '.join(PLACES)}")
        if (self.at in (FIRST, LAST)) != (self.heading is None):
            raise SectionError(f"the place {self.at!r} "
                               + ("names no section" if self.at in (FIRST, LAST) else "needs a section"))

    @property
    def ref(self) -> UnitRef | None:
        return None if self.heading is None else UnitRef(self.heading, self.parent)


@dataclass(frozen=True)
class Section:
    """One ``##`` or ``###`` of a body: its level, heading, the ``##`` above a ``###``
    (``None`` for a ``##`` and for a ``###`` before any ``##``), where its heading line starts,
    where its own text starts (after the heading line) and where the unit ends (a ``##``: at
    the next ``##``; a ``###``: at the next ``##`` or ``###``)."""

    level: int
    heading: str
    parent: str | None
    start: int
    text_start: int
    end: int

    @property
    def ref(self) -> UnitRef:
        return UnitRef(self.heading, self.parent)


def heading_lines(body: str) -> list[tuple[int, int, str, int]]:
    """``(level, start, heading, line end)`` of every heading line outside code fences."""
    found, offset, fenced = [], 0, False
    for line in body.splitlines(keepends=True):
        if FENCE.match(line):
            fenced = not fenced
        elif not fenced and (match := _HEADING.match(line.rstrip("\n"))):
            found.append((len(match.group(1)), offset, match.group(2), offset + len(line)))
        offset += len(line)
    return found


def outline(body: str) -> list[Section]:
    """Every ``##`` and ``###`` of ``body`` in order."""
    lines = heading_lines(body)
    sections, parent = [], None
    for index, (level, start, heading, line_end) in enumerate(lines):
        if level > SUB:
            continue
        end = next((other for lvl, other, _, _ in lines[index + 1:] if lvl <= level), len(body))
        if level == TOP:
            parent = heading
        sections.append(Section(level, heading, parent if level == SUB else None, start,
                                line_end, end))
    return sections


def lead_end(body: str) -> int:
    """Where the first ``##`` / ``###`` starts (the end of the body when there is none)."""
    sections = outline(body)
    return sections[0].start if sections else len(body)


def find_unit(body: str, ref: UnitRef) -> Section:
    """The one unit ``ref`` names (``SectionError`` when there is none, or more than one)."""
    found = [section for section in outline(body) if section.ref == ref]
    if not found:
        raise SectionError(f"the page has no section {ref.describe()}")
    if len(found) > 1:
        raise SectionError(f"the page has {len(found)} sections {ref.describe()}; rename one first")
    return found[0]


def subsections(body: str, unit: Section) -> list[Section]:
    """The ``###`` of a ``##`` unit (none for a ``###``)."""
    if unit.level != TOP:
        return []
    return [section for section in outline(body)
            if section.level == SUB and unit.start < section.start < unit.end]


def unit_text(body: str, unit: Section) -> str:
    """The unit's text as written, from its heading line to its end, ending with one newline."""
    return body[unit.start:unit.end].strip("\n") + "\n"


def joined(before: str, middle: str, after: str) -> str:
    """The non-empty pieces joined by one empty line, the body ending with one newline."""
    pieces = [piece.strip("\n") for piece in (before, middle, after)]
    return "\n\n".join(piece for piece in pieces if piece.strip()) + "\n"


def without_unit(body: str, unit: Section) -> str:
    """``body`` with the unit taken out."""
    return joined(body[:unit.start], "", body[unit.end:])


def shifted(text: str, levels: int) -> str:
    """``text`` with every heading line (outside code) moved ``levels`` levels down
    (positive) or up (negative)."""
    if not levels:
        return text
    starts = {start for _, start, _, _ in heading_lines(text)}
    out, offset = [], 0
    for line in text.splitlines(keepends=True):
        hashes = len(line) - len(line.lstrip("#"))
        out.append("#" * (hashes + levels) + line[hashes:] if offset in starts else line)
        offset += len(line)
    return "".join(out)


def _position(body: str, place: Place) -> tuple[int, int]:
    """Where on ``body`` a unit goes and at which level."""
    if place.at == FIRST:
        return lead_end(body), TOP
    if place.at == LAST:
        return len(body), TOP
    anchor = find_unit(body, place.ref)
    if place.at == AFTER:
        return anchor.end, anchor.level
    if anchor.level != TOP:
        raise SectionError(f"{place.ref.describe()} is a sub-section: a section goes at the "
                           "start or the end of a ## section only")
    if place.at == END_OF:
        return anchor.end, SUB
    children = subsections(body, anchor)
    return (children[0].start if children else anchor.end), SUB


def inserted(body: str, text: str, level: int, has_subsections: bool, place: Place
             ) -> tuple[str, str]:
    """``body`` with the unit ``text`` (whose own heading has ``level``) put at ``place``,
    and the unit's text as it now reads (its headings shifted to the level of the place)."""
    position, wanted = _position(body, place)
    if wanted == SUB and level == TOP and has_subsections:
        raise SectionError("a section with sub-sections cannot become a sub-section; put it "
                           "first, last or after a ## section")
    moved = shifted(text, wanted - level)
    return joined(body[:position], moved, body[position:]), moved


def arrival_span(body: str, moved: str, place: Place) -> tuple[int, int]:
    """Where the unit's text as it now reads (``moved``, the second value of ``inserted``)
    starts and ends in the body ``inserted`` made of ``body``."""
    position, _ = _position(body, place)
    end = len(joined(body[:position], moved, "")) - 1  # joined ends with one newline
    return end - len(moved.strip("\n")), end


def unlinked(text: str, page_id: str, visible: Callable[[WikiLink], str | None]
             ) -> tuple[str, int]:
    """``text`` with every wiki link to the page ``page_id`` turned into plain text (what
    ``visible`` says a reader sees of it, else its own text or target), and how many."""
    count = 0

    def resolve(link: WikiLink) -> str:
        nonlocal count
        if link.kind == "page" and link.target == page_id:
            count += 1
            return visible(link) or link.text or link.target
        return text[link.start:link.end]

    return replace_wiki_links(text, resolve), count


@dataclass(frozen=True)
class SentenceChange:
    """A sentence outside the unit that cited moved claims (the text a group of marks closes,
    from the end of the marks before it on its line), before and after their marks were
    taken out; ``unreferenced``: it is left with no mark at all."""

    before: str
    after: str
    unreferenced: bool


def without_marks(text: str, gone: Collection[str]) -> str:
    """``text`` without the marks of ``gone`` (and the spaces right before such a mark, unless
    a word follows it); every word stays."""

    def drop(match: re.Match[str]) -> str:
        if match.group(2) not in gone:
            return match.group(0)
        following = match.string[match.end():match.end() + 1]
        return match.group(1) if following.isalnum() else ""

    return _SPACED_MARK.sub(drop, text)


def mark_changes(body: str, claims: Collection[str]) -> list[tuple[int, int, SentenceChange]]:
    """Each sentence of ``body`` that cites one of ``claims`` (see ``SentenceChange``): where
    its text (``SentenceChange.before``) starts and ends in ``body``, and how it changes."""
    gone = set(claims)
    changes: list[tuple[int, int, SentenceChange]] = []
    offset = 0
    for line in body.split("\n"):
        start = 0
        for group in _MARK_GROUP.finditer(line):
            marker = _LIST_MARK.match(line) if start == 0 else None  # a list item's bullet
            begin = marker.end() if marker else start
            piece, start = line[begin:group.end()], group.end()
            if not gone.intersection(CITATION.findall(piece)):
                continue
            before = piece.strip()
            after = without_marks(before, gone)
            where = offset + begin + len(piece) - len(piece.lstrip())
            changes.append((where, where + len(before),
                            SentenceChange(before, after, not CITATION.search(after))))
        offset += len(line) + 1
    return changes


def strip_marks(body: str, claims: Collection[str]) -> tuple[str, list[SentenceChange]]:
    """``body`` without the marks of ``claims``, every word kept, and each sentence that lost
    a mark (see ``SentenceChange``)."""
    return (without_marks(body, set(claims)),
            [change for _, _, change in mark_changes(body, claims)])
