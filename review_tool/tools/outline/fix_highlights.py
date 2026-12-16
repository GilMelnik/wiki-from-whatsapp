"""A FIX the update call proposed (``page_engine.fixes.fix``) shown where it stands on the page
as it stands, in the change marks of ``highlights`` (``fix_passages``).

Each edit's ``old`` becomes its ``new`` with what it takes out marked ``REMOVED`` and what it
puts in marked ``ADDED`` (the text the two share at either end is left plain, so a sentence that
changes shows only the words that change); where a line break changes, the edit is taken as
whole lines of the page and its lines are lined up (``marked_edit``), so a paragraph that goes
or comes is marked whole and ``plain`` of a passage reads, block by block, as the page before and
after the fix. The page so marked is cut into blocks (``paragraphs.blocks_in``: text between
blank lines, a list one block); a block with a mark in it is CHANGED (a paragraph the fix adds
is a block of its own). Each changed block takes its CONTEXT: before it, the unchanged headings
up to the nearest block that is not a heading, and that block; after it, the same; at the page's
start or end, only the headings. Changed blocks whose blocks so taken overlap or touch make ONE
passage, so no block is shown twice. A passage is ``{where, parts}``: ``parts`` its blocks in
page order, each run of blocks of one kind one part ``{kind: "changed" | "context", text}``
(the marked page's text from the run's first block to its last); ``where`` the headings its
first changed block stands under on the page as it is, as plain text (``[]``: the opening,
before the first heading; a heading the fix rewords or deletes stands under itself; a heading
it adds under those above its level, or, a new top section, the section it follows). Which
edits are on the page and which touch the text of an earlier one is the very answer the fix is
applied by (``page_engine.model.edits``: ``locate``, ``touching``, as ``fix.edited_body``), so
the drawing and the applying never disagree: edits the fix applies whose whole lines overlap
(one changes a line break on a line another edit changes) are drawn together, as one edit of
those lines (``drawable``). A LANGUAGE EDIT (``page_engine.fixes.language``) is drawn by the
same code as a fix of one edit, with the start of what follows only (``around=False``): under
its headings, the changed block, then the context a fix takes after it with its last block,
when that is no heading, cut after its first sentence (``CUT`` says more follows). A language
edit changes a few words: the block before it adds nothing, and the start of the next one shows
how the paragraph is followed. An edit whose ``old`` is not on the page exactly once, that
touches the text of an earlier edit, or that changes nothing, or every edit of a page that
holds the characters of the marks, is not drawn (``undrawn``: ``{old, new, found}``).

The passages are built from the marked page by ``marked_passages``, which a reviewer's version
of a fix (``version_highlights``) is drawn by too.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

from page_engine.model.checks import plain as checks_plain, sentence_spans
from page_engine.model.edits import Located, locate, spliced, touching
from page_engine.model.paragraphs import Block, blocks_in
from page_engine.model.sections import heading_lines
from review_tool.tools.outline.highlights import (
    ADDED,
    CHANGED,
    CLOSE,
    CONTEXT,
    OPEN,
    REMOVED,
    Edit,
    edited,
    line_marked,
    plain,
)
from utils.wiki_links import WikiLink

CUT = " …"  # ends a context block that is shown up to the end of its first sentence
Visible = Callable[[WikiLink], str | None]  # what a reader sees of a wiki link


@dataclass(frozen=True)
class Group:
    """Edits drawn together: ``body[first:last]`` marked as they change it (``marked``)."""

    first: int
    last: int
    places: list[Located]
    marked: str


@dataclass(frozen=True)
class Drawable:
    """A fix's edits on a body: the groups that are drawn, in page order, and the edits that
    are not (``undrawn``: ``[{old, new, found}]``)."""

    groups: list[Group]
    undrawn: list[dict[str, Any]]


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
    return (old[:head] + (line_marked(REMOVED, gone, starts) if gone else "")
            + (line_marked(ADDED, put, starts) if put else "") + old[len(old) - tail:])


def _breaks_a_line(old: str, new: str) -> bool:
    """Whether what changes from ``old`` to ``new`` holds a line break."""
    head, tail = _ends(old, new)
    return "\n" in old[head:len(old) - tail] + new[head:len(new) - tail]


def marked_edit(old: str, new: str, line_start: bool) -> str:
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
            out += [line_marked(kind, line, starts or index > 0) for index, (kind, line)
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


def _where(blocks: Sequence[Block], first: int, visible: Visible, reads: tuple[str, str]
           ) -> list[str]:
    """The headings the changed block ``first`` stands under (see the module docstring);
    ``reads``: the kinds to drop to read the page before and after the change (``plain``)."""
    before, after = reads
    stack: list[tuple[int, str]] = []
    for block in blocks[:first + 1]:
        for level, _, heading, _ in heading_lines(plain(block.text, before)):
            stack = [*(entry for entry in stack if entry[0] < level), (level, heading)]
    text = blocks[first].text
    added = heading_lines(plain(text, after))
    if added and not heading_lines(plain(text, before)):
        stack = [entry for entry in stack if entry[0] < added[0][0]] or stack[:1]
    return [checks_plain(heading, visible) for _, heading in stack]


def _passage(body: str, blocks: Sequence[Block], changed: Sequence[bool], first: int,
             last: int, visible: Visible, reads: tuple[str, str]) -> dict[str, Any]:
    """The blocks ``first`` to ``last`` of the marked ``body`` as one passage."""
    runs: list[list[Any]] = []  # [kind, start, end]
    for index in range(first, last + 1):
        kind = CHANGED if changed[index] else CONTEXT
        if runs and runs[-1][0] == kind:
            runs[-1][2] = blocks[index].end
        else:
            runs.append([kind, blocks[index].start, blocks[index].end])
    return {"where": _where(blocks, changed.index(True, first), visible, reads),
            "parts": [{"kind": kind, "text": body[start:end]} for kind, start, end in runs]}


def _cut_passage(body: str, blocks: Sequence[Block], changed: Sequence[bool], first: int,
                 last: int, visible: Visible, reads: tuple[str, str]) -> dict[str, Any]:
    """The passage of the blocks ``first`` to ``last`` with its last block, when it is context
    and no heading, cut after its first sentence (``CUT`` put after it)."""
    block = blocks[last]
    spans = [] if changed[last] or _is_heading(block.text) else sentence_spans(block.text)
    if len(spans) < 2:
        return _passage(body, blocks, changed, first, last, visible, reads)
    end = block.start + spans[0][1]
    shown = [*blocks[:last], Block(block.start, end, body[block.start:end])]
    passage = _passage(body, shown, changed, first, last, visible, reads)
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
    ``body``, all inside it) made, marked (``marked_edit``)."""
    old = body[first:last]
    new = spliced(old, [Located(place.start - first, place.end - first, place.new)
                        for place in found])
    return marked_edit(old, new, not first or body[first - 1] == "\n")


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


def drawable(body: str, edits: Sequence[Mapping[str, str]]) -> Drawable:
    """Which of a fix's edits are drawn on ``body`` and how they group (see the module
    docstring)."""
    unmarkable = OPEN in body or CLOSE in body
    found = [locate(body, edit) for edit in edits]
    candidates = []
    for index, (place, touched) in enumerate(zip(found, touching(found))):
        if place is None or unmarkable or touched:
            continue
        first, last = _drawn_span(body, place)
        if OPEN in _marked_span(body, first, last, [place]):  # else it changes nothing
            candidates.append((index, place, first, last))
    groups: list[Group] = []
    drawn: set[int] = set()
    for group in _drawn_together(candidates):
        first, last = group[0][2], max(item[3] for item in group)
        places = [item[1] for item in group]
        marked = _marked_span(body, first, last, places)
        if OPEN in marked:
            groups.append(Group(first, last, places, marked))
            drawn.update(item[0] for item in group)
    undrawn = [{"old": edit["old"], "new": edit["new"], "found": place is not None}
               for index, (edit, place) in enumerate(zip(edits, found)) if index not in drawn]
    return Drawable(groups, undrawn)


def marked_passages(body: str, spans: Sequence[Edit], visible: Visible, *, around: bool = True,
                    reads: tuple[str, str] = (ADDED, REMOVED)) -> list[dict[str, Any]]:
    """The passages of ``body`` with the marked ``spans`` (``(start, end, marked text)``, none
    overlapping) in place (see the module docstring); ``reads``: the kinds to drop to read the
    page before and after the change, for ``where``."""
    marked_body = edited(body, 0, len(body), spans)[0]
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
    return [draw(marked_body, blocks, changed, first, last, visible, reads)
            for first, last in reaches]


def fix_passages(body: str, edits: Sequence[Mapping[str, str]], visible: Visible, *,
                 around: bool = True) -> dict[str, list[dict[str, Any]]]:
    """A proposed fix's edits where they stand on ``body`` (see the module docstring):
    ``{passages: [{where, parts: [{kind, text}]}], undrawn: [{old, new, found}]}``, the
    passages in page order; ``visible(link)``: what a reader sees of a wiki link;
    ``around=False``: no block before a changed block, and what follows it cut after its
    first sentence (``_cut_passage``)."""
    drawing = drawable(body, edits)
    spans = [(group.first, group.last, group.marked) for group in drawing.groups]
    return {"passages": marked_passages(body, spans, visible, around=around),
            "undrawn": drawing.undrawn}
