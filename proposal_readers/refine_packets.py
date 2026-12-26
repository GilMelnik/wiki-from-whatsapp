"""What the readers are shown of a page's refined sections (step 10's tightening edits).

The article as the edits apply to it and, section by section, every edit: its id
``<page id>:<n>`` (``n`` counts the edits of the page's still-proposed sections in order), the
model's kind and reason, OLD, NEW and the claims behind the marks of both with their dates and how
many members back or oppose each; then the claims the section's edits leave out.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from page_engine.model.checks import cited_ids, prose_words
from proposal_readers.kind import Packet
from proposal_readers.language_packets import claim_line
from proposal_readers.panel import StageError
from step_10_refine.refiner import KINDS

# A section's ``why`` holds ``(<kind>) <why>`` of each of its edits (``step_10_refine.tighten``).
_KIND = re.compile(rf"\(({'|'.join(KINDS)})\) ")


def reasons_of(proposal: Mapping[str, Any]) -> list[tuple[str, str]]:
    """``(kind, why)`` of each edit of a refined section, from its ``why``."""
    parts = _KIND.split(proposal["why"])
    found = [(kind, why.strip()) for kind, why in zip(parts[1::2], parts[2::2])]
    if len(found) != len(proposal["edits"]):
        raise StageError(f"{proposal['id']}: {len(found)} reasons for {len(proposal['edits'])} "
                         "edits")
    return found


def _edit_lines(item_id: str, item: Mapping[str, Any],
                claims: Mapping[str, Mapping[str, Any]]) -> list[str]:
    cited = sorted(set(cited_ids(item["old"] + item["new"])))
    return [f"### Edit {item_id}", "", f"The model's reason ({item['kind']}): {item['why']}", "",
            "OLD:", item["old"], "", "NEW:",
            item["new"] or "(nothing: the old text is deleted)", "",
            "Claims behind the marks of this edit:",
            *(claim_line(claims.get(claim_id), claim_id) for claim_id in cited), ""]


def _left_out_line(entry: Mapping[str, Any], claims: Mapping[str, Mapping[str, Any]]) -> str:
    claim = claim_line(claims.get(entry["claim"]), entry["claim"]).removeprefix("- ")
    return (f"Left out by this section's edits ({entry['reason']}: {entry.get('why', '')}): "
            f"{claim}")


def refine_packet(page_id: str, body: str, proposals: Sequence[Mapping[str, Any]],
                  claims: Mapping[str, Mapping[str, Any]]) -> Packet:
    """The packet of a page (``body``: as its sections are checked on it; ``claims``: its claim
    records by id). An item is one edit: ``{page, proposal, index, kind, why, old, new}``."""
    items: dict[str, dict[str, Any]] = {}
    lines = [f"# Edits proposed for the page {page_id}", ""]
    for proposal in proposals:
        lines += [f"## Section: {proposal['heading'] or '(the page opening)'}", ""]
        for index, (edit, (kind, why)) in enumerate(zip(proposal["edits"], reasons_of(proposal))):
            item_id = f"{page_id}:{len(items) + 1}"
            items[item_id] = {"page": page_id, "proposal": proposal["id"], "index": index,
                              "kind": kind, "why": why, "old": edit["old"], "new": edit["new"]}
            lines += _edit_lines(item_id, items[item_id], claims)
        for entry in proposal["left_out"]:
            lines += [_left_out_line(entry, claims), ""]
    return Packet(page_id, body, "\n".join(lines), items, prose_words(body))
