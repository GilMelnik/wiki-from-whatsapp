"""The WARNINGS of a refined section (task 120; kept for step 10's tightening edits, task 125,
``step_10_refine.tighten``): short English lines for the owner, stored with the proposal, when

- a contact detail (a phone number, an e-mail or a web address) or a link target stands in the
  section now and nowhere on the page once every proposal of the page is applied;
- the new text has sentences without a reference mark that the section does not have now,
  word for word (``new_unmarked``: a sentence that ends with a link, a pointer, and one that
  ends with a colon, which opens a list, aside; a dot, question or exclamation mark inside an
  e-mail or web address ends no sentence here, ``unmarked``); the line quotes the first words
  of each (``refine.quoted_words``);
- the new text is longer than the section now (in words);
- a claim is left out with no reason text.

``new_unmarked`` also drops a tightening edit whose sentences state something with no mark.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from page_engine.fixes.refine import link_targets
from page_engine.model.checks import CITATION, prose_words, sentences
from step_10_refine.refiner import REFINE_CONFIG
from utils.wiki_links import find_wiki_links

_CONTACT = re.compile(r"https?://\S+|www\.\S+|[\w.+-]+@[\w-]+\.[\w.-]+|\+?\d[\d \-()]{7,}\d")
_PHONE_DIGITS = 9
_TRAILING = ".,:;)"
# What may follow a pointer's link at the end of its sentence: punctuation and closing brackets.
_AFTER_POINTER = ".,:;!?)]}»\"' \t"
# A sentence's end mark inside an address (followed by a letter or digit) and its stand-in while
# the text is cut into sentences (``unmarked``).
_INNER_END = re.compile(r"[.!?](?=\w)")
_HIDE = str.maketrans(".!?", "\x01\x02\x03")
_SHOW = str.maketrans("\x01\x02\x03", ".!?")


def contacts(text: str) -> set[str]:
    """The web and e-mail addresses and phone numbers (nine digits or more) of ``text``."""
    found = {match.rstrip(_TRAILING) for match in _CONTACT.findall(CITATION.sub(" ", text))}
    return {item for item in found
            if not item[:1].isdigit() and not item.startswith("+")
            or sum(char.isdigit() for char in item) >= _PHONE_DIGITS}


def unmarked(text: str) -> list[str]:
    """The sentences of ``text`` (headings aside) that carry no reference mark, cut as
    ``checks.sentences`` cuts them except that an end mark inside an e-mail or web address
    (``_CONTACT``) ends no sentence; each as it is written."""
    hidden = _CONTACT.sub(lambda match: _INNER_END.sub(
        lambda end: end.group(0).translate(_HIDE), match.group(0)), text)
    return [sentence.translate(_SHOW) for sentence in sentences(hidden)
            if not sentence.startswith("#") and not CITATION.search(sentence)]


def pointer(sentence: str) -> bool:
    """Whether ``sentence`` ends with a wiki link (punctuation and closing brackets after it
    aside): it sends the reader to another page."""
    links = find_wiki_links(sentence)
    return bool(links) and not sentence[links[-1].end:].strip(_AFTER_POINTER)


def new_unmarked(old: str, new: str) -> list[str]:
    """The sentences of ``new`` without a reference mark (``unmarked``) that are not, word
    for word, a sentence without one of ``old``, a pointer (``pointer``) and a sentence that
    ends with a colon (it opens a list) aside. A sentence with a link elsewhere is named."""
    kept = set(unmarked(old))
    return [sentence for sentence in unmarked(new)
            if sentence not in kept and not pointer(sentence) and not sentence.endswith(":")]


def first_words(sentence: str) -> str:
    """The sentence's first ``refine.quoted_words`` words in «», with "…" when it has more."""
    words = sentence.split()
    size = REFINE_CONFIG["quoted_words"]
    return f"«{' '.join(words[:size])}{' …' if len(words) > size else ''}»"


def section_warnings(text: Mapping[str, str], applied: str,
                     left_out: Sequence[Mapping[str, str]]) -> list[str]:
    """The warnings of the module docstring for a section: ``text`` is the section as it
    stands (``old``) and with its proposal made (``new``), ``applied`` the page with every
    proposal of the page applied, ``left_out`` the proposal's claims left out."""
    old, new = text["old"], text["new"]
    found = []
    lost = sorted((contacts(old) | link_targets(old)) - (contacts(applied) | link_targets(applied)))
    if lost:
        found.append("It takes out what no other place of the page holds once every refined "
                     "section is applied: " + ", ".join(f"«{item}»" for item in lost) + ".")
    bare = new_unmarked(old, new)
    if bare:
        found.append("These sentences are new and carry no reference mark: "
                     + "; ".join(first_words(sentence) for sentence in bare) + ".")
    if prose_words(new) > prose_words(old):
        found.append(f"It is longer than the section now ({prose_words(new)} words; "
                     f"{prose_words(old)} now).")
    found += [f"The model leaves out {entry['claim']} with no reason text."
              for entry in left_out if not entry["why"].strip()]
    return found
