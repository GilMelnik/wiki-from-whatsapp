"""``read`` of ``proposal_readers``: the check of an answer, what is asked and asked again, the
review files, and the command's exit code. A fake route; no model."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest

from proposal_readers import run as stage_run
from proposal_readers.answers import checked
from proposal_readers.kinds import KINDS
from proposal_readers.panel import READERS_CONFIG, StageError
from proposal_readers.read import Reading
from proposal_readers.routes import Answer, Call, RouteError
from tests.readers_fixtures import (
    CHECKS,
    LOGGER,
    QUEUE,
    SOUND,
    FakeRoute,
    ReadersWorkspace,
    all_sound,
    answer_of,
    items_in,
)

IDS = ("p:L1.1", "p:L1.2")
KIND = KINDS["language"]


@pytest.fixture()
def space(tmp_path: Path) -> ReadersWorkspace:
    made = ReadersWorkspace(tmp_path)
    made.prepare()
    return made


def test_a_whole_answer_counts() -> None:
    found = checked(KIND, IDS, answer_of({IDS[0]: SOUND, IDS[1]: ("fault", "Wrong.", "אחר")}))
    assert found.problems == [] and found.summary == "A synthetic summary."
    assert found.reviews[IDS[1]] == {"verdict": "fault", "note": "Wrong.", "suggestion": "אחר"}


def test_an_answer_with_a_wrong_id_verdict_or_shape_does_not_count() -> None:
    whole = answer_of(dict.fromkeys(IDS, SOUND))
    missing = checked(KIND, IDS, answer_of({IDS[0]: SOUND}))
    assert missing.problems == ["p:L1.2: no entry"]
    unknown = checked(KIND, IDS, answer_of(dict.fromkeys((*IDS, "p:L7.7"), SOUND)))
    assert unknown.problems == ["entry 3 names no item of the group"]
    wrong = checked(KIND, IDS, answer_of({IDS[0]: SOUND, IDS[1]: ("good", "", None)}))
    assert wrong.problems == ["p:L1.2: its verdict is not one of sound, minor, fault"]
    twice = checked(KIND, IDS, {**whole, "reviews": [*whole["reviews"], whole["reviews"][0]]})
    assert twice.problems == ["p:L1.1: more than one entry"]
    typed = checked(KIND, IDS, answer_of({IDS[0]: SOUND, IDS[1]: ("minor", "Note.", 3)}))
    assert typed.problems == ["p:L1.2: its note is a text and its suggestion a text or null"]
    extra = {**whole, "reviews": [{**entry, "more": 1} for entry in whole["reviews"]]}
    assert len(checked(KIND, IDS, extra).problems) == 2
    for shape in (None, [], {"reviews": []}, {"reviews": {}, "summary": ""},
                  {"reviews": [], "summary": None}):
        assert checked(KIND, IDS, shape).problems == ["an answer is {reviews: [entry], summary: "
                                                      "text}"]


def test_each_reader_of_a_group_is_asked_once_and_its_review_is_stored(space: ReadersWorkspace
                                                                       ) -> None:
    route = FakeRoute()
    assert space.read(route) == []
    [calls] = route.asked
    assert [call.id for call in calls] == ["G01-A", "G01-B", "G01-C"]
    assert [call.reader.model for call in calls] == [
        entry["model"] for entry in READERS_CONFIG["kinds"]["language"]["panel"]]
    stage = space.round()
    stored = stage.prompt_path("G01").read_text(encoding="utf-8")
    assert calls[1].user == f"Reader 2 of 3.\n\n{stored}" and calls[1].items == 4
    # readers 1 and 2 are the same model: only the line that names them parts their requests
    assert calls[0].reader.model == calls[1].reader.model and calls[0].system == calls[1].system
    assert calls[0].user != calls[1].user
    review = json.loads((stage.folder / "reviews" / "G01-B.json").read_text(encoding="utf-8"))
    assert {key: review[key] for key in ("reader", "letter", "model", "effort", "route", "usage")
            } == {"reader": "reader-2", "letter": "B", "model": "claude-opus-5-5",
                  "effort": "high", "route": "fake", "usage": {"tokens": 1}}
    assert review["reviews"][QUEUE] == {"verdict": "sound", "note": "", "suggestion": None}
    assert review["asked_at"] and review["summary"] == "A synthetic summary."
    again = FakeRoute()
    assert space.read(again) == [] and again.asked == []


def test_only_missing_or_broken_reviews_are_asked(space: ReadersWorkspace) -> None:
    space.read(FakeRoute())
    reviews = space.round().folder / "reviews"
    (reviews / "G01-A.json").unlink()
    broken = json.loads((reviews / "G01-C.json").read_text(encoding="utf-8"))
    del broken["reviews"][CHECKS]
    (reviews / "G01-C.json").write_text(json.dumps(broken), encoding="utf-8")
    route = FakeRoute()
    assert space.read(route) == []
    assert [[call.id for call in calls] for calls in route.asked] == [["G01-A", "G01-C"]]
    (reviews / "G01-B.json").write_text("not json", encoding="utf-8")
    route = FakeRoute()
    space.read(route)
    assert [call.id for call in route.asked[0]] == ["G01-B"]


def test_an_answer_that_does_not_count_is_asked_again_and_then_reported(space: ReadersWorkspace
                                                                        ) -> None:
    def respond(call: Call) -> Any:
        if call.reader.letter == "B":
            return answer_of(dict.fromkeys(items_in(call.user)[1:], SOUND))
        if call.reader.letter == "C":
            return Answer(call, error="the command reports an error", raw="its text")
        return all_sound(call)

    route = FakeRoute(respond)
    assert space.read(route) == ["G01-B", "G01-C"]
    assert [[call.id for call in calls] for calls in route.asked] == [
        ["G01-A", "G01-B", "G01-C"], ["G01-B", "G01-C"]]
    # only an answer that came and was refused must not be served again from a cache
    assert [call.again for call in route.asked[1]] == [True, False]
    failed = space.round().failed
    assert sorted(path.name for path in failed.iterdir()) == [
        "G01-B-01.json", "G01-B-02.json", "G01-C-01.json", "G01-C-02.json"]
    kept = json.loads((failed / "G01-B-01.json").read_text(encoding="utf-8"))
    assert kept["problems"] == [f"{QUEUE}: no entry"] and len(kept["answer"]["reviews"]) == 3
    kept = json.loads((failed / "G01-C-01.json").read_text(encoding="utf-8"))
    assert (kept["problems"], kept["raw"]) == (["the command reports an error"], "its text")
    later = FakeRoute()
    assert space.read(later) == []
    assert [(call.id, call.again) for call in later.asked[0]] == [("G01-B", True),
                                                                  ("G01-C", False)]


def test_a_reading_needs_only_the_round_and_can_take_some_groups(space: ReadersWorkspace) -> None:
    space.prepare("two", max_items=3)
    route = FakeRoute()
    for path in (space.ws.fixes_path, space.ws.artifact.edited, space.ws.plan_path):
        path.unlink()
    assert Reading(space.kind, space.round("two"), route, LOGGER, ["G02"]).run(1) == []
    assert [call.id for call in route.asked[0]] == ["G02-A", "G02-B", "G02-C"]
    with pytest.raises(StageError, match="no groups \\['G09'\\]"):
        Reading(space.kind, space.round("two"), route, LOGGER, ["G09"])


# ------------------------------------------------------------------------- the command


class Command:
    """``run.main`` on the workspace, each route a fake (the api one costs money);
    ``batches``: whether each api route was made to ask by batch."""

    def __init__(self, space: ReadersWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
        self.claude, self.api = FakeRoute(), FakeRoute()
        self.claude.name, self.api.name, self.api.paid = "claude", "api", True
        self.batches: list[bool] = []
        monkeypatch.setattr(stage_run, "KINDS", {"language": space.kind})
        monkeypatch.setattr(stage_run, "PageFiles", lambda logger: space.files)
        monkeypatch.setattr(stage_run, "ClaudeRoute", lambda folder, logger: self.claude)
        monkeypatch.setattr(stage_run, "ApiRoute", self._api_route())

    def _api_route(self) -> type:
        command = self

        class Made:
            name = "api"

            def __new__(cls, logger: logging.Logger, *, batch: bool) -> FakeRoute:
                command.batches.append(batch)
                return command.api

        return Made

    def __call__(self, *words: str) -> int:
        return stage_run.main([words[0], "language", *words[1:]])


@pytest.fixture()
def command(space: ReadersWorkspace, monkeypatch: pytest.MonkeyPatch) -> Command:
    return Command(space, monkeypatch)


def test_read_defaults_to_the_claude_route_and_exits_with_1_while_a_review_is_missing(
        command: Command) -> None:
    command.claude.respond = lambda call: Answer(call, error="no")
    assert command("read", "one") == 1
    assert len(command.claude.asked) == READERS_CONFIG["attempts"] and command.api.asked == []
    command.claude.respond = all_sound
    assert command("read", "one") == 0
    assert command("read", "none") == 1  # no such round


def test_the_paid_route_makes_no_call_without_pay(command: Command) -> None:
    api = ("read", "one", "--route", "api")
    assert command(*api) == 1 and command(*api, "--estimate", "--pay") == 0
    assert command.api.asked == [] and command.claude.asked == []
    assert command(*api, "--pay", "--sync") == 0
    assert len(command.api.asked) == 1 and command.batches == [True, True, False]


def test_a_broken_route_stops_the_read(command: Command) -> None:
    def refuse(call: Call) -> Any:
        raise RouteError("the wrong login")

    command.claude.respond = refuse
    assert command("read", "one") == 1
    assert len(command.claude.asked) == 1


def test_the_whole_stage_through_the_command(command: Command, space: ReadersWorkspace) -> None:
    before = space.root / "before.json"
    before.write_bytes(space.ws.artifact.edited.read_bytes())
    assert command("prepare", "two", "--max-items", "3") == 0
    assert command("prepare", "two") == 1  # it has packets
    for name in ("read", "collect", "publish", "decide"):
        assert command(name, "two") == 0
    assert not space.reviews_path.exists() and set(space.statuses().values()) == {"proposed"}
    assert command("publish", "two", "--real") == 0
    assert command("verify", "two", str(before)) == 1  # not decided yet
    assert command("decide", "two", "--real") == 0
    assert set(space.statuses().values()) == {"accepted"}
    assert command("verify", "two", str(before)) == 0
