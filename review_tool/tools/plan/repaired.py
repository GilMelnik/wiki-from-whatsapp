"""The Plan tool's "Repaired claims": what the claim repair (``step_3_extract.repair``) changed.

``RepairedClaims(store).listing(kind, fault, offset, limit, name_removed)`` answers one page of
one of two lists, with both lists' counts and the counts per fault of the chosen one:

- ``rewritten``: the claims whose wording is the repair's rewrite (``_correction.by ==
  "repair"``), as the claim lists show them (``row``: the text now and where the claim is), with
  the wording before (``text_before``, ``entities_before``), the names now (``entities``) and
  what the rewrite did to them (``names_removed``, ``names_added``), ``faults``, ``note`` and
  ``at``; the Privacy tool's ``/corrections/{claim_id}/undo`` takes a rewrite back (final);
- ``dropped``: the claims the repair dropped (``_dropped``). They are not claim records any
  more (C6 leaves them out), so they are read from the claims file: ``claim_text``,
  ``entities``, ``faults``, ``note``, ``at``; the Privacy tool's
  ``/corrections/{claim_id}/restore`` brings one back (final).

Every item has its ``short_id`` (a dropped claim keeps its own: ``step_3_extract.short_ids``)
and ``claim_id`` (for the Privacy tool's routes, never shown). The lists are in the claims file's
order; ``fault`` keeps the items with that fault and ``name_removed`` the rewrites that took a
name off the claim (``with_name_removed`` counts them). ``dropped_claims`` also serves the claim
dialog, which opens a dropped claim in its conversation too.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Literal

from review_tool.tools.plan.store import PlanStore
from review_tool.tools.plan.views import claim_summary
from step_3_extract.corrections import CORRECTION, DROPPED, by_repair
from step_3_extract.short_ids import file_short_ids
from utils.json_io import read_json_if_present
from utils.paths import resolve_entities_path

REWRITTEN, DROPPED_LIST = "rewritten", "dropped"
KINDS = (REWRITTEN, DROPPED_LIST)
Kind = Literal[KINDS]


def raw_short_ids(store: PlanStore) -> dict[str, str]:
    """``claim_id -> short_id`` of every claim of the claims file, the dropped ones too."""

    entities = read_json_if_present(store.sources.entities or resolve_entities_path()) or {}
    return file_short_ids(store.raw_claims.values(), set(entities.get("deleted_claims") or []))


def dropped_claims(store: PlanStore) -> dict[str, dict[str, Any]]:
    """``short_id -> claim`` (C3, from the claims file) of the claims the repair dropped."""

    short = raw_short_ids(store)
    return {short[cid]: claim for cid, claim in store.raw_claims.items()
            if claim.get(DROPPED) and cid in short}


class RepairedClaims:
    """The two lists over one load of the plan store."""

    def __init__(self, store: PlanStore) -> None:
        self.store = store
        self.view = store.view if store.assignments.usable else None

    def _row(self, short_id: str) -> dict[str, Any]:
        if self.view is not None:
            return self.view.row(short_id)
        return {**claim_summary(self.store.claims[short_id]), "record": False,
                "corrected": False, "repaired": True}

    def _rewritten(self) -> list[dict[str, Any]]:
        items = []
        for short_id, record in (self.store.claims or {}).items():
            raw = self.store.raw_claims.get(record["claim_id"], {})
            if by_repair(raw):
                correction = raw[CORRECTION]
                before, now = list(correction["entities_before"]), list(raw.get("entities") or [])
                items.append({"short_id": short_id, "claim_id": record["claim_id"],
                              "text_before": correction["text_before"],
                              "entities_before": before, "entities": now,
                              "names_removed": [name for name in before if name not in now],
                              "names_added": [name for name in now if name not in before],
                              "faults": list(correction.get("faults") or []),
                              "note": correction.get("note") or "", "at": correction.get("at")})
        return items

    def _dropped(self) -> list[dict[str, Any]]:
        return [{"short_id": short_id, "claim_id": claim["claim_id"],
                 "claim_text": claim.get("claim_text") or "",
                 "entities": list(claim.get("entities") or []),
                 "faults": list(claim[DROPPED].get("faults") or []),
                 "note": claim[DROPPED].get("note") or "", "at": claim[DROPPED].get("at")}
                for short_id, claim in dropped_claims(self.store).items()]

    def listing(self, kind: Kind, fault: str | None, offset: int, limit: int,
                name_removed: bool = False) -> dict[str, Any]:
        records = self.store.claims is not None  # no claims yet: nothing was repaired
        lists = {REWRITTEN: self._rewritten() if records else [],
                 DROPPED_LIST: self._dropped() if records else []}
        chosen = lists[kind]
        faults = Counter(f for item in chosen for f in item["faults"])
        name_removed = name_removed and kind == REWRITTEN
        shown = [item for item in chosen if (fault is None or fault in item["faults"])
                 and (not name_removed or item["names_removed"])]
        page = shown[offset:offset + limit]
        if kind == REWRITTEN:
            page = [{**item, "row": self._row(item["short_id"])} for item in page]
        return {"kind": kind, "fault": fault, "name_removed": name_removed,
                "counts": {k: len(v) for k, v in lists.items()},
                "with_name_removed": sum(1 for item in lists[REWRITTEN] if item["names_removed"]),
                "faults": dict(sorted(faults.items())), "items": page, "total": len(shown),
                "offset": offset, "limit": limit}
