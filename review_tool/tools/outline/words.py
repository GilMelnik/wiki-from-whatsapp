"""Words as the Outline's drawings compare them, and the rule against confetti: the model's
change of a proposal (``fix_highlights.marked_edit``) and a reviewer's version over it
(``version_highlights``) both use these, so the two drawings never disagree on what a word is.

UNITS (``tokens``): a reference mark, a wiki link, a markdown link, a bold or an italic pair is
one unit, a run of spaces is one, a run of letters (a word, with the geresh, gershayim, hyphen
or apostrophe inside it) is one, any other character is one. A drawing puts its marks only
between units, so no mark splits them; the one cut it may make inside a word is after the
Hebrew prefix letters a word gains or loses (``prefixed``: ``review.outline.word_prefixes``, the
letters that stand for a word of their own, as "and", "the" or "in"), so a word that only gains
one shows only that letter as put in.

NO CONFETTI (``word_pairs``): of two stretches of units, a run they share that holds more than
``review.outline.absorbed_words`` words is ALWAYS kept apart, shown once, however different the
rest of the stretches is; a shorter shared run between two changes (one or two words that recur,
spaces, punctuation) counts as changed, so everything taken out between two kept runs is one
run and everything put in is one. Two stretches are MOSTLY DIFFERENT when the words of all their
shared runs (counted before the absorbing) are fewer than ``review.outline.least_shared`` of the
shorter one's. That decides two things only: whether two lines are alike (below), and whether a
shorter shared run at the very start or end of both stretches is kept (not when mostly
different, so a version's woven stretch shows no lone shared space or full stop; the model's
change compares a line only after the start and end it shares, so this never touches it).

LINES (``line_pairs``): of two lists of lines, the lines that are the same, or ALIKE (the same
heading, list or quote markers, ``highlights.LINE_LEAD``, and not mostly different), paired in
order, the most shared words in all; only the lines between two same ones are compared with each
other.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from difflib import Match, SequenceMatcher

from review_tool.tools.outline.highlights import LINE_LEAD
from utils.config import section

_OUTLINE = section("review")["outline"]
ABSORBED = int(_OUTLINE["absorbed_words"])
LEAST_SHARED = float(_OUTLINE["least_shared"])
PREFIXES = frozenset(_OUTLINE["word_prefixes"])

_LETTERS = r"[\w\u0591-\u05C7]+"  # with Hebrew points and the maqaf
_TOKEN = re.compile(r"\[\^[^\]\s]+\]|\[\[[^\]\n]*\]\]|\[[^\]\n]+\]\([^)\s]+\)|\*\*.+?\*\*"
                    rf"|\*[^*\n]+\*|\s+|{_LETTERS}(?:['\"\u05F3\u05F4-]{_LETTERS})*|.")


def tokens(text: str) -> list[str]:
    """``text`` as units (see the module docstring); joined, they are ``text``."""
    return _TOKEN.findall(text)


def prefixed(word: str, longer: str) -> bool:
    """Whether ``longer`` is the word ``word`` with Hebrew prefix letters before it."""
    gained = longer[:len(longer) - len(word)]
    return (bool(gained) and len(word) > 1 and longer.endswith(word) and word[:1].isalpha()
            and all(letter in PREFIXES for letter in gained))


def _is_word(unit: str) -> bool:
    """Whether a unit is a word (holds a letter or a digit)."""
    return any(char.isalnum() for char in unit)


def _words(units: Sequence[str]) -> int:
    """How many of the units are words."""
    return sum(map(_is_word, units))


def _shared_runs(ours: Sequence[str], theirs: Sequence[str]) -> list[Match]:
    """The runs of units ``ours`` and ``theirs`` share, in order."""
    return [block for block in SequenceMatcher(None, ours, theirs, autojunk=False)
            .get_matching_blocks() if block.size]


def _least(ours: Sequence[str], theirs: Sequence[str]) -> float:
    """How many words two stretches must share not to be mostly different."""
    return LEAST_SHARED * min(_words(ours), _words(theirs))


def _kept(ours: Sequence[str], theirs: Sequence[str], runs: Sequence[Match]
          ) -> list[tuple[int, int]]:
    """The units of the shared ``runs`` that stay apart from the change (see the module
    docstring: no confetti), paired in order."""
    end = (len(ours), len(theirs))
    alike = sum(_words(ours[run.a:run.a + run.size]) for run in runs) >= _least(ours, theirs)
    return [(run.a + step, run.b + step) for run in runs
            if _words(ours[run.a:run.a + run.size]) > ABSORBED or alike and (
                (run.a, run.b) == (0, 0) or (run.a + run.size, run.b + run.size) == end)
            for step in range(run.size)]


def word_pairs(ours: Sequence[str], theirs: Sequence[str]) -> list[tuple[int, int]]:
    """The units of ``ours`` and ``theirs`` that stay, paired in order (see the module
    docstring: no confetti; a long shared run stays however different the rest is)."""
    return _kept(ours, theirs, _shared_runs(ours, theirs))


def _alike(one: str, other: str) -> int:
    """How many words two lines share when they are alike (the same markers, and not mostly
    different: ``review.outline.least_shared``), counted in the runs ``word_pairs`` keeps;
    else 0."""
    lead, other_lead = LINE_LEAD.match(one).end(), LINE_LEAD.match(other).end()
    if one[:lead] != other[:other_lead]:
        return 0
    ours, theirs = tokens(one[lead:]), tokens(other[other_lead:])
    least = _least(ours, theirs)
    common = Counter(filter(_is_word, ours)) & Counter(theirs)
    if sum(common.values()) < least:
        return 0  # they cannot share more words in runs than these
    runs = _shared_runs(ours, theirs)
    if sum(_words(ours[run.a:run.a + run.size]) for run in runs) < least:
        return 0
    return _words([ours[at] for at, _ in _kept(ours, theirs, runs)])


def _alike_pairs(ours: Sequence[str], theirs: Sequence[str], mine: range, others: range
                 ) -> list[tuple[int, int]]:
    """The lines of ``ours[mine]`` and ``theirs[others]`` paired in order, the most shared
    words in all."""
    best = {(len(mine), at): (0, ()) for at in range(len(others) + 1)}
    best.update({(at, len(others)): (0, ()) for at in range(len(mine) + 1)})
    for one in reversed(range(len(mine))):
        for other in reversed(range(len(others))):
            options = [best[one + 1, other], best[one, other + 1]]
            shared = _alike(ours[mine[one]], theirs[others[other]])
            if shared:
                score, pairs = best[one + 1, other + 1]
                options.append((score + shared, ((mine[one], others[other]), *pairs)))
            best[one, other] = max(options, key=lambda option: option[0])
    return list(best[0, 0][1])


def line_pairs(ours: Sequence[str], theirs: Sequence[str]) -> list[tuple[int, int]]:
    """The lines of ``ours`` and ``theirs`` that are the same or alike, paired in order."""
    pairs: list[tuple[int, int]] = []
    for tag, one, one_end, other, other_end in SequenceMatcher(
            None, ours, theirs, autojunk=False).get_opcodes():
        if tag == "equal":
            pairs += zip(range(one, one_end), range(other, other_end))
        elif tag == "replace":
            pairs += _alike_pairs(ours, theirs, range(one, one_end), range(other, other_end))
    return pairs
