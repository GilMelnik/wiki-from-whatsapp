"""Step 8 asks a page whose claims changed for fixes, step 9 a page a move touched (task 105),
and the owner decides them (task 98), on synthetic pages.

``SectionWorkspace``: four written pages (agencies, costs, clinics, hospital) of
``section_fixtures.BODIES``; claim ``i`` is ``IDS[i]``. The update stage is a fake that answers
with the fixes a test gives per page.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from page_engine.fixes.fixes_file import ACCEPTED, PROPOSED, read_fixes
from page_engine.model.points import EDITOR_REASON
from page_engine.model.sections import Place
from page_engine.runs.fix_store import FixRefused, FixStore
from step_8_write_pages.run import run
from step_9_review.section_move import MoveRefused
from tests.fixes_support import (
    MOVE,
    SHORTER,
    TOR,
    claims_block,
    edit_fix,
    place_claim,
    step_8,
    step_9_moves,
)
from tests.pages_fixtures import IDS, FakeWriter
from tests.section_fixtures import SectionWorkspace, request
from utils.json_io import read_json_file
from utils.llm_client import _flatten
from utils.paths import resolve

@pytest.fixture()
def ws(tmp_path: Path) -> SectionWorkspace:
    return SectionWorkspace(tmp_path)


@pytest.fixture()
def moved(ws: SectionWorkspace) -> SectionWorkspace:
    """The section «תשלומים» moved from costs to clinics, and step 9 asked both pages: clinics
    got one fix, costs none."""
    ws.move(MOVE)
    result, update = step_9_moves(ws, {"clinics": [edit_fix(TOR, SHORTER)]})
    assert sorted(update.tasks()) == ["update:clinics", "update:costs"]
    assert result["moves"]["asked"] == 2 and result["moves"]["fixes"] == 1
    assert result["review_waiting"] == 1
    return ws


def test_a_new_claim_is_asked_with_only_the_claims_it_needs(ws: SectionWorkspace) -> None:
    place_claim(ws, 11, "agencies")
    before = ws.pages()["pages"]["agencies"]["body_md"]
    _, update = step_8(ws)
    [call] = update.calls
    assert call["task"] == "update:agencies" and call["schema"]["properties"].keys() == {"fixes"}
    block = claims_block(call["user"])
    assert block.startswith('<claims count="1">') and IDS[11] in block
    assert f"new: {IDS[11]}" in _flatten(call["user"])
    assert ws.pages()["pages"]["agencies"]["body_md"] == before
    # the answer told nothing about the new claim: it stays due, a later run asks again
    assert step_8(ws)[1].tasks() == ["update:agencies"]


def test_a_page_a_move_touched_is_asked_once(moved: SectionWorkspace) -> None:
    payload = read_fixes(moved.fixes_path)
    clinics = payload["pages"]["clinics"]
    assert clinics["asks"][0]["moves"] == [1] and clinics["asks"][0]["reasons"] == ["moves"]
    assert [fix["status"] for fix in clinics["fixes"]] == [PROPOSED]
    assert clinics["fixes"][0]["problem"] == "" and clinics["fixes"][0]["id"] == "clinics:1.1"
    assert TOR in moved.pages()["pages"]["clinics"]["body_md"]  # nothing written unaccepted
    assert step_9_moves(moved)[1].calls == [] and step_8(moved)[1].calls == []
    estimate, _ = step_8(moved, estimate=True)
    assert estimate["estimate"] == [] and estimate["waiting"] == 1
    assert moved.step_9(estimate=True)["moves"]["estimate"] == []


def test_the_request_tells_what_arrived_and_what_left(ws: SectionWorkspace) -> None:
    ws.move(MOVE)
    _, update = step_9_moves(ws)
    users = {call["task"]: _flatten(call["user"]) for call in update.calls}
    arrived = next(line for line in users["update:clinics"].splitlines()
                   if line.startswith("arrived:"))
    assert "«תשלומים»" in arrived and "from costs" in arrived and IDS[9] in arrived
    assert "also_cited: none" in arrived and "linking: none" in arrived
    assert claims_block(update.calls[0]["user"]).count("\n") >= 1
    left = next(line for line in users["update:costs"].splitlines() if line.startswith("left:"))
    assert "«תשלומים», now on clinics" in left


def test_a_move_is_not_refused_on_a_page_with_moves_or_fixes_waiting(ws: SectionWorkspace
                                                                       ) -> None:
    ws.move(MOVE)  # costs and clinics now have a move to be asked about
    ws.move(request("clinics", "תורים", "hospital", Place("last")))
    step_9_moves(ws, {"hospital": [edit_fix(f"משפט על לידה.[^{IDS[7]}]", "משפט על הלידה.")]})
    ws.move(request("hospital", "לידה", "agencies", Place("last")))  # hospital: a fix waits


def test_a_page_whose_claims_changed_is_still_refused(ws: SectionWorkspace) -> None:
    place_claim(ws, 11, "agencies")
    with pytest.raises(MoveRefused, match="due for step 8"):
        ws.move(request("agencies", "סיכום", "costs", Place("last")))


def test_a_page_with_claims_asked_and_fixes_waiting_can_take_a_move(ws: SectionWorkspace
                                                                     ) -> None:
    place_claim(ws, 11, "agencies")
    told = edit_fix(f"משפט על הבחירה.[^{IDS[4]}]", f"משפט על הבחירה.[^{IDS[4]}][^{IDS[11]}]",
                    "new_claim", joins=[{"claim": IDS[11], "to": IDS[4]}])
    step_8(ws, {"agencies": [told]})
    assert step_8(ws, estimate=True)[0]["modes"]["waiting"] == 1
    ws.move(request("agencies", "סיכום", "costs", Place("last")))
    # due for the move only (its claims were asked about): it stays movable for the next move,
    # and step 9 asks it, not step 8
    assert step_8(ws, estimate=True)[0]["estimate"] == []
    estimate = ws.step_9(estimate=True)["moves"]
    agencies = next(row for row in estimate["estimate"] if row["page"] == "agencies")
    assert agencies["reasons"] == ["moves"]
    ws.move(request("hospital", "לידה", "agencies", Place("last")))
    # the new claim is not written into the page yet: the next request asks about it again
    _, update = step_9_moves(ws)
    user = next(_flatten(c["user"]) for c in update.calls if c["task"] == "update:agencies")
    assert f"new: {IDS[11]}" in user


def test_accept_then_undo_puts_every_file_back(moved: SectionWorkspace) -> None:
    before = moved.files(log=False)
    store = FixStore(moved.mover())
    answer = store.accept("clinics")
    assert answer["accepted"] == ["clinics:1.1"] and answer["finished"]
    page = moved.pages()["pages"]["clinics"]
    assert SHORTER in page["body_md"] and TOR not in page["body_md"]
    assert moved.pages()["metadata"]["pages"]["clinics"]["mode"] == "fixes"
    assert step_8(moved, estimate=True)[0]["modes"] == {"keep": 4}
    with pytest.raises(FixRefused, match="already decided"):
        store.accept("clinics", ["clinics:1.1"])
    store.undo(answer["accept"])
    assert moved.files(log=False) == before
    assert read_fixes(moved.fixes_path)["pages"]["clinics"]["fixes"][0]["status"] == PROPOSED


def test_undo_is_refused_when_the_page_changed_since(moved: SectionWorkspace) -> None:
    store = FixStore(moved.mover())
    accept = store.accept("clinics")["accept"]
    moved.edit_page("clinics", SHORTER, f"משפט אחר על תורים.[^{IDS[10]}]")
    with pytest.raises(FixRefused, match="since the accept, so it cannot be undone"):
        store.undo(accept)


def test_a_fix_that_no_longer_fits_is_not_accepted(moved: SectionWorkspace) -> None:
    moved.edit_page("clinics", TOR, f"משפט ערוך על תורים.[^{IDS[10]}]")
    answer = FixStore(moved.mover()).accept("clinics")
    assert answer["accepted"] == [] and "not in the page" in answer["refused"]["clinics:1.1"]
    assert read_fixes(moved.fixes_path)["pages"]["clinics"]["fixes"][0]["status"] == PROPOSED


def test_a_rejected_new_claim_is_left_out_by_the_editor(ws: SectionWorkspace) -> None:
    place_claim(ws, 11, "agencies")
    told = edit_fix(f"משפט על הבחירה.[^{IDS[4]}]", f"משפט על הבחירה.[^{IDS[4]}] חדש.[^{IDS[11]}]",
                    "new_claim", points=[{"kind": "fact", "statement": "חדש", "claims": [IDS[11]]}])
    step_8(ws, {"agencies": [told]})
    body = ws.pages()["pages"]["agencies"]["body_md"]
    answer = FixStore(ws.mover()).reject("agencies")
    assert answer == {"rejected": ["agencies:1.1"], "finished": True}
    page = ws.pages()["pages"]["agencies"]
    assert page["body_md"] == body
    assert {"claim": IDS[11], "reason": EDITOR_REASON} in page["left_out"]
    report = ws.pages()["metadata"]["pages"]["agencies"]["report"]
    assert report["unaccounted"] == []  # the editor's reason is accepted by the checks
    assert not any("left_out reasons" in problem for problem in report["final_problems"])
    assert step_8(ws, estimate=True)[0]["modes"] == {"keep": 4}


def test_accepting_all_reports_the_fix_that_does_not_fit(ws: SectionWorkspace) -> None:
    ws.move(MOVE)
    twice: Callable[[], dict[str, Any]] = lambda: edit_fix(TOR, SHORTER)  # noqa: E731
    step_9_moves(ws, {"clinics": [twice(), twice()]})
    answer = FixStore(ws.mover()).accept("clinics")
    assert answer["accepted"] == ["clinics:1.1"] and list(answer["refused"]) == ["clinics:1.2"]
    fixes = read_fixes(ws.fixes_path)["pages"]["clinics"]["fixes"]
    assert [fix["status"] for fix in fixes] == [ACCEPTED, PROPOSED] and not answer["finished"]
    assert read_json_file(ws.artifact.original)["metadata"]["pages"]["clinics"]["mode"] == "fixes"
    # the page still waits for the owner: neither step asks it, step 8 does not write it
    assert step_8(ws)[1].calls == [] and step_9_moves(ws)[1].calls == []


def test_a_page_written_in_full_drops_its_waiting_fixes(moved: SectionWorkspace) -> None:
    claims = moved.claims()
    for index in (2, 6, 9, 10):  # every claim of clinics changes: a full write
        claims[index]["supporter_count"] += 1
    moved.write_claims(claims)
    write = FakeWriter(respond=lambda s, u, t: {
        "points": [{"kind": "fact", "statement": "נקודה", "claims": [IDS[2], IDS[6], IDS[9],
                                                                    IDS[10]]}],
        "left_out": [], "questions": [], "related": [],
        "body": f"פתיח.[^{IDS[2]}][^{IDS[6]}][^{IDS[9]}][^{IDS[10]}]\n"})
    run(**moved.step_record(8), sources=moved.sources, plan_path=moved.plan_path,
        assignments_path=resolve(moved.assignments_artifact), artifact=moved.artifact,
        llm=write, update_llm=FakeWriter("fake-update"), moves_path=moved.moves_path,
        fixes_path=moved.fixes_path, use_batch=False, only=["clinics"])
    assert "write:clinics" in write.tasks()
    assert read_fixes(moved.fixes_path)["pages"]["clinics"]["fixes"] == []


# --- a page that only lost claims it never told is settled by code (task 99) ---------------

UNTOLD = {"claim": IDS[11], "reason": "off_scope"}


def leave_out_on_agencies(ws: SectionWorkspace) -> None:
    """Claim 11 placed on agencies and left out there (no mark, in no point), by a fix the
    owner accepted: agencies is current again."""
    place_claim(ws, 11, "agencies")
    step_8(ws, {"agencies": [{"kind": "new_claim", "why": "synthetic", "edits": [], "joins": [],
                              "points": [], "left_out": [UNTOLD]}]})
    assert FixStore(ws.mover()).accept("agencies")["finished"]
    assert UNTOLD in ws.pages()["pages"]["agencies"]["left_out"]
    assert step_8(ws, estimate=True)[0]["modes"] == {"keep": 4}


@pytest.fixture()
def untold(ws: SectionWorkspace) -> SectionWorkspace:
    """Claim 11 left out on agencies, then moved to costs: agencies only lost a claim it
    never told."""
    leave_out_on_agencies(ws)
    place_claim(ws, 11, "costs")
    return ws


def test_a_page_that_lost_only_untold_claims_is_settled_with_no_call(untold: SectionWorkspace
                                                                      ) -> None:
    before = untold.pages()["pages"]["agencies"]
    result, update = step_8(untold)
    assert update.tasks() == ["update:costs"] and result["settled"] == 1
    page = untold.pages()["pages"]["agencies"]
    assert page["body_md"] == before["body_md"]
    assert UNTOLD not in page["left_out"] and page["points"] == before["points"]
    assert len(read_fixes(untold.fixes_path)["pages"]["agencies"]["asks"]) == 1  # no new ask
    estimate, _ = step_8(untold, estimate=True)
    assert [row["page"] for row in estimate["estimate"]] == ["costs"]  # 11 is new there
    assert "settle" not in estimate["modes"]


def test_the_estimate_counts_a_settled_page_as_free_and_stores_nothing(
        untold: SectionWorkspace, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    files = untold.files()
    fixes = untold.fixes_path.read_bytes()
    estimate, update = step_8(untold, estimate=True)
    assert update.calls == [] and untold.files() == files
    assert untold.fixes_path.read_bytes() == fixes
    assert estimate["modes"] == {"settle": 1, "update": 1, "keep": 2}
    assert [row["page"] for row in estimate["estimate"]] == ["costs"]
    assert f"agencies: lost only claims it never told ({IDS[11]})" in caplog.text
    assert "1 pages code settles at the run with no call (free) ['agencies']" in caplog.text


def test_a_removed_claim_that_was_told_is_asked_as_before(untold: SectionWorkspace) -> None:
    place_claim(untold, 8, "costs")  # cited on agencies: «משפט על שאלות.»
    asked: list[str] = []
    _, update = step_8(untold, asked=asked)
    assert sorted(update.tasks()) == ["update:agencies", "update:costs"]
    user = next(text for text in asked if "id: agencies" in text)
    assert "sentence that lost a mark: «משפט על שאלות.»" in user
    assert f"removed: {IDS[11]}" in user and f"removed: {IDS[8]}" in user


def test_a_page_that_lost_untold_claims_and_has_a_move_due_is_asked(untold: SectionWorkspace
                                                                     ) -> None:
    untold.move(request("agencies", "סיכום", "hospital", Place("last")))  # agencies is movable
    _, update = step_8(untold)
    # agencies is due for its lost claim and the move: the first step to run asks both
    assert sorted(update.tasks()) == ["update:agencies", "update:costs"]
    assert step_9_moves(untold)[1].tasks() == ["update:hospital"]
    assert UNTOLD not in untold.pages()["pages"]["agencies"]["left_out"]
    estimate, _ = step_8(untold, estimate=True)
    assert [row["page"] for row in estimate["estimate"]] == ["costs"]


def test_a_settled_page_can_take_a_move_and_is_then_asked_about_it(untold: SectionWorkspace
                                                                    ) -> None:
    untold.move(request("hospital", "לידה", "agencies", Place("last")))
    estimate, _ = step_8(untold, estimate=True)
    agencies = next(row for row in estimate["estimate"] if row["page"] == "agencies")
    assert agencies["reasons"] == ["claims", "moves"]  # the untold claim stays in its delta


def test_a_settled_page_keeps_its_waiting_fixes(ws: SectionWorkspace) -> None:
    leave_out_on_agencies(ws)
    ws.move(request("hospital", "לידה", "agencies", Place("last")))
    step_9_moves(ws, {"agencies": [edit_fix(f"משפט על לידה.[^{IDS[7]}]",
                                            f"משפט על הלידה.[^{IDS[7]}]")]})
    place_claim(ws, 11, "costs")
    result, update = step_8(ws)
    assert update.tasks() == ["update:costs"] and result["settled"] == 1
    assert UNTOLD not in ws.pages()["pages"]["agencies"]["left_out"]
    assert [fix["status"] for fix in read_fixes(ws.fixes_path)["pages"]["agencies"]["fixes"]
            if fix["ask"] == 2] == [PROPOSED]
    assert step_8(ws, estimate=True)[0]["modes"]["waiting"] == 1
