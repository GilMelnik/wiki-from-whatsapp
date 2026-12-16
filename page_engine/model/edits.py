"""A model's ``{old, new}`` edits on a page body: the one mechanism every user of them shares.

An EDIT replaces ``old``, a piece of the body copied exactly, by ``new`` (``EDIT_SCHEMA``); an
empty ``new`` deletes. An edit is LOCATED in a text when its ``old`` occurs there exactly once
(``find_once``; an empty ``old`` never is), and two edits TOUCH the same text when their spans
overlap (``touches``). Edits are applied in one of two ways:

- against the body before them: every ``old`` is looked up in that same body (``locate``), the
  edits' spans are compared there (``touching``) and the edits are made together, from the
  last to the first (``spliced``, whose ``join`` may close up where a deletion was made). The
  fixes (``page_engine.fixes.fix``) are applied so, and the Outline tool draws a fix by the
  same answer (``review_tool.tools.outline.fix_highlights``);
- one after another (``RunningBody``): each ``old`` is looked up in the body as the edits
  before it left it, and the spans of the replacements made so far are kept where they now
  stand. The second ask (``step_8_write_pages.second_ask``) applies its edits so, and step 10
  keeps the language edits it proposes so (``page_engine.fixes.language``).

What becomes of an edit that is not located or touches another is the caller's policy, not
this module's: a fix is refused whole, the second ask skips and counts it, a language edit is
dropped with a reason.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass

from page_engine.model.rules import object_schema

EDIT_SCHEMA = object_schema({"old": {"type": "string"}, "new": {"type": "string"}})
Span = tuple[int, int]
Join = Callable[[str, str, str], str]  # (text before, new, text after) -> the joined text


def find_once(text: str, old: str) -> int | None:
    """Where ``old`` starts when it occurs exactly once in ``text`` (overlapping occurrences
    counted), else None."""
    start = text.find(old)
    return start if old and start >= 0 and text.find(old, start + 1) < 0 else None


def touches(start: int, end: int, span: Span) -> bool:
    """Whether the text ``[start, end)`` overlaps ``span`` (an empty span, where a deletion
    was made: whether it lies strictly inside)."""
    left, right = span
    return start < right and left < end if left < right else start < left < end


@dataclass(frozen=True)
class Located:
    """An edit located in a text: ``text[start:end]`` is its ``old``; ``new`` replaces it."""

    start: int
    end: int
    new: str


def locate(text: str, edit: Mapping[str, str]) -> Located | None:
    """``edit`` located in ``text`` (``find_once``), or None."""
    start = find_once(text, edit["old"])
    return None if start is None else Located(start, start + len(edit["old"]), edit["new"])


def touching(found: Sequence[Located | None]) -> list[bool]:
    """For each edit located in one text (``None``: not located), whether it touches the text
    of an edit located before it."""
    return [place is not None and any(
        other is not None and touches(place.start, place.end, (other.start, other.end))
        for other in found[:index]) for index, place in enumerate(found)]


def _concatenated(left: str, new: str, right: str) -> str:
    return left + new + right


def spliced(text: str, found: Iterable[Located], join: Join = _concatenated) -> str:
    """``text`` with the edits ``found`` in it (no two touching) made from the last to the
    first, each as ``join(the text before it, its new, the text after it as already edited)``."""
    for place in sorted(found, key=lambda place: place.start, reverse=True):
        text = join(text[:place.start], place.new, text[place.end:])
    return text


class RunningBody:
    """A body edited one edit after another: ``locate`` looks an edit up in ``body`` as it
    stands, ``apply`` makes a located edit there; ``spans`` are the replacements made so far,
    where they stand in ``body`` now."""

    def __init__(self, body: str) -> None:
        self.body = body
        self.spans: list[Span] = []

    def locate(self, edit: Mapping[str, str]) -> Located | None:
        return locate(self.body, edit)

    def touches_applied(self, place: Located) -> bool:
        """Whether ``place`` touches the text of a replacement already made."""
        return any(touches(place.start, place.end, span) for span in self.spans)

    def apply(self, place: Located) -> None:
        """Make the edit located at ``place`` in ``body``."""
        shift = len(place.new) - (place.end - place.start)
        self.spans = [(left + shift, right + shift) if left >= place.end else (left, right)
                      for left, right in self.spans] + [(place.start, place.start + len(place.new))]
        self.body = spliced(self.body, [place])
