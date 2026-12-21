"""Read-only views of the assignments (C8) against today's plan and claim records (C6).

Every record is read as the next assignment run will see it (``assignments.followed``):
claims on a page that was merged away show under the survivor, marked as waiting for the
run; claims whose every page was deleted are in the "waiting" list, with the claims that
have no record yet (newer than the last run). Nothing here writes.

Lists (``scope``): ``page`` (the claims the page owns, then those that only mention it),
``label``, ``unplaced`` (``pages == []``) and ``waiting``. Default order: least certain
first (the classifier's probability for that page / label; the top page for an unplaced
claim), records pinned by hand last; also most certain first (pinned last too), by last
date or by supporters. For judging a
page's scope: the claims the classifier found closest to the page that it did not put there
(``near_claims``). Rows mark the claims withheld from the wiki now (the store's
``withheld``: the owner's rule minus what the same-complaint check released); they do not
count toward a page's size (``sizes``), and the claims whose wording the owner corrected
(``corrected``) or the claim repair rewrote (``repaired``).

"Changed by the last update": ``new_ids`` are the claims that rest on a message the last update
brought (``update_run.last_update``). A row of such a claim has ``update: ["new"]`` (else
``[]``); a list can be narrowed to them (``updated``); ``summary()["update"]`` counts them
(``claims``, ``unplaced``, ``waiting``, per page, per label, and the pending proposals that name
one); a proposal that names one has ``update: ["new_claims"]`` and ``update_count``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from review_tool.tools.plan.assignments import MANUAL, followed
from review_tool.tools.plan.history import Record
from review_tool.tools.plan.proposals import ACCEPTED, PENDING, REJECTED, status_of
from review_tool.tools.plan.sizes import page_sizes
from review_tool.tools.plan.views import claim_summary, redirect_map
from step_6_plan.model import PLAN_CONFIG, iter_nodes
from step_6_plan.operations import PlanEdit
from step_7_assign.rules import ASSIGN_CONFIG, apply_plan_edit, changes_from_edit

REVIEW_CONFIG = PLAN_CONFIG["review"]
FINDINGS = REVIEW_CONFIG["label_findings"]
SCOPES = ("page", "label", "unplaced", "waiting")
SORTS = ("uncertain", "certain", "date", "support")
ROLES = ("all", "primary", "mention")
# Why the last update changed a claim row / a proposal (its ``update``).
NEW, NEW_CLAIMS = "new", "new_claims"


def claim_matches(row: Mapping[str, Any], needle: str) -> bool:
    texts = [row.get("claim_text") or "", row["short_id"], *(row.get("entity_names") or [])]
    return any(needle in text.casefold() for text in texts)


class AssignmentView:
    """The assignments of one store load, read against ``plan`` and ``claims`` (records by
    short id; ``None``: no claim records yet, so rows have no text); ``withheld``: the short
    ids withheld from the wiki now; ``corrected``: those whose wording was corrected by hand;
    ``repaired``: those whose wording is the claim repair's rewrite; ``new_ids``: those of the
    last update."""

    def __init__(self, plan: dict[str, Any], data: Mapping[str, Any],
                 claims: Mapping[str, dict[str, Any]] | None, withheld: frozenset[str],
                 corrected: frozenset[str] = frozenset(),
                 repaired: frozenset[str] = frozenset(),
                 new_ids: frozenset[str] = frozenset()) -> None:
        self.plan = plan
        self.stored: dict[str, Record] = data["assignments"]
        self.proposals: list[dict[str, Any]] = data["proposals"]
        self.metadata: Mapping[str, Any] = data.get("metadata") or {}
        self.claims = claims
        order = list(claims) if claims is not None else list(self.stored)
        known = set(order)
        self.order = [sid for sid in order if sid in self.stored]
        self.new_claims = [sid for sid in order if sid not in self.stored]
        self.gone = [sid for sid in self.stored if sid not in known]
        self.records = {sid: followed(self.stored[sid], plan) for sid in self.order}
        self._redirects = redirect_map(plan)
        self.withheld = withheld
        self.corrected = corrected
        self.repaired = repaired
        self.new_ids = new_ids

    # --- one claim ----------------------------------------------------------------

    def _changed_ids(self, sid: str) -> tuple[dict[str, str], list[str]]:
        """Stored ids the plan no longer has: ``{merged-away: survivor}`` and deleted ones."""

        stored = self.stored[sid]
        live = set(self.plan["pages"]) | set(self.plan["labels"])
        stale = [i for i in [*stored["pages"], *stored["labels"]] if i not in live]
        moved = {i: self._redirects[i] for i in stale if i in self._redirects}
        return moved, [i for i in stale if i not in moved]

    def row(self, sid: str, certainty: float | None = None, role: str | None = None
            ) -> dict[str, Any]:
        """One claim as the lists show it (its text and where it is)."""

        claim = (self.claims or {}).get(sid)
        base = claim_summary(claim) if claim else {"short_id": sid, "missing": self.claims is not None}
        base["withheld"] = sid in self.withheld
        base["corrected"] = sid in self.corrected
        base["repaired"] = sid in self.repaired
        base["update"] = [NEW] if sid in self.new_ids else []
        record = self.records.get(sid)
        if record is None:
            return {**base, "record": False}
        moved, dropped = self._changed_ids(sid)
        return {
            **base,
            "record": True,
            "pages": record["pages"],
            "labels": record["labels"],
            "manual": bool(record.get(MANUAL)),
            "p": sorted(record["p"].items(), key=lambda kv: -kv[1]),
            "redirected": moved,
            "dropped": dropped,
            "certainty": certainty,
            "role": role,
        }

    # --- lists --------------------------------------------------------------------

    def _members(self, scope: str, item_id: str | None) -> list[tuple[str, float | None, str | None]]:
        """``(short_id, certainty, role)`` of every claim in the list, in record order."""

        out: list[tuple[str, float | None, str | None]] = []
        if scope == "waiting":
            lost = [sid for sid in self.order
                    if self.stored[sid]["pages"] and not self.records[sid]["pages"]]
            return [(sid, None, None) for sid in [*lost, *self.new_claims]]
        for sid in self.order:
            record = self.records[sid]
            if scope == "page" and item_id in record["pages"]:
                role = "primary" if record["pages"][0] == item_id else "mention"
                out.append((sid, record["p"].get(item_id, 0.0), role))
            elif scope == "label" and item_id in record["labels"]:
                out.append((sid, record["label_p"].get(item_id, 0.0), None))
            elif scope == "unplaced" and not record["pages"] and not self.stored[sid]["pages"]:
                out.append((sid, max(record["p"].values(), default=0.0), None))
        return out

    def claims_list(self, *, scope: str, item_id: str | None, role: str, sort: str, q: str,
                    offset: int, limit: int, updated: bool = False) -> dict[str, Any]:
        """One page of a list, filtered by ``role`` (page lists), the text ``q`` and, with
        ``updated``, to the claims of the last update."""

        members = self._members(scope, item_id)
        if updated:
            members = [m for m in members if m[0] in self.new_ids]
        counts = {"all": len(members),
                  "primary": sum(1 for _, _, r in members if r == "primary"),
                  "mention": sum(1 for _, _, r in members if r == "mention")}
        if role != "all":
            members = [m for m in members if m[2] == role]
        rows = [self.row(sid, certainty, member_role) for sid, certainty, member_role in members]
        needle = q.strip().casefold()
        if needle:
            rows = [row for row in rows if claim_matches(row, needle)]
        rows = self._sorted(rows, sort)
        return {"scope": scope, "id": item_id, "items": rows[offset:offset + limit],
                "total": len(rows), "offset": offset, "limit": limit, "counts": counts,
                "manual": sum(1 for row in rows if row.get("manual"))}

    def near_claims(self, page_id: str, limit: int) -> list[dict[str, Any]]:
        """The claims not on ``page_id`` to which the classifier gave it the highest
        probability, most probable first: where the page's scope ends."""

        near = sorted(((record["p"].get(page_id, 0.0), sid) for sid, record in self.records.items()
                       if page_id not in record["pages"] and record["p"].get(page_id, 0.0) > 0),
                      key=lambda item: -item[0])
        return [self.row(sid, certainty) for certainty, sid in near[:limit]]

    @staticmethod
    def _sorted(rows: list[dict[str, Any]], sort: str) -> list[dict[str, Any]]:
        if sort == "date":
            rows = sorted(rows, key=lambda row: row.get("last_date") or "", reverse=True)
        elif sort == "support":
            rows = sorted(rows, key=lambda row: -(row.get("supporter_count") or 0))
        elif sort == "certain":
            rows = sorted(rows, key=lambda row: (bool(row.get("manual")),
                                                 -(row.get("certainty") or 0.0)))
        else:
            rows = sorted(rows, key=lambda row: (bool(row.get("manual")), row.get("certainty") or 0.0))
        # A page's own claims first, then those that only mention it (stable: order kept).
        return sorted(rows, key=lambda row: row.get("role") == "mention")

    # --- numbers ------------------------------------------------------------------

    def label_findings(self, counts: Mapping[str, int]) -> list[dict[str, Any]]:
        """Labels that attach to very few claims or to a very large share of them."""

        total = len(self.order)
        found = []
        for label_id, count in counts.items():
            share = count / total if total else 0.0
            finding = ("large" if share >= FINDINGS["large_share"]
                       else "few" if count <= FINDINGS["few_claims"] else None)
            if finding:
                found.append({"label_id": label_id, "count": count, "share": share,
                              "finding": finding})
        return found

    def summary(self) -> dict[str, Any]:
        """The numbers the overview and the tree show."""

        records = self.records
        pages = {pid: {"all": 0, "primary": 0, "manual": 0} for pid in self.plan["pages"]}
        labels = dict.fromkeys(self.plan["labels"], 0)
        for record in records.values():
            for index, pid in enumerate(record["pages"]):
                pages[pid]["all"] += 1
                pages[pid]["primary"] += index == 0
                pages[pid]["manual"] += bool(record.get(MANUAL))
            for lid in record["labels"]:
                labels[lid] += 1
        statuses = dict.fromkeys((PENDING, ACCEPTED, REJECTED), 0)
        for proposal in self.proposals:
            statuses[status_of(proposal)] = statuses.get(status_of(proposal), 0) + 1
        new = self.new_ids
        update = {
            "claims": sum(1 for sid in [*self.order, *self.new_claims] if sid in new),
            "unplaced": sum(1 for sid, _, _ in self._members("unplaced", None) if sid in new),
            "waiting": sum(1 for sid, _, _ in self._members("waiting", None) if sid in new),
            "pages": {pid: count for pid, count in self._counted(new, "pages").items() if count},
            "labels": {lid: count for lid, count in self._counted(new, "labels").items() if count},
            "proposals": sum(1 for p in self.proposals
                             if status_of(p) == PENDING and new & set(p["claims"])),
        }
        return {
            "generated_at": self.metadata.get("generated_at"),
            "classifier": self.metadata.get("classifier"),
            "counts": {
                "claims": len(records),
                "unplaced": len(self._members("unplaced", None)),
                "two_pages": sum(1 for r in records.values() if len(r["pages"]) > 1),
                "manual": sum(1 for r in records.values() if r.get(MANUAL)),
                "waiting": len(self._members("waiting", None)),
                "new_claims": len(self.new_claims),
                "followed": sum(1 for sid in self.order if any(self._changed_ids(sid))),
                "gone": len(self.gone),
            },
            "pages": pages,
            "sizes": page_sizes(records, self.plan, self.withheld),
            "labels": labels,
            "label_findings": self.label_findings(labels),
            "proposals": statuses,
            "update": update,
            # Below these the classifier was unsure (the step's own decision rules).
            "thresholds": {"page": ASSIGN_CONFIG["confident_probability"],
                           "label": ASSIGN_CONFIG["label_probability"]},
        }

    def _counted(self, ids: frozenset[str], key: str) -> dict[str, int]:
        """How many of the claims ``ids`` each page (``key`` "pages") or label is given."""

        counts: dict[str, int] = {}
        for sid in self.order:
            if sid in ids:
                for item in self.records[sid][key]:
                    counts[item] = counts.get(item, 0) + 1
        return counts

    # --- proposals ----------------------------------------------------------------

    def _target(self, proposal: Mapping[str, Any], check_id: Callable[[str], dict[str, Any]]
                ) -> dict[str, Any]:
        kind, target = proposal.get("kind"), proposal.get("target_id") or ""
        if kind == "scope":
            page_id = self._redirects.get(target, target)
            page = self.plan["pages"].get(page_id)
            return {"page_id": page_id if page else None,
                    "title_he": page["title_he"] if page else None,
                    "scope": page["scope"] if page else None}
        answer: dict[str, Any] = {"id_check": check_id(target) if target else None}
        if kind == "page":
            answer["parent_ok"] = (proposal.get("parent_id") or "") in _category_ids(self.plan)
        else:
            answer["kind_known"] = proposal.get("label_kind") in {
                label["kind"] for label in self.plan["labels"].values()}
        return answer

    def proposals_view(self, check_id: Callable[[str], dict[str, Any]]) -> dict[str, Any]:
        """Every proposal, pending first, with the rows of its claims (``claim_rows``) and
        what its target looks like in today's plan."""

        ordered = sorted(self.proposals, key=lambda p: status_of(p) != PENDING)
        items = []
        for proposal in ordered:
            count = sum(1 for sid in proposal["claims"] if sid in self.new_ids)
            items.append({**proposal,
                          "status": status_of(proposal),
                          "claim_rows": [self.row(sid) for sid in proposal["claims"]],
                          "target": self._target(proposal, check_id),
                          "update": [NEW_CLAIMS] if count else [], "update_count": count})
        return {"items": items, "counts": self.summary()["proposals"]}

    # --- what a plan operation means for the assignments ----------------------------

    def plan_edit_effect(self, edit: PlanEdit) -> dict[str, Any]:
        """For the operation dialogs: how many claims the next assignment run redirects,
        asks again or takes off a deleted page / label, and how many hand-pinned records
        lose a page (``step_7_assign.rules.apply_plan_edit``), in the run's configured mode
        (``after_plan_change``); ``changed_pages``: the new and re-worded pages."""

        mode = ASSIGN_CONFIG["after_plan_change"]
        result = apply_plan_edit(self.stored, edit, mode)
        moved = set(edit.redirects)
        manual = {sid for sid, record in self.stored.items() if record.get(MANUAL)}
        removed_pages, removed_labels = set(edit.removed_pages), set(edit.removed_labels)
        new_labels = [i for i in edit.created
                      if i in edit.plan["labels"] and i not in edit.redirects.values()]
        return {
            "redirected": sum(1 for r in self.stored.values()
                              if moved & {*r["pages"], *r["labels"]}),
            "reask": len(result.reask),
            "screen_pages": list(result.screen_pages),
            "after_plan_change": mode,
            "changed_pages": list(changes_from_edit(edit).screen_pages),
            "asked_labels": new_labels,
            "pages_cleared": sum(1 for ids in result.cleared.values() if removed_pages & set(ids)),
            "labels_cleared": sum(1 for ids in result.cleared.values() if removed_labels & set(ids)),
            "manual_lost": sum(1 for sid, ids in result.cleared.items()
                               if sid in manual and removed_pages & set(ids)),
            "manual_reask": sum(1 for sid in result.reask if sid in manual),
        }


def _category_ids(plan: Mapping[str, Any]) -> set[str]:
    return {node["id"] for node, _ in iter_nodes(plan["tree"]) if node["id"] not in plan["pages"]}
