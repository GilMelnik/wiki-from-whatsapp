"""What a suggested section move is now, for the Outline tool. The file, its model and every
write of it are ``step_9_review.suggestions_file`` (step 9 writes its own groups there too).

What an item is now, worked out on every read against the outline: ``dismissed`` and
``moved`` as stored; ``unusable`` (the page or the target is not in the plan, the page has no
such unit now, or, for a paragraph, the unit's own text does not hold those blocks next to each
other exactly once, or they are all of its text; when some of its blocks left with a stored
paragraph move, the reason says so), else ``waiting``.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any

from step_8_write_pages.paragraphs import find_run
from step_8_write_pages.sections import SectionError, UnitRef, find_unit
from step_9_review.suggestions_file import DISMISSED, MOVED, Item

WAITING, UNUSABLE = "waiting", "unusable"
STATES = (WAITING, MOVED, DISMISSED, UNUSABLE)


def item_state(item: Item, plan: dict[str, Any], bodies: dict[str, str | None],
               moved_blocks: Mapping[tuple[str, str, str | None], Collection[str]] | None = None
               ) -> tuple[str, str | None]:
    """``(state, reason)`` of an item now (see the module docstring); ``moved_blocks``: the
    block ids stored paragraph moves took off each unit (page id, heading, parent)."""
    if item.status is not None:
        return item.status, None
    for page_id in (item.page_id, item.target_page_id):
        if page_id not in plan["pages"]:
            return UNUSABLE, f"The page {page_id} is not in the plan (any more)."
    body = bodies.get(item.page_id)
    if body is None:
        return UNUSABLE, f"The page {item.page_id} has no text yet."
    try:
        unit = find_unit(body, UnitRef(item.heading, item.parent))
        if item.blocks is not None:
            find_run(body, unit, tuple(item.blocks))
    except SectionError as exc:
        left = set(item.blocks or ()) & set((moved_blocks or {}).get(item.key[:3], ()))
        if left:
            return UNUSABLE, (f"Part of it was moved: {len(left)} of its {len(item.blocks)} "
                              "paragraphs left the section with another paragraph move; move "
                              "the rest by hand if it should follow.")
        return UNUSABLE, f"Not on the page now: {exc.args[0]}."
    return WAITING, None
