"""What a previewed move changes on its two pages, marked for the Outline tool's reader, so the
browser draws each change where it is without comparing texts.

Worked out on the server from the move's own plan (``step_9_review.section_move.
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

A FIX the update call proposed (``page_engine.fixes.fix``) is shown the same way
(``fix_passages``), on the page as it stands. Each edit's ``old`` becomes its ``new`` with what
it takes out marked ``REMOVED`` and what it puts in marked ``ADDED`` (the text the two share at
either end is left plain, so a sentence that changes shows only the words that change); where
a line break changes, the edit is taken as whole lines of the page and its lines are lined up
(``_marked_edit``), so a paragraph that goes or comes is marked whole and ``plain`` of a
passage reads, block by block, as the page before and after the fix. The page so marked is cut into blocks (``paragraphs.blocks_in``: text between blank lines, a list
one block); a block with a mark in it is CHANGED (a paragraph the fix adds is a block of its
own). Each changed block takes its CONTEXT: before it, the unchanged headings up to the nearest
block that is not a heading, and that block; after it, the same; at the page's start or end,
only the headings. Changed blocks whose blocks so taken overlap or touch make ONE passage, so
no block is shown twice. A passage is ``{where, parts}``: ``parts`` its blocks in page order,
each run of blocks of one kind one part ``{kind: "changed" | "context", text}`` (the marked
page's text from the run's first block to its last); ``where`` the headings its first changed
block stands under on the page as it is, as plain text (``[]``: the opening, before the first
heading; a heading the fix rewords or deletes stands under itself; a heading it adds under
those above its level, or, a new top section, the section it follows). Which edits are on the
page and which touch the text of an earlier one is the very answer the fix is applied by
(``page_engine.model.edits``: ``locate``, ``touching``, as ``fix.edited_body``), so the
drawing and the applying never disagree: edits the fix applies whose whole lines overlap (one
changes a line break on a line another edit changes) are drawn together, as one edit of those
lines. A LANGUAGE EDIT (``page_engine.fixes.language``) is drawn by the same code as a fix of
one edit, with the start of what follows only (``around=False``): under its headings, the
changed block, then the context a fix takes after it with its last block, when that is no
heading, cut after its first sentence (``CUT`` says more follows). A language edit changes a
few words: the block before it adds nothing, and the start of the next one shows how the
paragraph is followed. An edit whose ``old`` is not on the page exactly once, that touches the text of an
earlier edit, or that changes nothing, or every edit of a page that holds the characters of
the marks, is not drawn (``undrawn``: ``{old, new, found}``).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping, Sequence
from difflib import SequenceMatcher
from typing import Any

from page_engine.model.checks import CITATION, plain as checks_plain, sentence_spans
from page_engine.model.edits import Located, locate, spliced, touching
from page_engine.model.names_in_text import link_text
from page_engine.model.paragraphs import Block, blocks_in, find_run, taken
from page_engine.model.sections import (
    SentenceChange,
    arrival_span,
    find_unit,
    heading_lines,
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
CUT = " …"  # ends a context block that is shown up to the end of its first sentence
# What a line starts with before its own text: block quote marks, then a heading's or a list
# item's marker. A sentence that starts its line keeps them outside its change, so the line
# still reads as a heading, a list item or a quote.
_LINE_LEAD = re.compile(rf"(?:[ \t]*>)*[ \t]*(?:{HEADING_MARKER}|{LIST_MARKER})?")

Edit = tuple[int, int, str]  # replace body[start:end] by the text
Visible = Callable[[WikiLink], str | None]  # what a reader sees of a wiki link


def wrapped(kind: str, text: str) -> str:
    """``text`` marked as a change of ``kind``."""
    return f"{OPEN}{kind}{text}{CLOSE}"


def _unmarked(text: str, drop: str) -> str:
    """``text`` without its change marks and the text of the changes of the kind ``drop``."""
    out, inside, index = [], [], 0
    while index < len(text):
        if text[index] == OPEN:
            inside.append(text[index + 1:index + 2])
            index += 2  # the mark and its kind letter
            continue
        if text[index] == CLOSE:
            if inside:
                inside.pop()
        elif not drop or drop not in inside:
            out.append(text[index])
        index += 1
    return "".join(out)


def plain(text: str, drop: str = "") -> str:
    """``text`` without its change marks; with ``drop``, also without the changes of that kind,
    a line that is all such a change gone whole (a fix's text: ``drop`` ``ADDED`` gives it
    as it stands, ``REMOVED`` as the fix leaves it, blank lines aside)."""
    if drop:
        text = "\n".join(line for line in text.split("\n")
                         if f"{OPEN}{drop}" not in line
                         or _unmarked(line[_LINE_LEAD.match(line).end():], drop).strip())
    return _unmarked(text, drop)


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


def _line_marked(kind: str, line: str, line_start: bool) -> str:
    """One line (or the piece of a line that changes) wholly marked as a change of ``kind``
    (a change never spans a line: the reader reads a block at a time); ``line_start``: it
    starts its line, so the line's heading, list or quote markers stay outside. A blank line
    stays as it is."""
    lead = _LINE_LEAD.match(line).end() if line_start else 0
    return line[:lead] + wrapped(kind, line[lead:]) if line[lead:].strip() else line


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


def _ends(old: str, new: str) -> tuple[int, int]:
    """How long the start and the end ``old`` and ``new`` share are (``_shared``)."""
    head = _shared(old, new)
    return head, _shared(old[head:][::-1], new[head:][::-1])


def _inline(old: str, new: str, line_start: bool) -> str:
    """``old`` turned into ``new`` where no line break changes: the words that go marked
    ``REMOVED``, the words that come ``ADDED``; ``line_start``: ``old`` starts its line."""
    head, tail = _ends(old, new)
    gone, put = old[head:len(old) - tail], new[head:len(new) - tail]
    starts = line_start if head == 0 else old[head - 1] == "\n"
    return (old[:head] + (_line_marked(REMOVED, gone, starts) if gone else "")
            + (_line_marked(ADDED, put, starts) if put else "") + old[len(old) - tail:])


def _breaks_a_line(old: str, new: str) -> bool:
    """Whether what changes from ``old`` to ``new`` holds a line break."""
    head, tail = _ends(old, new)
    return "\n" in old[head:len(old) - tail] + new[head:len(new) - tail]


def _marked_edit(old: str, new: str, line_start: bool) -> str:
    """``old`` turned into ``new`` (no mark: the edit changes nothing); ``line_start``: ``old``
    starts its line. Where a line break changes (``old`` is then whole lines), the lines that
    change are lined up (``difflib``): a line that stays is plain, lines replaced one for one
    show the words that change, other lines go or come whole."""
    if not _breaks_a_line(old, new):
        return _inline(old, new, line_start)
    head, tail = _ends(old, new)
    first = old.rfind("\n", 0, head) + 1
    last = old.find("\n", len(old) - tail)
    last = len(old) if last < 0 else last
    olds = old[first:last].split("\n")
    news = new[first:len(new) - (len(old) - last)].split("\n")
    out: list[str] = []
    for tag, old_from, old_to, new_from, new_to in SequenceMatcher(
            None, olds, news, autojunk=False).get_opcodes():
        starts = line_start or first > 0 or bool(out)
        if tag == "equal":
            out += olds[old_from:old_to]
        elif old_to - old_from == new_to - new_from:
            out += [_inline(line, put, starts or index > 0) for index, (line, put)
                    in enumerate(zip(olds[old_from:old_to], news[new_from:new_to]))]
        else:
            lines = [(REMOVED, line) for line in olds[old_from:old_to]]
            out += [_line_marked(kind, line, starts or index > 0) for index, (kind, line)
                    in enumerate([*lines, *((ADDED, line) for line in news[new_from:new_to])])]
    return old[:first] + "\n".join(out) + old[last:]


def _is_heading(text: str) -> bool:
    """Whether every line of a block is a heading line."""
    return len(heading_lines(text)) == len(text.split("\n"))


def _reach(blocks: Sequence[Block], changed: Sequence[bool], index: int, step: int) -> int:
    """The last block the context of the changed block ``index`` takes in the direction
    ``step`` (see the module docstring)."""
    at = index + step
    while 0 <= at < len(blocks) and not changed[at] and _is_heading(blocks[at].text):
        at += step
    return at if 0 <= at < len(blocks) else at - step


def _where(blocks: Sequence[Block], first: int, visible: Visible) -> list[str]:
    """The headings the changed block ``first`` stands under (see the module docstring)."""
    stack: list[tuple[int, str]] = []
    for block in blocks[:first + 1]:
        for level, _, heading, _ in heading_lines(plain(block.text, ADDED)):
            stack = [*(entry for entry in stack if entry[0] < level), (level, heading)]
    text = blocks[first].text
    added = heading_lines(plain(text, REMOVED))
    if added and not heading_lines(plain(text, ADDED)):
        stack = [entry for entry in stack if entry[0] < added[0][0]] or stack[:1]
    return [checks_plain(heading, visible) for _, heading in stack]


def _passage(body: str, blocks: Sequence[Block], changed: Sequence[bool], first: int,
             last: int, visible: Visible) -> dict[str, Any]:
    """The blocks ``first`` to ``last`` of the marked ``body`` as one passage."""
    runs: list[list[Any]] = []  # [kind, start, end]
    for index in range(first, last + 1):
        kind = CHANGED if changed[index] else CONTEXT
        if runs and runs[-1][0] == kind:
            runs[-1][2] = blocks[index].end
        else:
            runs.append([kind, blocks[index].start, blocks[index].end])
    return {"where": _where(blocks, changed.index(True, first), visible),
            "parts": [{"kind": kind, "text": body[start:end]} for kind, start, end in runs]}


def _cut_passage(body: str, blocks: Sequence[Block], changed: Sequence[bool], first: int,
                 last: int, visible: Visible) -> dict[str, Any]:
    """The passage of the blocks ``first`` to ``last`` with its last block, when it is context
    and no heading, cut after its first sentence (``CUT`` put after it)."""
    block = blocks[last]
    spans = [] if changed[last] or _is_heading(block.text) else sentence_spans(block.text)
    if len(spans) < 2:
        return _passage(body, blocks, changed, first, last, visible)
    end = block.start + spans[0][1]
    shown = [*blocks[:last], Block(block.start, end, body[block.start:end])]
    passage = _passage(body, shown, changed, first, last, visible)
    passage["parts"][-1]["text"] += CUT
    return passage


def _drawn_span(body: str, place: Located) -> tuple[int, int]:
    """Where an edit located in ``body`` is drawn: its own text, or, where it changes a line
    break, the whole lines of the page it stands on (so its lines line up)."""
    if not _breaks_a_line(body[place.start:place.end], place.new):
        return place.start, place.end
    first = body.rfind("\n", 0, place.start) + 1
    last = body.find("\n", place.end)
    return first, len(body) if last < 0 else last


def _marked_span(body: str, first: int, last: int, found: Sequence[Located]) -> str:
    """The change from ``body[first:last]`` to that text with the edits ``found`` (located in
    ``body``, all inside it) made, marked (``_marked_edit``)."""
    old = body[first:last]
    new = spliced(old, [Located(place.start - first, place.end - first, place.new)
                        for place in found])
    return _marked_edit(old, new, not first or body[first - 1] == "\n")


def _drawn_together(drawable: Sequence[tuple[int, Located, int, int]]
                    ) -> list[list[tuple[int, Located, int, int]]]:
    """The drawable edits ``(index, place, first, last)`` in page order, those whose drawn
    spans overlap in one group."""
    groups: list[list[tuple[int, Located, int, int]]] = []
    for item in sorted(drawable, key=lambda item: item[2]):
        if groups and item[2] < max(other[3] for other in groups[-1]):
            groups[-1].append(item)
        else:
            groups.append([item])
    return groups


def fix_passages(body: str, edits: Sequence[Mapping[str, str]], visible: Visible, *,
                 around: bool = True) -> dict[str, list[dict[str, Any]]]:
    """A proposed fix's edits where they stand on ``body`` (see the module docstring):
    ``{passages: [{where, parts: [{kind, text}]}], undrawn: [{old, new, found}]}``, the
    passages in page order; ``visible(link)``: what a reader sees of a wiki link;
    ``around=False``: no block before a changed block, and what follows it cut after its
    first sentence (``_cut_passage``)."""
    unmarkable = OPEN in body or CLOSE in body
    found = [locate(body, edit) for edit in edits]
    drawable = []
    for index, (place, touched) in enumerate(zip(found, touching(found))):
        if place is None or unmarkable or touched:
            continue
        first, last = _drawn_span(body, place)
        if OPEN in _marked_span(body, first, last, [place]):  # else it changes nothing
            drawable.append((index, place, first, last))
    spans: list[Edit] = []
    drawn: set[int] = set()
    for group in _drawn_together(drawable):
        first, last = group[0][2], max(item[3] for item in group)
        marked = _marked_span(body, first, last, [item[1] for item in group])
        if OPEN in marked:
            spans.append((first, last, marked))
            drawn.update(item[0] for item in group)
    undrawn = [{"old": edit["old"], "new": edit["new"], "found": place is not None}
               for index, (edit, place) in enumerate(zip(edits, found)) if index not in drawn]
    marked_body = _edited(body, 0, len(body), spans)[0]
    blocks = blocks_in(marked_body, 0, len(marked_body)) if spans else []
    changed = [OPEN in block.text for block in blocks]
    reaches: list[list[int]] = []
    for index in (index for index, change in enumerate(changed) if change):
        first = _reach(blocks, changed, index, -1) if around else index
        last = _reach(blocks, changed, index, 1)
        if reaches and first <= reaches[-1][1] + 1:
            reaches[-1][1] = max(reaches[-1][1], last)
        else:
            reaches.append([first, last])
    draw = _passage if around else _cut_passage
    return {"passages": [draw(marked_body, blocks, changed, first, last, visible)
                         for first, last in reaches],
            "undrawn": undrawn}
