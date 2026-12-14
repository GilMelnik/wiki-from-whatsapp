"""A list asked again by the same-complaint check (``step_5_same_complaint.run``): the earlier
groups stay and only the claims new to the list are judged (the owner's rule), except for a
first answer, ``--rebuild`` and a stored answer without its list. A fake model, synthetic data."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable

import pytest

from step_5_same_complaint.changes import RELEASED, CheckRecord
from step_5_same_complaint.claim_records import load_claim_records
from step_5_same_complaint.release import WAITING, Check
from tests.same_complaint_support import FakeModel, World, changes_path, run_check, same_text
from utils.json_io import read_json_file, write_json_file

DEPOSIT = {"deposit": "did not return the deposit"}
SLOW = {"slow": "answers very slowly"}


class Story:
    """The agency: two deposit complaints and a slow one; the clinic: two deposit complaints.
    The first answer groups the deposit complaints; the update brings a second slow-answer
    complaint about the agency ("n"), and the new answer groups the slow answers only."""

    def __init__(self, root: Path) -> None:
        self.world = World(root)
        add = self.world.add
        self.ids = {
            "a": add(["e0001"], [1], text="They kept my deposit."),
            "b": add(["e0001"], [2], text="The deposit never came back."),
            "c": add(["e0001"], [3], text="Very slow answers."),
            "d": add(["e0002"], [4], text="The clinic lost the deposit."),
            "e": add(["e0002"], [5], text="The clinic kept the deposit too."),
        }
        self.answers = root / "same_complaint.json"
        self.model = FakeModel(same_text(DEPOSIT))

    def run(self, answer: Callable[[str, dict[str, str]], Any] | None = None,
            **kwargs: Any) -> dict[str, Any]:
        self.sources = self.world.write()
        if answer is not None:
            self.model = FakeModel(answer)
        return run_check(self.sources, self.model, **kwargs)

    def bring_new_claim(self) -> None:
        self.ids["n"] = self.world.add(["e0001"], [6], text="Slow, slow answers.")

    def entry(self, entity_id: str) -> dict[str, Any]:
        return read_json_file(self.answers)["entities"][entity_id]

    def groups(self, entity_id: str) -> list[tuple[str, list[str]]]:
        key_of = {short_id: key for key, short_id in self.ids.items()}
        return [(group["label"], [key_of[c] for c in group["claims"]])
                for group in self.entry(entity_id)["groups"]]

    def check(self) -> Check:
        return Check.load(load_claim_records(self.sources), self.sources)

    def released(self) -> set[str]:
        key_of = {short_id: key for key, short_id in self.ids.items()}
        return {key_of[short_id] for short_id in self.check().released}


@pytest.fixture
def story(tmp_path: Path) -> Story:
    return Story(tmp_path)


def test_a_first_answer_is_taken_whole_and_remembers_its_list(story: Story) -> None:
    story.run()
    assert story.groups("e0001") == [(DEPOSIT["deposit"], ["a", "b"])]
    assert story.entry("e0001")["claims"] == [story.ids[k] for k in "abc"]
    assert list(story.entry("e0001")) == ["fingerprint", "claims", "groups", "problem",
                                          "answered_at"]
    assert story.released() == {"a", "b", "d", "e"}


def test_a_list_asked_again_keeps_its_earlier_groups(story: Story) -> None:
    story.run()
    story.bring_new_claim()
    result = story.run(same_text(SLOW))
    assert result["due"] == 1 and result["answered"] == 1
    assert story.model.calls[-1].request_id == "e0001"
    # the new answer dropped the deposit group: it stays; the new claim pairs with "c"
    assert story.groups("e0001") == [(DEPOSIT["deposit"], ["a", "b"]), (SLOW["slow"], ["c", "n"])]
    assert story.entry("e0001")["claims"] == [story.ids[k] for k in "abcn"]
    assert story.released() == {"a", "b", "c", "n", "d", "e"}
    (*_, last) = CheckRecord(changes_path(story.sources)).runs()
    assert set(last[RELEASED]) == {story.ids[k] for k in "abcnde"}  # the record of runs


def test_rebuild_takes_the_answer_whole(story: Story) -> None:
    story.run()
    story.bring_new_claim()
    story.run(same_text(SLOW), rebuild=True)
    assert story.groups("e0001") == [(SLOW["slow"], ["c", "n"])]
    assert story.entry("e0001")["claims"] == [story.ids[k] for k in "abcn"]
    assert story.released() == {"c", "n"}  # the clinic's answer was taken whole too


def test_only_applies_the_rule_to_the_lists_it_asks(story: Story) -> None:
    story.run()
    clinic = story.entry("e0002")
    story.bring_new_claim()
    story.world.add(["e0002"], [7], text="The clinic lost my deposit as well.")
    result = story.run(same_text(SLOW), only=["e0001"])
    assert result["due"] == 1
    assert story.groups("e0001") == [(DEPOSIT["deposit"], ["a", "b"]), (SLOW["slow"], ["c", "n"])]
    assert story.entry("e0002") == clinic  # not asked: as it was


def test_answers_without_their_list_are_taken_whole_with_one_warning(
        story: Story, caplog: pytest.LogCaptureFixture) -> None:
    story.run()
    stored = read_json_file(story.answers)
    for entry in stored["entities"].values():  # written before answers stored their list
        del entry["claims"]
    write_json_file(stored, story.answers)
    story.bring_new_claim()
    story.world.add(["e0002"], [7], text="Slow clinic too.")
    with caplog.at_level(logging.WARNING):
        result = story.run(same_text(SLOW))
    assert result["due"] == 2
    assert story.groups("e0001") == [(SLOW["slow"], ["c", "n"])]
    assert story.entry("e0002")["groups"] == [] and "claims" in story.entry("e0002")
    warnings = [r.getMessage() for r in caplog.records if "without 'claims'" in r.getMessage()]
    assert len(warnings) == 1 and warnings[0].startswith("2 list(s) asked again")


@pytest.mark.parametrize("answer, count", [
    (lambda thing, claims: {"groups": [{"label": "x", "claims": ["C1", "C9"]}]}, "unusable"),
    (lambda thing, claims: None, "failed"),
])
def test_an_unusable_answer_or_a_failed_call_keeps_the_stored_answer(
        story: Story, answer: Callable[[str, dict[str, str]], Any], count: str) -> None:
    story.run()
    before = story.entry("e0001")
    story.bring_new_claim()
    result = story.run(answer)
    assert result[count] == 1 and result["answered"] == 0
    assert story.entry("e0001") == before
    assert story.check().states["e0001"] == WAITING
    assert story.released() == {"a", "b", "d", "e"}  # its groups stay in force meanwhile
    again = story.run(same_text(SLOW))  # the next run asks again
    assert again["due"] == 1 and again["answered"] == 1
    assert story.released() == {"a", "b", "c", "n", "d", "e"}


def test_a_new_list_with_an_unusable_answer_stores_its_problem(story: Story) -> None:
    result = story.run(lambda thing, claims: {"groups": [{"label": "x", "claims": ["C1"]}]})
    assert result["unusable"] == 2
    entry = story.entry("e0001")
    assert entry["groups"] == [] and "fewer than two" in entry["problem"]
    assert entry["claims"] == [story.ids[k] for k in "abc"]


def test_the_estimate_writes_nothing(story: Story) -> None:
    story.run()
    story.bring_new_claim()
    answers, record = story.answers.read_bytes(), changes_path(story.sources).read_bytes()
    result = story.run(same_text(SLOW), estimate=True)
    assert result["due"] == 1 and story.model.calls == []
    assert story.answers.read_bytes() == answers
    assert changes_path(story.sources).read_bytes() == record
