"""Step 5's record of runs (``step_5_same_complaint.changes``): what the check releases at the
end of each run, update by update, and what the last update changed in it. A fake model,
synthetic claims and people."""

from __future__ import annotations

from pathlib import Path

import pytest

from step_5_same_complaint import changes
from step_5_same_complaint.changes import (
    HAND_RELEASED,
    KEPT,
    NEW,
    RELEASED,
    RELEASED_BY_UPDATE,
    WITHHELD,
    WITHHELD_AGAIN,
    WITHHELD_BY_UPDATE,
    CheckRecord,
    check_state,
    marked_before,
    update_reasons,
)
from step_5_same_complaint.claim_records import claim_backers, load_claim_records
from step_5_same_complaint.release import Marks, load_answers, load_marks, save_marks
from step_5_same_complaint.run import run
from tests.same_complaint_support import FakeModel, World, changes_path, run_check, same_text
from utils.json_io import read_json_file

BEFORE, NOW = "2026-08-31", "2026-12-11"
DEPOSIT = {"deposit": "did not return the deposit"}
SLOW = {"slow": "answers very slowly"}


class Story:
    """Before the update the check grouped two deposit complaints about the agency; the update
    brings a second slow-answer complaint and deletes the deposit complaint "b", the agency's
    list is asked again, and the new answer groups the slow answers: the new claim and "c". The
    deposit group, left with "a" alone, is dropped."""

    def __init__(self, root: Path) -> None:
        self.world = World(root)
        add = self.world.add
        self.ids = {
            "a": add(["e0001"], [1], text="They kept my deposit."),
            "b": add(["e0001"], [2], text="The deposit never came back."),
            "c": add(["e0001"], [3], text="Very slow answers."),
            "d": add(["e0002"], [4], text="The clinic is far."),
        }
        self.sources = self.world.write()
        self.record = CheckRecord(changes_path(self.sources))

    def before(self) -> None:
        run_check(self.sources, FakeModel(same_text(DEPOSIT)), chat_until=BEFORE)

    def bring_new_claim(self) -> str:
        self.ids["n"] = self.world.add(["e0001"], [5], text="Slow, slow answers.")
        self.world.records = [r for r in self.world.records if r["short_id"] != self.ids["b"]]
        self.sources = self.world.write()
        return self.ids["n"]

    def state(self) -> dict[str, list[str]]:
        records = load_claim_records(self.sources)
        return check_state(records, claim_backers(records, self.sources.audit),
                           load_answers(self.sources.same_complaint),
                           load_marks(self.sources.same_complaint_vetoes))

    def keys(self, reasons: dict[str, str]) -> dict[str, str]:
        key_of = {short_id: key for key, short_id in self.ids.items()}
        return {key_of[short_id]: reason for short_id, reason in reasons.items()}


@pytest.fixture
def story(tmp_path: Path) -> Story:
    return Story(tmp_path)


def test_a_run_records_what_the_check_releases_at_its_end(story: Story) -> None:
    story.before()
    (run_record,) = story.record.runs()
    assert run_record["chat_until"] == BEFORE
    ids = story.ids
    assert run_record[RELEASED] == sorted([ids["a"], ids["b"]])
    assert run_record[WITHHELD] == sorted([ids["c"], ids["d"]])
    text = changes_path(story.sources).read_text(encoding="utf-8")
    assert "SECRET" not in text and "deposit" not in text  # short ids only


def test_the_last_update_finds_new_released_and_withheld_again_claims(story: Story) -> None:
    story.before()
    new = story.bring_new_claim()
    run_check(story.sources, FakeModel(same_text(SLOW)), chat_until=NOW)
    before = story.record.last_run_before(NOW)
    assert before is not None and before["chat_until"] == BEFORE
    reasons = update_reasons([new], before, story.state())
    assert story.keys(reasons) == {"n": NEW, "c": RELEASED_BY_UPDATE, "a": WITHHELD_AGAIN}


def test_comparing_the_old_answers_on_the_new_records_is_the_trap(story: Story) -> None:
    """On the new records the old answer's deposit group has lost "b", so "a" would look
    withheld before the update and its loss would go unseen. The recorded state of before
    finds it."""

    story.before()
    old_answers = load_answers(story.sources.same_complaint)
    new = story.bring_new_claim()
    run_check(story.sources, FakeModel(same_text(SLOW)), chat_until=NOW)
    records = load_claim_records(story.sources)
    wrong = check_state(records, claim_backers(records, story.sources.audit), old_answers, Marks())
    assert story.keys(update_reasons([new], wrong, story.state())) == {
        "n": NEW, "c": RELEASED_BY_UPDATE}
    right = story.keys(update_reasons([new], story.record.last_run_before(NOW), story.state()))
    assert right["a"] == WITHHELD_AGAIN


def test_a_slice_and_the_full_run_of_one_update_add_up(story: Story, tmp_path: Path) -> None:
    story.before()
    story.bring_new_claim()
    model = FakeModel(same_text(SLOW))
    run_check(story.sources, model, chat_until=NOW, only=["e0002"])
    run_check(story.sources, model, chat_until=NOW)
    days = [run_record["chat_until"] for run_record in story.record.runs()]
    assert days == [BEFORE, NOW, NOW]
    assert story.record.last_run_before(NOW)["chat_until"] == BEFORE
    newest, runs = story.record.newest()
    assert newest == NOW
    assert {key: runs[-1][key] for key in story.state()} == story.state()


def test_the_estimate_writes_nothing_and_needs_no_chat(story: Story, tmp_path: Path) -> None:
    run(sources=story.sources, llm=FakeModel(same_text(DEPOSIT)), estimate=True,  # type: ignore[arg-type]
        threads_path=tmp_path / "no_threads.json", changes_path=story.record.path)
    assert not story.record.path.exists()


def test_a_run_without_the_chat_date_fails_before_any_call(story: Story, tmp_path: Path) -> None:
    model = FakeModel(same_text(DEPOSIT))
    with pytest.raises(FileNotFoundError, match="no_threads.json"):
        run(sources=story.sources, llm=model,  # type: ignore[arg-type]
            threads_path=tmp_path / "no_threads.json", changes_path=story.record.path)
    assert model.calls == [] and not story.sources.same_complaint.exists()


def test_rebuild_keeps_the_record_of_before(story: Story) -> None:
    story.before()
    story.bring_new_claim()
    run_check(story.sources, FakeModel(same_text(SLOW)), chat_until=NOW, rebuild=True)
    assert [r["chat_until"] for r in story.record.runs()] == [BEFORE, NOW]
    assert story.record.last_run_before(NOW)[RELEASED] == sorted([story.ids["a"], story.ids["b"]])


def test_the_owner_marks_are_stored_but_change_nothing_released(story: Story) -> None:
    story.before()
    state = story.state()
    assert state[HAND_RELEASED] == state[KEPT] == []
    save_marks(Marks(frozenset({story.ids["a"]}), frozenset({story.ids["d"]})),
               story.sources.same_complaint_vetoes)
    marked = story.state()
    assert {k: marked[k] for k in (RELEASED, WITHHELD)} == {k: state[k] for k in (RELEASED, WITHHELD)}
    assert (marked[HAND_RELEASED], marked[KEPT]) == ([story.ids["d"]], [story.ids["a"]])


def test_an_older_claim_that_was_published_and_is_withheld_now() -> None:
    before = {RELEASED: ["g-1"], WITHHELD: ["g-2"]}
    now = {RELEASED: ["g-2"], WITHHELD: ["g-1", "g-3", "g-4"]}
    assert update_reasons(["g-4", "g-9"], before, now) == {
        "g-4": NEW, "g-2": RELEASED_BY_UPDATE, "g-1": WITHHELD_AGAIN, "g-3": WITHHELD_BY_UPDATE}
    assert update_reasons(["g-4"], None, now) == {"g-4": NEW}


def test_the_record_is_a_pure_side_product(tmp_path: Path, monkeypatch: pytest.MonkeyPatch
                                           ) -> None:
    """The answers file holds the same answers with and without the record."""

    stored = []
    for name, record in (("with", True), ("without", False)):
        story = Story(tmp_path / name)
        if not record:
            monkeypatch.setattr(changes.ChangeRecord, "append", lambda *args, **kwargs: False)
        story.before()
        assert story.record.path.exists() == record
        answers = read_json_file(story.sources.same_complaint)
        assert set(answers) == {"entities", "metadata"}
        stored.append({e: {k: v for k, v in entry.items() if k != "answered_at"}
                       for e, entry in answers["entities"].items()})
        assert not story.sources.same_complaint_vetoes.exists()
    assert stored[0] == stored[1]


# ------------------------------------------------------------------ the owner's marks of before


class Marked(Story):
    """Before the update the owner released "c" by hand and kept "e" withheld (a slow-answer
    complaint about the agency, by person 9); the update brings "n", the check now groups the
    slow answers: it releases "c" and, without the mark, "e" too."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.ids["e"] = self.world.add(["e0001"], [9], text="Again very slow answers.")
        self.sources = self.world.write()
        self.marks = self.sources.same_complaint_vetoes

    def mark(self, released: set[str], kept: set[str] = frozenset()) -> None:
        save_marks(Marks(frozenset(self.ids[k] for k in kept),
                         frozenset(self.ids[k] for k in released)), self.marks)

    def reasons(self) -> dict[str, str]:
        record = self.record
        return self.keys(update_reasons([self.ids["n"]], record.last_run_before(NOW),
                                        self.state(), marked_before(record.first_run_of(NOW))))


@pytest.fixture
def marked(tmp_path: Path) -> Marked:
    return Marked(tmp_path)


def test_a_claim_the_owner_marked_before_the_update_gets_no_badge(marked: Marked) -> None:
    marked.mark(released={"c"}, kept={"e"})
    marked.before()
    marked.bring_new_claim()
    run_check(marked.sources, FakeModel(same_text(SLOW)), chat_until=NOW)
    assert marked.ids["e"] in marked.state()[RELEASED]  # the check alone would release it now
    reasons = marked.reasons()
    assert "c" not in reasons and "e" not in reasons  # both were the owner's decision
    assert reasons == {"n": NEW, "a": WITHHELD_AGAIN}


def test_a_mark_set_after_the_first_run_of_the_update_keeps_the_badge(marked: Marked) -> None:
    marked.before()
    marked.bring_new_claim()
    model = FakeModel(same_text(SLOW))
    run_check(marked.sources, model, chat_until=NOW, only=["e0002"])  # the slice comes first
    marked.mark(released={"a"}, kept={"c"})  # during the review
    run_check(marked.sources, model, chat_until=NOW)
    assert marked.record.first_run_of(NOW)[HAND_RELEASED] == []
    assert marked.record.newest()[1][-1][HAND_RELEASED] == [marked.ids["a"]]
    reasons = marked.reasons()
    assert reasons["a"] == WITHHELD_AGAIN and reasons["c"] == RELEASED_BY_UPDATE


def test_without_a_run_of_the_update_no_mark_leaves_a_claim_out(marked: Marked) -> None:
    marked.mark(released={"c"})
    marked.before()
    assert marked_before(marked.record.first_run_of(NOW)) == frozenset()
    assert marked_before({RELEASED: [], WITHHELD: []}) == frozenset()  # a run of before marks
