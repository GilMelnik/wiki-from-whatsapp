"""``publish``, ``decide`` and ``verify`` of ``proposal_readers`` for the fixes of steps 8 and 9:
the readers' versions on the site (checked by the site's own checker), the owner's rule with the
orchestrator's word on a fix all three call sound, what is accepted through the store, and what
stops a decision. Synthetic pages, fake readers; no model."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from page_engine.runs import reviews_check
from proposal_readers import decide as decide_module
from proposal_readers.panel import StageError
from tests.fixes_support import TOR
from tests.pages_fixtures import IDS
from tests.readers_fixes_fixtures import (
    BIRTH,
    CHECKS,
    FLAGGED,
    INSURANCE,
    OPENING,
    POINT,
    QUEUE,
    SOUND,
    FixesWorkspace,
    placed,
    suggestion,
)
from utils.json_io import read_json_file, write_json_file
from utils.paths import resolve

LONGER = f"משפט ארוך על תורים.[^{IDS[10]}]"
BRIEF = f"{BIRTH} ביטוח.[^{IDS[11]}]"
MINOR = ("new", "minor", "Too long.", None)
# QUEUE: one sound, a version that fits and one that does not; CHECKS: two sound; OPENING: three;
# INSURANCE: two versions with one effect; FLAGGED: three faults, nothing to write instead.
SAID = {
    QUEUE: (SOUND, ("mark", "minor", "Too short.", suggestion(TOR, LONGER)),
            ("mark", "fault", "Wrong.", suggestion("טקסט שאינו בדף", "חדש"))),
    CHECKS: (SOUND, MINOR, SOUND),
    INSURANCE: (("new", "minor", "Say less.", suggestion(
                    BIRTH, BRIEF, placed(IDS[11], "sentence", statement="ביטוח"))),
                ("new", "minor", "Shorter.", suggestion(
                    BIRTH, BRIEF, placed(IDS[11], "sentence", statement="על ביטוח"))), SOUND),
    FLAGGED: (("mark", "fault", "No such text.", None),) * 3}
OWN: dict[str, dict[str, Any]] = {
    "mine/M01.json": {CHECKS: {"verdict": "sound", "note": "Accept as it is. it reads better."}},
    "wait/W01.json": {
        QUEUE: {"verdict": "minor", "note": "The longer one is clearer.", "pick": "reader-2"},
        INSURANCE: {"verdict": "sound", "note": "Sound: the claim is new.", "pick": "model"},
        FLAGGED: {"verdict": "fault", "pick": "old"}}}


@pytest.fixture()
def space(tmp_path: Path) -> FixesWorkspace:
    """A round read and collected."""
    made = FixesWorkspace(tmp_path)
    made.collected(SAID)
    return made


@pytest.fixture()
def answered(space: FixesWorkspace) -> FixesWorkspace:
    """The round with the orchestrator's answers."""
    for file, answers in OWN.items():
        space.answer(file, answers)
    return space


def safe_copy(space: FixesWorkspace) -> Path:
    before = space.root / "before.json"
    before.write_bytes(resolve(space.ws.artifact).read_bytes())
    return before


# ------------------------------------------------------------------------------ publish


def test_publish_turns_the_readers_suggestions_into_versions_of_the_fix(space: FixesWorkspace
                                                                       ) -> None:
    other = {"version": 1, "pages": {"clinics": {"clinics:0.9": {"of": "x", "reviews": []}},
                                     "costs": {"costs:1.1": {"of": "x", "reviews": []}}}}
    write_json_file(other, space.reviews_path)
    space.decision().publish(real=False)
    assert read_json_file(space.reviews_path) == other
    space.decision().publish(real=True)
    stored = read_json_file(space.reviews_path)
    assert stored["pages"].pop("costs") == other["pages"]["costs"]  # another round's entries stay
    assert stored["pages"]["clinics"].pop("clinics:0.9") == {"of": "x", "reviews": []}
    assert "kind" not in stored and reviews_check.check(stored, space.files) == []
    assert set(space.statuses().values()) == {"proposed"}
    reviews = space.reviews(QUEUE)
    assert list(reviews) == ["reader-1", "reader-2", "reader-3"]
    assert reviews["reader-1"] == {"by": "reader-1", "verdict": "sound", "note": "It is right.",
                                   "suggestion": None}
    assert reviews["reader-2"]["suggestion"] == {
        "why": "Too short.", "edits": [{"old": TOR, "new": LONGER}], "joins": [], "points": [],
        "left_out": []}
    assert reviews["reader-3"] == {
        "by": "reader-3", "verdict": "fault", "suggestion": None,
        "note": "Wrong. (This reviewer's own wording is not shown: it does not fit the page.)"}


def test_versions_with_one_effect_get_the_same_fields(space: FixesWorkspace) -> None:
    space.decision().publish(real=True)
    reviews = space.reviews(INSURANCE)
    first, second = reviews["reader-1"]["suggestion"], reviews["reader-2"]["suggestion"]
    assert first["points"] == second["points"] == [
        {"kind": "warning", "statement": "ביטוח", "claims": [IDS[11]]}]
    assert (first["why"], second["why"]) == ("Say less.", "Shorter.")


def test_the_reviews_file_is_backed_up_before_a_round_is_merged_into_it(
        space: FixesWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    backed_up: list[Path] = []
    monkeypatch.setattr(decide_module, "backup_file", backed_up.append)
    space.decision().publish(real=False)
    assert backed_up == []
    space.decision().publish(real=True)
    assert backed_up == [space.reviews_path]


def test_publish_shows_the_orchestrator_s_answers_and_claims_no_accept(answered: FixesWorkspace
                                                                       ) -> None:
    answered.decision().publish(real=True)
    assert answered.reviews(CHECKS)["orchestrator"]["note"] == (
        "Two readers call it sound and so do I. It reads better.")
    assert "orchestrator" not in answered.reviews(OPENING)
    answered.answer("mine/M01.json", {**OWN["mine/M01.json"], OPENING: "sound"})
    answered.decision().publish(real=True)
    assert answered.reviews(OPENING)["orchestrator"]["note"] == (
        "All three readers and I call it sound.")


# ------------------------------------------------------------------------------- decide


def test_decide_accepts_what_passes_and_leaves_the_rest_to_the_owner(answered: FixesWorkspace
                                                                     ) -> None:
    before, fixes = safe_copy(answered), answered.ws.fixes_path.read_bytes()
    answered.decision().decide(real=False)
    assert answered.ws.fixes_path.read_bytes() == fixes and not answered.reviews_path.exists()
    assert resolve(answered.ws.artifact).read_bytes() == before.read_bytes()
    answered.decision().decide(real=True)
    assert answered.statuses() == {CHECKS: "accepted", OPENING: "accepted", QUEUE: "proposed",
                                   INSURANCE: "proposed", FLAGGED: "proposed"}
    body = answered.body("clinics")
    assert "משפט קצר על בדיקות" in body and "פתיח קצר על מרפאות" in body and TOR in body
    notes = {item_id: answered.reviews(item_id)["orchestrator"] for item_id in answered.statuses()}
    assert notes[OPENING]["note"] == (
        "All three readers call it sound: accepted under the owner's rule.")
    assert notes[CHECKS]["note"] == (
        "Accepted under your rule: two readers and I call it sound. It reads better.")
    assert notes[INSURANCE] == {
        "by": "orchestrator", "verdict": "sound", "suggestion": None,
        "note": "Waits for you, because fewer than two readers call it sound; I would accept it as "
                "it is. My pick: the model's fix as proposed. The claim is new."}
    assert notes[FLAGGED]["note"] == "My pick: leave the text as it is."
    assert notes[QUEUE]["note"] == "My pick: Reader 2's version. The longer one is clearer."
    theirs = answered.reviews(QUEUE)["reader-2"]["suggestion"]
    assert notes[QUEUE]["suggestion"] == {**theirs, "why": "The longer one is clearer."}
    assert answered.decision().verify(before) == []


def test_a_fix_all_three_call_sound_is_held_back_by_the_orchestrator(answered: FixesWorkspace
                                                                     ) -> None:
    held = {"verdict": "fault", "note": "It points to the wrong page.", "pick": "old"}
    answered.answer("mine/M01.json", {**OWN["mine/M01.json"], OPENING: {**held, "pick": None}})
    with pytest.raises(StageError, match=f"1 items that are not accepted have no pick.*{OPENING}"):
        answered.decision().decide(real=True)
    answered.answer("mine/M01.json", {**OWN["mine/M01.json"], OPENING: held})
    before = safe_copy(answered)
    answered.decision().decide(real=True)
    assert answered.statuses()[OPENING] == "proposed"
    assert answered.reviews(OPENING)["orchestrator"] == {
        "by": "orchestrator", "verdict": "fault", "suggestion": None,
        "note": "My pick: leave the text as it is. It points to the wrong page."}
    assert answered.decision().verify(before) == []


def test_the_orchestrator_s_own_version_has_the_shape_of_a_reader_s(answered: FixesWorkspace
                                                                    ) -> None:
    def answer(pick: Any, note: str = "Mine.") -> None:
        answered.answer("wait/W01.json", {**OWN["wait/W01.json"], INSURANCE: {
            "verdict": "minor", "note": note, "pick": pick}})

    answer({"edits": [{"old": BIRTH, "new": BRIEF}], "claims": [
        {"claim": IDS[11], "as": "sentence", "statement": POINT, "kind": "dispute"}]})
    answered.decision().publish(real=True)
    review = answered.reviews(INSURANCE)["orchestrator"]
    assert review["note"] == "My pick: my own version. Mine."
    # the readers' versions do the same to the page, so his takes their fields
    assert review["suggestion"] == {**answered.reviews(INSURANCE)["reader-1"]["suggestion"],
                                    "why": "Mine."}
    alone = f"{BIRTH} משפט אחר על ביטוח.[^{IDS[11]}]"
    answer({"edits": [{"old": BIRTH, "new": alone}], "claims": [
        {"claim": IDS[11], "as": "sentence", "statement": POINT, "kind": "dispute"}]})
    answered.decision().publish(real=True)
    assert answered.reviews(INSURANCE)["orchestrator"]["suggestion"] == {
        "why": "Mine.", "edits": [{"old": BIRTH, "new": alone}], "joins": [],
        "points": [{"kind": "dispute", "statement": POINT, "claims": [IDS[11]]}], "left_out": []}
    answer({"edits": [], "points": []})
    with pytest.raises(StageError, match="own version: a suggestion is"):
        answered.decision().decide(real=True)
    answer(suggestion("טקסט שאינו בדף", "חדש"))
    with pytest.raises(StageError, match="does not fit the page"):
        answered.decision().decide(real=True)


def test_decide_stops_without_a_verdict_or_a_pick(answered: FixesWorkspace) -> None:
    def stops(file: str, answers: dict[str, Any], why: str) -> None:
        for name, given in {**OWN, file: answers}.items():
            answered.answer(name, given)
        with pytest.raises(StageError, match=why):
            answered.decision().decide(real=True)

    waits = OWN["wait/W01.json"]
    stops("mine/M01.json", {}, "1 two-sound items have no verdict of the orchestrator")
    stops("mine/M01.json", {CHECKS: "minor"}, "1 items that are not accepted have no pick")
    stops("wait/W01.json", {**waits, QUEUE: "fault"}, "1 items that are not accepted have no pick")
    stops("wait/W01.json", {**waits, QUEUE: {"verdict": "minor", "pick": "reader-1"}},
          "wrote no version")
    assert set(answered.statuses().values()) == {"proposed"}
    assert not answered.reviews_path.exists()


# ------------------------------------------------------------------------------- verify


def test_verify_finds_a_fix_or_a_page_that_is_not_as_the_rule_left_it(answered: FixesWorkspace
                                                                      ) -> None:
    before = safe_copy(answered)
    assert answered.decision().verify(before) == [f"{CHECKS}: proposed, not accepted",
                                                  f"{OPENING}: proposed, not accepted"]
    answered.decision().decide(real=True)
    answered.ws.fix_store(answered.kind.proposals).reject("clinics", [QUEUE])
    fixes = read_json_file(answered.ws.fixes_path)
    fixes["pages"]["hospital"]["fixes"].pop()
    write_json_file(fixes, answered.ws.fixes_path)
    answered.ws.edit_page("costs", "משפט על מחירים", "משפט אחר")
    assert answered.decision().verify(before) == [
        f"{QUEUE}: rejected, not proposed", f"{FLAGGED}: no longer in the fixes file, not proposed",
        "pages without an accepted fix changed: ['costs']"]
