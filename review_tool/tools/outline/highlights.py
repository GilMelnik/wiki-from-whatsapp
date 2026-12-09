"""What a previewed move changes on its two pages, marked for the Outline tool's reader, so the
browser draws each change where it is without comparing texts.

Worked out on the server from the move's own plan (``step_8_write_pages.section_move.
MovePlan``) with the same text functions the move uses; nothing here decides anything about
the move. Each page is a list of PARTS in reading order, ``{"kind", "text"}``:

- ``leaves`` (the source): the text the move takes off the page, as it stands now;
- ``arrives`` (the target): the text as it arrives, under its heading, where it goes;
- ``changed``: a block of the page (text between blank lines) that the move changes in place;
- ``same``: a block the move leaves as it is.

Inside a part's markdown, a change is wrapped in two private-use characters: ``OPEN`` and a
kind letter before it, ``CLOSE`` after it (a page that already holds either character gets no highlights: both
pages are checked to read exactly as the plan's text once the marks are taken out). The kinds:
``LOSES``, a sentence elsewhere on the source that loses a reference mark; ``BARE``, such a
sentence left with no mark at all (it needs a hand edit); ``GONE``, inside one of those, a mark
that goes; ``UNLINKED``, in the arriving text, a wiki link to the target that becomes plain
text (its visible text). The browser's reader (``web/src/tools/outline/markdown.js``) reads
the same characters.

A FIX the update call proposed (``step_8_write_pages.fixes``) is shown the same way, one
PASSAGE per edit (``fix_passage``): the place on the page as it stands, from the sentence
before the edit to the sentence after it, with what the edit takes out marked ``REMOVED`` and
what it puts in marked ``ADDED`` (the text the two share at either end is left plain, so a
sentence that changes shows only the words that change).
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from typing import Any

from step_8_write_pages.checks import CITATION, sentence_spans
from step_8_write_pages.names_in_text import link_text
from step_8_write_pages.paragraphs import blocks_in, find_run, taken
from step_8_write_pages.second_ask import find_once
from step_8_write_pages.section_move import MovePlan
from step_8_write_pages.sections import (
    SentenceChange,
    arrival_span,
    find_unit,
    inserted,
    mark_changes,
    unlinked,
)
from utils.wiki_links import WikiLink

OPEN, CLOSE = "", ""
LOSES, BARE, GONE, UNLINKED, REMOVED, ADDED = "L", "B", "G", "U", "R", "A"
SAME, CHANGED, LEAVES, ARRIVES = "same", "changed", "leaves", "arrives"
# What a line starts with before its own text: block quote marks, then a heading's or a list
# item's marker. A sentence that starts its line keeps them outside its change, so the line
# still reads as a heading, a list item or a quote.
_LINE_LEAD = re.compile(r"(?:[ \t]*>)*[ \t]*(?:#{1,6}[ \t]+|(?:[-*+]|\d{1,9}[.)])[ \t]+)?")

Edit = tuple[int, int, str]  # replace body[start:end] by the text


def wrapped(kind: str, text: str) -> str:
    """``text`` marked as a change of ``kind``."""
    return f"{OPEN}{kind}{text}{CLOSE}"


def plain(text: str) -> str:
    """``text`` without its change marks."""
    out, index = [], 0
    while index < len(text):
        if text[index] == OPEN:
            index += 2  # the mark and its kind letter
            continue
        if text[index] != CLOSE:
            out.append(text[index])
        index += 1
    return "".join(out)


def marked_sentence(text: str, change: SentenceChange, claims: Collection[str],
                    line_start: bool) -> str:
    """A sentence that loses marks: its gone marks marked ``GONE``, the whole ``LOSES`` or
    ``BARE``; ``line_start``: it starts its line, so the line's markers stay outside."""
    lead = _LINE_LEAD.match(text).end() if line_start else 0
    out, last = [], lead
    for match in CITATION.finditer(text, lead):
        if match.group(1) in claims:
            out += [text[last:match.start()], wrapped(GONE, match.group(0))]
            last = match.end()
    out.append(text[last:])
    return text[:lead] + wrapped(BARE if change.unreferenced else LOSES, "".join(out))


def _edited(body: str, start: int, end: int, edits: Collection[Edit]) -> tuple[str, bool]:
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
            text, changed = _edited(body, block.start, block.end, edits)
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
    _checked(_edited(body, 0, len(body), edits)[0], body, request.source)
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


def _lines_marked(kind: str, text: str) -> str:
    """``text`` marked as a change of ``kind`` line by line (a change never spans a line: the
    reader reads a block at a time), each line's heading, list or quote markers outside."""
    out = []
    for line in text.split("\n"):
        lead = _LINE_LEAD.match(line).end()
        out.append(line[:lead] + wrapped(kind, line[lead:]) if line[lead:].strip() else line)
    return "\n".join(out)


def _shared(first: str, second: str) -> int:
    """How long the start ``first`` and ``second`` share is, cut back to a word's start unless
    one of them is all shared."""
    size = 0
    while size < min(len(first), len(second)) and first[size] == second[size]:
        size += 1
    if size in (len(first), len(second)):
        return size
    while size and not first[size - 1].isspace():
        size -= 1
    return size


def _context(body: str, start: int, end: int) -> tuple[int, int]:
    """Where the passage of ``body[start:end]`` starts and ends: from the start of the sentence
    before the one the edit starts in, to the end of the sentence after the one it ends in."""
    spans = sentence_spans(body)
    before = [span for span in spans if span[0] <= start]
    if before and before[-1][1] > start:  # the sentence the edit starts in
        before = before[:-1]
    after = [span for span in spans if span[1] >= end]
    if after and after[0][0] < end:  # the sentence the edit ends in
        after = after[1:]
    return (before[-1][0] if before else 0), (after[0][1] if after else len(body))


def fix_passage(body: str, edit: Mapping[str, str]) -> dict[str, Any]:
    """One edit of a fix where it stands on ``body`` (see the module docstring): ``{old, new,
    found, text}``; ``found`` false (``text`` null) when ``old`` is not on the page exactly
    once; ``text`` null too when the page holds the characters of the change marks."""
    old, new = edit["old"], edit["new"]
    start = find_once(body, old)
    if start is None or OPEN in body or CLOSE in body:
        return {"old": old, "new": new, "found": start is not None, "text": None}
    end = start + len(old)
    head = _shared(old, new)
    tail = _shared(old[head:][::-1], new[head:][::-1])
    gone, put = old[head:len(old) - tail], new[head:len(new) - tail]
    begin, finish = _context(body, start, end)
    text = (body[begin:start + head] + (_lines_marked(REMOVED, gone) if gone else "")
            + (_lines_marked(ADDED, put) if put else "") + body[end - tail:finish])
    return {"old": old, "new": new, "found": True, "text": text.strip("\n")}
