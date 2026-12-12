"""The page writer's second ask by edits (task 92), fake model only: which edits apply, the
points when they change, an unusable second answer, the whole-answer exception for an empty
body, a write, and an update that has none. Every page here is synthetic."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest

from step_8_write_pages.edits import find_once
from step_8_write_pages.inputs import Corpus, PageContext
from step_8_write_pages.prompts import WRITE_SCHEMA
from step_8_write_pages.second_ask import EDITS_SCHEMA, SecondAsk, second_ask
from step_8_write_pages.update_prompt import UPDATE_SCHEMA, ClaimDelta, update_request
from step_8_write_pages.writer import PageWriter
from tests.pages_fixtures import (
    FakeWriter,
    PagesWorkspace,
    article,
    edits_answer,
    main_ids_in,
    points_of,
)
from utils.llm_client import CacheSegment, _flatten

LOGGER = logging.getLogger("test-second-ask")
BODY = "Lead.\n\n## Part\n\nFirst sentence.[^g-1] Second sentence.[^g-2] Again.[^g-2]\n"
FIRST = {"points": [{"kind": "fact", "statement": "p", "claims": ["g-1", "g-2"]}],
         "left_out": [], "body": BODY, "questions": ["q?"], "related": []}
NEW_POINTS = {"points": [{"kind": "fact", "statement": "one", "claims": ["g-1"]},
                         {"kind": "warning", "statement": "two", "claims": ["g-2"]}],
              "left_out": [{"claim": "g-3", "reason": "local"}]}


def _ask(first: dict[str, Any] = FIRST) -> SecondAsk:
    return second_ask([CacheSegment("cat", cache=True), CacheSegment("page")], WRITE_SCHEMA,
                      first, ["a problem"])


def test_an_old_that_occurs_exactly_once_is_replaced_in_order_others_are_skipped() -> None:
    answer, record = _ask().patched(edits_answer(
        ("sentence", "x"),                                  # occurs twice: skipped
        ("Second sentence.[^g-2]", ""),                     # applied: a deletion
        ("First sentence.[^g-1]", "First sentence.[^g-1] Added.[^g-1]"),  # applied: an addition
        ("Added.[^g-1]", "Added, changed.[^g-1]"),          # applied to the patched body
        ("not in the body", "x"),                           # missing: skipped
        ("", "x")))                                         # empty: skipped
    assert answer["body"] == ("Lead.\n\n## Part\n\nFirst sentence.[^g-1] Added, changed.[^g-1]"
                              "  Again.[^g-2]\n")
    assert record == {"by": "edits", "usable": True, "applied": 3, "skipped": 3,
                      "points_changed": False}
    assert answer["points"] == FIRST["points"] and answer["questions"] == ["q?"]
    assert find_once("aaa", "aa") is None and find_once("abc", "b") == 1  # overlaps count


def test_the_points_change_only_when_the_answer_says_so() -> None:
    answer, record = _ask().patched(edits_answer(points=NEW_POINTS))
    assert record["usable"] and record["points_changed"] and record["applied"] == 0
    assert answer["points"] == NEW_POINTS["points"] and answer["left_out"] == NEW_POINTS["left_out"]
    assert answer["body"] == BODY
    ignored = {**edits_answer(("Again.[^g-2]", "")), **NEW_POINTS}  # points_changed false
    answer, record = _ask().patched(ignored)
    assert answer["points"] == FIRST["points"] and answer["left_out"] == []
    assert answer["body"] == BODY.replace("Again.[^g-2]", "") and not record["points_changed"]


@pytest.mark.parametrize("raw", [
    None, "text", {"body": "a whole answer"}, {"body_edits": [], "points": [], "left_out": []},
    {"body_edits": [{"old": "Lead."}], "points_changed": False, "points": [], "left_out": []},
    {"body_edits": [], "points_changed": True, "points": [{"kind": "fact"}], "left_out": []},
    {"body_edits": [], "points_changed": True, "points": [], "left_out": None},
])
def test_an_answer_not_of_the_shape_keeps_the_first_answer(raw: Any) -> None:
    answer, record = _ask().patched(raw)
    assert answer == FIRST and record["usable"] is False and record["applied"] == 0


def test_nothing_applied_and_nothing_changed_keeps_the_first_answer() -> None:
    for raw in (edits_answer(), edits_answer(("missing", "x"), ("sentence", "y"))):
        answer, record = _ask().patched(raw)
        assert answer == FIRST and record["usable"] is False


def test_only_an_empty_body_is_asked_for_the_whole_answer() -> None:
    by_edits = _ask()
    assert by_edits.by_edits and by_edits.schema is EDITS_SCHEMA
    text = _flatten(by_edits.user)
    assert text.startswith("catpage\n\n<previous_answer>\n") and "\n- a problem\n" in text
    assert "Do not return the whole answer again" in text
    assert by_edits.user[0] == CacheSegment("cat", cache=True)  # the cached prefix is the same
    whole = _ask({**FIRST, "body": " \n"})
    assert not whole.by_edits and whole.schema is WRITE_SCHEMA
    assert _flatten(whole.user).endswith("Return the whole answer again with these problems "
                                         "fixed. Keep everything else as it was.")
    assert whole.record() == {"by": "whole"}


def test_the_edits_schema_returns_only_the_changes() -> None:
    assert list(EDITS_SCHEMA["properties"]) == ["body_edits", "points_changed", "points",
                                                "left_out"]
    assert EDITS_SCHEMA["properties"]["points"] == WRITE_SCHEMA["properties"]["points"]
    assert EDITS_SCHEMA["properties"]["body_edits"]["items"]["required"] == ["old", "new"]


# ------------------------------------------------------------------ write and update


@pytest.fixture()
def page(tmp_path: Path) -> tuple[Corpus, PageContext]:
    ws = PagesWorkspace(tmp_path)
    corpus = Corpus.load(ws.sources, ws.plan_path, ws.assignments_path)
    return corpus, corpus.context("agencies", corpus.catalogue())


BAD = " ראו [[nowhere|שם]]."


def test_a_write_is_fixed_by_edits(page: tuple[Corpus, PageContext]) -> None:
    corpus, context = page
    good = article(sorted(context.ids), "agencies")

    def respond(system: Any, user: Any, task: str) -> dict[str, Any]:
        if "<previous_answer>" in _flatten(user):
            return edits_answer((BAD, ""))
        return {**points_of(main_ids_in(user)), "body": good + BAD, "questions": ["ש?"],
                "related": []}

    write = FakeWriter(respond=respond)
    text = PageWriter(write, FakeWriter("fake-update"), corpus.plan, LOGGER).write(context)
    assert [call["schema"] for call in write.calls] == [WRITE_SCHEMA, EDITS_SCHEMA]
    assert text.body == good.strip() + "\n" and text.report["final_problems"] == []
    assert text.report["repairs"] == [] and text.report["second_ask"]["applied"] == 1


def test_an_update_has_no_second_ask(page: tuple[Corpus, PageContext]) -> None:
    """The update's answer is a list of fixes, checked and stored as proposals: a fix with a
    problem is shown with it, never sent back to the model (task 98)."""
    corpus, context = page
    current = {"body": article(sorted(context.ids), "agencies"), "questions": ["ש?"],
               "related": [], **points_of(context.main_ids)}
    broken = {"kind": "pointer", "why": "x", "edits": [{"old": "nowhere", "new": BAD}],
              "joins": [], "points": [], "left_out": []}
    update = FakeWriter("fake-update", respond=lambda system, user, task: {"fixes": [broken]})
    writer = PageWriter(FakeWriter(), update, corpus.plan, LOGGER)
    call = writer.update_call(context, update_request(context, current, ClaimDelta(), [], {}, {}))
    assert writer.ask_fixes(call) == [broken]
    assert [c["schema"] for c in update.calls] == [UPDATE_SCHEMA]
