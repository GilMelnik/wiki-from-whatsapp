"""What a proposed change set would do to the plan, computed and never stored: the difference
between the plan now and the plan after its operations, in the shapes the "Proposed changes"
view draws (``change_sets``).

- ``pages``, ``categories`` and ``labels``: one card per item whose shown fields differ, with
  the fields ``before`` and ``after`` (``None`` for a new / removed item), the names of the
  ``changed`` fields and, for a page, its place (the titles of its categories) before and
  after; a removed page or label that was merged carries the ``redirect`` it now follows.
  A page card's ``role`` is ``main`` (a page the set is about) or ``pointing`` (a page that
  only changes because its text points to one of those);
- ``menu``: the navigation tree before and after (``views.flat_tree`` rows), each row marked
  ``status`` (``new`` / ``removed`` / ``same``), ``moved`` (``{from, to}`` parent titles,
  ``None`` = the top level), ``renamed`` (``{from, to}`` titles), ``reordered`` and its
  ``stage`` (the top-level node it is under).

The text itself is compared word by word in the browser.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from difflib import SequenceMatcher
from typing import Any

from review_tool.tools.plan.references import refers_to
from review_tool.tools.plan.views import CATEGORY, flat_tree
from step_6_plan.operation_requests import Operation
from step_6_plan.operations import PlanEdit

PAGE_FIELDS = ("title_he", "description", "scope", "aliases")
NODE_FIELDS = ("title_he", "description")
LABEL_FIELDS = ("title_he", "description", "kind")
# Request fields that name the items an operation is about (not where it puts them).
SUBJECT_FIELDS = ("item_id", "page_id", "new_page_id", "survivor_id", "node_id", "label_id",
                  "new_id")
Row = dict[str, Any]


def _fields(item: Mapping[str, Any] | None, names: Sequence[str]) -> dict[str, Any] | None:
    return None if item is None else {name: item[name] for name in names}


def _card(item_id: str, before: Mapping[str, Any] | None, after: Mapping[str, Any] | None,
          names: Sequence[str], redirects: Mapping[str, str]) -> dict[str, Any]:
    old, new = _fields(before, names), _fields(after, names)
    status = "new" if old is None else "removed" if new is None else "changed"
    changed = [name for name in names if old and new and old[name] != new[name]]
    return {"id": item_id, "status": status, "before": old, "after": new, "changed": changed,
            "redirect": redirects.get(item_id) if new is None else None}


def _cards(before: Mapping[str, Mapping[str, Any]], after: Mapping[str, Mapping[str, Any]],
           names: Sequence[str], redirects: Mapping[str, str]) -> list[dict[str, Any]]:
    """A card per item of either side: items of ``after`` in their order, then the removed
    ones (``_shown`` keeps those that differ)."""

    ids = [*after, *(item_id for item_id in before if item_id not in after)]
    return [_card(item_id, before.get(item_id), after.get(item_id), names, redirects)
            for item_id in ids]


def _shown(cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [card for card in cards if card["status"] != "changed" or card["changed"]]


def _place(plan: Mapping[str, Any], rows: Mapping[str, Row], page_id: str) -> list[str] | None:
    page = plan["pages"].get(page_id)
    return None if page is None else [rows[node_id]["title_he"] for node_id in page["path"]]


def named_ids(operations: Iterable[Operation], *, edits: bool = True) -> list[str]:
    """The ids the operations are about, in order (a split's both pages, a merge's survivor
    and merged pages, a moved, renamed or edited item, ...); ``edits=False`` leaves out what
    is only edited."""

    ids: list[str] = []
    for op in operations:
        if edits or op.op != "edit":
            ids += [getattr(op, name) for name in SUBJECT_FIELDS if getattr(op, name, None)]
            ids += getattr(op, "merged_ids", [])
    return list(dict.fromkeys(ids))


def _page_cards(before: Mapping[str, Any], after: Mapping[str, Any], operations: Sequence[Operation],
                redirects: Mapping[str, str], rows: tuple[Mapping[str, Row], Mapping[str, Row]]
                ) -> list[dict[str, Any]]:
    cards = _cards(before["pages"], after["pages"], PAGE_FIELDS, redirects)
    for card in cards:
        card["place_before"] = _place(before, rows[0], card["id"])
        card["place_after"] = _place(after, rows[1], card["id"])
        # Moved itself (not only with its category, which the menu and the category show).
        if card["status"] == "changed" and (before["pages"][card["id"]]["path"][-1]
                                            != after["pages"][card["id"]]["path"][-1]):
            card["changed"].append("place")
    order = {item_id: index for index, item_id in enumerate(rows[1])}  # the menu's order
    cards = sorted(_shown(cards), key=lambda card: order.get(card["id"], len(order)))
    subjects = set(named_ids(operations, edits=False)) or {card["id"] for card in cards}
    titles = {page_id: plan["pages"][page_id]["title_he"]
              for plan in (before, after) for page_id in subjects if page_id in plan["pages"]}
    for card in cards:
        pointing = card["id"] not in subjects and any(
            refers_to(plan["pages"][card["id"]], titles)
            for plan in (before, after) if card["id"] in plan["pages"])
        card["role"] = "pointing" if pointing else "main"
    return cards


def _category_cards(before: Mapping[str, Any], after: Mapping[str, Any],
                    rows: tuple[Mapping[str, Row], Mapping[str, Row]]) -> list[dict[str, Any]]:
    """A card per category or stage (top-level node, ``stage: true``) that is new, removed,
    renamed, re-described or under another parent (``place``)."""

    old, new = ({row_id: row for row_id, row in side.items() if row["kind"] == CATEGORY}
                for side in rows)
    cards = _shown(_cards(old, new, (*NODE_FIELDS, "parent_id"), {}))
    for card in cards:
        parents = [side[card["id"]]["parent_id"] if card["id"] in side else None for side in (old, new)]
        for fields in (card["before"], card["after"]):
            if fields:
                del fields["parent_id"]
        card["changed"] = ["place" if name == "parent_id" else name for name in card["changed"]]
        card["place_before"] = _title(rows[0], parents[0])
        card["place_after"] = _title(rows[1], parents[1])
        card["stage"] = (new.get(card["id"]) or old[card["id"]])["depth"] == 1
    return cards


def _stages(rows: Sequence[Row]) -> dict[str, str]:
    """Each row's top-level node (rows in display order: a parent comes before its children)."""

    stages: dict[str, str] = {}
    for row in rows:
        stages[row["id"]] = row["id"] if row["parent_id"] is None else stages[row["parent_id"]]
    return stages


def _reordered(before: Sequence[Row], after: Sequence[Row]) -> set[str]:
    """Items that kept their parent but changed their order among the siblings that are
    there both before and after."""

    def children(rows: Sequence[Row]) -> dict[str | None, list[str]]:
        found: dict[str | None, list[str]] = {}
        for row in rows:
            found.setdefault(row["parent_id"], []).append(row["id"])
        return found

    old, new = children(before), children(after)
    moved: set[str] = set()
    for parent, ids in new.items():
        kept = set(ids) & set(old.get(parent, ()))
        first = [i for i in old.get(parent, ()) if i in kept]
        second = [i for i in ids if i in kept]
        blocks = SequenceMatcher(None, first, second, autojunk=False).get_matching_blocks()
        stayed = {i for block in blocks for i in first[block.a:block.a + block.size]}
        moved |= kept - stayed
    return moved


def _title(rows: Mapping[str, Row], node_id: str | None) -> str | None:
    return None if node_id is None else rows[node_id]["title_he"]


def menu(rows_before: list[Row], rows_after: list[Row]) -> dict[str, list[Row]]:
    """The navigation tree before and after (``views.flat_tree`` rows), every row marked (see
    the module's docstring)."""

    old = {row["id"]: row for row in rows_before}
    new = {row["id"]: row for row in rows_after}
    reordered = _reordered(rows_before, rows_after)

    def marked(rows: list[Row], other: Mapping[str, Row], stages: Mapping[str, str],
               is_after: bool) -> list[Row]:
        result = []
        for row in rows:
            twin = other.get(row["id"])
            first, second = (twin, row) if is_after else (row, twin)
            moved = twin is not None and first["parent_id"] != second["parent_id"]
            result.append({
                **row,
                "stage": stages[row["id"]],
                "status": "same" if twin else ("new" if is_after else "removed"),
                "moved": {"from": _title(old, first["parent_id"]),
                          "to": _title(new, second["parent_id"])} if moved else None,
                "renamed": {"from": first["title_he"], "to": second["title_he"]}
                if twin and first["title_he"] != second["title_he"] else None,
                "reordered": row["id"] in reordered,
            })
        return result

    return {"before": marked(rows_before, new, _stages(rows_before), False),
            "after": marked(rows_after, old, _stages(rows_after), True)}


def difference(before: Mapping[str, Any], edit: PlanEdit, operations: Sequence[Operation]
               ) -> dict[str, Any]:
    """Everything the view shows about the plan ``edit.plan`` next to ``before``."""

    after = edit.plan
    flat = (flat_tree(dict(before)), flat_tree(after))
    rows = ({row["id"]: row for row in flat[0]}, {row["id"]: row for row in flat[1]})
    return {
        "pages": _page_cards(before, after, operations, edit.redirects, rows),
        "categories": _category_cards(before, after, rows),
        "labels": _shown(_cards(before["labels"], after["labels"], LABEL_FIELDS, edit.redirects)),
        "menu": menu(*flat),
    }
