"""What a previewed move changes on its two pages, marked for the Outline tool's reader, so the
browser draws each change where it is without comparing texts; and the change marks every
drawing of the Outline shares (a fix: ``fix_highlights``; a reviewer's version of a fix:
``version_highlights``).

Worked out on the server from the move's own plan (``step_9_review.section_move.
MovePlan``) with the same text functions the move uses; nothing here decides anything about
the move. Each page is a list of PARTS in reading order, ``{"kind", "text"}``:

- ``leaves`` (the source): the text the move takes off the page, as it stands now;
- ``arrives`` (the target): the text as it arrives, under its heading, where it goes;
- ``changed``: a block of the page (text between blank lines) that the move changes in place;
- ``same``: a block the move leaves as it is.

Inside a part's markdown, a change is wrapped in two private-use characters: ``OPEN`` and a
kind letter before it, ``CLOSE`` after it (a page that already holds either character gets no highlights: both
pages are checked to read exactly as the plan's text once the marks are taken out). The kinds
of a move: ``LOSES``, a sentence elsewhere on the source that loses a reference mark; ``BARE``,
such a sentence left with no mark at all (it needs a hand edit); ``GONE``, inside one of those,
a mark that goes; ``UNLINKED``, in the arriving text, a wiki link to the target that becomes
plain text (its visible text). Of a fix: ``REMOVED`` and ``ADDED``; of a version, four more
(``version_highlights``). A change never spans a line, and a line's heading, list or quote
markers stay outside it (``line_marked``), so every line still reads as what it is. ``plain``
reads a text back without its marks, or without the changes of some kinds too. The browser's
reader (``web/src/shell/markdown.js``) reads the same characters.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from typing import Any

from page_engine.model.checks import CITATION
from page_engine.model.names_in_text import link_text
from page_engine.model.paragraphs import blocks_in, find_run, taken
from page_engine.model.sections import (
    SentenceChange,
    arrival_span,
    find_unit,
    inserted,
    mark_changes,
    unlinked,
)
from step_9_review.section_move import MovePlan
from utils.markdown import HEADING_MARKER, LIST_MARKER
from utils.wiki_links import WikiLink

OPEN, CLOSE = "", ""
LOSES, BARE, GONE, UNLINKED, REMOVED, ADDED = "L", "B", "G", "U", "R", "A"
SAME, CHANGED, LEAVES, ARRIVES, CONTEXT = "same", "changed", "leaves", "arrives", "context"
# What a line starts with before its own text: block quote marks, then a heading's or a list
# item's marker. A sentence that starts its line keeps them outside its change, so the line
# still reads as a heading, a list item or a quote.
LINE_LEAD = re.compile(rf"(?:[ \t]*>)*[ \t]*(?:{HEADING_MARKER}|{LIST_MARKER})?")

Edit = tuple[int, int, str]  # replace body[start:end] by the text


def wrapped(kind: str, text: str) -> str:
    """``text`` marked as a change of ``kind``."""
    return f"{OPEN}{kind}{text}{CLOSE}"


def _unmarked(text: str, drop: str) -> str:
    """``text`` without its change marks and the text of the changes of the kinds ``drop``."""
    out, inside, index = [], [], 0
    while index < len(text):
        if text[index] == OPEN:
            inside.append(text[index + 1:index + 2])
            index += 2  # the mark and its kind letter
            continue
        if text[index] == CLOSE:
            if inside:
                inside.pop()
        elif not any(kind and kind in drop for kind in inside):
            out.append(text[index])
        index += 1
    return "".join(out)


def plain(text: str, drop: str = "") -> str:
    """``text`` without its change marks; with ``drop`` (kind letters), also without the
    changes of those kinds, a line that holds one and has nothing else but its markers gone
    whole (a fix's text: ``drop`` ``ADDED`` gives it as it stands, ``REMOVED`` as the fix
    leaves it, blank lines aside)."""
    if drop:
        text = "\n".join(line for line in text.split("\n")
                         if not any(f"{OPEN}{kind}" in line for kind in drop)
                         or _unmarked(line[LINE_LEAD.match(line).end():], drop).strip())
    return _unmarked(text, drop)


def marked_sentence(text: str, change: SentenceChange, claims: Collection[str],
                    line_start: bool) -> str:
    """A sentence that loses marks: its gone marks marked ``GONE``, the whole ``LOSES`` or
    ``BARE``; ``line_start``: it starts its line, so the line's markers stay outside."""
    lead = LINE_LEAD.match(text).end() if line_start else 0
    out, last = [], lead
    for match in CITATION.finditer(text, lead):
        if match.group(1) in claims:
            out += [text[last:match.start()], wrapped(GONE, match.group(0))]
            last = match.end()
    out.append(text[last:])
    return text[:lead] + wrapped(BARE if change.unreferenced else LOSES, "".join(out))


def edited(body: str, start: int, end: int, edits: Collection[Edit]) -> tuple[str, bool]:
    """``body[start:end]`` with the edits that lie inside it made, and whether there was one."""
    inside = sorted(edit for edit in edits if start <= edit[0] and edit[1] <= end)
    out, last = [], start
    for edit_start, edit_end, text in inside:
        out += [body[last:edit_start], text]
        last = edit_end
    out.append(body[last:end])
    return "".join(out), bool(inside)


def _parts(body: str, span: tuple[int, int], kind: str, edits: Collection[Edit] = ()
           ) -> list[dict[str, str]]:
    """``body`` as parts: ``span`` as one part of ``kind``, the rest block by block, a block
    with an edit in it ``changed``."""
    start, end = span

    def blocks(begin: int, finish: int) -> list[dict[str, str]]:
        found = []
        for block in blocks_in(body, begin, finish):
            text, changed = edited(body, block.start, block.end, edits)
            found.append({"kind": CHANGED if changed else SAME, "text": text})
        return found

    return [*blocks(0, start), {"kind": kind, "text": body[start:end].strip("\n")},
            *blocks(end, len(body))]


def _checked(marked: str, text: str, page_id: str) -> None:
    """``ValueError`` unless ``marked`` without its change marks is exactly ``text`` (it is
    not when the page itself holds the characters of the marks)."""
    if plain(marked) != text:
        raise ValueError(f"The marked text of {page_id} is not the text of the move's plan: "
                         "the page holds the characters of the change marks, or the highlights "
                         "are out of step with the move.")


def source_parts(plan: MovePlan) -> list[dict[str, str]]:
    """The source page before the move, with what leaves it and the sentences that lose a
    reference mark."""
    request = plan.request
    body = plan.pages[request.source].before
    unit = find_unit(body, request.unit)
    span = ((unit.start, unit.end) if request.paragraph is None
            else find_run(body, unit, request.paragraph.blocks))
    claims = set(plan.claims)
    edits = [(start, end, marked_sentence(body[start:end], change, claims,
                                          not body[body.rfind("\n", 0, start) + 1:start].strip()))
             for start, end, change in mark_changes(body, claims)
             if end <= span[0] or start >= span[1]]
    _checked(edited(body, 0, len(body), edits)[0], body, request.source)
    return _parts(body, span, LEAVES, edits)


def target_parts(plan: MovePlan, wiki_plan: Mapping[str, Any]) -> list[dict[str, str]]:
    """The target page after the move, with the text that arrives (its links to the target
    that became plain text marked)."""
    request = plan.request
    source = plan.pages[request.source].before
    part = taken(source, find_unit(source, request.unit), request.paragraph)

    def visible(link: WikiLink) -> str:
        return wrapped(UNLINKED, link_text(link, wiki_plan) or link.text or link.target)

    text, _ = unlinked(part.text, request.target, visible)
    before = plan.pages[request.target].before
    body, moved = inserted(before, text, part.level, part.has_subsections, request.place)
    _checked(body, plan.pages[request.target].after, request.target)
    return _parts(body, arrival_span(before, moved, request.place), ARRIVES)


def highlights(plan: MovePlan, wiki_plan: Mapping[str, Any]) -> dict[str, list[dict[str, str]]]:
    """The parts of each page the move changes the text of (a cut: the source only), by id."""
    request = plan.request
    pages = {request.source: source_parts(plan)}
    if not request.cut:
        pages[request.target] = target_parts(plan, wiki_plan)
    return pages


def line_marked(kind: str, line: str, line_start: bool) -> str:
    """One line (or the piece of a line that changes) wholly marked as a change of ``kind``
    (a change never spans a line: the reader reads a block at a time); ``line_start``: it
    starts its line, so the line's heading, list or quote markers stay outside. A blank line
    stays as it is."""
    lead = LINE_LEAD.match(line).end() if line_start else 0
    return line[:lead] + wrapped(kind, line[lead:]) if line[lead:].strip() else line
