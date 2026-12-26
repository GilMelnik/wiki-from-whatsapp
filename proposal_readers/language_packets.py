"""What the readers are shown of a page's language edits (step 11).

The article as the edits were proposed on it (footnote definitions left out) and, for every edit:
its id, its kind and the editor's reason, OLD, NEW, the paragraph it stands in with the OLD text
between ``⟦`` and ``⟧``, the touched sentences as they read after the edit, and the claims behind
the marks of those sentences with their dates and how many members back or oppose each.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from page_engine.fixes.language import edit_group, touched
from page_engine.model.checks import CITATION, prose_words
from page_engine.model.edits import Span, locate, spliced
from proposal_readers.kind import Packet
from proposal_readers.panel import StageError

OPEN, CLOSE = "⟦", "⟧"
_BLANK = re.compile(r"\n[ \t]*\n")


def claim_line(record: Mapping[str, Any] | None, claim_id: str) -> str:
    """One claim as a line: its id, when it was said, how many members back or oppose it."""
    if not record:
        return f"- {claim_id}: (claim text not found)"
    when = record.get("first") or "no date"
    if record.get("last") and record.get("last") != record.get("first"):
        when += f" to {record['last']}"
    return (f"- {claim_id} ({when}; {record.get('supporters', 0)} for, "
            f"{record.get('opposers', 0)} against): {record.get('text', '')}")


def _paragraph(body: str, start: int, end: int) -> Span:
    """The span of the block (between blank lines) that ``body[start:end]`` stands in."""
    left = max((match.end() for match in _BLANK.finditer(body, 0, start)), default=0)
    following = _BLANK.search(body, end)
    return left, following.start() if following else len(body.rstrip())


def _statement(body: str, sentences: Sequence[Span], edit_end: int, paragraph_end: int) -> Span:
    """From the first of the touched ``sentences`` to the end of the reference marks that close
    the statement an edit ending at ``edit_end`` stands in: the touched sentences when a mark
    follows the edit inside them, else on to the first run of marks after them in the paragraph
    (a web address or an abbreviation can end a "sentence" before its marks)."""
    start = sentences[0][0] if sentences else edit_end
    end = sentences[-1][1] if sentences else edit_end
    if CITATION.search(body, edit_end, end):
        return start, end
    following = CITATION.search(body, end, paragraph_end)
    while following is not None:
        end = following.end()
        following = CITATION.match(body, end, paragraph_end)
    return start, end


def edit_item(page_id: str, body: str, edit: Mapping[str, Any],
              claims: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """An edit as an item of the round (``claims``: the page's claim records by id)."""
    place = locate(body, edit)
    if place is None:
        raise StageError(f"{edit['id']}: its old text is not on the page exactly once")
    left, right = _paragraph(body, place.start, place.end)
    after_body = spliced(body, [place])
    after = touched(after_body, place.start, place.start + len(place.new))
    span = _statement(body, touched(body, place.start, place.end), place.end, right)
    cited = sorted({match.group(1) for match in CITATION.finditer(body, *span)})
    paragraph = (body[left:place.start] + OPEN + body[place.start:place.end] + CLOSE
                 + body[place.end:right])
    return {"page": page_id, "kind": edit["kind"], "group": edit_group(edit), "why": edit["why"],
            "old": edit["old"], "new": edit["new"], "warning": edit.get("warning"),
            "paragraph": paragraph.strip(),
            "after": " ".join(after_body[start:end] for start, end in after), "claims": cited,
            "claim_lines": [claim_line(claims.get(claim_id), claim_id) for claim_id in cited]}


def _edit_lines(edit_id: str, item: Mapping[str, Any]) -> list[str]:
    lines = [f"### Edit {edit_id}", "",
             f"Kind: {item['kind']} ({item['group']}). The editor's reason: {item['why']}", "",
             "OLD:", item["old"], "", "NEW:", item["new"] or "(nothing: deleted)", ""]
    if item["warning"]:
        lines += ["Code's warning: the same numbers stand in another order in NEW "
                  f"({item['warning']['old']} -> {item['warning']['new']}).", ""]
    return [*lines, f"The paragraph as it stands, the OLD text between {OPEN} and {CLOSE}:",
            item["paragraph"], "", "The touched sentence(s) after the edit:", item["after"], "",
            "Claims behind the marks of the touched sentence(s):", *item["claim_lines"], ""]


def language_packet(page_id: str, body: str, edits: Sequence[Mapping[str, Any]],
                    claims: Mapping[str, Mapping[str, Any]]) -> Packet:
    """The packet of a page (``body``: without footnote definitions)."""
    items = {edit["id"]: edit_item(page_id, body, edit, claims) for edit in edits}
    lines = [f"# Language edits proposed for the page {page_id}", "",
             *(line for edit_id, item in items.items() for line in _edit_lines(edit_id, item))]
    return Packet(page_id, body, "\n".join(lines), items, prose_words(body))


def near(paragraph: str, around: int) -> str:
    """``paragraph`` cut to ``around`` characters on each side of its marked OLD text."""
    start, end = paragraph.index(OPEN), paragraph.index(CLOSE) + 1
    left, right = max(0, start - around), min(len(paragraph), end + around)
    return ("… " if left else "") + paragraph[left:right] + (" …" if right < len(paragraph) else "")
