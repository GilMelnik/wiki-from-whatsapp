"""What the readers are shown of a page's proposed fixes (steps 8 and 9), and of the wiki.

``page_titles``: every page's id, title and description, once before the pages of a group. Per
page (``FixPacket``): the article as the fixes are checked on it (the body of ``fix.base_page``,
so a piece a reader copies from it is found on the page); the fixes as text (the editor's reason, a
CODE FLAG when the fix cannot be accepted as it is, its edits, joins, new points and left-out
claims, and every claim it cites, NEW when it arrived with the page's latest ask); and the same
fixes for a machine (``MACHINE_FIELDS``).
"""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from page_engine.fixes.fix import named_claims
from page_engine.model.checks import cited_ids, prose_words
from proposal_readers.kind import Packet, Part

MACHINE_FIELDS = ("id", "edits", "accounts_for", "new_claims_marked", "code_flag")


@dataclass(frozen=True)
class FixPacket(Packet):
    """A page's packet (``edits``: its fixes as text) with its fixes for a machine
    (``machine``: JSON)."""

    machine: str

    def parts(self) -> list[Part]:
        return [Part("article", "page.md", self.article), Part("fixes", "fixes.md", self.edits),
                Part("fixes_json", "fixes.json", self.machine)]


def page_titles(plan: Mapping[str, Any]) -> str:
    """Every page of the plan as ``id | title | what it holds``."""
    return "\n".join(["# The wiki's pages: id | title | what it holds", "",
                      *(f"- `{page_id}` | {page['title_he']} | {page['description']}"
                        for page_id, page in sorted(plan["pages"].items()))])


def _claim_line(claim_id: str, claim: Mapping[str, Any] | None, new: Collection[str]) -> str:
    """One cited claim: NEW or older, its stance, who backs it, when it was said, its text."""
    if claim is None:
        return f"  {claim_id}: (not among the claims now)"
    first, last = claim["first_date"][:7], claim["last_date"][:7]
    said = first if first == last else f"{first} to {last}"
    return (f"  {claim_id} [{'NEW' if claim_id in new else 'older'}; {claim['stance']}; backed by "
            f"{claim['supporter_count']}, disputed by {claim['opposer_count']}; said {said}]: "
            f"{claim['claim_text']}")


def _fix_text(fix: Mapping[str, Any], claims: Mapping[str, Mapping[str, Any]],
              new: Collection[str]) -> str:
    """A fix with the claims it cites, for reading."""
    lines = [f"=== FIX {fix['id']}", f"WHY (the editor model's own words): {fix['why']}"]
    if fix["problem"]:
        lines.append(f"CODE FLAG (the fix cannot be accepted as it is): {fix['problem']}")
    cited: list[str] = []
    for number, edit in enumerate(fix["edits"], start=1):
        lines += [f"--- edit {number} OLD:", edit["old"], f"--- edit {number} NEW:", edit["new"]]
        cited += cited_ids(edit["old"]) + cited_ids(edit["new"])
    for join in fix["joins"]:
        lines.append(f"JOIN: {join['claim']} joins the point of {join['to']}")
        cited += [join["claim"], join["to"]]
    for point in fix["points"]:
        lines.append(f"NEW POINT ({point['kind']}): {point['statement']} | claims "
                     f"{point['claims']}")
        cited += point["claims"]
    for entry in fix["left_out"]:
        lines.append(f"LEFT OUT: {entry['claim']} ({entry['reason']})")
        cited.append(entry["claim"])
    lines.append("CLAIMS CITED (NEW = arrived with this update; older = was on the page before):")
    lines += [_claim_line(claim_id, claims.get(claim_id), new)
              for claim_id in dict.fromkeys(cited)]
    return "\n".join(lines)


def _fix_item(page_id: str, fix: Mapping[str, Any], claims: Mapping[str, Mapping[str, Any]],
              new: Collection[str]) -> dict[str, Any]:
    """A fix as an item of the round: its page, its text and its ``MACHINE_FIELDS``."""
    marked = [claim_id for edit in fix["edits"] for claim_id in cited_ids(edit["new"])
              if claim_id in new and claim_id not in cited_ids(edit["old"])]
    return {"page": page_id, "text": _fix_text(fix, claims, new), "id": fix["id"],
            "edits": fix["edits"], "accounts_for": named_claims(fix),
            "new_claims_marked": list(dict.fromkeys(marked)), "code_flag": fix["problem"]}


def fix_packet(page_id: str, body: str, fixes: Sequence[Mapping[str, Any]],
               claims: Mapping[str, Mapping[str, Any]], new: Collection[str]) -> FixPacket:
    """The packet of a page (``body``: as the fixes are checked on it; ``claims``: the claim
    records by short id; ``new``: the claims that arrived with the page's latest ask)."""
    items = {fix["id"]: _fix_item(page_id, fix, claims, new) for fix in fixes}
    head = (f"PAGE {page_id}: {len(items)} proposed fixes; new claims of this update on the page: "
            f"{len(new)}")
    machine = [{key: item[key] for key in MACHINE_FIELDS} for item in items.values()]
    return FixPacket(page_id, body, "\n\n".join([head, *(item["text"] for item in items.values())]),
                     items, prose_words(body), json.dumps(machine, ensure_ascii=False, indent=2))


def suggestion_lines(suggestion: Mapping[str, Any], model_edits: Sequence[Mapping[str, str]]
                     ) -> list[str]:
    """A reader's version of a fix as the orchestrator reads it: its edits (an ``old`` that is
    the model's is only named) and where each claim goes."""
    olds = [edit["old"] for edit in model_edits]
    lines = []
    for number, edit in enumerate(suggestion["edits"], start=1):
        old = (f"= the model's edit {olds.index(edit['old']) + 1} OLD" if edit["old"] in olds
               else edit["old"])
        lines += [f"    edit {number} OLD: {old}", f"    edit {number} NEW: {edit['new']}"]
    placed = {"sentence": lambda entry: f"sentence «{entry.get('statement') or ''}»",
              "mark": lambda entry: f"mark->{entry.get('to')}",
              "left_out": lambda entry: f"left_out ({entry.get('reason')})"}
    return [*lines, "    claims: " + ("; ".join(f"{entry['claim']} {placed[entry['as']](entry)}"
                                               for entry in suggestion["claims"]) or "none")]
