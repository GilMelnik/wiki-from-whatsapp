"""Whether a page's text names an entity: the one rule behind a page's ``entities`` list (step
8's front matter, step 10 after a language edit, step 11 when it publishes) and the pages of an
entity tag (``step_11_site.entity_tags``). The owner's rule: a page lists a name, and counts for
an entity's tag, only when its final text holds that name or one of the entity's aliases.

The text is what a reader sees: the body without stored reference definitions and without
marks, each wiki link as its visible text (``link_text``: its own text, else the title of the
planned page or label it points to; a link's target id never counts, not even for a link to
nothing planned), headings included.

A name is held when its words appear in the text in order and next to each other, as whole
words. Both sides go through step 4's ``normalize_name`` (case, niqqud, Hebrew final letters,
punctuation and a leading title do not matter); a word is then a run of letters and digits. The
first word in the text may carry ONE Hebrew prefix of ``mcp.search.hebrew_prefixes`` (the list
holds the combined prefixes, such as ``ושב``, as prefixes of their own) when at least
``min_stem_length`` letters are left (``prefix_stems``); the following words must be equal. A
name shorter than ``min_stem_length`` characters (normalised) is never held: such an entity
counts only through a longer name of its own.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from step_4_entities.normalize import normalize_name
from step_8_write_pages.checks import plain, strip_definitions
from utils.config import section
from utils.wiki_links import WikiLink

SEARCH_CONFIG = section("mcp")["search"]
_WORD = re.compile(r"\w+")


def prefix_stems(word: str) -> set[str]:
    """The word and its stems without one Hebrew prefix (keeping ``min_stem_length`` letters)."""
    stem = SEARCH_CONFIG["min_stem_length"]
    return {word, *(word[len(prefix):] for prefix in SEARCH_CONFIG["hebrew_prefixes"]
                    if word.startswith(prefix) and len(word) - len(prefix) >= stem)}


def link_text(link: WikiLink, plan: Mapping[str, Any]) -> str | None:
    """What a reader sees of a wiki link: its own text, else the title of the planned page or
    label it points to (``None``: neither)."""
    planned = plan["labels" if link.kind == "label" else "pages"].get(link.target)
    return link.text or (planned["title_he"] if planned else None)


def _words(text: str) -> tuple[str, ...]:
    return tuple(_WORD.findall(normalize_name(text)))


class TextNames:
    """The words of one page's text as a reader sees it (``body`` with ``plan``'s titles for
    links), to tell which names it holds (the rule in the module docstring)."""

    def __init__(self, body: str, plan: Mapping[str, Any]) -> None:
        self._words = _words(plain(strip_definitions(body), lambda link: link_text(link, plan) or ""))
        self._starts: dict[str, list[int]] = {}
        for index, word in enumerate(self._words):
            for stem in prefix_stems(word):
                self._starts.setdefault(stem, []).append(index)
        self._held: dict[str, bool] = {}

    def _holds(self, name: str) -> bool:
        words = _words(name)
        if not words or len(" ".join(words)) < SEARCH_CONFIG["min_stem_length"]:
            return False
        rest = words[1:]
        return any(self._words[start + 1:start + len(words)] == rest
                   for start in self._starts.get(words[0], ()))

    def holds(self, names: Iterable[str]) -> bool:
        """Whether the text holds one of ``names`` (an entity's canonical name and aliases)."""
        for name in names:
            if name not in self._held:
                self._held[name] = self._holds(name)
            if self._held[name]:
                return True
        return False
