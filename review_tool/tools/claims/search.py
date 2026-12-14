"""The Claims tool's search: claims by their short ids, or by their text and entity names.

A query that is nothing but claim short ids (``g-1a2b3c4d``; also without the prefix, in any
case, several of them separated by spaces, commas, semicolons or new lines, each perhaps in
quotes, backticks or brackets as the orchestrator's reports write them) finds those claims, in
the order given, the claims the repair dropped too; the ids no claim has are listed as
``missing``. Any other query searches the claim records' text and entity names the way the
Plan tool's claim lists do (``assignment_views.claim_matches``), one page at a time, in the
claims file's order.

"Changed by the last update" (``updated``): the claims that rest on a message the last update
brought (``update_run.last_update``), narrowed by a text query when there is one (an empty
query then lists them all); a search by short ids is not narrowed. Every item says whether it
is such a claim (``update``: ``["new"]`` or ``[]``).
"""

from __future__ import annotations

import re
from typing import Any

from review_tool.tools.plan.assignment_views import claim_matches
from review_tool.tools.plan.conversation import ClaimConversation
from review_tool.tools.plan.store import ItemNotFound
from review_tool.tools.plan.views import claim_summary
from step_3_extract.short_ids import SHORT_ID_HASH_CHARS, SHORT_ID_PREFIX
from update_run.last_update import LatestUpdate

# What separates the ids of a pasted list, and what may wrap one id.
_SEPARATORS = re.compile(r"[\s,;]+")
_WRAPPING = "\"'`()[]{}<>.:"
_HASH = re.compile(f"(?:{re.escape(SHORT_ID_PREFIX)})?([0-9a-f]{{{SHORT_ID_HASH_CHARS}}})")
NEW = "new"


def short_ids_in(query: str) -> list[str] | None:
    """The short ids ``query`` names, in its order without repeats (each with its prefix), or
    ``None`` when it is empty or holds anything that is no short id."""

    tokens = [token.strip(_WRAPPING).casefold() for token in _SEPARATORS.split(query)]
    tokens = [token for token in tokens if token]
    matches = [_HASH.fullmatch(token) for token in tokens]
    if not matches or not all(matches):
        return None
    return list(dict.fromkeys(SHORT_ID_PREFIX + match.group(1) for match in matches))


def _of_update(claims: ClaimConversation, update: LatestUpdate, claim_id: str) -> list[str]:
    """``["new"]`` when the claim rests on a message the last update brought, else ``[]``."""

    raw = claims.store.raw_claims.get(claim_id) or {}
    return [NEW] if update.brought(raw.get("supporting_message_ids") or []) else []


def search(claims: ClaimConversation, query: str, offset: int, limit: int,
           update: LatestUpdate = LatestUpdate(), updated: bool = False) -> dict[str, Any]:
    """The answer of ``GET /api/claims/search`` (see ``review_tool.tools.claims.tool``):
    ``updated`` lists only the claims of the last update ``update``."""

    query = query.strip()
    wanted = short_ids_in(query)
    if wanted is not None:
        items, missing = [], []
        for short_id in wanted:
            try:
                record, row = claims.found(short_id)
                items.append({**row, "update": _of_update(claims, update, record["claim_id"])})
            except ItemNotFound:
                missing.append(short_id)
        return {"query": query, "by_id": True, "items": items, "missing": missing,
                "total": len(items), "offset": 0, "limit": len(items), "updated": updated}
    needle = query.casefold()
    records = claims.store.claims or {}
    found = [short_id for short_id, record in records.items()
             if (needle or updated) and (not needle or claim_matches(claim_summary(record), needle))
             and (not updated or _of_update(claims, update, record["claim_id"]))]
    items = [{**claims.row(short_id), "update": _of_update(claims, update, records[short_id]["claim_id"])}
             for short_id in found[offset:offset + limit]]
    return {"query": query, "by_id": False, "items": items, "missing": [], "total": len(found),
            "offset": offset, "limit": limit, "updated": updated}
