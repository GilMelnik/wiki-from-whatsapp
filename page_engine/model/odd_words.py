"""Words that are not words: letters of two alphabets in one word, or a digit inside a Hebrew word.

A model that writes Hebrew now and then slips a letter of another alphabet into a word (a
Hebrew word with two Latin letters in its middle: the owner's find of 2026-12-12), and nothing
but reading catches it. ``odd_words`` lists such words of a text, each once, in their order.

A WORD is a run of letters, digits and combining marks (vowel points); anything else ends it: a
space, a hyphen, a maqaf, a quote mark, a slash, a dot. So a Hebrew prefix joined to a Latin
name or to a number by a hyphen, a hyphenated Latin name and a Hebrew abbreviation with
gershayim are words of one alphabet each. A word is odd when

- its letters come from more than one of the alphabets of ``pages.odd_words.alphabets`` (the
  first word of a letter's Unicode name: ``HEBREW``, ``LATIN``, ...; a letter of an alphabet
  that is not listed, such as a Greek letter used as a symbol, is not counted), or
- it holds a letter of ``pages.odd_words.no_digit_inside`` (Hebrew) and a digit that stands
  after its first letter and before its last (a prefix glued to a year, or a section number
  with a letter after it, pass: their digits stand at an end).

A name in Latin letters with a digit inside (a gene, a form number, a web address, a claim's
short id) is a real name and passes.
"""

from __future__ import annotations

import unicodedata
from itertools import groupby

from utils.config import section

_CONFIG = section("pages")["odd_words"]
ALPHABETS = frozenset(_CONFIG["alphabets"])
NO_DIGIT_INSIDE = frozenset(_CONFIG["no_digit_inside"])


def _in_word(char: str) -> bool:
    return char.isalnum() or unicodedata.category(char).startswith("M")


def _alphabets(word: str) -> set[str]:
    """The listed alphabets the letters of ``word`` come from."""
    names = (unicodedata.name(char, "").partition(" ")[0] for char in word if char.isalpha())
    return {name for name in names if name in ALPHABETS}


def _digit_inside(word: str) -> bool:
    letters = [index for index, char in enumerate(word) if char.isalpha()]
    return any(char.isdigit() for char in word[letters[0]:letters[-1]])


def is_odd(word: str) -> bool:
    """Whether ``word`` (one run of letters, digits and marks) is odd (see the module)."""
    found = _alphabets(word)
    return len(found) > 1 or (bool(found & NO_DIGIT_INSIDE) and _digit_inside(word))


def odd_words(text: str) -> list[str]:
    """The odd words of ``text``, each once, in the order they first stand in it."""
    words = ("".join(run) for in_word, run in groupby(text, key=_in_word) if in_word)
    return list(dict.fromkeys(word for word in words if is_odd(word)))
