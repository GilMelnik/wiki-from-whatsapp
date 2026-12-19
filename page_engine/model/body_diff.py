"""The differences between two page bodies as the fewest replacements ``{old, new}`` (task
127b: the record of an owner's edit, "a copy of just the differences").

``replacements(before, after)`` compares the bodies line by line, then unit by unit inside the
lines that differ (``_UNIT``: a reference mark ``[^…]`` and a wiki link ``[[…]]`` are each one
unit, then words, runs of white space and single other characters, so no replacement cuts a mark
or a link in two; comparing lines first keeps a long page with a few changes fast; a comparison
that would weigh more than ``pages.owner_edits.diff_max_unit_pairs`` pairs gives its whole stretch
as one coarser replacement, so any change of a long page answers fast), and gives one
replacement per changed run, grown by whole units of the unchanged text around it until

- its ``old`` is not empty and stands exactly once in ``before`` (``edits.find_once``: the rule
  every ``{old, new}`` edit of a page keeps, so the list applies as a fix's edits apply:
  ``fix.edited_body``), and
- its ``new`` is not empty and stands exactly once in ``after``, so the replacements also apply
  the other way round (``reversed_edits``: the restore of an owner's edit);
- and, where the bodies allow it, its ``old`` and its ``new`` each hold a letter or a digit, so
  a replacement read alone says where it was (a deleted mark comes with the word before it,
  not with a full stop alone).

Runs that touch once grown are one replacement. Made against ``before`` from the last to the
first (``edits.spliced``), the replacements give ``after`` exactly; they never touch each
other. Pure text work: no page, no claim, no file.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any
from difflib import SequenceMatcher

from page_engine.model.edits import Located, find_once, locate, spliced, touching
from page_engine.model.inputs import PAGES_CONFIG

# One unit of a body: a mark, a wiki link, a word, a run of white space, any other character.
_UNIT = re.compile(r"\[\^[^\]\s]+\]|\[\[[^\]\n]*\]\]|\w+|\s+|[^\w\s]")
_MARK = re.compile(r"\[\^[^\]\s]+\]")
_WORD = re.compile(r"\w")
# The most pairs of items one comparison may weigh; past it, the stretch is one change.
MAX_PAIRS = PAGES_CONFIG["owner_edits"]["diff_max_unit_pairs"]
Edit = dict[str, str]


def _units(text: str) -> list[str]:
    return _UNIT.findall(text)


class _Run:
    """One changed run as unit indexes: ``before[first:last]`` becomes ``after[start:end]``."""

    def __init__(self, first: int, last: int, start: int, end: int) -> None:
        self.first, self.last, self.start, self.end = first, last, start, end


class _Bodies:
    """The two bodies, their units and where each unit starts."""

    def __init__(self, before: str, after: str) -> None:
        self.before, self.after = before, after
        self.olds, self.news = _units(before), _units(after)
        self.old_at = self._starts(self.olds)
        self.new_at = self._starts(self.news)

    @staticmethod
    def _starts(units: Sequence[str]) -> list[int]:
        starts = [0]
        for unit in units:
            starts.append(starts[-1] + len(unit))
        return starts

    def old(self, run: _Run) -> str:
        return self.before[self.old_at[run.first]:self.old_at[run.last]]

    def new(self, run: _Run) -> str:
        return self.after[self.new_at[run.start]:self.new_at[run.end]]

    def fits(self, run: _Run) -> bool:
        """Whether the run's ``old`` and ``new`` each stand once in their body (not empty)."""
        return (find_once(self.before, self.old(run)) is not None
                and find_once(self.after, self.new(run)) is not None)

    def readable(self, run: _Run) -> bool:
        """Whether the run fits and its ``old`` and ``new`` each hold a letter or a digit."""
        return self.fits(run) and all(_WORD.search(_MARK.sub("", text))  # a mark's id is no word
                                      for text in (self.old(run), self.new(run)))

    def grown(self, run: _Run, floor: _Run | None, ceiling: _Run | None) -> _Run:
        """``run`` grown by one unchanged unit, when it is not ``readable`` and can grow: after
        it or before it, in turn (by its length), a line break crossed last (a replacement keeps
        to its line while it can), never into the run before (``floor``) or after
        (``ceiling``) or past the bodies' ends."""
        if self.readable(run):
            return run
        can_right = run.last < len(self.olds) and (ceiling is None or run.last < ceiling.first)
        can_left = run.first > 0 and (floor is None or run.first > floor.last)
        right = (run.last - run.first) % 2 == 0
        if can_right and can_left:
            breaks = ("\n" in self.olds[run.last], "\n" in self.olds[run.first - 1])
            right = not breaks[0] if breaks[0] != breaks[1] else right
        if can_right and (right or not can_left):
            return _Run(run.first, run.last + 1, run.start, run.end + 1)
        if can_left:
            return _Run(run.first - 1, run.last, run.start - 1, run.end)
        return run


def _chunks(units: Sequence[str]) -> list[tuple[int, int]]:
    """Where each chunk of ``units`` starts and ends: a chunk ends with a unit that holds a line
    break (a line, with the blank lines after it)."""
    found, start = [], 0
    for index, unit in enumerate(units):
        if "\n" in unit:
            found.append((start, index + 1))
            start = index + 1
    if start < len(units):
        found.append((start, len(units)))
    return found


def _edge(chunks: Sequence[tuple[int, int]], index: int, size: int) -> int:
    """Where the chunk ``index`` starts (the end of the units past the last chunk)."""
    return chunks[index][0] if index < len(chunks) else size


def _compared(olds: Sequence[Any], news: Sequence[Any]) -> list[tuple[int, int, int, int]]:
    """Where ``olds`` and ``news`` differ (``(first, last, start, end)``: ``olds[first:last]``
    became ``news[start:end]``): compared item by item when that costs no more than
    ``pages.owner_edits.diff_max_unit_pairs`` pairs, else the whole of both as one change."""
    if len(olds) * len(news) > MAX_PAIRS:
        return [(0, len(olds), 0, len(news))]
    matcher = SequenceMatcher(None, olds, news, autojunk=False)
    return [(first, last, start, end)
            for tag, first, last, start, end in matcher.get_opcodes() if tag != "equal"]


def _changed_runs(bodies: _Bodies) -> list[_Run]:
    """The changed runs of units: the units both bodies start and end with are set aside, then
    the chunks (lines) of what is left are compared, then the units of each stretch of chunks
    that differ; a comparison that would cost too much gives its whole stretch as one run
    (``_compared``), so any change of a long page is worked out fast, more coarsely."""
    olds, news = bodies.olds, bodies.news
    head = 0
    while head < min(len(olds), len(news)) and olds[head] == news[head]:
        head += 1
    tail = 0
    while (tail < min(len(olds), len(news)) - head
           and olds[len(olds) - 1 - tail] == news[len(news) - 1 - tail]):
        tail += 1
    olds, news = olds[head:len(olds) - tail], news[head:len(news) - tail]
    old_chunks, new_chunks = _chunks(olds), _chunks(news)
    runs = []
    for first, last, start, end in _compared(
            [tuple(olds[one:two]) for one, two in old_chunks],
            [tuple(news[one:two]) for one, two in new_chunks]):
        old_from = _edge(old_chunks, first, len(olds))
        old_to = _edge(old_chunks, last, len(olds))
        new_from = _edge(new_chunks, start, len(news))
        new_to = _edge(new_chunks, end, len(news))
        runs += [_Run(head + old_from + one, head + old_from + two,
                      head + new_from + three, head + new_from + four)
                 for one, two, three, four in _compared(olds[old_from:old_to],
                                                       news[new_from:new_to])]
    return runs


def _key(run: _Run) -> tuple[int, int, int, int]:
    return run.first, run.last, run.start, run.end


def _merged(runs: Sequence[_Run]) -> list[_Run]:
    """The runs with every two that overlap or touch made one."""
    out: list[_Run] = []
    for run in runs:
        if out and run.first <= out[-1].last:
            last = out[-1]
            out[-1] = _Run(last.first, max(last.last, run.last), last.start, max(last.end, run.end))
        else:
            out.append(run)
    return out


def replacements(before: str, after: str) -> list[Edit]:
    """The fewest replacements that turn ``before`` into ``after`` (see the module docstring);
    ``[]`` when they are the same."""
    bodies = _Bodies(before, after)
    runs = _changed_runs(bodies)
    while True:  # every run grows one unit at a time, so close runs meet before they spread
        grown = [bodies.grown(run, runs[index - 1] if index else None,
                              runs[index + 1] if index + 1 < len(runs) else None)
                 for index, run in enumerate(runs)]
        merged = _merged(grown)
        if [_key(run) for run in merged] == [_key(run) for run in runs]:
            break
        runs = merged
    if not all(bodies.fits(run) for run in runs):
        raise ValueError("an empty body has no replacements that stand once in it")
    edits = [{"old": bodies.old(run), "new": bodies.new(run)} for run in runs]
    if applied(before, edits) != after:
        raise ValueError("the replacements do not turn the first body into the second")
    return edits


def applied(body: str, edits: Sequence[Mapping[str, str]]) -> str | None:
    """``body`` with ``edits`` made against it, or ``None`` when one is not on it exactly once
    or two touch the same text."""
    found = [locate(body, edit) for edit in edits]
    if any(place is None for place in found) or any(touching(found)):
        return None
    return spliced(body, [place for place in found if isinstance(place, Located)])


def reversed_edits(edits: Sequence[Mapping[str, str]]) -> list[Edit]:
    """The replacements that undo ``edits``: each ``new`` back to its ``old``."""
    return [{"old": edit["new"], "new": edit["old"]} for edit in edits]
