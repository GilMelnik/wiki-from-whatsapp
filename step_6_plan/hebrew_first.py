"""The rule "Hebrew first" in code: no text unit that holds Hebrew opens with a word in Latin letters.

The wiki is read right to left. A chat app, a search result or a preview lays a line out by its
first strong character, so a line that holds Hebrew but opens with a Latin word is shown left to
right, its words in the wrong order. A text unit FAILS (``fails``) when it holds at least one
Hebrew letter and the first strong character of its visible text (``unicodedata.bidirectional``
``L``, ``R`` or ``AL``) is ``L``. Digits, punctuation, quotes, brackets and spaces are weak or
neutral and skipped: ``2023 הייתה…`` passes, ``3 weeks לפני…`` fails. A unit with no Hebrew
letter at all passes (a heading that is only a name in Latin letters).

Visible text: of a wiki link ``[[target|text]]`` / ``[[label:target|text]]`` only ``text``
counts (``utils.wiki_links``; a link without text counts as nothing), of a markdown link
``[text](url)`` only ``text``; a footnote mark ``[^…]`` and an HTML tag are not text. The other
markdown marks (``#``, list markers, ``>``, ``*``, ``_``) are neutral characters and are skipped
like any other.

The units of a body (``units``, footnote definitions already taken out), line by line: a
heading (one unit, any level), a list item's start, a paragraph line's start (both after any
block quote ``>``), and each sentence start inside a paragraph or a list item. A sentence ends
only at ``.``, ``!`` or ``?`` (one or more), with any closing quotes or brackets and footnote
marks after it, followed by white space: a dot inside a token (an e-mail or web address, a
decimal, ``U.S.A``) ends nothing. Nor does a dot after a known abbreviation: a single Latin
letter (``J. Smith``), letter-dot-letter forms (``U.S.``, ``a.m.``) and the words of
``pages.hebrew_first.abbreviations`` (``Dr. Smith``). A colon, a semicolon or a dash never
starts a sentence. This splitter is the rule's own: ``step_8_write_pages.checks.sentence_spans``
cuts at every dot, which is right for counting statements and wrong for asking what a sentence
opens with.

Used by step 6 (the plan's Hebrew titles and descriptions), step 8 (its answer checks and the
questions), step 10 (through step 8's checks) and step 11 (a warning for the site's own pages).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass

from utils.config import section
from utils.markdown import HEADING_MARKER, LIST_MARKER
from utils.wiki_links import find_wiki_links

ABBREVIATIONS = tuple(section("pages")["hebrew_first"]["abbreviations"])
HEADING, LIST_ITEM, SENTENCE = "heading", "list item", "sentence"
_RIGHT_TO_LEFT = ("R", "AL")
_LEFT_TO_RIGHT = "L"
_HIDDEN = re.compile(r"\[\^[^\]\s]+\]|<[^<>\n]+>")
_MD_LINK = re.compile(r"\[([^\[\]\n]+)\]\([^()\s]*\)")
_BLOCK = re.compile(r"[ \t]*(?:>[ \t]?)*[ \t]*")
_HEADING = re.compile(HEADING_MARKER)
_LIST_ITEM = re.compile(LIST_MARKER)
_END = re.compile(r"[.!?]+[\"'״”’»)\]]*(?:\[\^[^\]\s]+\])*(?=\s)")
_ONE_DOT = re.compile(r"\.(?![.!?])")
# What a dot that ends nothing follows: a lone Latin letter, letters with dots between them, or a
# known abbreviation, not glued to a Latin letter, a digit or a dot before it.
_NO_END = re.compile(r"(?<![A-Za-z0-9.])(?:(?:[A-Za-z]\.)*[A-Za-z]|"
                     + "|".join(map(re.escape, ABBREVIATIONS)) + r")$")


@dataclass(frozen=True)
class Unit:
    """One unit of a body: its kind (``HEADING``, ``LIST_ITEM`` or ``SENTENCE``), its markdown
    (the markers before it left out) and where in the body its first strong visible character
    is."""

    kind: str
    text: str
    opening: int


def _is_hebrew_letter(char: str) -> bool:
    return unicodedata.name(char, "").startswith("HEBREW LETTER")


def _hidden(text: str) -> list[tuple[int, int]]:
    """The spans of ``text`` that are markup, not visible text (see the module docstring)."""
    spans: list[tuple[int, int]] = []
    for link in find_wiki_links(text):
        shown = link.end - 2 - len(link.text)
        spans += [(link.start, shown), (link.end - 2, link.end)] if link.text else [(link.start, link.end)]
    links = list(spans)

    def outside(start: int) -> bool:
        return not any(left <= start < right for left, right in links)

    for match in _MD_LINK.finditer(text):
        if outside(match.start()):
            spans += [(match.start(), match.start(1)), (match.end(1), match.end())]
    spans += [match.span() for match in _HIDDEN.finditer(text) if outside(match.start())]
    return spans


def _visible(text: str, start: int, end: int, hidden: list[tuple[int, int]]) -> Iterator[int]:
    """The positions in ``text[start:end]`` of its visible characters, in order."""
    for index in range(start, end):
        if not any(left <= index < right for left, right in hidden):
            yield index


def _judged(text: str, start: int, end: int, hidden: list[tuple[int, int]]) -> tuple[int, bool]:
    """Where the first strong visible character of ``text[start:end]`` is (``-1``: none) and
    whether the span fails the rule."""
    opening, direction, hebrew = -1, "", False
    for index in _visible(text, start, end, hidden):
        char = text[index]
        if opening < 0:
            kind = unicodedata.bidirectional(char)
            if kind == _LEFT_TO_RIGHT or kind in _RIGHT_TO_LEFT:
                opening, direction = index, kind
        if _is_hebrew_letter(char):
            hebrew = True
            break
    return opening, hebrew and direction == _LEFT_TO_RIGHT


def fails(text: str) -> bool:
    """Whether ``text``, as one unit, holds Hebrew and opens with a Latin letter."""
    return _judged(text, 0, len(text), _hidden(text))[1]


def _sentence_ends(line: str, start: int) -> Iterator[int]:
    """Where each sentence of ``line[start:]`` ends (the end of its end mark and what closes it)."""
    for match in _END.finditer(line, start):
        if _ONE_DOT.match(match.group(0)) and _NO_END.search(line[start:match.start()]):
            continue
        yield match.end()
        start = match.end()


def _failing(line: str, offset: int) -> list[Unit]:
    """The units of one line of a body, which starts at ``offset`` in it, that fail the rule."""
    hidden = _hidden(line)
    position = _BLOCK.match(line).end()
    heading = _HEADING.match(line, position)
    if heading:
        bounds = [(HEADING, heading.end(), len(line))]
    else:
        item = _LIST_ITEM.match(line, position)
        kind, position = (LIST_ITEM, item.end()) if item else (SENTENCE, position)
        bounds, start = [], position
        for end in _sentence_ends(line, position):
            bounds.append((kind, start, end))
            kind, start = SENTENCE, end
        bounds.append((kind, start, len(line)))
    found = []
    for kind, start, end in bounds:
        opening, failed = _judged(line, start, end, hidden)
        if failed:
            found.append(Unit(kind, line[start:end].strip(), offset + opening))
    return found


def latin_first(body: str) -> list[Unit]:
    """The units of ``body`` (footnote definitions taken out) that fail the rule, in order."""
    found, offset = [], 0
    for line in body.splitlines(keepends=True):
        found += _failing(line, offset)
        offset += len(line)
    return found
