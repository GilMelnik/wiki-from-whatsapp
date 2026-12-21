"""A FIX the update call proposed (``page_engine.fixes.fix``) shown where it stands on the page
as it stands, in the change marks of ``highlights`` (``fix_passages``).

Each edit is drawn as ONE text with its changes in it, word by word (``marked_edit``): the words
``old`` and ``new`` share are plain once, the words that go are marked ``REMOVED`` where they
stood, the words that come ``ADDED`` where they go. Only the lines the change is on are
compared; where it changes a line break or a line's heading, list or quote markers, the edit is
taken as whole lines of the page. The lines are lined up (``words.line_pairs``: the same lines,
then lines alike); a line that stays is plain, a pair of lines, or one line between two pairs
replaced by one with the same markers, is compared word by word, and other lines go whole, then
come whole (a paragraph the fix deletes or adds is marked whole). Inside a pair of lines, the
units both start and end with are plain, and between them every shared run of more than
``review.outline.absorbed_words`` words stays plain, once, however different the rest is
(``words.word_pairs``, no confetti): a shorter shared run between two changes goes with them, so
between two plain runs all that goes is one struck run, then all that comes is one green run.
Words are ``words.tokens`` units, so no mark splits a word, a reference mark, a link or a bold
or italic pair (but a word that only gains or loses Hebrew prefix letters shows only them:
``words.prefixed``), and a line's markers stay outside every mark. A sentence that only moves
shows as taken out in one place and put in in the other. ``plain`` of a passage reads, block by
block, as the page before and after the fix. The page so marked is cut into blocks
(``paragraphs.blocks_in``: text between blank lines, a list one block); a block with a mark in
it is CHANGED (a paragraph the fix adds is a block of its own). Each changed block takes its
CONTEXT: before it, the unchanged headings up to the nearest block that is not a heading, and
that block; after it, the same; at the page's start or end, only the headings. Changed blocks
whose blocks so taken overlap or touch make ONE passage, so no block is shown twice. A passage
is ``{where, parts}``: ``parts`` its blocks in page order, each run of blocks of one kind one
part ``{kind: "changed" | "context", text}`` (the marked page's text from the run's first block
to its last); ``where`` the headings its first changed block stands under on the page as it is,
as plain text (``[]``: the opening, before the first heading; a heading the fix rewords or
deletes stands under itself; a heading it adds under those above its level, or, a new top
section, the section it follows). Which edits are on the page and which touch the text of an
earlier one is the very answer the fix is applied by (``page_engine.model.edits``: ``locate``,
``touching``, as ``fix.edited_body``), so the drawing and the applying never disagree: edits the
fix applies whose whole lines overlap (one changes a line break on a line another edit changes)
are drawn together, as one edit of those lines (``drawable``). A LANGUAGE EDIT
(``page_engine.fixes.language``) is drawn by the same code as a fix of one edit, with the start
of what follows only (``around=False``): under its headings, the changed block, then the context
a fix takes after it with its last block, when that is no heading, cut after its first sentence
(``CUT`` says more follows). A language edit changes a few words: the block before it adds
nothing, and the start of the next one shows how the paragraph is followed. An edit whose
``old`` is not on the page exactly once, that touches the text of an earlier edit, or that
changes nothing, or every edit of a page that holds the characters of the marks, is not drawn
(``undrawn``: ``{old, new, found}``).

The passages are built from the marked page by ``marked_passages``, which a reviewer's version
of a fix (``version_highlights``) is drawn by too.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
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
    LINE_LEAD,
    OPEN,
    REMOVED,
    Edit,
    edited,
    line_marked,
    plain,
    wrapped,
)
from review_tool.tools.outline.words import line_pairs, prefixed, tokens, word_pairs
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


def _lead(line: str, starts: bool) -> int:
    """How long a line's heading, list or quote markers are (none when ``starts`` is false:
    the line is the end of a line of the page)."""
    return LINE_LEAD.match(line).end() if starts else 0


def _by_lines(old: str, new: str, line_start: bool) -> bool:
    """Whether the change from ``old`` to ``new`` is drawn as whole lines: it changes a line
    break, or a line's heading, list or quote markers; ``line_start``: ``old`` starts its
    line."""
    head, tail = _ends(old, new)
    if "\n" in old[head:len(old) - tail] + new[head:len(new) - tail]:
        return True
    first = old.rfind("\n", 0, head) + 1
    starts = line_start or first > 0
    old_line, new_line = old[first:], new[first:]
    return old_line[:_lead(old_line, starts)] != new_line[:_lead(new_line, starts)]


def _changed(kind: str, units: Sequence[str]) -> str:
    """The units as one change of ``kind``, or nothing when there are none."""
    return wrapped(kind, "".join(units)) if units else ""


def _swapped(gone: Sequence[str], put: Sequence[str]) -> str:
    """What goes, then what comes, marked; a word that only gains or loses Hebrew prefix
    letters (``words.prefixed``) shows only those letters as put in or taken out."""
    if len(gone) == len(put) == 1:
        old, new = gone[0], put[0]
        if prefixed(old, new):
            return wrapped(ADDED, new[:len(new) - len(old)]) + old
        if prefixed(new, old):
            return wrapped(REMOVED, old[:len(old) - len(new)]) + new
    return _changed(REMOVED, gone) + _changed(ADDED, put)


def _line_words(old: str, new: str, starts: bool) -> str:
    """One line turned into another with the same markers, word by word: the units both start
    and end with plain, and between them the runs ``words.word_pairs`` keeps plain once, what
    goes between two of them marked ``REMOVED`` as one run, then what comes ``ADDED`` as one
    run (no runs kept: what goes goes whole, what comes comes whole)."""
    lead = _lead(old, starts)
    ours, theirs = tokens(old[lead:]), tokens(new[lead:])
    head = 0
    while head < min(len(ours), len(theirs)) and ours[head] == theirs[head]:
        head += 1
    tail = 0
    while tail < min(len(ours), len(theirs)) - head and ours[-1 - tail] == theirs[-1 - tail]:
        tail += 1
    gone, put = ours[head:len(ours) - tail], theirs[head:len(theirs) - tail]
    out = [old[:lead], *ours[:head]]
    mine = other = 0
    for at, their_at in [*word_pairs(gone, put), (len(gone), len(put))]:
        out.append(_swapped(gone[mine:at], put[other:their_at]))
        out += gone[at:at + 1]
        mine, other = at + 1, their_at + 1
    return "".join([*out, *ours[len(ours) - tail:]])


def _words_marked(olds: Sequence[str], news: Sequence[str], starts: bool) -> list[str]:
    """The lines ``olds`` turned into the lines ``news``, marked; ``starts``: the first line
    starts its line on the page. Lines are lined up (``words.line_pairs``); a pair is drawn
    word by word (``_line_words``), and so is one line between two pairs replaced by one
    with the same markers; other lines between two pairs go whole, then come whole."""
    def begins(index: int) -> bool:
        return starts or index > 0

    def one_for_one(gone: range, put: range) -> bool:
        if len(gone) != 1 or len(put) != 1:
            return False
        old, new = olds[gone[0]], news[put[0]]
        return old[:_lead(old, begins(gone[0]))] == new[:_lead(new, begins(put[0]))]

    out: list[str] = []
    mine = other = 0
    for at, their_at in [*line_pairs(olds, news), (len(olds), len(news))]:
        gone, put = range(mine, at), range(other, their_at)
        if one_for_one(gone, put):
            out.append(_line_words(olds[gone[0]], news[put[0]], begins(gone[0])))
        else:
            out += [line_marked(REMOVED, olds[index], begins(index)) for index in gone]
            out += [line_marked(ADDED, news[index], begins(index)) for index in put]
        if at < len(olds):
            out.append(olds[at] if olds[at] == news[their_at]
                       else _line_words(olds[at], news[their_at], begins(at)))
        mine, other = at + 1, their_at + 1
    return out


def marked_edit(old: str, new: str, line_start: bool) -> str:
    """``old`` turned into ``new``, word by word (no mark: the edit changes nothing);
    ``line_start``: ``old`` starts its line. Only the lines the change is on are compared
    (``_words_marked``): those of ``old`` from the first that changes to the last."""
    head, tail = _ends(old, new)
    first = old.rfind("\n", 0, head) + 1
    last = old.find("\n", len(old) - tail)
    last = len(old) if last < 0 else last
    olds = old[first:last].split("\n")
    news = new[first:len(new) - (len(old) - last)].split("\n")
    return old[:first] + "\n".join(_words_marked(olds, news, line_start or first > 0)) + old[last:]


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
    for block in (block for block in blocks[:first + 1] if "#" in block.text):  # a heading's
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
    break or a line's markers (``_by_lines``), the whole lines of the page it stands on (so its
    lines line up)."""
    if not _by_lines(body[place.start:place.end], place.new,
                     not place.start or body[place.start - 1] == "\n"):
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
