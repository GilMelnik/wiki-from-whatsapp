"""References in words between the plan's pages, and the ones a change would leave pointing
nowhere (a warning of the proposed changes, never a refusal).

A page's scope (or short description) points to another page by quoting it, for example
``(ראו ״צפון קפריסין״)``: usually with the start of the other page's title, sometimes with the
part of the title before its colon. Every quoted span counts as a possible reference; one
matches a page when the page's title starts with it, up to a word's end (so the whole title
and the part before its colon match too).

Hebrew uses the same mark (gershayim, ״, or a plain ``"``) for quotes and inside abbreviations
(``חו״ל``, ``ארה"ב``): a mark opens a quote only when no letter comes right before it (or one
letter prefix such as ``ו`` or ``ל``, itself after a non-letter), and closes one only when no
letter comes right after it. Not seen: a reference without quotes, and ``ראו העמוד בשם זה``
("see the page of this name"), which names its page by the words before it.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

OPENING = "״\"“"
CLOSING = "״\"”"
# One-letter Hebrew prefixes that may sit before an opening quote (ו״א״, ל״ב״).
PREFIXES = "ובלהמשכ"
# Where a reference is looked for, per page.
TEXT_FIELDS = ("scope", "description")


def _letter(text: str, index: int) -> bool:
    """A letter or a digit at ``index`` (``False`` outside the text)."""

    return 0 <= index < len(text) and text[index].isalnum()


def _opens(text: str, index: int) -> bool:
    if text[index] not in OPENING or not _letter(text, index + 1):
        return False
    if not _letter(text, index - 1):
        return True
    return text[index - 1] in PREFIXES and not _letter(text, index - 2)


def _closes(text: str, index: int) -> bool:
    return text[index] in CLOSING and _letter(text, index - 1) and not _letter(text, index + 1)


def quoted_spans(text: str) -> list[str]:
    """The quoted spans of ``text``, in order (marks inside words are not quotes)."""

    spans: list[str] = []
    index = 0
    while index < len(text):
        if _opens(text, index):
            end = next((j for j in range(index + 1, len(text)) if _closes(text, j)), None)
            if end is not None and "\n" not in text[index:end]:
                spans.append(text[index + 1:end])
                index = end
        index += 1
    return spans


def normalized(text: str) -> str:
    """For comparing: plain quote marks as Hebrew ones, single spaces, no outer spaces."""

    return " ".join(text.replace('"', "״").replace("'", "׳").split())


def matches(reference: str, title: str) -> bool:
    """Whether ``reference`` names a page titled ``title``: the title, or its start up to a
    word's end (the part before its colon is one)."""

    ref, full = normalized(reference), normalized(title)
    return bool(ref) and full.startswith(ref) and not _letter(full, len(ref))


def pages_named(reference: str, pages: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """The ids of the pages ``reference`` matches."""

    return [page_id for page_id, page in pages.items() if matches(reference, page["title_he"])]


@dataclass(frozen=True)
class Reference:
    page_id: str
    field: str
    text: str


def references(plan: Mapping[str, Any]) -> Iterator[Reference]:
    """Every quoted span in every page's scope and description."""

    for page_id, page in plan["pages"].items():
        for field in TEXT_FIELDS:
            for text in quoted_spans(page[field]):
                yield Reference(page_id, field, text)


def broken_references(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The references of ``after`` that match no page of ``after`` but did match one of
    ``before`` (the change leaves them pointing nowhere), with the page that holds them and
    the pages they matched before."""

    found = []
    for ref in references(after):
        matched_before = pages_named(ref.text, before["pages"])
        if matched_before and not pages_named(ref.text, after["pages"]):
            found.append({
                "page_id": ref.page_id,
                "page_title": after["pages"][ref.page_id]["title_he"],
                "field": ref.field,
                "reference": ref.text,
                "matched_before": [{"id": page_id, "title_he": before["pages"][page_id]["title_he"]}
                                   for page_id in matched_before],
            })
    return found


def refers_to(page: Mapping[str, Any], titles: Mapping[str, str]) -> bool:
    """Whether a page's scope or description quotes any of ``titles`` (``{id: title}``)."""

    return any(matches(text, title)
               for field in TEXT_FIELDS for text in quoted_spans(page[field])
               for title in titles.values())
