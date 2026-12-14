"""The hand repair of answers a run took whole (``step_5_same_complaint.repair``): every answer
gains its list, the lists asked again get their earlier groups back. A fake model, synthetic
claims and people; the run "of before the rule" is played by answers without their list."""

from __future__ import annotations

import logging
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

import pytest

from step_5_same_complaint.changes import RELEASED, CheckRecord
from step_5_same_complaint.claim_records import ClaimSources, load_claim_records
from step_5_same_complaint.release import Check, list_fingerprint, load_answers
from step_5_same_complaint.repair import (
    CLAIMS,
    LEFT,
    MERGED,
    RESTORED,
    WHOLE,
    main,
    repair_answers,
    repaired_entries,
)
from tests.entities_fixtures import write_chat
from tests.same_complaint_support import FakeModel, World, changes_path, run_check
from utils.json_io import read_json_file, write_json_file

TEXTS = {"a": "They kept my deposit.", "b": "The deposit never came back.",
         "c": "Very slow answers.", "d": "Rude staff.", "e": "The staff were rude to us.",
         "n": "No deposit refund and slow answers.",
         "x": "The clinic lost the deposit.", "y": "The clinic kept the deposit too."}


def grouping(*groups: tuple[str, str]) -> Callable[[str, dict[str, str]], dict[str, Any]]:
    """An answer with the groups ``(label, "a b ...")`` of the claims present in the list."""

    def answer(thing: str, claims: dict[str, str]) -> dict[str, Any]:
        local = {text: c for c, text in claims.items()}
        found = [(label, [local[TEXTS[k]] for k in keys.split() if TEXTS[k] in local])
                 for label, keys in groups]
        return {"groups": [{"label": label, "claims": ids} for label, ids in found if len(ids) >= 2]}

    return answer


BEFORE_ANSWER = grouping(("deposit", "a b"), ("clinic deposit", "x y"))
# The update's answer, taken whole: it split the deposit group and grouped older claims only.
WHOLE_ANSWER = grouping(("refund", "b n"), ("rude", "d e"), ("clinic deposit", "x y"))


def forget_lists(path: Path) -> None:
    """Take ``claims`` out of every stored answer: what the run wrote before the rule."""

    stored = read_json_file(path)
    for entry in stored["entities"].values():
        entry.pop("claims", None)
    write_json_file(stored, path)


class Story:
    """The agency's list asked again after the update brought "n"; the answer taken whole."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.world = World(root)
        self.ids = {key: self.world.add(["e0002" if key in "xy" else "e0001"], [k], text=text)
                    for k, (key, text) in enumerate(TEXTS.items(), 1) if key != "n"}
        self.sources = self.world.write()
        run_check(self.sources, FakeModel(BEFORE_ANSWER))
        forget_lists(self.sources.same_complaint)
        safe = root / "safe"
        safe.mkdir()
        for path in (self.sources.claims, self.sources.entities, self.sources.audit,
                     self.sources.same_complaint):
            shutil.copy2(path, safe / path.name)
        self.before = ClaimSources(claims=safe / "claims.json", entities=safe / "entities.json",
                                   audit=safe / "audit.json",
                                   same_complaint=safe / "same_complaint.json")
        self.ids["n"] = self.world.add(["e0001"], [9], text=TEXTS["n"])
        self.sources = self.world.write()
        run_check(self.sources, FakeModel(WHOLE_ANSWER))
        forget_lists(self.sources.same_complaint)

    def keys(self, short_ids: Any) -> set[str]:
        key_of = {short_id: key for key, short_id in self.ids.items()}
        return {key_of[short_id] for short_id in short_ids}

    def released(self) -> set[str]:
        return self.keys(Check.load(load_claim_records(self.sources), self.sources).released)

    def repair(self, *, write: bool) -> Any:
        return repair_answers(self.before, write=write, logger=logging.getLogger("test"),
                              sources=self.sources,
                              threads_path=write_chat(self.root / "threads.json"),
                              changes_path=changes_path(self.sources))


@pytest.fixture
def story(tmp_path: Path) -> Story:
    return Story(tmp_path)


def test_the_repair_puts_the_earlier_groups_back(story: Story,
                                                 caplog: pytest.LogCaptureFixture) -> None:
    assert story.released() == {"b", "n", "d", "e", "x", "y"}  # taken whole
    answers = story.sources.same_complaint.read_bytes()
    with caplog.at_level(logging.INFO):
        repair = story.repair(write=False)
    assert story.sources.same_complaint.read_bytes() == answers  # nothing written
    assert repair.kinds[MERGED] == ["e0001"] and repair.kinds[CLAIMS] == ["e0002"]
    groups = [(g["label"], story.keys(g["claims"])) for g in repair.entries["e0001"]["groups"]]
    # "n" joined its earlier partner's group; the group of older claims only is ignored
    assert groups == [("deposit", {"a", "b", "n"})]
    released, withheld = sorted([story.ids["a"]]), sorted([story.ids["d"], story.ids["e"]])
    assert (f"after the repair and not now: {released}; released now and not after the repair: "
            f"{withheld}") in caplog.text
    runs = len(CheckRecord(changes_path(story.sources)).runs())

    story.repair(write=True)
    stored = load_answers(story.sources.same_complaint)
    records = load_claim_records(story.sources)
    assert stored == repair.entries
    assert stored["e0002"]["claims"] == [story.ids["x"], story.ids["y"]]
    assert stored["e0001"]["claims"] == [r["short_id"] for r in records
                                         if "e0001" in r["entity_ids"]]
    assert story.released() == {"a", "b", "n", "x", "y"}  # "d" and "e" withheld again
    assert "repair" in read_json_file(story.sources.same_complaint)["metadata"]
    record = CheckRecord(changes_path(story.sources)).runs()
    assert len(record) == runs + 1 and story.keys(record[-1][RELEASED]) == story.released()
    # a second repair changes nothing: every answer now has its list
    assert story.repair(write=False).kinds[LEFT] == ["e0001", "e0002"]


def test_an_unusable_answer_today_puts_the_earlier_answer_back(story: Story) -> None:
    stored = read_json_file(story.sources.same_complaint)
    stored["entities"]["e0001"].update(groups=[], problem="a group holds fewer than two claims")
    write_json_file(stored, story.sources.same_complaint)
    story.repair(write=True)
    entry = load_answers(story.sources.same_complaint)["e0001"]
    before = load_answers(story.before.same_complaint)["e0001"]
    assert entry == {**before, "claims": [story.ids[k] for k in "abcde"]}
    assert story.released() == {"a", "b", "x", "y"}  # the list waits; its groups stay in force


def test_answers_that_cannot_be_matched_are_left_or_kept_whole() -> None:
    record = {"short_id": "g-1", "claim_text": "t"}
    other = {"short_id": "g-2", "claim_text": "u"}
    lists = {"e1": [record, other], "e2": [record, other], "e3": [record, other]}
    now = list_fingerprint([record, other])
    entries = {
        "e1": {"fingerprint": "stale", "groups": []},  # waits for the check
        "e2": {"fingerprint": now, "claims": ["g-1", "g-2"], "groups": []},  # has its list
        "e3": {"fingerprint": now, "groups": [{"label": "l", "claims": ["g-1", "g-2"]}]},
    }
    before = {"e3": {"fingerprint": "of another list", "groups": []}}
    repair = repaired_entries(entries, lists, before, {"e3": [record]})
    assert repair.kinds[LEFT] == ["e1", "e2"] and repair.kinds[WHOLE] == ["e3"]
    assert repair.kinds[RESTORED] == []
    assert repair.entries["e3"] == {**entries["e3"], "claims": ["g-1", "g-2"]}
    assert repair.entries["e1"] == entries["e1"]


def test_the_command_line(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    monkeypatch.setattr("step_5_same_complaint.repair.repair_answers",
                        lambda before, **kwargs: seen.update(before=before, **kwargs))
    main(["--before-answers", "a.json", "--before-claims", "c.json", "--before-entities",
          "e.json", "--before-audit", "u.json"])
    assert seen["before"] == replace(ClaimSources(), claims=Path("c.json"),
                                     entities=Path("e.json"), audit=Path("u.json"),
                                     same_complaint=Path("a.json"))
    assert seen["write"] is False
