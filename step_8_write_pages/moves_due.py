"""Which pages a section move touched and has not asked about yet, and what an update request
tells about it (task 98, part B).

Every move the owner stored and did not undo (the moves log, ``SECTION_MOVES_PATH``) touches
two pages: the one the unit LEFT and the one it ARRIVED at. A unit moved on again before the
page it passed through was asked about it is one EVENT from the first source to the page that
holds it now: a unit moved A to B and later B to C left A for C, and B is not touched by it
(``events``). A later move continues an event only when it takes every claim of it (a move of
one paragraph of an arrived unit is an event of its own). A unit moved back to where it came
from touches nothing. A cut (no place) leaves its source; the page that gets its claims is
asked about them as new claims.

An event is DUE for a page it touches until that page has been asked about every move of it
(``due``; the fixes file keeps the move ids each page was asked about). A log entry without an
id or a request (written by hand) is logged and touches no page. What the request says:

- ``arrived``: the unit's heading here (the heading the last move gave it; when that heading is
  not on the page any more, the headings of the sections whose sentences cite its claims), the
  page it came from, the claims it brought that are the page's now, and two hints worked out by
  code: ``also_cited``, the claims cited both inside the unit and by a sentence outside it, and
  the sentences outside it that link to the page it came from;
- ``left``: the unit's heading, the page that holds it now and the statements of the points it
  took there (the holder's points that hold one of its claims).
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from step_8_write_pages.checks import cited_ids, sentence_spans
from step_8_write_pages.points import Point
from step_8_write_pages.sections import SectionError, UnitRef, find_unit, outline
from utils.wiki_links import find_wiki_links

ARRIVED = "arrived"
LEFT = "left"
logger = logging.getLogger(__name__)


@dataclass
class Event:
    """A unit's journey: the moves it took (ids, in order), the page it left, the page that
    holds it now, its heading as the last move gave it, its claims and whether it was cut."""

    moves: list[int]
    source: str
    holder: str
    heading: str
    claims: set[str]
    cut: bool


def _heading(move: Mapping[str, Any]) -> str:
    request = move["request"]
    paragraph = request.get("paragraph")
    return paragraph["heading"] if paragraph else request["unit"]["heading"]


def events(moves: Sequence[Mapping[str, Any]], asked: Mapping[str, Collection[int]]
           ) -> list[Event]:
    """The events of the moves log's ``moves`` that were not undone (see the module docstring);
    ``asked``: the move ids each page was asked about."""
    found: list[Event] = []
    for move in moves:
        if move.get("undone"):
            continue
        if not isinstance(move.get("id"), int) or not isinstance(move.get("request"), Mapping):
            logger.warning(f"A move of the moves log has no id or no request; no page is asked "
                           f"about it: {str(dict(move))[:200]}")
            continue
        request, claims = move["request"], set(move.get("claims") or ())
        source, target = request["source"], request["target"]
        cut = bool(move.get("cut"))
        carried = next((event for event in reversed(found)
                        if event.holder == source and not event.cut and event.claims
                        and event.claims <= claims
                        and event.moves[-1] not in asked.get(source, ())), None)
        if carried is not None:
            carried.moves.append(move["id"])
            carried.holder, carried.heading, carried.cut = target, _heading(move), cut
            claims -= carried.claims
            if not claims:
                continue
        found.append(Event([move["id"]], source, target, _heading(move), claims, cut))
    return [event for event in found if event.source != event.holder]


@dataclass(frozen=True)
class Touch:
    """An event as one page sees it: ``role`` is ``arrived`` or ``left``."""

    role: str
    event: Event


def due(moves: Sequence[Mapping[str, Any]], asked: Mapping[str, Collection[int]]
        ) -> dict[str, list[Touch]]:
    """By page, the events that touch it and that it has not been asked about yet."""
    pending: dict[str, list[Touch]] = {}
    for event in events(moves, asked):
        pages = [(event.source, LEFT)] + ([] if event.cut else [(event.holder, ARRIVED)])
        for page_id, role in pages:
            if not set(event.moves) <= set(asked.get(page_id, ())):
                pending.setdefault(page_id, []).append(Touch(role, event))
    return pending


@dataclass(frozen=True)
class Arrived:
    """What an ``arrived`` entry says (see the module docstring)."""

    headings: list[str]
    source: str
    claims: list[str]
    also_cited: list[str]
    linking: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Left:
    """What a ``left`` entry says (see the module docstring)."""

    heading: str
    holder: str
    statements: list[str]


def _unit_span(body: str, event: Event) -> tuple[int, int] | None:
    """Where the arrived unit stands in ``body``: its section under the heading the last move
    gave it (``None`` when that heading is not there once)."""
    matches = [section for section in outline(body) if section.heading == event.heading]
    if len(matches) != 1:
        return None
    try:
        unit = find_unit(body, UnitRef(matches[0].heading, matches[0].parent))
    except SectionError:
        return None
    return unit.start, unit.end


def arrived(body: str, event: Event, page_claims: Collection[str]) -> Arrived:
    """The ``arrived`` entry of ``event`` on the page whose body is ``body``."""
    claims = [sid for sid in sorted(event.claims) if sid in page_claims]
    spans = sentence_spans(body)
    unit = _unit_span(body, event)
    if unit is not None:
        inside = [span for span in spans if unit[0] <= span[0] < unit[1]]
        headings = [event.heading]
    else:
        inside = [span for span in spans if event.claims & set(cited_ids(body[span[0]:span[1]]))]
        headings = list(dict.fromkeys(
            next((section.heading for section in reversed(outline(body))
                  if section.start <= start), "the opening paragraph")
            for start, _ in inside))
    outside = [span for span in spans if span not in inside]
    within = {sid for start, end in inside for sid in cited_ids(body[start:end])}
    beyond = {sid for start, end in outside for sid in cited_ids(body[start:end])}
    linking = [body[start:end] for start, end in outside
               if any(link.kind == "page" and link.target == event.source
                      for link in find_wiki_links(body[start:end]))]
    return Arrived(headings, event.source, claims, sorted(within & beyond), linking)


def left(event: Event, holder_points: Sequence[Point]) -> Left:
    """The ``left`` entry of ``event``; ``holder_points``: the points of the page that holds
    the unit now."""
    statements = [point["statement"] for point in holder_points
                  if event.claims & set(point["claims"])]
    return Left(event.heading, event.holder, statements)
