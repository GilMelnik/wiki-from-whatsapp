"""The reviews of the language edits (task 126): the reviews file of the kind ``language``
(shape, ``of``, stale reviews), ``reviews_check`` on a good and a bad file,
``FixStore.accept_as`` of a language edit (the version applied, the model's fields kept, undo, a
version that changes a number or a mark refused, a stale ``of`` refused) and, in the
Proofreading tab, the reviews of each edit with its versions drawn over the model's change, the
list's counts and ``/edits/accept_version``. Synthetic pages (``tests.section_fixtures``, through
``tests.test_proofreading_tool.Setup``); no model."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from page_engine.fixes.fixes_file import (
    ACCEPTED_FROM,
    LANGUAGE,
    MODEL,
    language_edits,
    read_fixes,
    write_fixes,
)
from page_engine.fixes.reviews_file import (
    FixReviews,
    fix_of,
    in_version,
    read_reviews,
    reviews_of,
    same_version,
    shape_problems,
)
from page_engine.runs.fix_store import FixRefused, FixStore
from page_engine.runs.language_store import LANGUAGE_EDITS
from page_engine.runs.reviews_check import check, main
from review_tool.tools.outline.highlights import CHANGED, CLOSE, OPEN
from review_tool.tools.outline.version_highlights import MODEL_LEFT_OUT, VERSION_ADDED
from tests.test_proofreading_tool import CHECKS_ID, OPENING_ID, QUEUE_ID, THE_QUEUE, Setup
from utils.json_io import write_json_file

OTHER = "משפט על התורות"
DIGIT = "משפט על 3 תורים"
MARKED = "משפט על התורים[^g-00000001]"
FAKE_WARNING = {"old": ["שלוש", "חמש"], "new": ["חמש", "שלוש"]}


def version(new: str, why: str = "Reads better.") -> dict[str, str]:
    return {"new": new, "why": why}


def review(by: str, verdict: str = "sound", suggestion: dict[str, str] | None = None
           ) -> dict[str, Any]:
    return {"by": by, "verdict": verdict, "note": "A synthetic note.", "suggestion": suggestion}


@pytest.fixture()
def setup(tmp_path: Path) -> Setup:
    return Setup(tmp_path)


def edits(setup: Setup, page_id: str = "clinics") -> dict[str, dict[str, Any]]:
    return {edit["id"]: edit for edit in language_edits(read_fixes(setup.ws.fixes_path), page_id)}


def write_reviews(setup: Setup, entries: dict[str, list[dict[str, Any]]],
                  of: dict[str, str] | None = None) -> dict[str, Any]:
    stored = edits(setup)
    payload = {"version": 1, "kind": LANGUAGE, "pages": {"clinics": {
        edit_id: {"of": (of or {}).get(edit_id) or fix_of(stored[edit_id], LANGUAGE),
                  "reviews": reviews}
        for edit_id, reviews in entries.items()}}}
    write_json_file(payload, setup.reviews)
    return payload


def store(setup: Setup) -> FixStore:
    return FixStore(setup.ws.mover(), LANGUAGE_EDITS)


def body(setup: Setup) -> str:
    return setup.ws.pages(edited=True)["pages"]["clinics"]["body_md"]


# --------------------------------------------------------------------------- the file


def test_the_shape_of_a_file_of_language_edits_is_checked() -> None:
    good = {"version": 1, "kind": LANGUAGE, "pages": {"p": {"p:L1.1": {"of": "x", "reviews": [
        review("orchestrator"), review("reader-2", "minor", version("חדש"))]}}}}
    assert shape_problems(good) == [] and shape_problems(good, LANGUAGE) == []
    assert shape_problems(good, "refine") == ["the file holds reviews of language, not of refine"]
    for wrong in ({"new": "חדש"}, {"new": 1, "why": "w"}, {**version("חדש"), "old": "ישן"},
                  {"why": "w", "edits": [], "joins": [], "points": [], "left_out": []}):
        payload = {"version": 1, "kind": LANGUAGE, "pages": {"p": {"p:L1.1": {
            "of": "x", "reviews": [review("reader-1", "minor", wrong)]}}}}
        assert shape_problems(payload) == [
            "p:L1.1: a suggestion of a language edit is {new: text, why: text}"], wrong
    assert "'language'" in shape_problems({"version": 1, "kind": "other", "pages": {}})[0]


def test_of_is_the_model_s_change_and_reviews_of_another_edit_are_stale() -> None:
    edit = {"id": "p:L1.1", "old": "ישן", "new": "חדש", "kind": "grammar", "why": "w",
            "warning": None}
    assert fix_of(edit, LANGUAGE) == fix_of({**edit, "why": "other", "kind": "calque"}, LANGUAGE)
    assert fix_of(edit, LANGUAGE) != fix_of({**edit, "new": "אחר"}, LANGUAGE)
    accepted_as = {**in_version(edit, version("אחר"), LANGUAGE), MODEL: dict(edit)}
    assert accepted_as["new"] == "אחר" and fix_of(accepted_as, LANGUAGE) == fix_of(edit, LANGUAGE)
    payload = {"version": 1, "kind": LANGUAGE, "pages": {"p": {"p:L1.1": {
        "of": fix_of(edit, LANGUAGE), "reviews": [review("reader-1")]}}}}
    assert reviews_of(payload, "p", edit) == FixReviews([review("reader-1")], 0)
    assert reviews_of(payload, "p", {**edit, "new": "אחר"}) == FixReviews([], 1)
    assert same_version(version("א", "one"), version("א", "two"), LANGUAGE)
    assert not same_version(version("א"), version("ב"), LANGUAGE)
    assert read_reviews(Path("/nonexistent/reviews.json"), LANGUAGE) == {
        "version": 1, "kind": LANGUAGE, "pages": {}}


def test_a_version_carries_the_warning_of_its_own_numbers() -> None:
    edit = {"id": "p:L1.1", "old": "שלוש פעמים וחמש שנים", "new": "שלוש פעמים וחמש שנים.",
            "kind": "grammar", "why": "w", "warning": None}
    swapped = in_version(edit, version("חמש שנים ושלוש פעמים"), LANGUAGE)
    assert swapped["warning"] == {"old": ["שלוש", "וחמש"], "new": ["חמש", "ושלוש"]}
    assert in_version({**edit, "warning": FAKE_WARNING}, version("שלוש פעמים, וחמש שנים"),
                      LANGUAGE)["warning"] is None


def test_check_finds_what_does_not_fit_the_edits_or_the_page(setup: Setup) -> None:
    files = setup.ws.mover()
    good = write_reviews(setup, {QUEUE_ID: [review("orchestrator"),
                                            review("reader-1", "minor", version(OTHER))],
                                 OPENING_ID: [review("reader-2")]})
    assert check(good, files) == []
    bad = write_reviews(setup, {
        QUEUE_ID: [review("reader-1", "minor", version(DIGIT)),
                   review("reader-2", "fault", version(MARKED))],
        OPENING_ID: [review("reader-1")], "clinics:L9.9": []},
        of={OPENING_ID: "0" * 40, "clinics:L9.9": "x"})
    found = check(bad, files)
    assert found[:2] == [
        f"{QUEUE_ID}: reader-1's suggestion does not fit: It would change a reference mark, a "
        "link target or a number in digits.",
        f"{QUEUE_ID}: reader-2's suggestion does not fit: It would change a reference mark, a "
        "link target or a number in digits."]
    assert f"{OPENING_ID}: its of does not match the fix's edits" in found
    assert "clinics:L9.9: no such fix in the fixes file" in found
    store(setup).accept("clinics", [CHECKS_ID])
    decided = write_reviews(setup, {CHECKS_ID: [review("reader-1")]})
    assert check(decided, files) == [f"{CHECKS_ID}: the fix is accepted, not proposed"]


def test_the_command_checks_a_file_of_language_edits(tmp_path: Path,
                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "proofread_reviews.json"
    write_json_file({"version": 1, "kind": LANGUAGE, "pages": {"p": {"p:L1.1": {
        "of": "x", "reviews": [review("reader-1", "minor", {"new": 2, "why": "w"})]}}}}, path)
    monkeypatch.setattr("sys.argv", ["reviews_check", str(path)])
    with pytest.raises(SystemExit) as exited:
        main()
    assert exited.value.code == 1


# --------------------------------------------------------------------------- accept_as


def test_accept_as_applies_the_version_keeps_the_model_s_and_undo_gives_it_back(setup: Setup
                                                                               ) -> None:
    payload = read_fixes(setup.ws.fixes_path)
    payload["pages"]["clinics"]["language"]["edits"][0]["warning"] = FAKE_WARNING
    write_fixes(setup.ws.fixes_path, payload)
    model = dict(edits(setup)[QUEUE_ID])
    of = fix_of(model, LANGUAGE)
    with pytest.raises(FixRefused, match="language edit .* is not the one that was reviewed"):
        store(setup).accept_as("clinics", QUEUE_ID, version(OTHER), "0" * 40, ["reader-1"])
    answer = store(setup).accept_as("clinics", QUEUE_ID, version(OTHER, "Plural."), of,
                                    ["reader-1", "reader-2"])
    assert answer["accepted"] == [QUEUE_ID] and answer["accept"] == 1
    assert f"{OTHER}." in body(setup) and THE_QUEUE[1] not in body(setup)
    accepted = edits(setup)[QUEUE_ID]
    assert (accepted["status"], accepted["old"], accepted["new"], accepted["why"]) == (
        "accepted", THE_QUEUE[0], OTHER, "Plural.")
    assert accepted["kind"] == "grammar" and accepted["warning"] is None
    assert accepted[MODEL] == {key: model[key] for key in ("old", "new", "kind", "why", "warning")}
    assert accepted[ACCEPTED_FROM] == ["reader-1", "reader-2"]
    assert fix_of(accepted, LANGUAGE) == of
    page = setup.ws.pages(edited=True)["pages"]["clinics"]
    assert page["language_edits"]["applied"] == [
        {"old": THE_QUEUE[0], "new": OTHER, "kind": "grammar", "why": "Plural."}]
    store(setup).undo(1)
    back = edits(setup)[QUEUE_ID]
    assert back["status"] == "proposed" and back["new"] == THE_QUEUE[1]
    assert back["why"] == model["why"] and back["warning"] == FAKE_WARNING
    assert MODEL not in back and ACCEPTED_FROM not in back
    assert OTHER not in body(setup)


@pytest.mark.parametrize("new", [DIGIT, MARKED, "משפט על שלושה תורים"])
def test_a_version_that_changes_a_number_or_a_mark_is_refused(setup: Setup, new: str) -> None:
    before = body(setup) if setup.ws.artifact.edited.is_file() else None
    of = fix_of(edits(setup)[QUEUE_ID], LANGUAGE)
    answer = store(setup).accept_as("clinics", QUEUE_ID, version(new), of, ["reader-1"])
    assert answer["accepted"] == [] and answer["accept"] is None
    assert "would change" in answer["refused"][QUEUE_ID]
    stored = edits(setup)[QUEUE_ID]
    assert stored["status"] == "proposed" and stored["new"] == THE_QUEUE[1]
    assert MODEL not in stored and ACCEPTED_FROM not in stored
    assert (body(setup) if setup.ws.artifact.edited.is_file() else None) == before


# --------------------------------------------------------------------------- the tab


def test_without_a_file_or_with_a_broken_one_the_edits_show_as_before(setup: Setup) -> None:
    page = setup.get("/edits/page", page_id="clinics")
    assert page["reviews_file"] is False and page["reviews_problem"] is None
    assert page["fixes"][0]["reviews"] == {"shown": [], "stale": 0, "sound": False}
    setup.reviews.write_text("{", encoding="utf-8")
    assert "not valid JSON" in setup.get("/edits/page", page_id="clinics")["reviews_problem"]
    write_json_file({"version": 1, "pages": {}}, setup.reviews)  # a file of fixes
    assert "not of language" in setup.get("/edits")["reviews_problem"]


def test_a_page_shows_each_edit_s_reviews_and_its_versions_drawn_over_the_model_s(
        setup: Setup) -> None:
    write_reviews(setup, {
        QUEUE_ID: [review("orchestrator"), review("reader-1", "minor", version(OTHER)),
                   review("reader-2", "fault", version(DIGIT)), review("reader-3")],
        OPENING_ID: [review("orchestrator"), review("reader-1")],
        CHECKS_ID: [review("orchestrator")]}, of={CHECKS_ID: "0" * 40})
    page = setup.get("/edits/page", page_id="clinics")
    assert (page["sound_needs"], page["reviews_problem"], page["reviews_file"]) == (2, None, True)
    queue, opening, checks = page["fixes"]
    shown = queue["reviews"]["shown"]
    assert [r["by"] for r in shown] == ["orchestrator", "reader-1", "reader-2", "reader-3"]
    assert not queue["reviews"]["sound"] and opening["reviews"]["sound"]
    fits, misfit = shown[1]["suggestion"], shown[2]["suggestion"]
    assert (fits["new"], fits["why"], fits["warning"]) == (OTHER, "Reads better.", None)
    assert fits["edits"] == [{"old": THE_QUEUE[0], "new": OTHER}]
    assert fits["acceptable"] and fits["problem"] == "" and fits["against_model"]
    [passage] = fits["passages"]
    assert passage["where"] == ["תורים"] and [p["kind"] for p in passage["parts"]] == [CHANGED]
    text = passage["parts"][0]["text"]
    assert f"{OPEN}{MODEL_LEFT_OUT}" in text and f"{OPEN}{VERSION_ADDED}" in text and CLOSE in text
    assert not misfit["acceptable"] and "number in digits" in misfit["problem"]
    assert checks["reviews"] == {"shown": [], "stale": 1, "sound": False}
    listing = setup.get("/edits")
    clinics, hospital = listing["pages"]
    assert clinics["reviews"] == {"sound": 1, "suggestion": 1, "fault": 1, "unreviewed": 1}
    assert hospital["reviews"] == {"sound": 0, "suggestion": 0, "fault": 0, "unreviewed": 1}
    assert listing["reviews_problem"] is None and clinics["waiting"] == {"mistake": 2,
                                                                          "rewording": 1}


def test_accept_this_version_from_the_tab_and_its_undo(setup: Setup) -> None:
    write_reviews(setup, {QUEUE_ID: [review("orchestrator"),
                                     review("reader-1", "minor", version(OTHER)),
                                     review("reader-2", "minor", version(OTHER, "Other words."))]})
    page = setup.get("/edits/page", page_id="clinics")
    body_ = {"page_id": "clinics", "fix_id": QUEUE_ID, "digest": page["digest"]}
    assert "proposed no version" in setup.post("/edits/accept_version",
                                               {**body_, "by": "orchestrator"}, 409)["detail"]
    setup.post("/edits/accept_version", {**body_, "by": "reader-1", "digest": "old"}, 409)
    answer = setup.post("/edits/accept_version", {**body_, "by": "reader-2"})
    assert answer["result"]["accepted"] == [QUEUE_ID]
    accepted = answer["page"]["fixes"][0]
    assert accepted["status"] == "accepted" and accepted[ACCEPTED_FROM] == ["reader-1", "reader-2"]
    assert accepted["edits"] == [{"old": THE_QUEUE[0], "new": OTHER}]
    assert accepted["why"] == "Other words."
    assert accepted[MODEL]["edits"] == [{"old": THE_QUEUE[0], "new": THE_QUEUE[1]}]
    decided = accepted["reviews"]["shown"][1]["suggestion"]
    assert decided["passages"] == [] and decided["against_model"] is False
    assert decided["edits"] == [{"old": THE_QUEUE[0], "new": OTHER}]
    assert len(accepted["reviews"]["shown"]) == 3  # still the reviews of the model's edit
    assert answer["list"]["last_accept"]["fixes"] == [QUEUE_ID]
    undone = setup.post("/edits/undo", {"id": answer["result"]["accept"]})
    again = undone["page"]["fixes"][0]
    assert again["status"] == "proposed" and again["edits"] == [
        {"old": THE_QUEUE[0], "new": THE_QUEUE[1]}]
    assert MODEL not in again and len(again["reviews"]["shown"]) == 3


def test_the_tab_has_no_accept_of_the_sound_set(setup: Setup) -> None:
    write_reviews(setup, {QUEUE_ID: [review("orchestrator"), review("reader-1")]})
    page = setup.get("/edits/page", page_id="clinics")
    response = setup.client.post("/api/proofreading/edits/accept_sound", json={
        "page_id": "clinics", "fix_ids": [QUEUE_ID], "digest": page["digest"]})
    assert response.status_code in (404, 405)
    assert edits(setup)[QUEUE_ID]["status"] == "proposed"
