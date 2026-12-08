"""Step 9's suggestions for the Outline tool: its usable findings as items of the suggestions file
(``step_9_review.suggestions_file``, ``SECTION_SUGGESTIONS_PATH``).

The step owns three groups, one per certainty, with the fixed ids, titles and ``why`` of
``placement.suggestion_groups`` (high, medium, low, in that order, after every other group of the
file); a group with no item is left out. It never touches a group it does not own (the
hand-written ones). For the pages a run checked (those of its answered requests):

- the step's items about those pages that carry no ``status`` are taken out of its groups; an
  item with a ``status`` (moved or dismissed: the owner's decision, which an undo needs) stays,
  also when its section is no longer on the page;
- every finding without a problem becomes an item: a whole unit as a section item, paragraphs as
  a paragraph item with their ``blocks`` and the finding's ``heading`` as ``new_heading``;
  ``target_page_id`` the finding's target; ``note`` its reason; ``place`` from its ``near``
  (``place_of``): ``after`` that unit when the finding is a whole unit or ``near`` is a
  sub-section, ``end_of`` it when the finding is paragraphs and ``near`` is a section, ``last``
  on the page when there is no ``near``; a whole ``##`` with sub-sections cannot stand after a
  ``###``, so there it goes ``after`` the ``##`` that ``###`` is under;
- a finding makes no item when its section, or for paragraphs its blocks next to each other, is
  not on the page now (the pages are read again when the items are written: the owner may have
  moved something meanwhile); when the section is already listed in any group (a whole-section
  item, or for paragraphs one of their blocks; this also keeps the file valid: a section has
  either one whole-section item or paragraph items); or when the ``##`` above it, or a ``###``
  under it, is listed whole in any group (a section and its sub-sections are one text);
- a finding with the key (page, section, blocks) of one of the step's items that carries a
  ``status`` on that page replaces that item and keeps its ``status``, ``moved_to`` and
  ``moved_by``, which only the Outline tool writes.

The file is read, changed and written under its lock, after a backup (``SuggestionsFile.
rewrite``); a run that changes nothing writes nothing. The log says how many items were written
and how many findings were left out, by reason.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from step_8_write_pages.paragraphs import find_run
from step_8_write_pages.sections import (
    AFTER,
    END_OF,
    LAST,
    SUB,
    TOP,
    SectionError,
    UnitRef,
    find_unit,
    subsections,
)
from step_9_review.outline import PLACEMENT_CONFIG
from step_9_review.suggestions_file import Key, SuggestionsFile, item_key

GROUPS: Mapping[str, Mapping[str, str]] = PLACEMENT_CONFIG["suggestion_groups"]
OWNED = frozenset(group["id"] for group in GROUPS.values())
TOOL_KEYS = ("status", "moved_to", "moved_by")
A_PROBLEM, NOT_ON_PAGE, LISTED, NEIGHBOUR_LISTED = (
    "a problem in the finding", "not on the page now", "already listed",
    "its ## or a ### under it is listed whole")
Unit = tuple[str, str, str | None]   # page id, heading, parent


def place_of(finding: Mapping[str, Any], nested: bool = False) -> dict[str, Any]:
    """Where the item's text should go on the target (see the module docstring); ``nested``:
    the finding moves a whole ``##`` that has sub-sections."""
    near = finding["near"]
    if near is None:
        return {"at": LAST}
    if nested and near["level"] == SUB:
        if near["parent"] is None:  # a ### before any ##: nothing to stand after
            return {"at": LAST}
        return {"at": AFTER, "heading": near["parent"], "parent": None}
    if finding["whole"] or near["level"] == SUB:
        return {"at": AFTER, "heading": near["heading"], "parent": near["parent"]}
    return {"at": END_OF, "heading": near["heading"], "parent": None}


def item_of(finding: Mapping[str, Any], nested: bool) -> dict[str, Any]:
    """The suggestions-file item of a usable finding (``nested``: see ``place_of``)."""
    unit = finding["unit"]
    item: dict[str, Any] = {"page_id": finding["page_id"], "heading": unit["heading"],
                            "parent": unit["parent"]}
    if not finding["whole"]:
        item.update(blocks=list(finding["blocks"]), new_heading=finding["heading"])
    item.update(target_page_id=finding["target"], place=place_of(finding, nested),
                note=finding["reason"])
    return item


def on_page(finding: Mapping[str, Any], bodies: Mapping[str, str]) -> bool | None:
    """``None`` when the finding's section, or its paragraph, is not on its page now; else
    whether the finding moves a whole ``##`` that has sub-sections there."""
    body = bodies.get(finding["page_id"])
    if body is None:
        return None
    unit = finding["unit"]
    try:
        section = find_unit(body, UnitRef(unit["heading"], unit["parent"]))
        if not finding["whole"]:
            find_run(body, section, tuple(finding["blocks"]))
    except SectionError:
        return None
    return finding["whole"] and section.level == TOP and bool(subsections(body, section))


class Listed:
    """The sections and paragraph blocks the file lists already."""

    def __init__(self) -> None:
        self.whole: set[Unit] = set()
        self.parted: set[Unit] = set()
        self.blocks: set[tuple[str, str, str | None, str]] = set()

    def add(self, item: Mapping[str, Any]) -> None:
        unit = item_key(dict(item))[:3]
        if item.get("blocks") is None:
            self.whole.add(unit)
            return
        self.parted.add(unit)
        self.blocks.update((*unit, block) for block in item["blocks"])

    def has(self, item: Mapping[str, Any]) -> bool:
        """The item's section is listed (whole, or for paragraphs one of their blocks)."""
        unit = item_key(dict(item))[:3]
        if unit in self.whole:
            return True
        if item.get("blocks") is None:
            return unit in self.parted
        return any((*unit, block) in self.blocks for block in item["blocks"])

    def neighbour(self, item: Mapping[str, Any]) -> bool:
        """The ``##`` above the item's ``###``, or a ``###`` under its ``##``, is listed whole."""
        page_id, heading, parent = item_key(dict(item))[:3]
        if parent is not None:
            return (page_id, parent, None) in self.whole
        return any(other[0] == page_id and other[2] == heading for other in self.whole)


class StepGroups:
    """One rewrite of the step's groups (see the module docstring)."""

    def __init__(self, findings: Sequence[Mapping[str, Any]], checked: Collection[str],
                 bodies: Mapping[str, str]) -> None:
        self.findings = findings
        self.checked = set(checked)
        self.bodies = bodies
        self.left: Counter[str] = Counter()
        self.written = 0

    def __call__(self, data: dict[str, Any]) -> dict[str, Any]:
        self.left.clear()
        others = [group for group in data["groups"] if group["id"] not in OWNED]
        owned = {group["id"]: group["items"] for group in data["groups"] if group["id"] in OWNED}
        items = {certainty: [item for item in owned.get(spec["id"], [])
                             if item["page_id"] not in self.checked or "status" in item]
                 for certainty, spec in GROUPS.items()}
        decided: dict[Key, dict[str, Any]] = {
            item_key(item): item for kept in items.values() for item in kept
            if item["page_id"] in self.checked}
        listed = Listed()
        for item in [*(i for group in others for i in group["items"]),
                     *(i for kept in items.values() for i in kept)]:
            listed.add(item)
        added = 0
        for finding in self.findings:
            if finding["problem"]:
                self.left[A_PROBLEM] += 1
                continue
            nested = on_page(finding, self.bodies)
            if nested is None:
                self.left[NOT_ON_PAGE] += 1
                continue
            item = item_of(finding, nested)
            old = decided.pop(item_key(item), None)
            if old is not None:  # it replaces the item that carries the owner's decision
                for kept in items.values():
                    if any(entry is old for entry in kept):
                        kept[:] = [entry for entry in kept if entry is not old]
                item.update({key: old[key] for key in TOOL_KEYS if key in old})
            elif listed.has(item):
                self.left[LISTED] += 1
                continue
            elif listed.neighbour(item):
                self.left[NEIGHBOUR_LISTED] += 1
                continue
            listed.add(item)
            items[finding["certainty"]].append(item)
            added += 1
        self.written = added
        groups = [{"id": spec["id"], "title": spec["title"], "why": spec["why"],
                   "items": items[certainty]}
                  for certainty, spec in GROUPS.items() if items[certainty]]
        return {**data, "groups": [*others, *groups]}


def write_suggestions(path: Path, findings: Sequence[Mapping[str, Any]], checked: Collection[str],
                      bodies: Mapping[str, str], logger: logging.Logger) -> dict[str, Any]:
    """Write the step's groups for the pages ``checked`` (see the module docstring); ``bodies``:
    the effective pages' bodies now. Returns ``items`` (written for these pages), ``left_out``
    (by reason) and ``backup``."""
    groups = StepGroups(findings, checked, bodies)
    backup = SuggestionsFile(path).rewrite(groups)
    left = dict(groups.left)
    logger.info(f"Suggestions for the Outline tool ({path}): {groups.written} items for the "
                f"{len(set(checked))} pages checked; findings left out: "
                f"{sum(left.values())} ({left or 'none'}); backup {backup}")
    return {"items": groups.written, "left_out": left, "backup": str(backup) if backup else None}
