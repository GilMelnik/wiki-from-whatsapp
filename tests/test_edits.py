"""The shared mechanism for a model's ``{old, new}`` edits (``step_8_write_pages.edits``): both
ways of applying, what touching means, an edit that is not located, an empty ``new``."""

from __future__ import annotations

from step_8_write_pages.edits import Located, RunningBody, locate, spliced, touches, touching

BODY = "one two three. four five six.\n"


def edit(old: str, new: str) -> dict[str, str]:
    return {"old": old, "new": new}


def test_an_edit_is_located_only_when_its_old_occurs_exactly_once() -> None:
    assert locate(BODY, edit("two", "2")) == Located(4, 7, "2")
    assert locate(BODY, edit("o", "0")) is None  # many times
    assert locate(BODY, edit("seven", "7")) is None  # not there
    assert locate(BODY, edit("", "x")) is None  # an empty old never is


def test_against_the_body_before_every_edit_is_looked_up_there_and_all_are_made() -> None:
    edits = [edit("five", "5"), edit("one two", "1"), edit("three.", "three!")]
    found = [locate(BODY, item) for item in edits]
    assert touching(found) == [False, False, False]
    assert spliced(BODY, found) == "1 three! four 5 six.\n"


def test_two_edits_on_the_same_text_touch_and_edits_side_by_side_do_not() -> None:
    found = [locate(BODY, edit("two three", "x")), locate(BODY, edit("three.", "y")),
             locate(BODY, edit("four", "z")), None]
    assert touching(found) == [False, True, False, False]
    assert touching([locate(BODY, edit("one ", "")), locate(BODY, edit("two", "2"))]) == [False, False]


def test_a_join_closes_up_where_an_edit_deletes() -> None:
    def closed(left: str, new: str, right: str) -> str:
        return left.rstrip(" ") + " " + right.lstrip(" ") if not new else left + new + right

    found = [locate(BODY, edit("two", "")), locate(BODY, edit("five", ""))]
    assert spliced(BODY, found) == "one  three. four  six.\n"
    assert spliced(BODY, found, closed) == "one three. four six.\n"


def test_one_after_another_each_edit_is_looked_up_in_the_body_as_it_stands() -> None:
    running = RunningBody(BODY)
    first = running.locate(edit("two", "TWO two"))
    running.apply(first)
    assert running.body == "one TWO two three. four five six.\n"
    assert running.locate(edit("two", "x")) == Located(8, 11, "x")  # in the new text
    assert running.locate(edit("TWO", "x")) is not None
    assert running.spans == [(4, 11)]


def test_one_after_another_the_spans_made_follow_the_text_and_a_deletion_leaves_a_point() -> None:
    running = RunningBody(BODY)
    running.apply(running.locate(edit("four", "")))
    running.apply(running.locate(edit("one", "first")))
    assert running.body == "first two three.  five six.\n"
    assert running.spans == [(17, 17), (0, 5)]
    assert running.touches_applied(running.locate(edit("first", "1")))
    assert running.touches_applied(running.locate(edit(".  f", ". f")))  # spans the deletion
    assert not running.touches_applied(running.locate(edit("five", "5")))
    assert not running.touches_applied(running.locate(edit("three. ", "3. ")))  # ends at it


def test_touches_an_empty_span_only_across_it() -> None:
    assert touches(2, 5, (4, 4)) and not touches(4, 6, (4, 4)) and not touches(1, 4, (4, 4))
    assert touches(2, 5, (4, 9)) and not touches(2, 4, (4, 9))
