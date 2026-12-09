"""Which pages a section move touched and has not asked about yet (``step_8_write_pages.
moves_due``), and the state a move stores for a page whose fixes wait (``fixes_file.
carried_state``). Synthetic moves and pages only."""

from __future__ import annotations

from typing import Any

from step_8_write_pages.fixes_file import carried_state
from step_8_write_pages.moves_due import ARRIVED, LEFT, arrived, due, events, left


def move(move_id: int, source: str, target: str, claims: list[str], heading: str = "חלק",
         *, cut: bool = False, undone: bool = False, paragraph: str | None = None
         ) -> dict[str, Any]:
    request = {"source": source, "target": target, "unit": {"heading": heading, "parent": None},
               "paragraph": None if paragraph is None else {"blocks": ["p-1"],
                                                            "heading": paragraph}}
    return {"id": move_id, "request": request, "claims": claims, "cut": cut,
            **({"undone": "2026-01-01T00:00:00Z"} if undone else {})}


def roles(found: dict[str, list[Any]]) -> dict[str, list[tuple[str, list[int]]]]:
    return {page: [(touch.role, touch.event.moves) for touch in touches]
            for page, touches in found.items()}


def test_a_move_touches_the_page_it_left_and_the_page_it_arrived_at() -> None:
    assert roles(due([move(1, "a", "b", ["g-1"])], {})) == {"a": [(LEFT, [1])],
                                                           "b": [(ARRIVED, [1])]}
    assert due([move(1, "a", "b", ["g-1"])], {"a": {1}, "b": {1}}) == {}
    assert roles(due([move(1, "a", "b", ["g-1"])], {"a": {1}})) == {"b": [(ARRIVED, [1])]}


def test_a_unit_moved_on_before_its_page_was_asked_left_the_first_page_for_the_last() -> None:
    moves = [move(1, "a", "b", ["g-1", "g-2"]), move(2, "b", "c", ["g-1", "g-2"], "שם חדש")]
    [event] = events(moves, {})
    assert (event.source, event.holder, event.moves, event.heading) == ("a", "c", [1, 2], "שם חדש")
    assert roles(due(moves, {})) == {"a": [(LEFT, [1, 2])], "c": [(ARRIVED, [1, 2])]}
    # b was asked about the first move before the second: two events
    asked = {"a": {1}, "b": {1}}
    assert roles(due(moves, asked)) == {"b": [(LEFT, [2])], "c": [(ARRIVED, [2])]}


def test_a_paragraph_moved_on_from_an_arrived_unit_is_an_event_of_its_own() -> None:
    moves = [move(1, "a", "b", ["g-1", "g-2"]), move(2, "b", "c", ["g-1"], paragraph="פסקה")]
    assert roles(due(moves, {})) == {"a": [(LEFT, [1])], "b": [(ARRIVED, [1]), (LEFT, [2])],
                                     "c": [(ARRIVED, [2])]}


def test_a_unit_moved_back_an_undone_move_and_a_cut() -> None:
    assert due([move(1, "a", "b", ["g-1"]), move(2, "b", "a", ["g-1"])], {}) == {}
    assert due([move(1, "a", "b", ["g-1"], undone=True)], {}) == {}
    assert roles(due([move(1, "a", "b", ["g-1"], cut=True)], {})) == {"a": [(LEFT, [1])]}


def test_an_arrived_entry_names_its_heading_and_the_two_hints() -> None:
    [event] = events([move(1, "a", "b", ["g-1", "g-2"], "מחירים")], {})
    body = ("פתיח.[^g-1] ראו [[a|הדף הקודם]] על המחירים.\n\n## תורים\n\nמשפט.[^g-9]\n\n"
            "## מחירים\n\nמחיר אחד.[^g-1] מחיר שני.[^g-2]\n")
    entry = arrived(body, event, {"g-1", "g-2", "g-9"})
    assert entry.headings == ["מחירים"] and entry.claims == ["g-1", "g-2"]
    assert entry.also_cited == ["g-1"] and entry.source == "a"
    assert entry.linking == ["ראו [[a|הדף הקודם]] על המחירים."]
    renamed = body.replace("## מחירים", "## עלויות")
    assert arrived(renamed, event, {"g-1", "g-2"}).headings == ["the opening paragraph", "עלויות"]


def test_a_left_entry_names_the_points_that_went_with_it() -> None:
    [event] = events([move(1, "a", "b", ["g-1"], "מחירים")], {})
    points = [{"kind": "fact", "statement": "הלכה", "claims": ["g-1", "g-5"]},
              {"kind": "fact", "statement": "נשארה", "claims": ["g-7"]}]
    entry = left(event, points)
    assert (entry.heading, entry.holder, entry.statements) == ("מחירים", "b", ["הלכה"])


def state(**claims: str) -> dict[str, Any]:
    return {"writer": "w", "brief": "b", "claims": claims}


def test_a_move_keeps_what_a_waiting_page_was_not_written_for_due() -> None:
    stored = state(old="1", changed="1", removed="1")
    before = state(old="1", changed="2", new="1", moved="1")  # asked about: fixes wait
    after = state(old="1", changed="2", new="1", arrived="1")  # the move took moved, brought arrived
    assert carried_state(stored, before, after) == state(
        old="1", changed="1", arrived="1", removed="1")
    assert carried_state(before, before, after) == after  # a current page: step 8's state
