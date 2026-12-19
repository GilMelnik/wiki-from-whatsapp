"""A reviewer's VERSION of a proposed fix (``page_engine.fixes.reviews_file``) drawn over the
model's own fix (task 117): the model's change in the model's colours, and only what the version
changes in the model's version apart.

Three texts of the page: P, the page as it stands (the base the fix is checked on); M, the page
with the model's edits; R, the page with the version's drawn edits. Every piece of a version's
drawing is in some of them, and its kind letter says which (``KINDS``; all three: plain):

- ``REMOVED`` (P): taken out, as the model proposed (red, struck through);
- ``ADDED`` (M and R): put in, as the model proposed (bold green);
- ``VERSION_ADDED`` (R): put in by this version only;
- ``MODEL_LEFT_OUT`` (M): the model's words this version leaves out;
- ``PAGE_LEFT_OUT`` (P and M): words of the page only this version takes out;
- ``KEPT`` (P and R): words of the page the model takes out and this version keeps.

``plain(text, READS[t])`` reads the text ``t`` back from a version's drawing, a line that holds
nothing of it but its markers gone whole (blank lines aside, as a fix's drawing reads).

The model's edits and the version's are each grouped as a fix's are (``fix_highlights.
drawable``); their spans on P that overlap make one REGION, and only regions are compared, never
the whole page. A region where M and R read the same is drawn as the model's fix is
(``fix_highlights.marked_edit``), so a version whose edits equal the model's is drawn exactly as
the model's own. Any other region is taken as whole lines of P: P → M is drawn as the model's
fix is and read back as lines of pieces (in P, in M, in both: ``_model_lines``), then R's lines
are woven in (``_woven``): a line M and R share (the same, or alike: the same markers and enough
words in common) takes R, and within an alike line R's words are woven in the same way; what M
has and R does not stays as it is (in M only, or in P and M); what R has and M does not goes
with the words (lines) the model takes out that read the same (in P and R) or comes in as R's
own, after what R leaves out. Words are compared as the model's change compares them
(``words``: the same units, so no mark splits one, and the same rule against confetti: a run of
more than ``review.outline.absorbed_words`` words two stretches share is always woven, kept in
its colours, however different the rest is; shorter shared runs between two changes are not, so
what the one leaves out there goes as one run and what the other puts in comes as one; two
lines too different to be alike are not woven, the one leaves out whole, the other puts in
whole); a line's heading, list or quote markers stay outside every mark.

``version_passages``: ``{passages, undrawn, against_model}``, the passages as
``fix_highlights.fix_passages`` gives them (``where`` read on P and R), ``undrawn`` the version's
edits that cannot be drawn in place. When the model's own fix cannot be drawn whole on P (an
edit of it is undrawn), the version is drawn against the page alone as a fix is, with
``against_model: false``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, TypeVar

from page_engine.model.edits import Located, spliced
from review_tool.tools.outline.fix_highlights import (
    Group,
    Visible,
    drawable,
    fix_passages,
    marked_edit,
    marked_passages,
)
from review_tool.tools.outline.highlights import (
    ADDED,
    CLOSE,
    LINE_LEAD,
    OPEN,
    REMOVED,
    Edit,
    wrapped,
)
from review_tool.tools.outline.words import line_pairs, tokens, word_pairs

VERSION_ADDED, MODEL_LEFT_OUT, PAGE_LEFT_OUT, KEPT = "V", "O", "D", "K"
ALL = "PMR"
# The kind of a piece by the texts it is in (always written in the order of ALL).
KINDS = {"P": REMOVED, "MR": ADDED, "R": VERSION_ADDED, "M": MODEL_LEFT_OUT,
         "PM": PAGE_LEFT_OUT, "PR": KEPT}
# The kinds to drop (``plain``) to read each text back.
READS = {text: "".join(kind for texts, kind in KINDS.items() if text not in texts)
         for text in ALL}
_MARK = re.compile(f"{OPEN}(.)|{CLOSE}")

Unit = TypeVar("Unit")
Pairs = Callable[[Sequence[str], Sequence[str]], list[tuple[int, int]]]
Piece = tuple[str, str]  # (text, the texts it is in)


@dataclass(frozen=True)
class _Line:
    """A line of a region's drawing: the texts it is in, its markers and its pieces."""

    texts: str
    lead: str
    pieces: tuple[Piece, ...]

    def read(self, text: str) -> str:
        """The line as ``text`` has it."""
        return self.lead + "".join(piece for piece, texts in self.pieces if text in texts)


def _woven(units: Sequence[Unit], texts: Callable[[Unit], str], key: Callable[[Unit], str],
           theirs: Sequence[str], pairs: Pairs, joined: Callable[[Unit, str], Unit],
           own: Callable[[str], Unit]) -> list[Unit]:
    """``units`` (each in P, M or both) with R's units ``theirs`` woven in (see the module
    docstring): those of M that ``pairs`` pairs with one of R are ``joined`` with it; between
    two such, the units the model takes out are paired with what R has there, and what R has
    besides comes in as its ``own``, before the unit of P it precedes, else after the rest."""
    in_m = [index for index, unit in enumerate(units) if "M" in texts(unit)]
    anchors = [(in_m[mine], other) for mine, other in pairs([key(units[i]) for i in in_m], theirs)]
    out: list[Unit] = []
    unit_from = their_from = 0
    for unit_at, their_at in [*anchors, (len(units), len(theirs))]:
        hole = range(unit_from, unit_at)
        page_only = [index for index in hole if texts(units[index]) == "P"]
        kept = {page_only[mine]: their_from + other for mine, other in pairs(
            [key(units[index]) for index in page_only], theirs[their_from:their_at])}
        next_their = their_from
        for index in hole:
            if index in kept:
                out += [own(text) for text in theirs[next_their:kept[index]]]
                out.append(joined(units[index], theirs[kept[index]]))
                next_their = kept[index] + 1
            else:
                out.append(units[index])
        out += [own(text) for text in theirs[next_their:their_at]]
        if unit_at < len(units):
            out.append(joined(units[unit_at], theirs[their_at]))
        unit_from, their_from = unit_at + 1, their_at + 1
    return out


def _model_lines(marked: str) -> list[_Line]:
    """A region's P → M drawing (``marked_edit``, whole lines) as lines of pieces in P, in M
    or in both, each line in the texts ``plain`` reads it in."""
    lines = []
    for raw in marked.split("\n"):
        lead = LINE_LEAD.match(raw).end()
        pieces, texts, last = [], "PM", lead
        for match in _MARK.finditer(raw, lead):
            pieces.append((raw[last:match.start()], texts))
            texts = {REMOVED: "P", ADDED: "M"}[match.group(1)] if match.group(1) else "PM"
            last = match.end()
        pieces = [piece for piece in [*pieces, (raw[last:], texts)] if piece[0]]
        line_texts = "".join(
            text for text in "PM" if all(text in texts for _, texts in pieces)
            or "".join(piece for piece, texts in pieces if text in texts).strip())
        lines.append(_Line(line_texts, raw[:lead], tuple(
            (piece, kept) for piece, texts in pieces
            if (kept := "".join(text for text in texts if text in line_texts)))))
    return lines


def _joined_piece(piece: Piece, _: str) -> Piece:
    return piece[0], piece[1] + "R"


def _own_piece(token: str) -> Piece:
    return token, "R"


def _joined_line(line: _Line, theirs: str) -> _Line:
    """A line of P or M with R's line that is the same or alike, its words woven."""
    pieces = [(token, texts) for text, texts in line.pieces for token in tokens(text)]
    woven = _woven(pieces, lambda piece: piece[1], lambda piece: piece[0],
                   tokens(theirs[len(line.lead):]), word_pairs, _joined_piece, _own_piece)
    return _Line(line.texts + "R", line.lead, tuple(woven))


def _own_line(theirs: str) -> _Line:
    lead = LINE_LEAD.match(theirs).end()
    return _Line("R", theirs[:lead], ((theirs[lead:], "R"),) if theirs[lead:] else ())


def _drawn(line: _Line) -> str:
    """A woven line marked: each run of pieces in the same texts one change of its kind."""
    runs: list[list[str]] = []
    for text, texts in line.pieces:
        if runs and runs[-1][1] == texts:
            runs[-1][0] += text
        else:
            runs.append([text, texts])
    return line.lead + "".join(text if texts == ALL else wrapped(KINDS[texts], text)
                               for text, texts in runs)


def _woven_region(old: str, ours: str, theirs: str) -> str:
    """Whole lines ``old`` of P, as M (``ours``) and R (``theirs``) have them, marked."""
    lines = _model_lines(marked_edit(old, ours, True))
    woven = _woven(lines, lambda line: line.texts,
                   lambda line: line.read("M" if "M" in line.texts else "P"),
                   theirs.split("\n"), line_pairs, _joined_line, _own_line)
    return "\n".join(_drawn(line) for line in woven)


def _merged(spans: Sequence[tuple[int, int]]) -> list[tuple[int, int]]:
    """The spans, those that overlap made one, in order."""
    out: list[tuple[int, int]] = []
    for first, last in sorted(spans):
        if out and first < out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], last))
        else:
            out.append((first, last))
    return out


def _whole_lines(body: str, first: int, last: int) -> tuple[int, int]:
    end = body.find("\n", last)
    return body.rfind("\n", 0, first) + 1, len(body) if end < 0 else end


def _made(body: str, first: int, last: int, groups: Sequence[Group]) -> str:
    """``body[first:last]`` with the edits of the ``groups`` inside it made."""
    return spliced(body[first:last], [
        Located(place.start - first, place.end - first, place.new)
        for group in groups if first <= group.first and group.last <= last
        for place in group.places])


def version_marked(body: str, model_edits: Sequence[Mapping[str, str]],
                   version_edits: Sequence[Mapping[str, str]]
                   ) -> tuple[list[Edit], list[dict[str, Any]]] | None:
    """The marked regions of a version drawn over the model's fix on ``body`` (``(start, end,
    marked text)``, in page order) and the version's undrawn edits; ``None`` when the model's
    fix cannot be drawn whole (see the module docstring)."""
    model = drawable(body, model_edits)
    if model.undrawn:
        return None
    version = drawable(body, version_edits)

    def differ(first: int, last: int) -> bool:
        return _made(body, first, last, model.groups) != _made(body, first, last, version.groups)

    regions = _merged([(group.first, group.last) for group in [*model.groups, *version.groups]])
    while True:
        grown = _merged([_whole_lines(body, first, last) if differ(first, last) else (first, last)
                         for first, last in regions])
        if grown == regions:
            break
        regions = grown
    spans = []
    for first, last in regions:
        old = body[first:last]
        ours, theirs = (_made(body, first, last, found.groups) for found in (model, version))
        spans.append((first, last, marked_edit(old, ours, not first or body[first - 1] == "\n")
                      if ours == theirs else _woven_region(old, ours, theirs)))
    return spans, version.undrawn


def version_passages(body: str, model_edits: Sequence[Mapping[str, str]],
                     version_edits: Sequence[Mapping[str, str]], visible: Visible, *,
                     around: bool = True) -> dict[str, Any]:
    """A reviewer's version where it stands on ``body``, drawn over the model's fix (see the
    module docstring): ``{passages, undrawn, against_model}``; ``around``: as
    ``fix_highlights.fix_passages`` (``False``: a language edit's paragraph and the start of
    what follows)."""
    found = version_marked(body, model_edits, version_edits)
    if found is None:
        return {**fix_passages(body, version_edits, visible, around=around),
                "against_model": False}
    spans, undrawn = found
    return {"passages": marked_passages(body, spans, visible, around=around,
                                        reads=(READS["P"], READS["R"])),
            "undrawn": undrawn, "against_model": True}
