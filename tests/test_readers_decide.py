"""``collect``, ``publish``, ``decide`` and ``verify`` of ``proposal_readers`` on made pages with
proposed language edits: the owner's rule, the orchestrator's files, the reviews on the site
(checked by the site's own checker), what is accepted through the store, and a second reading of
corrected edits. Fake readers; no model."""

from __future__ import annotations

from pathlib import Path

import pytest

from page_engine.fixes.fixes_file import ACCEPTED_FROM, LANGUAGE, MODEL
from page_engine.fixes.reviews_file import read_reviews
from page_engine.runs.reviews_check import check
from proposal_readers import collect as collect_module
from proposal_readers.collect import collect
from proposal_readers.panel import READERS_CONFIG, StageError
from proposal_readers.round import Round
from tests.readers_fixtures import (
    BIRTH,
    CHECKS,
    DIGIT,
    LOGGER,
    OPENING,
    OTHER,
    QUEUE,
    SOUND,
    FakeRoute,
    ReadersWorkspace,
)
from utils.json_io import read_json_file, write_json_file

MINOR = ("minor", "Only different.", None)
# OPENING: two sound; QUEUE: one sound, two replacements (the second refused by the page).
VERDICTS = {OPENING: (SOUND, MINOR, SOUND),
            QUEUE: (SOUND, ("minor", "Another number.", OTHER), ("fault", "Wrong.", DIGIT))}
OWN = {"mine/M01.json": {OPENING: "sound"},
       "wait/W01.json": {QUEUE: {"verdict": "minor", "note": "The plural reads better.",
                                 "pick": "reader-2"}}}


@pytest.fixture()
def space(tmp_path: Path) -> ReadersWorkspace:
    return ReadersWorkspace(tmp_path)


@pytest.fixture()
def answered(space: ReadersWorkspace) -> ReadersWorkspace:
    """A round read, collected and answered by the orchestrator."""
    space.collected(VERDICTS)
    for file, answers in OWN.items():
        space.answer(file, answers)
    return space


# ------------------------------------------------------------------------------ collect


def test_collect_gives_each_item_its_status_and_the_orchestrator_his_files(
        space: ReadersWorkspace) -> None:
    stage = space.collected(VERDICTS)
    outcome = read_json_file(stage.outcome_path)
    assert {item_id: entry["status"] for item_id, entry in outcome.items()} == {
        QUEUE: "wait", OPENING: "mine", CHECKS: "keep", BIRTH: "keep"}
    assert outcome[QUEUE] == {
        "verdicts": {"reader-1": "sound", "reader-2": "minor", "reader-3": "fault"},
        "notes": {"reader-2": "Another number.", "reader-3": "Wrong."},
        "suggestions": {"reader-2": OTHER, "reader-3": DIGIT}, "status": "wait"}
    waits = (stage.folder / "wait" / "W01.md").read_text(encoding="utf-8")
    for line in (f"### {QUEUE}  (grammar, mistake: reads better)", "OLD: משפט על תורים",
                 "NEW: משפט על התורים", "reader-2 says MINOR: Another number.",
                 f"reader-2 would write: {OTHER}", "reader-3 says FAULT: Wrong."):
        assert line in waits.split("\n")
    assert "PLACE: ⟦משפט על תורים⟧" in waits and "reader-1" not in waits and OPENING not in waits
    mine = (stage.folder / "mine" / "M01.md").read_text(encoding="utf-8")
    assert OPENING in mine and QUEUE not in mine


def test_an_answered_file_is_kept_and_only_what_is_left_is_written_again(
        space: ReadersWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(collect_module, "READERS_CONFIG", {**READERS_CONFIG, "own_chunk": 1})
    stage = space.collected(dict.fromkeys((OPENING, QUEUE, CHECKS), (SOUND, MINOR, SOUND)))
    folder = stage.folder / "mine"
    assert sorted(path.name for path in folder.iterdir()) == ["M01.md", "M02.md", "M03.md"]
    shown = (folder / "M02.md").read_text(encoding="utf-8")
    answered_id = next(item_id for item_id in (OPENING, QUEUE, CHECKS) if item_id in shown)
    space.answer("mine/M02.json", {answered_id: "sound"})
    collect(space.kind, space.round(), LOGGER)
    assert sorted(path.name for path in folder.iterdir()) == ["M02.json", "M02.md", "M03.md",
                                                              "M04.md"]
    assert (folder / "M02.md").read_text(encoding="utf-8") == shown
    assert not any(answered_id in (folder / name).read_text(encoding="utf-8")
                   for name in ("M03.md", "M04.md"))


def test_an_item_without_every_verdict_has_no_outcome(space: ReadersWorkspace) -> None:
    stage = space.prepare()
    space.read(FakeRoute())
    (stage.folder / "reviews" / "G01-C.json").unlink()
    collect(space.kind, stage, LOGGER)
    assert read_json_file(stage.outcome_path) == {}
    with pytest.raises(StageError, match="4 items have no outcome"):
        space.decision().decide(real=False)


# ------------------------------------------------------------------------------ publish


def test_publish_shows_what_every_reader_said_and_accepts_nothing(space: ReadersWorkspace) -> None:
    space.collected(VERDICTS)
    other = {"version": 1, "kind": LANGUAGE, "pages": {"costs": {"costs:L1.1": {
        "of": "x", "reviews": []}}}}
    write_json_file(other, space.reviews_path)
    space.decision().publish(real=False)
    assert read_json_file(space.reviews_path) == other
    space.decision().publish(real=True)
    stored = read_reviews(space.reviews_path, LANGUAGE)
    assert stored["pages"].pop("costs") == other["pages"]["costs"]  # another round's entry stays
    assert check(stored, space.files) == []
    assert set(space.statuses().values()) == {"proposed"}
    reviews = space.reviews(QUEUE)
    assert list(reviews) == ["reader-1", "reader-2", "reader-3"]  # he has not answered
    assert reviews["reader-1"] == {"by": "reader-1", "verdict": "sound", "note": "Sound.",
                                   "suggestion": None}
    assert reviews["reader-2"]["suggestion"]["new"] == OTHER
    assert reviews["reader-3"]["suggestion"] is None  # the page refuses it, and the note says so
    assert reviews["reader-3"]["note"].startswith("Wrong. (This reader's own replacement is left "
                                                  "out: It would change a reference mark")
    assert set(space.reviews(CHECKS)) == {"reader-1", "reader-2", "reader-3"}


def test_publish_adds_the_orchestrator_where_he_answered_and_claims_no_accept(
        answered: ReadersWorkspace) -> None:
    answered.decision().publish(real=True)
    assert answered.reviews(OPENING)["orchestrator"]["note"] == (
        "Two readers call it sound and so do I.")
    assert answered.reviews(QUEUE)["orchestrator"]["suggestion"]["new"] == OTHER
    answered.answer("wait/W01.json", {QUEUE: "fault"})  # no pick yet: publish does not need it
    answered.decision().publish(real=True)
    assert "orchestrator" not in answered.reviews(QUEUE)


def test_publish_leaves_out_what_the_owner_decided_meanwhile(space: ReadersWorkspace) -> None:
    space.collected(VERDICTS)
    space.ws.fix_store(space.kind.proposals).reject("clinics", [QUEUE])
    space.decision().publish(real=True)
    stored = read_json_file(space.reviews_path)["pages"]
    assert set(stored["clinics"]) == {OPENING, CHECKS} and set(stored["hospital"]) == {BIRTH}


# ------------------------------------------------------------------------------- decide


def test_decide_accepts_what_passes_and_leaves_the_rest_to_the_owner(answered: ReadersWorkspace
                                                                     ) -> None:
    before = answered.root / "before.json"
    before.write_bytes(answered.ws.artifact.edited.read_bytes())
    fixes = answered.ws.fixes_path.read_bytes()
    answered.decision().decide(real=False)
    assert answered.ws.fixes_path.read_bytes() == fixes and not answered.reviews_path.exists()
    assert answered.ws.artifact.edited.read_bytes() == before.read_bytes()
    answered.decision().decide(real=True)
    assert answered.statuses() == {QUEUE: "proposed", OPENING: "accepted", CHECKS: "accepted",
                                   BIRTH: "accepted"}
    body = answered.body("clinics")
    assert "פתיחה על מרפאות" in body and "משפט על הבדיקות" in body and "משפט על תורים" in body
    waiting = answered.reviews(QUEUE)["orchestrator"]
    assert waiting["verdict"] == "minor" and waiting["suggestion"]["new"] == OTHER
    assert waiting["note"] == "My pick: Reader 2's version. The plural reads better."
    assert "accepted under the owner's rule" in answered.reviews(CHECKS)["orchestrator"]["note"]
    assert "and so do I: accepted" in answered.reviews(OPENING)["orchestrator"]["note"]
    assert answered.decision().verify(before) == []
    with pytest.raises(StageError, match="3 items of the round are no longer proposed"):
        answered.decision().decide(real=True)


def test_verify_finds_a_page_that_changed_otherwise(answered: ReadersWorkspace) -> None:
    before = answered.root / "before.json"
    before.write_bytes(answered.ws.artifact.edited.read_bytes())
    answered.decision().decide(real=True)
    answered.ws.edit_page("clinics", "משפט על תורים", "משפט אחר")
    answered.ws.edit_page("costs", "משפט על מחירים", "משפט אחר")
    payload = read_json_file(answered.ws.artifact.edited)
    payload["pages"]["hospital"]["questions"] = []
    write_json_file(payload, answered.ws.artifact.edited)
    assert answered.decision().verify(before) == [
        "clinics: its text is not the text before with the accepted edits",
        "hospital: changed besides its text and record: ['questions']",
        "pages outside the round changed: ['costs']"]
    answered.ws.fix_store(answered.kind.proposals).reject("clinics", [QUEUE])
    assert f"{QUEUE}: rejected, not proposed" in answered.decision().verify(before)


def test_decide_stops_without_the_orchestrator_s_verdict_or_pick(answered: ReadersWorkspace
                                                                 ) -> None:
    def stops(file: str, answers: dict[str, object], why: str) -> None:
        for name, given in {**OWN, file: answers}.items():
            answered.answer(name, given)
        with pytest.raises(StageError, match=why):
            answered.decision().decide(real=True)

    stops("mine/M01.json", {}, "1 two-sound items have no verdict of the orchestrator")
    stops("wait/W01.json", {QUEUE: "fault"}, "1 items that are not accepted have no pick")
    stops("mine/M01.json", {OPENING: "minor"}, "1 items that are not accepted have no pick")
    stops("wait/W01.json", {QUEUE: {"verdict": "fault", "pick": "model"}}, "disagree")
    stops("wait/W01.json", {QUEUE: {"verdict": "sound", "pick": "old"}}, "disagree")
    stops("wait/W01.json", {QUEUE: {"verdict": "minor", "pick": "reader-1"}}, "wrote no version")
    stops("wait/W01.json", {QUEUE: {"verdict": "minor", "pick": "reader-3"}}, "does not fit")
    stops("wait/W01.json", {QUEUE: {"verdict": "minor", "pick": {"new": OTHER}}}, "new: text, why")
    stops("wait/W01.json", {QUEUE: "good"}, "a verdict of sound, minor, fault")
    stops("wait/W01.json", {"clinics:L9.9": "fault"}, "names an item of the round")
    assert set(answered.statuses().values()) == {"proposed"}
    assert not answered.reviews_path.exists()


def test_the_picks_that_carry_no_version_and_his_own(answered: ReadersWorkspace) -> None:
    def note_and_version(answer: dict[str, object]) -> tuple[str, object]:
        answered.answer("wait/W01.json", {QUEUE: answer})
        answered.decision().publish(real=True)
        review = answered.reviews(QUEUE)["orchestrator"]
        return review["note"], review["suggestion"]

    assert note_and_version({"verdict": "minor", "pick": "model"}) == (
        "My pick: the model's edit as proposed.", None)
    assert note_and_version({"verdict": "fault", "note": "No gain.", "pick": "old"}) == (
        "My pick: leave the text as it is. No gain.", None)
    own = {"new": "משפט על תור", "why": "One."}
    assert note_and_version({"verdict": "minor", "pick": own}) == ("My pick: my own version.", own)


# --------------------------------------------------------------------- a second reading


def second_reading(space: ReadersWorkspace, verdicts: dict[str, tuple]) -> Round:
    """``QUEUE`` corrected after the first round was decided, and read again."""
    space.decision().decide(real=True)
    write_json_file({QUEUE: {"new": OTHER, "why": "The plural.", "by": ["reader-2"]}},
                    space.round().refix_path)
    return space.collected(verdicts, "again", refix_of="one")


def test_a_corrected_edit_that_passes_is_accepted_in_the_corrected_version(
        answered: ReadersWorkspace) -> None:
    second_reading(answered, {})
    before = answered.root / "before.json"
    before.write_bytes(answered.ws.artifact.edited.read_bytes())
    with pytest.raises(StageError, match="a second reading of one"):
        answered.decision("again").publish(real=False)
    answered.decision("again").decide(real=False)
    assert answered.statuses()[QUEUE] == "proposed"
    answered.decision("again").decide(real=True)
    edit = answered.edits()[QUEUE]
    assert (edit["status"], edit["new"], edit[ACCEPTED_FROM]) == ("accepted", OTHER, ["reader-2"])
    assert edit[MODEL]["new"] == "משפט על התורים" and OTHER in answered.body("clinics")
    reviews = answered.reviews(QUEUE)
    assert list(reviews) == ["reader-1", "reader-2", "reader-3", "orchestrator"]
    assert reviews["reader-3"]["verdict"] == "fault"  # the first readers' reviews stay
    assert reviews["orchestrator"]["note"] == (
        "My pick: Reader 2's version. The plural reads better. Corrected by reader-2: The plural. "
        "Three readers read the corrected edit again (sound, sound, sound): accepted in this "
        "version under the owner's rule.")
    assert answered.decision("again").verify(before) == []


def test_a_corrected_edit_that_does_not_pass_waits_for_the_owner(answered: ReadersWorkspace
                                                                 ) -> None:
    second_reading(answered, {QUEUE: (SOUND, MINOR, MINOR)})
    answered.decision("again").decide(real=True)  # it needs no pick: the first one stands
    assert answered.statuses()[QUEUE] == "proposed"
    assert answered.reviews(QUEUE)["orchestrator"]["note"].endswith(
        "(sound, minor, minor): it does not pass, so the edit waits for the owner.")


def test_a_corrected_edit_the_owner_decided_meanwhile_is_left_as_it_is(
        answered: ReadersWorkspace) -> None:
    second_reading(answered, {})
    reviews = answered.reviews_path.read_bytes()
    answered.ws.fix_store(answered.kind.proposals).reject("clinics", [QUEUE])
    answered.decision("again").decide(real=True)
    assert answered.statuses()[QUEUE] == "rejected"
    assert answered.reviews_path.read_bytes() == reviews
