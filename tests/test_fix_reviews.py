"""The reviews of the proposed fixes (task 116): the reviews file (shape, ``of``, stale reviews,
a suggestion that fits and one that does not), ``FixStore.accept_as`` (the page after it, the
model's fields kept, undo) and, in the Outline, the reviews of a fix, the counts of the list and
the page's sound set with its accept. Synthetic pages (``tests.section_fixtures``); no model."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from page_engine.fixes.fixes_file import ACCEPTED_FROM, MODEL, model_version, read_fixes
from page_engine.runs.reviews_check import check, main
from page_engine.fixes.reviews_file import (
    FixReviews,
    fix_of,
    reviews_of,
    shape_problems,
)
from page_engine.runs.fix_store import FixRefused, FixStore
from review_tool.tools.outline.highlights import CHANGED, CLOSE, OPEN
from review_tool.tools.outline.version_highlights import MODEL_LEFT_OUT, VERSION_ADDED
from tests.fixes_support import MOVE, SHORTER, TOR, edit_fix, step_9_moves
from tests.pages_fixtures import IDS
from tests.test_outline_tool import Setup
from utils.json_io import write_json_file

LATER = f"משפט על תורים, מאוחר יותר.[^{IDS[10]}]"
LONGER = f"משפט ארוך על תורים.[^{IDS[10]}]"
FIRST, SECOND = "clinics:1.1", "clinics:1.2"


def version(old: str, new: str) -> dict[str, Any]:
    return {"why": "synthetic", "edits": [{"old": old, "new": new}], "joins": [], "points": [],
            "left_out": []}


def review(by: str, verdict: str = "sound", suggestion: dict[str, Any] | None = None
           ) -> dict[str, Any]:
    return {"by": by, "verdict": verdict, "note": "A synthetic note.", "suggestion": suggestion}


@pytest.fixture()
def setup(tmp_path: Path) -> Setup:
    """The Outline over a workspace where step 9 proposed two fixes for clinics after a move
    (they touch the same sentence)."""
    setup = Setup(tmp_path)
    setup.ws.move(MOVE)
    step_9_moves(setup.ws, {"clinics": [edit_fix(TOR, SHORTER), edit_fix(TOR, LATER)]})
    return setup


def fixes(setup: Setup) -> dict[str, dict[str, Any]]:
    return {fix["id"]: fix for fix in read_fixes(setup.ws.fixes_path)["pages"]["clinics"]["fixes"]}


def write_reviews(setup: Setup, entries: dict[str, list[dict[str, Any]]],
                  of: dict[str, str] | None = None) -> dict[str, Any]:
    stored = fixes(setup)
    payload = {"version": 1, "pages": {"clinics": {
        fix_id: {"of": (of or {}).get(fix_id, fix_of(stored[fix_id])), "reviews": reviews}
        for fix_id, reviews in entries.items()}}}
    write_json_file(payload, setup.reviews)
    return payload


# --------------------------------------------------------------------------- the file


def test_the_shape_is_checked() -> None:
    good = {"version": 1, "pages": {"p": {"p:1.1": {"of": "x", "reviews": [
        review("orchestrator"), review("reader-2", "minor", version("a", "b"))]}}}}
    assert shape_problems(good) == []
    assert shape_problems({"pages": {}}) and shape_problems([])
    bad = [review("reader-0"), review("reader-1", "fine"), {**review("reader-1"), "note": ""},
           review("reader-1", suggestion={"edits": []}),
           review("reader-1", suggestion={**version("a", "b"), "edits": [{"old": 1, "new": "b"}]}),
           ]
    for wrong in bad:
        payload = {"version": 1, "pages": {"p": {"p:1.1": {"of": "x", "reviews": [wrong]}}}}
        assert len(shape_problems(payload)) == 1, wrong
    twice = {"version": 1, "pages": {"p": {"p:1.1": {"of": "x", "reviews": [
        review("reader-1"), review("reader-1")]}}}}
    assert shape_problems(twice) == ["p:1.1: a reviewer reviews a fix once"]
    elsewhere = {"version": 1, "pages": {"p": {"q:1.1": {"of": "x", "reviews": []}}}}
    assert "another page" in shape_problems(elsewhere)[0]


def test_of_is_the_model_s_edits_and_reviews_of_another_version_are_stale() -> None:
    fix = {"id": "p:1.1", **edit_fix("a", "b")}
    assert fix_of(fix) == fix_of({**fix, "why": "other"}) != fix_of(edit_fix("a", "c"))
    accepted_as = {**fix, "edits": [{"old": "a", "new": "z"}], MODEL: model_version(fix)}
    assert fix_of(accepted_as) == fix_of(fix)
    payload = {"pages": {"p": {"p:1.1": {"of": fix_of(fix), "reviews": [review("reader-1")]}}}}
    assert reviews_of(payload, "p", fix) == FixReviews([review("reader-1")], 0)
    assert reviews_of(payload, "p", {**fix, **edit_fix("a", "c")}) == FixReviews([], 1)
    assert reviews_of(payload, "p", {**fix, "id": "p:1.2"}) == FixReviews()


def test_a_fix_is_sound_with_enough_reviews_every_one_sound() -> None:
    assert FixReviews([review("orchestrator"), review("reader-1")]).sound(2)
    assert not FixReviews([review("orchestrator")]).sound(2)
    assert not FixReviews([review("orchestrator"), review("reader-1", "minor")]).sound(2)
    assert not FixReviews().sound(2)


def test_check_finds_what_does_not_fit_the_fixes_or_the_page(setup: Setup) -> None:
    payload = write_reviews(setup, {
        FIRST: [review("reader-1", "minor", version(TOR, LONGER))],
        SECOND: [review("reader-1", "fault", version("טקסט שאינו בדף", "חדש"))]})
    files = setup.ws.mover()
    [problem] = check(payload, files)
    assert problem.startswith(f"{SECOND}: reader-1's suggestion does not fit")
    assert "טקסט" not in problem  # quoted page text is taken out
    payload["pages"]["clinics"][FIRST]["of"] = "0" * 40
    payload["pages"]["clinics"]["clinics:9.9"] = {"of": "x", "reviews": []}
    found = check(payload, files)
    assert f"{FIRST}: its of does not match the fix's edits" in found
    assert "clinics:9.9: no such fix in the fixes file" in found


# --------------------------------------------------------------------------- accept_as


def test_accept_as_applies_the_version_keeps_the_model_s_and_undo_gives_it_back(setup: Setup
                                                                               ) -> None:
    store = FixStore(setup.ws.mover())
    body = setup.ws.pages()["pages"]["clinics"]["body_md"]
    model = model_version(fixes(setup)[FIRST])
    with pytest.raises(FixRefused, match="not the one that was reviewed"):
        store.accept_as("clinics", FIRST, version(TOR, LONGER), "0" * 40, ["reader-1"])
    of = fix_of(fixes(setup)[FIRST])
    misfit = store.accept_as("clinics", FIRST, version("טקסט שאינו בדף", "חדש"), of,
                             ["reader-1"])
    assert misfit["accepted"] == [] and FIRST in misfit["refused"]
    assert MODEL not in fixes(setup)[FIRST]  # nothing written
    answer = store.accept_as("clinics", FIRST, version(TOR, LONGER), of, ["reader-1", "reader-2"])
    assert answer["accepted"] == [FIRST] and answer["accept"] == 1
    assert LONGER in setup.ws.pages()["pages"]["clinics"]["body_md"]
    accepted = fixes(setup)[FIRST]
    assert accepted["status"] == "accepted" and accepted["edits"] == [{"old": TOR, "new": LONGER}]
    assert accepted[MODEL] == model and accepted[ACCEPTED_FROM] == ["reader-1", "reader-2"]
    assert fix_of(accepted) == of
    store.undo(1)
    back = fixes(setup)[FIRST]
    assert back["status"] == "proposed" and model_version(back) == model
    assert MODEL not in back and ACCEPTED_FROM not in back
    assert setup.ws.pages()["pages"]["clinics"]["body_md"] == body


# --------------------------------------------------------------------------- the Outline


def test_a_page_shows_each_fix_s_reviews_and_its_suggestions_checked(setup: Setup) -> None:
    write_reviews(setup, {
        FIRST: [review("orchestrator"), review("reader-1", "minor", version(TOR, LONGER)),
                review("reader-2", "fault", version("טקסט שאינו בדף", "חדש"))],
        SECOND: [review("orchestrator")]}, of={SECOND: "0" * 40})
    page = setup.get("/fixes/page", page_id="clinics")
    assert page["sound_needs"] == 2 and page["reviews_problem"] is None
    first, second = page["fixes"]
    shown = first["reviews"]["shown"]
    assert [r["by"] for r in shown] == ["orchestrator", "reader-1", "reader-2"]
    assert shown[0]["suggestion"] is None and not first["reviews"]["sound"]
    fits, misfit = shown[1]["suggestion"], shown[2]["suggestion"]
    assert fits["acceptable"] and fits["problem"] == "" and fits["passages"]
    assert not misfit["acceptable"] and "not in the page" in misfit["problem"]
    # drawn over the model's fix: "קצר" is the model's word the version leaves out, "ארוך"
    # the version's own
    assert fits["against_model"] and misfit["against_model"]
    [changed] = [part["text"] for part in fits["passages"][0]["parts"] if part["kind"] == CHANGED]
    assert f"{OPEN}{MODEL_LEFT_OUT}קצר{CLOSE}{OPEN}{VERSION_ADDED}ארוך{CLOSE}" in changed
    assert misfit["undrawn"] == [{"old": "טקסט שאינו בדף", "new": "חדש", "found": False}]
    assert second["reviews"] == {"shown": [], "stale": 1, "sound": False}
    listing = setup.get("/fixes")
    assert listing["pages"][0]["reviews"] == {"sound": 0, "suggestion": 1, "fault": 1,
                                              "unreviewed": 1}


def test_without_a_file_or_with_a_broken_one_the_fixes_show_as_before(setup: Setup) -> None:
    assert setup.get("/fixes/page", page_id="clinics")["fixes"][0]["reviews"] == {
        "shown": [], "stale": 0, "sound": False}
    setup.reviews.write_text("{", encoding="utf-8")
    page = setup.get("/fixes/page", page_id="clinics")
    assert "not valid JSON" in page["reviews_problem"]
    write_json_file({"version": 1, "pages": {"clinics": {FIRST: {"of": "x"}}}}, setup.reviews)
    assert "1 problems" in setup.get("/fixes")["reviews_problem"]


def test_the_sound_set_needs_enough_reviews_all_sound_and_no_code_problem(setup: Setup) -> None:
    write_reviews(setup, {FIRST: [review("orchestrator"), review("reader-1")],
                          SECOND: [review("orchestrator")]})
    page = setup.get("/fixes/page", page_id="clinics")
    assert [fix["reviews"]["sound"] for fix in page["fixes"]] == [True, False]
    assert setup.get("/fixes")["pages"][0]["reviews"]["sound"] == 1
    body = {"page_id": "clinics", "digest": page["digest"]}
    assert "changed since" in setup.post("/fixes/accept_sound", {**body, "fix_ids": [FIRST, SECOND]},
                                         409)["detail"]
    answer = setup.post("/fixes/accept_sound", {**body, "fix_ids": [FIRST]})
    assert answer["result"]["accepted"] == [FIRST]
    assert [fix["status"] for fix in answer["page"]["fixes"]] == ["accepted", "proposed"]
    # the second, now sound for the reviews, no longer fits the page: no sound set
    write_reviews(setup, {SECOND: [review("orchestrator"), review("reader-1")]})
    after = setup.get("/fixes/page", page_id="clinics")
    assert after["fixes"][1]["reviews"]["sound"] and not after["fixes"][1]["acceptable"]
    setup.post("/fixes/accept_sound", {"page_id": "clinics", "fix_ids": [],
                                       "digest": after["digest"]}, 409)


def test_accept_this_version_from_the_outline(setup: Setup) -> None:
    write_reviews(setup, {FIRST: [review("orchestrator"),
                                  review("reader-1", "minor", version(TOR, LONGER)),
                                  review("reader-2", "minor",
                                         {**version(TOR, LONGER), "why": "Another reason."})]})
    page = setup.get("/fixes/page", page_id="clinics")
    body = {"page_id": "clinics", "fix_id": FIRST, "digest": page["digest"]}
    setup.post("/fixes/accept_version", {**body, "by": "orchestrator"}, 409)
    answer = setup.post("/fixes/accept_version", {**body, "by": "reader-2"})
    assert answer["result"]["accepted"] == [FIRST]
    accepted = answer["page"]["fixes"][0]
    assert accepted[ACCEPTED_FROM] == ["reader-1", "reader-2"]
    decided = accepted["reviews"]["shown"][1]["suggestion"]
    assert decided["passages"] == [] and decided["against_model"] is False
    assert accepted[MODEL]["edits"] == [{"old": TOR, "new": SHORTER}]
    assert len(accepted["reviews"]["shown"]) == 3  # still the reviews of the model's fix
    undone = setup.post("/fixes/undo", {"id": 1})
    assert undone["page"]["fixes"][0]["edits"] == [{"old": TOR, "new": SHORTER}]
    assert len(undone["page"]["fixes"][0]["reviews"]["shown"]) == 3


def test_the_command_exits_with_1_on_a_problem(tmp_path: Path, monkeypatch: pytest.MonkeyPatch
                                               ) -> None:
    path = tmp_path / "fix_reviews.json"
    write_json_file({"version": 2, "pages": {}}, path)
    monkeypatch.setattr("sys.argv", ["reviews_file", str(path)])
    with pytest.raises(SystemExit) as exited:
        main()
    assert exited.value.code == 1
