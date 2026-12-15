"""The update call's prompt: FIXES to a written page, never the page again (task 98).

The system prompt is the writer's own rules (``page_engine.model.rules.SYSTEM_RULES``, unchanged)
followed by the update's part (``UPDATE_RULES``, the fix kinds of ``pages.fixes.kinds``) and what to
return (``UPDATE_SCHEMA``: ``{fixes: [{kind, why, edits, joins, points, left_out}]}``,
``page_engine.fixes.fix``). The request (``update_prompt``), after the catalogue segment:
``<page>``, ``<current_article>`` (the body as code left it, ``fix.base_page``: the marks of
claims that are no longer the page's taken out), ``<current_points>``, ``<changes>`` and
``<claims>``, which holds only the new and the changed claims and the claims the arrived units cite
(the page's other claims are told by sentences that stay as they are).

``<changes>`` lists, one per line: ``new: <id>``, ``changed: <id>``, ``removed: <id>``, each
sentence that lost a mark (as it reads now), each point whose last claim left the page, each
unit that ``arrived`` (``page_engine.fixes.moves_due.Arrived``) or ``left`` (``Left``), and a
line when the page's title, description or scope changed.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from page_engine.fixes.fix import FIX_KINDS, FIXES_CONFIG, Base, PageParts, base_page
from page_engine.fixes.moves_due import ARRIVED, Arrived, Left, Touch, arrived, left
from page_engine.model.edits import EDIT_SCHEMA
from page_engine.model.inputs import PageContext
from page_engine.model.points import Point
from page_engine.model.rules import (
    POINTS_PROPERTIES,
    SYSTEM_RULES,
    catalogue_segment,
    claims_block,
    object_schema,
    page_block,
)
from utils.llm_client import CacheSegment

_UPDATE_RULES = """

## Updating an existing article
You do not write from scratch and you do not return the article. You return FIXES to \
<current_article>, because something about the page changed. The current article may contain \
edits by the wiki's editor: keep them. Everything a fix does not touch stays exactly as it is. \
Each fix is shown to the editor, who accepts or rejects it as a whole. A fix is one problem \
with everything its solution needs: all the edits, joins, points and left-out claims that \
only make sense together go into the same fix, wherever in the article they are. Changes \
that depend on each other are never split across fixes, and two problems that need to \
change the same sentence are one fix. Problems that can be solved apart are separate \
fixes, so that the editor can accept one and reject another: whichever of them the editor \
accepts, the article must read correctly.

- <current_points> lists the points the current article was written from (`kind | statement \
| claims`) and the claims it left out.
- <changes> lists what changed:
  - claims that are `new` to the page (no sentence tells them yet), `changed` (counts, dates, \
role or wording; their line in <claims> shows the current version) and `removed` (their marks \
are already taken out; the sentences that lost a mark are listed);
  - units that `arrived` from another page: the text was written for that page and was moved \
here word for word, under the heading named. `also_cited` lists the claims that are cited both \
inside the unit and by a sentence elsewhere in the article. `linking` lists the sentences \
elsewhere in the article that link to the page the unit came from;
  - units that `left` for another page, with the points they took: that subject is now told \
there;
  - whether the page's title, description or scope changed (see <page>).
- <claims> holds the new and the changed claims and the claims the arrived units cite. The \
page's other claims are not shown: the article already tells them, and their sentences stay.

What a fix may do (its `kind`):
{kinds}

Rules for every fix:
- A fix states nothing that the article or the claims shown do not already say.
- Everything you add or change follows the writing rules.
- Every fix answers a line of <changes>. To take a change in, a fix may rewrite or \
restructure text that the change did not touch, for example an existing sentence that \
takes in a detail from an arrived unit or from a new claim. Propose nothing that no line \
of <changes> gives a reason for: the wording of the rest of the article is checked in a \
later step.
- Every new claim is accounted for: told by a fix or left out by a fix.
- A new claim earns new text only for what the article does not yet say: another fact, number, \
condition, provider, change or disagreement. When the article already says it, in other words or \
from an earlier time, add only the claim's mark to that sentence. When that sentence gives a time \
and the claim is newer, also bring the time up to date, in as few words as you can: move \
"נכון ל..." to the claim's month, and take out a warning that the information may be out of date \
when writing rule 5 no longer asks for one. That a thing was said again is not news: it adds a \
mark and at most a newer date, never a sentence. In an update many claims add only a mark.
- The month in a claim's line is when it was SAID, not when the thing happened: never date an \
event by it ("בספטמבר 2026 הקופה דחתה"), unless the claim's text itself gives the date of the \
event. A new sentence carries a date only where writing rule 5 asks for one; a report is not \
dated only because it is new.
- Change a date the article already gives ("נכון ל...") only when a new or changed claim backs \
that very statement. A statement that no line of <changes> speaks about keeps its date.
- One member's report is told as one member's ("חבר סיפר", "לפי חבר אחד"), never as "נמסר" and \
never as a plain fact.
- When a new claim disagrees with what the article already says about the same thing, tell it \
next to that sentence and say which is newer. Do not leave the two apart, and do not set \
against each other two claims that are about different things.
- Prefer a new short sentence to a longer old one. Do not add a clause to a sentence that \
already has two.
- An empty list is the right answer for a page that needs nothing.

## What you return
A JSON object with `fixes`: the list of fixes, in the order the editor should read them. Each \
fix has:
- `kind`: one of the kinds above.
- `why`: one or two English sentences for the wiki's editor: what is wrong and what the fix \
does.
- `edits`: the changes to the body of <current_article>. Each is `{{old, new}}`: `old` is a \
piece of the current body copied exactly, marks and links included, long enough to occur only \
once in it; `new` is the text that replaces it. To add text, take the sentence before the \
place as `old` and return it followed by the addition as `new`. An empty `new` deletes `old`. \
No two edits, of one fix or of two, touch the same text. A fix that only leaves a claim out \
has no edits.
- `joins`: one `{{claim, to}}` for each claim that joins the point that holds the claim `to` (a \
repeat that is merged; a new claim that an existing sentence already tells). A claim that \
gets a sentence of its own is not a join: make it a new point in `points`.
- `points`: the new points the fix makes, each with `kind`, `statement` (the point in one \
short Hebrew sentence, no marks, no links) and `claims`.
- `left_out`: one `{{claim, reason}}` for each main claim the fix decides not to tell.
A claim named in `joins`, in a new point or in `left_out` leaves the point it was in, and a \
point left with no claim is dropped. `questions` and `related` stay as they are."""

UPDATE_RULES = _UPDATE_RULES.format(kinds="\n".join(
    f"- `{name}`: {text}" for name, text in FIXES_CONFIG["kinds"].items()))
UPDATE_SYSTEM = SYSTEM_RULES + UPDATE_RULES

_TEXT = {"type": "string"}
_LIST = "array"
UPDATE_SCHEMA = object_schema({"fixes": {"type": _LIST, "items": object_schema({
    "kind": {"type": "string", "enum": list(FIX_KINDS)},
    "why": _TEXT,
    "edits": {"type": _LIST, "items": EDIT_SCHEMA},
    "joins": {"type": _LIST, "items": object_schema({"claim": _TEXT, "to": _TEXT})},
    "points": POINTS_PROPERTIES["points"],
    "left_out": POINTS_PROPERTIES["left_out"],
})}})


@dataclass(frozen=True)
class ClaimDelta:
    """What changed on a page since its text was written: short ids new to it, changed
    (record fingerprint differs) and removed, and whether its title / description / scope
    changed."""

    new: tuple[str, ...] = ()
    changed: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    brief_changed: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {"new": list(self.new), "changed": list(self.changed),
                "removed": list(self.removed), "brief_changed": self.brief_changed}


@dataclass(frozen=True)
class UpdateRequest:
    """Everything one page is asked about: its base (``fix.base_page``), its claim delta,
    the units that arrived and left by moves, the ids of those moves, the page titles by id
    and its current questions and related pages (shown, never asked for)."""

    base: Base
    delta: ClaimDelta
    arrived: list[Arrived] = field(default_factory=list)
    left: list[Left] = field(default_factory=list)
    moves: tuple[int, ...] = ()
    titles: Mapping[str, str] = field(default_factory=dict)
    meta: Mapping[str, Any] = field(default_factory=dict)

    @property
    def page(self) -> PageParts:
        return self.base.page

    def shown_claims(self) -> set[str]:
        """The claims ``<claims>`` holds."""
        return {*self.delta.new, *self.delta.changed,
                *(sid for unit in self.arrived for sid in unit.claims)}


def update_request(context: PageContext, current: Mapping[str, Any], delta: ClaimDelta,
                   touches: Sequence[Touch], points_of: Mapping[str, Sequence[Point]],
                   titles: Mapping[str, str]) -> UpdateRequest:
    """The request for ``context``'s page from its effective text ``current``
    (``page_engine.model.text.current_text``), its claim ``delta`` and the move events due for it
    (``moves_due.due``); ``points_of``: each page's stored points (a unit that left names the
    points it took to the page that holds it now). A claim no sentence tells any more after
    code deleted a sentence (``Base.orphaned``) is a new claim of the delta."""
    base = base_page(current, context)
    if base.orphaned:  # no sentence tells them any more: asked about as new claims
        delta = replace(delta, new=tuple(dict.fromkeys([*delta.new, *base.orphaned])),
                        changed=tuple(sid for sid in delta.changed if sid not in base.orphaned))
    came = [arrived(base.page.body, touch.event, context.ids)
            for touch in touches if touch.role == ARRIVED]
    went = [left(touch.event, points_of.get(touch.event.holder, ()))
            for touch in touches if touch.role != ARRIVED]
    moves = tuple(sorted({move for touch in touches for move in touch.event.moves}))
    meta = {key: current[key] for key in ("questions", "related")}
    return UpdateRequest(base, delta, came, went, moves, titles, meta)


def point_line(point: Point) -> str:
    """One stored point as an update reads it: ``kind | statement | claims``."""
    return f"{point['kind']} | {point['statement']} | {', '.join(point['claims'])}"


def _current_block(request: UpdateRequest) -> str:
    return "\n".join([
        "<current_article>",
        f"<meta>{json.dumps(dict(request.meta), ensure_ascii=False)}</meta>",
        "<body>", request.page.body, "</body>",
        "</current_article>",
    ])


def _points_block(page: PageParts) -> str:
    if not page.points and not page.left_out:
        return "<current_points>\nnone stored\n</current_points>"
    lines = [f"- {point_line(point)}" for point in page.points]
    if page.left_out:
        lines.append("left out: " + ", ".join(f"{e['claim']} ({e['reason']})"
                                              for e in page.left_out))
    return "<current_points>\n" + "\n".join(lines) + "\n</current_points>"


def _page_name(page_id: str, titles: Mapping[str, str]) -> str:
    return f"{page_id} ({titles[page_id]})" if page_id in titles else page_id


def _quoted(texts: Sequence[str]) -> str:
    return "; ".join(f"«{text}»" for text in texts) or "none"


def _changes_block(request: UpdateRequest) -> str:
    delta, titles = request.delta, request.titles
    lines = [f"new: {sid}" for sid in delta.new]
    lines += [f"changed: {sid}" for sid in delta.changed]
    lines += [f"removed: {sid}" for sid in delta.removed]
    lines += [f"sentence that lost a mark: «{change.after}»"
              + (" (it rests on no claim now)" if change.unreferenced else "")
              for change in request.base.lost]
    lines += [f"point gone (its last claim left the page): {point_line(point)}"
              for point in request.base.gone]
    lines += [f"arrived: under {_quoted(unit.headings)}, from {_page_name(unit.source, titles)}; "
              f"claims: {', '.join(unit.claims) or 'none'}; "
              f"also_cited: {', '.join(unit.also_cited) or 'none'}; "
              f"linking: {_quoted(unit.linking)}" for unit in request.arrived]
    lines += [f"left: «{unit.heading}», now on {_page_name(unit.holder, titles)}; "
              f"points: {_quoted(unit.statements)}" for unit in request.left]
    if delta.brief_changed:
        lines.append("the page's title, description or scope changed (see <page>)")
    return "<changes>\n" + "\n".join(lines) + "\n</changes>"


def update_prompt(context: PageContext, request: UpdateRequest
                  ) -> tuple[str, list[CacheSegment]]:
    """``(system, user)`` of an update (see the module docstring)."""
    shown = request.shown_claims()
    tail = "\n\n".join([
        page_block(context),
        _current_block(request),
        _points_block(request.page),
        _changes_block(request),
        claims_block([record for record in context.records if record["id"] in shown]),
        "Return the fixes.",
    ])
    return UPDATE_SYSTEM, [catalogue_segment(context), CacheSegment(tail)]
