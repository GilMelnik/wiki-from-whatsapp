"""Step 9's suggestions for the Outline tool: its usable findings as items of the suggestions file
(``step_9_review.suggestions_file``, ``SECTION_SUGGESTIONS_PATH``).

The step owns three groups, one per certainty, with the fixed ids, titles and ``why`` of
``placement.suggestion_groups`` (high, medium, low, in that order, after every other group of the
file); a group with no item is left out. It never touches a group it does not own (the
hand-written ones). After a run, for the pages it checked (those of the answered requests):

- the step's old items about those pages are taken out of its groups;
- every finding without a problem becomes an item: a whole unit as a section item, paragraphs as
  a paragraph item with their ``blocks`` and the finding's ``heading`` as ``new_heading``;
  ``target_page_id`` the finding's target; ``note`` its reason; ``place`` from its ``near``
  (``place_of``): ``after`` that unit when the finding is a whole unit or ``near`` is a
  sub-section, ``end_of`` it when the finding is paragraphs and ``near`` is a section, ``last``
  on the page when there is no ``near``;
- an item is left out when its section, or for paragraphs its blocks next to each other, is not
  on the page now (the pages are read again when the items are written: the owner may have moved
  something while the model read), or when its section or paragraph is already listed in any
  group (a whole-section item, or for paragraphs one of their blocks; this also keeps the file
  valid: a section has either one whole-section item or paragraph items);
- an item whose key (page, section, blocks) is the key of one of the step's old items keeps that
  item's ``status``, ``moved_to`` and ``moved_by``, which only the Outline tool writes.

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
from step_8_write_pages.sections import AFTER, END_OF, LAST, SUB, SectionError, UnitRef, find_unit
from step_9_review.outline import PLACEMENT_CONFIG
from step_9_review.suggestions_file import SuggestionsFile, item_key

GROUPS: Mapping[str, Mapping[str, str]] = PLACEMENT_CONFIG["suggestion_groups"]
OWNED = frozenset(group["id"] for group in GROUPS.values())
TOOL_KEYS = ("status", "moved_to", "moved_by")
A_PROBLEM, NOT_ON_PAGE, LISTED = ("a problem in the finding", "not on the page now",
                                  "already listed")


def place_of(finding: Mapping[str, Any]) -> dict[str, Any]:
    """Where the item's text should go on the target (see the module docstring)."""
    near = finding["near"]
    if near is None:
        return {"at": LAST}
    if finding["whole"] or near["level"] == SUB:
        return {"at": AFTER, "heading": near["heading"], "parent": near["parent"]}
    return {"at": END_OF, "heading": near["heading"], "parent": None}


def item_of(finding: Mapping[str, Any]) -> dict[str, Any]:
    """The suggestions-file item of a usable finding."""
    unit = finding["unit"]
    item: dict[str, Any] = {"page_id": finding["page_id"], "heading": unit["heading"],
                            "parent": unit["parent"]}
    if not finding["whole"]:
        item.update(blocks=list(finding["blocks"]), new_heading=finding["heading"])
    item.update(target_page_id=finding["target"], place=place_of(finding),
                note=finding["reason"])
    return item


def missing(item: Mapping[str, Any], bodies: Mapping[str, str]) -> str | None:
    """Why the item's section or paragraph is not on its page now (``None``: it is)."""
    body = bodies.get(item["page_id"])
    if body is None:
        return f"the page {item['page_id']} has no text now"
    try:
        unit = find_unit(body, UnitRef(item["heading"], item.get("parent")))
        if item.get("blocks") is not None:
            find_run(body, unit, tuple(item["blocks"]))
    except SectionError as error:
        return str(error.args[0])
    return None


class Listed:
    """The sections and paragraph blocks the file lists already."""

    def __init__(self) -> None:
        self.whole: set[tuple[str, str, str | None]] = set()
        self.parted: set[tuple[str, str, str | None]] = set()
        self.blocks: set[tuple[str, str, str | None, str]] = set()

    def add(self, item: Mapping[str, Any]) -> None:
        unit = item_key(dict(item))[:3]
        if item.get("blocks") is None:
            self.whole.add(unit)
            return
        self.parted.add(unit)
        self.blocks.update((*unit, block) for block in item["blocks"])

    def has(self, item: Mapping[str, Any]) -> bool:
        unit = item_key(dict(item))[:3]
        if unit in self.whole:
            return True
        if item.get("blocks") is None:
            return unit in self.parted
        return any((*unit, block) in self.blocks for block in item["blocks"])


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
        old = {item_key(item): {key: item[key] for key in TOOL_KEYS if key in item}
               for items in owned.values() for item in items if item["page_id"] in self.checked}
        items = {certainty: [item for item in owned.get(spec["id"], [])
                             if item["page_id"] not in self.checked]
                 for certainty, spec in GROUPS.items()}
        listed = Listed()
        for item in [*(i for group in others for i in group["items"]),
                     *(i for kept in items.values() for i in kept)]:
            listed.add(item)
        added = 0
        for finding in self.findings:
            if finding["problem"]:
                self.left[A_PROBLEM] += 1
                continue
            item = item_of(finding)
            if missing(item, self.bodies) is not None:
                self.left[NOT_ON_PAGE] += 1
                continue
            if listed.has(item):
                self.left[LISTED] += 1
                continue
            item.update(old.get(item_key(item), {}))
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
