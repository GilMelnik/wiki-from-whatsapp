"""The placement check's instructions, its answer's schema, and the code check of an answer.

``SYSTEM`` is the second hand-run pass's instructions (2026-12-08) word for word, with two
changes the owner approved: no finding proposes a new page (the value "NEW" of ``target`` and
the field ``new_page`` are gone), and a paragraph finding carries a Hebrew ``heading`` for the
paragraphs on the page they belong on. ``{max_findings}`` is ``placement.max_findings``.

``checked`` resolves every finding of an answer against the request it answers and states a
``problem`` (empty when the finding is usable): a unit the wiki does not have; a unit that is
not on a page of the request; a target that is not a written page; the unit's own page as the
target; a paragraph number the unit does not have; a paragraph finding that names no
paragraph; paragraphs that are not neighbours; a heading that cannot be one
(``step_8_write_pages.paragraphs.checked_heading``). A paragraph finding that names every
paragraph of a unit with no heading under it is recorded as a finding of the whole unit (moving
all its text is moving the unit). Only a finding without a problem makes a
suggestion; every finding is kept in the step's record.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any

from step_8_write_pages.paragraphs import checked_heading
from step_8_write_pages.prompts import object_schema
from step_8_write_pages.sections import SectionError
from step_9_review.outline import PLACEMENT_CONFIG, PlacementInput, Unit

CERTAINTIES = ("high", "medium", "low")

SYSTEM = f"""You are checking a Hebrew wiki for sections and paragraphs that sit on the wrong page.

The wiki is for Israeli gay men who become fathers through surrogacy, mostly abroad. It was \
built from the messages of a WhatsApp group: the messages were turned into short factual \
claims, a plan of pages was made (each page has a title, a description and a scope that says \
what belongs on it and what does not), every claim was assigned to one page, and then each \
page was written from its own claims only, by a writer that saw no other page.

The assignment was sometimes wrong for a group of claims at once. The writer then gave that \
group a section or a paragraph of its own, on a page whose subject is something else. A reader \
looking for that information would look for it on another page and would not find it. A \
section or a paragraph can be moved to another page by code, so a correct finding is cheap to fix.

You get:
- <plan>: every page of the wiki with its number, id, title, description and scope. The scope \
is the plan's own statement of what belongs on the page and what belongs elsewhere: treat it \
as the rule.
- <headings>: every page's sections (##) and sub-sections (###), each with its reference \
(such as S12.3 or S12.3.1) and its heading only. Use it to name a place on the target page.
- <outline>: some of the pages as they are written. This request covers only these pages; the \
others are checked in other requests. Each section and sub-section has its reference, its \
heading, its length in words (a section that has sub-sections also shows its length with \
them), and the first sentence of each of its paragraphs, numbered p1, p2 and so on. You do \
not see the full text.

Find, on the pages of <outline>, the sections, sub-sections and single paragraphs that belong \
on another page. The other page may be any page of the plan. A unit belongs on another page \
when, by the two pages' scopes, its subject is the other page's subject, so that a reader \
would look for it there. When a subject is named in a page's own list of what does not belong \
on it, a unit or a paragraph on that subject is a finding, also when it is short, and also \
when it ends with a sentence that sends the reader to the other page.

When a whole unit is misplaced, report it with `whole` true. When a unit belongs where it is \
but one or more of its paragraphs do not, report the unit with `whole` false and name those \
paragraphs in `paragraphs`.

These are not findings:
- A unit that tells its own page's side of a subject two pages share (for example what a step \
costs, told on the page about that step, when there is also a page about costs).
- One or two sentences inside a paragraph that mention another page's subject and send the \
reader there.
- A unit that fits its page, when another page also has something on the same subject. If two \
units tell the same thing at length, report the one that sits on the page whose scope does \
not cover it.
- A unit that would only read better in another order or under another heading on its own page.

Report every finding, the clearest first, at most {PLACEMENT_CONFIG["max_findings"]} for this \
request. The owner \
checks each finding by hand and can dismiss a wrong one in a moment, but a misplaced unit that \
is not reported stays hidden from them. So when you are in doubt, report it with certainty \
"low". An empty list is still the right answer when nothing is misplaced. Each finding has:
- `unit`: the reference of the section or sub-section, exactly as given.
- `whole`: true when the whole unit should move, false when only some of its paragraphs should.
- `paragraphs`: when `whole` is false, the numbers of the misplaced paragraphs (1 for p1); \
otherwise an empty list.
- `heading`: when `whole` is false, a short Hebrew heading (two to six words) for those \
paragraphs on the page they belong on, which says what they are about and opens with a Hebrew \
word; otherwise an empty string.
- `target`: the id of the page it belongs on.
- `near`: the reference of the unit on the target page that it should stand next to or be \
merged with, when there is one; otherwise an empty string.
- `certainty`: "high" when the two scopes leave no doubt; "medium" when the scopes point to \
the other page but a reader could defend either; "low" when you are in doubt.
- `reason`: one or two English sentences that say what the unit or the paragraph is about and \
which words of the two scopes decide it. Refer to pages by id and to units by reference; \
write no Hebrew."""

SCHEMA = object_schema({"findings": {"type": "array", "items": object_schema({
    "unit": {"type": "string"},
    "whole": {"type": "boolean"},
    "paragraphs": {"type": "array", "items": {"type": "integer"}},
    "heading": {"type": "string"},
    "target": {"type": "string"},
    "near": {"type": "string"},
    "certainty": {"type": "string", "enum": list(CERTAINTIES)},
    "reason": {"type": "string"},
})}})


def _paragraph_problem(unit: Unit, numbers: Collection[int], heading: str) -> str:
    """Why a paragraph finding of ``unit`` cannot be a suggestion ("" when it can)."""
    if not all(1 <= number <= len(unit.blocks) for number in numbers):
        return "a paragraph number the unit does not have"
    if not numbers:
        return "no paragraph named"
    ordered = sorted(set(numbers))
    if ordered != list(range(ordered[0], ordered[-1] + 1)):
        return "the paragraphs named are not next to each other"
    try:
        checked_heading(heading)
    except SectionError as error:
        return f"the heading cannot be used: {error}"
    return ""


def _all_of(unit: Unit | None, finding: Mapping[str, Any]) -> bool:
    """A paragraph finding that names every paragraph of a unit with nothing under it: moving
    that is moving the unit."""
    return (unit is not None and not finding["whole"] and unit.only_own
            and sorted(set(finding["paragraphs"])) == list(range(1, len(unit.blocks) + 1)))


def _problem(wiki: PlacementInput, pages: Collection[str], finding: Mapping[str, Any]) -> str:
    unit = wiki.units.get(finding["unit"])
    if unit is None:
        return "unknown unit"
    if unit.page_id not in pages:
        return "the unit is not on a page of this request"
    if finding["target"] not in wiki.by_page:
        return "unknown target page"
    if finding["target"] == unit.page_id:
        return "the target is the unit's own page"
    if not finding["whole"]:
        return _paragraph_problem(unit, finding["paragraphs"], finding["heading"])
    return ""


def _near(wiki: PlacementInput, target: str, ref: str) -> dict[str, Any] | None:
    """The unit ``ref`` names when it is on ``target`` (the finding's place hint), else ``None``."""
    unit = wiki.units.get(ref)
    if unit is None or unit.page_id != target:
        return None
    return {"ref": unit.ref, "heading": unit.heading, "parent": unit.parent, "level": unit.level}


def checked(wiki: PlacementInput, pages: Collection[str], answer: Mapping[str, Any]
            ) -> list[dict[str, Any]]:
    """The answer's findings (at most ``placement.max_findings``), each resolved against the
    wiki and with its ``problem`` (see the module docstring)."""
    found = []
    for finding in answer["findings"][:PLACEMENT_CONFIG["max_findings"]]:
        unit = wiki.units.get(finding["unit"])
        if _all_of(unit, finding):
            finding = {**finding, "whole": True}
        problem = _problem(wiki, pages, finding)
        whole = bool(finding["whole"])
        numbers = sorted(set(finding["paragraphs"])) if not whole else []
        blocks = ([unit.blocks[number - 1] for number in numbers]
                  if unit is not None and not whole and not problem else [])
        found.append({
            "page_id": unit.page_id if unit else "",
            "unit": {"ref": finding["unit"], "heading": unit.heading if unit else "",
                     "parent": unit.parent if unit else None, "level": unit.level if unit else 0},
            "whole": whole,
            "paragraphs": numbers,
            "blocks": blocks,
            "heading": "" if whole else finding["heading"].strip(),
            "target": finding["target"],
            "near": _near(wiki, finding["target"], finding["near"]),
            "certainty": finding["certainty"],
            "reason": finding["reason"],
            "problem": problem,
        })
    return found
