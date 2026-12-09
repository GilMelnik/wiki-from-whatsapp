"""Step 8 asks a page for fixes, the owner decides them (task 98), on synthetic pages.

``SectionWorkspace``: four written pages (agencies, costs, clinics, hospital) of
``section_fixtures.BODIES``; claim ``i`` is ``IDS[i]``. The update stage is a fake that answers
with the fixes a test gives per page.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from step_8_write_pages.fix_store import FixRefused, FixStore
from step_8_write_pages.fixes_file import ACCEPTED, PROPOSED, read_fixes
from step_8_write_pages.points import EDITOR_REASON
from step_8_write_pages.run import run
from step_8_write_pages.section_move import MoveRefused
from step_8_write_pages.sections import Place
from tests.pages_fixtures import IDS, FakeWriter, page_id_in
from tests.section_fixtures import SectionWorkspace, request
from utils.json_io import read_json_file, write_json_file
from utils.llm_client import _flatten
from utils.paths import resolve

TOR = f"משפט על תורים.[^{IDS[10]}]"
SHORTER = f"משפט קצר על תורים.[^{IDS[10]}]"
MOVE = request("costs", "תשלומים", "clinics", Place("last"))


def edit_fix(old: str, new: str, kind: str = "pointer", **accounting: Any) -> dict[str, Any]:
    return {"kind": kind, "why": "synthetic", "edits": [{"old": old, "new": new}],
            "joins": [], "points": [], "left_out": [], **accounting}


Answers = dict[str, list[dict[str, Any]]]


def step_8(ws: SectionWorkspace, answers: Answers | None = None, **kwargs: Any
           ) -> tuple[dict[str, Any], FakeWriter]:
    """Step 8 on the workspace; the update stage answers ``answers[page_id]`` (no fix for a
    page not named)."""
    answers = answers or {}

    def respond(system: Any, user: Any, task: str) -> dict[str, Any]:
        return {"fixes": answers.get(page_id_in(user), [])}

    update = FakeWriter("fake-update", respond=respond)
    write = FakeWriter()
    result = run(sources=ws.sources, plan_path=ws.plan_path,
                 assignments_path=resolve(ws.assignments_artifact), artifact=ws.artifact,
                 llm=write, update_llm=update, moves_path=ws.moves_path,
                 fixes_path=ws.fixes_path, use_batch=False, count_tokens=lambda *a: 0, **kwargs)
    assert write.calls == []
    return result, update


def claims_block(user: Any) -> str:
    text = _flatten(user)
    return text[text.rindex("<claims"):]


def place_claim(ws: SectionWorkspace, index: int, page_id: str) -> None:
    payload = ws.effective_assignments()
    payload["assignments"][IDS[index]]["pages"] = [page_id]
    write_json_file(payload, ws.assignments_artifact.edited)


@pytest.fixture()
def ws(tmp_path: Path) -> SectionWorkspace:
    return SectionWorkspace(tmp_path)


@pytest.fixture()
def moved(ws: SectionWorkspace) -> SectionWorkspace:
    """The section «תשלומים» moved from costs to clinics, and step 8 asked both pages: clinics
    got one fix, costs none."""
    ws.move(MOVE)
    result, update = step_8(ws, {"clinics": [edit_fix(TOR, SHORTER)]})
    assert sorted(update.tasks()) == ["update:clinics", "update:costs"]
    assert result["asked"] == 2 and result["fixes"] == 1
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
    result, update = step_8(moved)
    assert update.calls == []
    estimate, _ = step_8(moved, estimate=True)
    assert estimate["estimate"] == [] and estimate["waiting"] == 1


def test_the_request_tells_what_arrived_and_what_left(ws: SectionWorkspace) -> None:
    ws.move(MOVE)
    _, update = step_8(ws)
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
    step_8(ws, {"hospital": [edit_fix(f"משפט על לידה.[^{IDS[7]}]", "משפט על הלידה.")]})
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
    # the new claim is still not written into the page: agencies is asked again
    estimate, _ = step_8(ws, estimate=True)
    agencies = next(row for row in estimate["estimate"] if row["page"] == "agencies")
    assert agencies["reasons"] == ["claims", "moves"]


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
    step_8(ws, {"clinics": [twice(), twice()]})
    answer = FixStore(ws.mover()).accept("clinics")
    assert answer["accepted"] == ["clinics:1.1"] and list(answer["refused"]) == ["clinics:1.2"]
    fixes = read_fixes(ws.fixes_path)["pages"]["clinics"]["fixes"]
    assert [fix["status"] for fix in fixes] == [ACCEPTED, PROPOSED] and not answer["finished"]
    assert read_json_file(ws.artifact.original)["metadata"]["pages"]["clinics"]["mode"] == "fixes"
    # the page still waits for the owner: step 8 neither asks it nor writes it
    assert step_8(ws)[1].calls == []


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
    run(sources=moved.sources, plan_path=moved.plan_path,
        assignments_path=resolve(moved.assignments_artifact), artifact=moved.artifact,
        llm=write, update_llm=FakeWriter("fake-update"), moves_path=moved.moves_path,
        fixes_path=moved.fixes_path, use_batch=False, only=["clinics"])
    assert "write:clinics" in write.tasks()
    assert read_fixes(moved.fixes_path)["pages"]["clinics"]["fixes"] == []
