"""Where a page accounts for each claim, and the claim moves an owner's save records (task 127b,
``page_engine.fixes.owner_edit``).

A PLACE is where the page accounts for a claim: ``{"point": {kind, statement}, "position":
[point index, claim index]}``, ``{"left_out": reason, "position": index}`` or ``None`` (nowhere:
a mention claim, or a main claim the page does not account for). A MOVE is ``{claim, role, mark,
from, to}``: the claim taken out of the place ``from`` and put ``to``; ``mark`` says why (its
marks all left the page, ``gone``; they came back, ``back``; its point is told by no sentence
any more, ``untold``; or again, ``told``). Moves are made one after another (``moved``), each
``from`` taken on the page as the moves before left it, so a save's moves made backwards
(``reversed_move``) put every claim, point and left-out entry back where it was, in the same
order: a dropped point is made again at its place, a claim goes back to its place in its point.
A ``to`` without a ``position`` goes at the end. Two places are the same place when they say the
same apart from the position (``bare``).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from page_engine.fixes.fix import PageParts
from page_engine.model.points import Point

GONE, BACK, UNTOLD, TOLD = "gone", "back", "untold", "told"
# A move made backwards says the opposite.
_REVERSED_MARKS = {GONE: BACK, BACK: GONE, UNTOLD: TOLD, TOLD: UNTOLD}
Place = dict[str, Any] | None
POSITION = "position"


def place_of(parts: PageParts, claim: str) -> Place:
    """Where ``parts`` account for ``claim`` (see the module docstring)."""
    for index, point in enumerate(parts.points):
        if claim in point["claims"]:
            return {"point": {"kind": point["kind"], "statement": point["statement"]},
                    POSITION: [index, point["claims"].index(claim)]}
    for index, entry in enumerate(parts.left_out):
        if entry["claim"] == claim:
            return {"left_out": entry["reason"], POSITION: index}
    return None


def bare(place: Place) -> Place:
    """``place`` without its position."""
    return None if place is None else {key: value for key, value in place.items()
                                       if key != POSITION}


def reversed_move(move: Mapping[str, Any], now: Place) -> dict[str, Any]:
    """``move`` made backwards, from the claim's place ``now``."""
    return {**move, "mark": _REVERSED_MARKS[move["mark"]], "from": now, "to": move["from"]}


def _same_point(point: Point, place: Mapping[str, Any]) -> bool:
    return (point["kind"], point["statement"]) == (place["kind"], place["statement"])


def _put(points: list[Point], left_out: list[dict[str, str]], claim: str, to: Place) -> None:
    """Put ``claim`` at the place ``to`` (at its position when it has one, else at the end)."""
    if to is None:
        return
    position = to.get(POSITION)
    if "point" in to:
        holder = next((point for point in points if _same_point(point, to["point"])), None)
        if holder is None:
            at = len(points) if position is None else min(position[0], len(points))
            points.insert(at, {**to["point"], "claims": [claim]})
        else:
            at = len(holder["claims"]) if position is None else position[1]
            holder["claims"].insert(min(at, len(holder["claims"])), claim)
        return
    at = len(left_out) if position is None else min(position, len(left_out))
    left_out.insert(at, {"claim": claim, "reason": to["left_out"]})


def moved(parts: PageParts, moves: Sequence[Mapping[str, Any]]) -> PageParts:
    """``parts`` with ``moves`` made one after another (see the module docstring); a point left
    with no claim is dropped as soon as it is."""
    points = [{**point, "claims": list(point["claims"])} for point in parts.points]
    left_out = [dict(entry) for entry in parts.left_out]
    for move in moves:
        if bare(move["to"]) == bare(move["from"]):
            continue
        claim = move["claim"]
        for point in points:
            point["claims"] = [sid for sid in point["claims"] if sid != claim]
        points = [point for point in points if point["claims"]]
        left_out = [entry for entry in left_out if entry["claim"] != claim]
        _put(points, left_out, claim, move["to"])
    return PageParts(parts.body, points, left_out)
