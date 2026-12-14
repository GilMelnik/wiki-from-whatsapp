"""The independent review of task 98 (phase 1): its scenarios S1 to S7 and the cases it asked
for, as tests. Synthetic pages (``tests.section_fixtures``); the update stage is a fake."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest

import page_engine.model.inputs as inputs
from page_engine.fixes.fix import edited_body
from page_engine.fixes.fixes_file import PROPOSED, read_fixes, record_ask, summary, write_fixes
from page_engine.fixes.moves_due import due
from page_engine.model.sections import Place
from page_engine.runs.fix_store import FixRefused, FixStore
from step_8_write_pages.run import run
from tests.fixes_support import MOVE, SHORTER, TOR, edit_fix, place_claim, step_8, step_9_moves
from tests.pages_fixtures import IDS, FakeWriter
from tests.section_fixtures import SectionWorkspace, request
from utils.json_io import write_json_file
from utils.llm_client import _flatten
from utils.paths import resolve

PRICES = request("costs", "מחירים", "hospital", Place("last"))
COSTS_LEAD = f"פתיח על עלויות.[^{IDS[1]}]"


@pytest.fixture()
def ws(tmp_path: Path) -> SectionWorkspace:
    return SectionWorkspace(tmp_path)


def modes(ws: SectionWorkspace) -> dict[str, str]:
    """What step 8 would do with each page now."""
    estimate = step_8(ws, estimate=True)[0]
    rows = {row["page"]: row["mode"] for row in estimate["estimate"]}
    return {page: rows.get(page, "") for page in ("agencies", "costs", "clinics", "hospital")}


# ---------------------------------------------------------------- B1: a move after the ask


@pytest.mark.parametrize("decide", ["accept", "reject"])
def test_a_move_after_the_ask_then_every_fix_decided_never_makes_a_write(
        ws: SectionWorkspace, decide: str) -> None:
    """Review S4 and the test it wanted most (1): a move, step 9 asks both pages, the owner
    moves another section from costs, then decides costs' old fix."""
    ws.move(MOVE)
    step_9_moves(ws, {"clinics": [edit_fix(TOR, SHORTER)],
                      "costs": [edit_fix(COSTS_LEAD, f"פתיח קצר על עלויות.[^{IDS[1]}]")]})
    ws.move(PRICES)
    stored = ws.pages()["metadata"]["pages"]["costs"]["claims"]
    getattr(FixStore(ws.mover()), decide)("costs")
    assert "write" not in modes(ws).values()
    assert ws.pages()["metadata"]["pages"]["costs"]["claims"] == stored  # the move's state stays
    ws.move(request("agencies", "סיכום", "costs", Place("last")))  # costs is still movable


def test_accepting_after_a_move_into_the_page_keeps_the_arrived_claims(ws: SectionWorkspace
                                                                         ) -> None:
    """Review S1: clinics asked about a new claim, a move brings a section in, the owner
    accepts the waiting fix: the stored state keeps the moved claim and the page stays
    movable."""
    place_claim(ws, 11, "clinics")
    told = edit_fix(TOR, TOR + f" עוד.[^{IDS[11]}]", "new_claim",
                    points=[{"kind": "fact", "statement": "עוד", "claims": [IDS[11]]}])
    step_8(ws, {"clinics": [told]})
    ws.move(MOVE)
    ws.move(request("clinics", "בדיקות", "hospital", Place("last")))  # fixes wait: movable
    assert FixStore(ws.mover()).accept("clinics")["accepted"] == ["clinics:1.1"]
    state = ws.pages()["metadata"]["pages"]["clinics"]["claims"]
    assert IDS[9] in state and IDS[11] in state
    assert "write" not in modes(ws).values()
    ws.move(request("hospital", "לידה", "clinics", Place("last")))


# ------------------------------------------------------------------ B2: withheld claims


def test_a_claim_that_becomes_withheld_loses_its_sentence_at_the_run(
        ws: SectionWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    """Review S5 and the test it wanted (2): a claim cited on clinics becomes withheld and the
    update answers no fix: its sentence is gone from the stored page, by code."""
    real = inputs.withheld_ids
    monkeypatch.setattr(inputs, "withheld_ids",
                        lambda claims, sources: frozenset(real(claims, sources)) | {IDS[10]})
    _, update = step_8(ws)
    user = _flatten(update.calls[0]["user"])
    assert update.tasks() == ["update:clinics"] and TOR not in user
    page = ws.pages()["pages"]["clinics"]
    assert IDS[10] not in page["body_md"] and TOR.split(".")[0] not in page["body_md"]
    ask = read_fixes(ws.fixes_path)["pages"]["clinics"]["asks"][0]
    assert ask["withheld"] == [IDS[10]] and ask["deleted"] == 1
    assert modes(ws)["clinics"] == ""


def test_code_stores_its_own_change_at_the_run_while_the_fixes_wait(
        ws: SectionWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    real = inputs.withheld_ids
    monkeypatch.setattr(inputs, "withheld_ids",
                        lambda claims, sources: frozenset(real(claims, sources)) | {IDS[10]})
    other = f"משפט על בדיקות.[^{IDS[6]}]"
    step_8(ws, {"clinics": [edit_fix(other, f"משפט על הבדיקות.[^{IDS[6]}]")]})
    page = ws.pages()["pages"]["clinics"]
    assert IDS[10] not in page["body_md"] and other in page["body_md"]  # the fix waits
    assert read_fixes(ws.fixes_path)["pages"]["clinics"]["fixes"][0]["status"] == PROPOSED


# ------------------------------------------------------- S-b: a second ask covers the first


def test_a_second_move_asks_again_about_the_first_whose_fixes_it_drops(ws: SectionWorkspace
                                                                        ) -> None:
    """Review S6 and the test it wanted (3)."""
    ws.move(MOVE)
    step_9_moves(ws, {"clinics": [edit_fix(TOR, SHORTER)]})
    ws.move(request("costs", "מחירים", "clinics", Place("last")))
    _, update = step_9_moves(ws)
    user = next(_flatten(c["user"]) for c in update.calls if c["task"] == "update:clinics")
    arrived = [line for line in user.splitlines() if line.startswith("arrived:")]
    assert len(arrived) == 2 and "«תשלומים»" in arrived[0] and "«מחירים»" in arrived[1]
    asks = read_fixes(ws.fixes_path)["pages"]["clinics"]["asks"]
    assert [ask["moves"] for ask in asks] == [[1], [1, 2]]


# ---------------------------------------------------------- S-a: a run and a concurrent accept


def test_a_run_does_not_overwrite_an_accept_made_while_it_ran(ws: SectionWorkspace) -> None:
    """Review S3 and the test it wanted (4)."""
    ws.move(MOVE)
    step_9_moves(ws, {"clinics": [edit_fix(TOR, SHORTER)]})
    place_claim(ws, 11, "agencies")
    accepted: dict[str, Any] = {}

    def respond(system: Any, user: Any, task: str) -> dict[str, Any]:
        accepted.update(FixStore(ws.mover()).accept("clinics"))
        return {"fixes": [edit_fix(f"פתיח על סוכנויות.[^{IDS[0]}]", "פתיח.")]}

    run(**ws.step_record(8), sources=ws.sources, plan_path=ws.plan_path,
        assignments_path=resolve(ws.assignments_artifact), artifact=ws.artifact,
        llm=FakeWriter(), update_llm=FakeWriter("fake-update", respond=respond),
        moves_path=ws.moves_path, fixes_path=ws.fixes_path, use_batch=False)
    assert accepted["accepted"] == ["clinics:1.1"]
    body = ws.pages()["pages"]["clinics"]["body_md"]
    assert SHORTER in body and TOR not in body
    assert read_fixes(ws.fixes_path)["pages"]["clinics"]["fixes"][0]["status"] == "accepted"


def test_a_page_changed_while_the_run_went_on_keeps_its_change_and_stays_due(
        ws: SectionWorkspace) -> None:
    place_claim(ws, 11, "agencies")
    edit = ("פתיח על סוכנויות.", "פתיח ערוך על סוכנויות.")

    def respond(system: Any, user: Any, task: str) -> dict[str, Any]:
        ws.edit_page("agencies", *edit)
        return {"fixes": []}

    run(**ws.step_record(8), sources=ws.sources, plan_path=ws.plan_path,
        assignments_path=resolve(ws.assignments_artifact), artifact=ws.artifact,
        llm=FakeWriter(), update_llm=FakeWriter("fake-update", respond=respond),
        moves_path=ws.moves_path, fixes_path=ws.fixes_path, use_batch=False)
    assert edit[1] in ws.pages(edited=True)["pages"]["agencies"]["body_md"]
    assert "agencies" not in read_fixes(ws.fixes_path)["pages"]  # its ask is dropped
    assert modes(ws)["agencies"] == "update"


# -------------------------------------------------------------- S-c, S-d: undo and writes


def test_undoing_a_move_drops_the_waiting_fixes_of_the_asks_that_covered_it(
        ws: SectionWorkspace) -> None:
    """Review S2: an undo after the ask (here the ask is recorded without a step-8 write,
    which would make the undo refuse)."""
    ws.move(MOVE)
    payload = read_fixes(ws.fixes_path)
    ask = {"at": "x", "model": "m", "reasons": ["moves"], "moves": [1], "page_state": {},
           "delta": {"new": [], "changed": [], "removed": [], "brief_changed": False}}
    record_ask(payload, "clinics", ask, [edit_fix(TOR, SHORTER)], [""])
    write_fixes(ws.fixes_path, payload)
    ws.store().undo(1)
    assert read_fixes(ws.fixes_path)["pages"]["clinics"]["fixes"] == []


def test_a_page_written_in_full_is_not_asked_about_older_moves(ws: SectionWorkspace) -> None:
    """Review S7."""
    ws.move(MOVE)
    claims = ws.claims()
    for index in (2, 6, 9, 10):  # every claim of clinics changes: a full write
        claims[index]["supporter_count"] += 1
    ws.write_claims(claims)
    write = FakeWriter(respond=lambda s, u, t: {
        "points": [{"kind": "fact", "statement": "נקודה",
                    "claims": [IDS[2], IDS[6], IDS[9], IDS[10]]}],
        "left_out": [], "questions": [], "related": [],
        "body": f"פתיח.[^{IDS[2]}][^{IDS[6]}][^{IDS[9]}][^{IDS[10]}]\n"})
    run(**ws.step_record(8), sources=ws.sources, plan_path=ws.plan_path,
        assignments_path=resolve(ws.assignments_artifact), artifact=ws.artifact,
        llm=write, update_llm=FakeWriter("fake-update"), moves_path=ws.moves_path,
        fixes_path=ws.fixes_path, use_batch=False)
    assert write.tasks() == ["write:clinics"]
    assert modes(ws)["clinics"] == ""
    assert read_fixes(ws.fixes_path)["pages"]["clinics"]["covered"] == [1]


# ------------------------------------------------------------------------ minor findings


def test_a_move_without_an_id_is_logged_and_touches_nothing(caplog: pytest.LogCaptureFixture
                                                            ) -> None:
    good = {"id": 2, "request": {"source": "a", "target": "b", "unit": {"heading": "x"}},
            "claims": ["g-1"]}
    with caplog.at_level(logging.WARNING):
        found = due([{"request": good["request"], "claims": ["g-1"]}, {"id": 3}, good], {})
    assert set(found) == {"a", "b"} and "no id or no request" in caplog.text


def test_fixes_on_a_page_that_left_the_plan_can_be_rejected(ws: SectionWorkspace) -> None:
    ws.move(MOVE)
    step_9_moves(ws, {"clinics": [edit_fix(TOR, SHORTER)]})
    payload = ws.effective_assignments()
    for record in payload["assignments"].values():
        record["pages"] = [page for page in record["pages"] if page != "clinics"]
    write_json_file(payload, ws.assignments_artifact.edited)
    assert FixStore(ws.mover()).reject("clinics") == {"rejected": ["clinics:1.1"],
                                                        "finished": True}


def test_an_accept_cannot_be_undone_once_the_page_was_asked_again(ws: SectionWorkspace) -> None:
    ws.move(MOVE)
    step_9_moves(ws, {"clinics": [edit_fix(TOR, SHORTER),
                                  edit_fix(f"משפט על בדיקות.[^{IDS[6]}]",
                                           f"משפט על הבדיקות.[^{IDS[6]}]")]})
    accept = FixStore(ws.mover()).accept("clinics", ["clinics:1.1"])["accept"]
    payload = read_fixes(ws.fixes_path)
    ask = {**payload["pages"]["clinics"]["asks"][0], "at": "later"}
    del ask["ask"]
    record_ask(payload, "clinics", ask, [], [])
    write_fixes(ws.fixes_path, payload)
    with pytest.raises(FixRefused, match="asked again"):
        FixStore(ws.mover()).undo(accept)


def test_a_fix_asked_again_from_the_cache_is_counted_once(ws: SectionWorkspace) -> None:
    payload = read_fixes(ws.fixes_path)
    ask = {"at": "x", "model": "m", "reasons": ["moves"], "moves": [], "page_state": {},
           "delta": {"new": [], "changed": [], "removed": [], "brief_changed": False}}
    fix = edit_fix(TOR, SHORTER)
    record_ask(payload, "clinics", ask, [fix], [""])
    record_ask(payload, "clinics", ask, [fix], [""])
    record_ask(payload, "clinics", ask, [fix, edit_fix(SHORTER, TOR)], ["", ""])
    assert summary(payload)["proposed"] == 2


def test_a_move_only_page_whose_fixes_wait_is_reported_waiting(ws: SectionWorkspace) -> None:
    ws.move(MOVE)
    step_9_moves(ws, {"clinics": [edit_fix(TOR, SHORTER)]})
    estimate = step_8(ws, estimate=True)[0]
    assert estimate["modes"] == {"keep": 3, "waiting": 1} and estimate["waiting"] == 1


def test_the_run_says_whether_fixes_wait_for_the_owner(ws: SectionWorkspace) -> None:
    ws.move(MOVE)
    assert step_9_moves(ws)[0]["review_waiting"] == 0  # asked, no fix proposed
    ws.move(request("clinics", "תשלומים", "costs", Place("last")))
    assert step_9_moves(ws, {"costs": [edit_fix(COSTS_LEAD, "פתיח.")]})[0]["review_waiting"] == 1
    # still waiting from the run before: step 8 counts every page whose fixes wait, step 9
    # only the pages it asked in that run
    assert step_8(ws)[0]["review_waiting"] == 1
    assert step_9_moves(ws)[0]["review_waiting"] == 0


def test_a_deletion_closes_up_only_where_it_was() -> None:
    body = "אחת.  שתיים שלוש.\n\n\n\nטקסט רחוק.\n\nא ב ג.\n"
    assert edited_body(body, [{"old": "ב ", "new": ""}]) == "אחת.  שתיים שלוש.\n\n\n\nטקסט רחוק.\n\nא ג.\n"
    assert edited_body("א ב ג.\n", [{"old": "ב", "new": ""}]) == "א ג.\n"
    assert edited_body("פתיח.\n\n## א\n\nטקסט.\n\n## ב\n\nעוד.\n",
                       [{"old": "## א\n\nטקסט.", "new": ""}]) == "פתיח.\n\n## ב\n\nעוד.\n"
    assert edited_body("ראשון. שני.\nשלישי.\n", [{"old": "ראשון.", "new": ""}]) == "שני.\nשלישי.\n"


# ------------------------------------------------------------------- second review (round 2)


def withhold(monkeypatch: pytest.MonkeyPatch, index: int) -> None:
    real = inputs.withheld_ids
    monkeypatch.setattr(inputs, "withheld_ids",
                        lambda claims, sources: frozenset(real(claims, sources)) | {IDS[index]})


def test_a_claim_whose_only_mark_went_with_a_withheld_sentence_is_asked_as_new(
        ws: SectionWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    """Review S8: claim 6's only mark sits on the sentence of claim 10, which becomes
    withheld. Code deletes the sentence; claim 6 is then a new claim of the page: asked about,
    due until a fix tells it, current once the fix is accepted."""
    ws.edit_page("clinics", f"משפט על בדיקות.[^{IDS[6]}]", "משפט על בדיקות.")
    ws.edit_page("clinics", TOR, f"משפט על תורים.[^{IDS[10]}][^{IDS[6]}]")
    withhold(monkeypatch, 10)
    _, update = step_8(ws)
    user = _flatten(update.calls[0]["user"])
    assert f"new: {IDS[6]}\n" in user and IDS[6] in user[user.rindex("<claims"):]
    page = ws.pages(edited=True)["pages"]["clinics"]
    assert IDS[6] not in page["body_md"]
    assert not any(IDS[6] in point["claims"] for point in page["points"])
    ask = read_fixes(ws.fixes_path)["pages"]["clinics"]["asks"][0]
    assert ask["orphaned"] == [IDS[6]] and ask["deleted"] == 1
    assert modes(ws)["clinics"] == "update"  # no fix told it: it stays due
    told = edit_fix("משפט על בדיקות.", f"משפט על בדיקות.[^{IDS[6]}]", "new_claim",
                    points=[{"kind": "fact", "statement": "בדיקות", "claims": [IDS[6]]}])
    step_8(ws, {"clinics": [told]})
    assert FixStore(ws.mover()).accept("clinics")["finished"]
    assert modes(ws)["clinics"] == ""


def test_a_run_that_dies_between_its_two_writes_asks_nothing_new_next_time(
        ws: SectionWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    """The asks are written before the pages: a run that dies after the first write leaves a
    state from which the next run sends the same request or none, never a different one."""
    import page_engine.runs.run_guard as guard

    ws.move(MOVE)
    place_claim(ws, 11, "agencies")
    real = guard.with_current

    def dies(*args: Any) -> Any:
        raise OSError("the disk went away")

    monkeypatch.setattr(guard, "with_current", dies)
    first: list[str] = []
    with pytest.raises(OSError):
        step_9_moves(ws, {"clinics": [edit_fix(TOR, SHORTER)]}, asked=first)
    assert read_fixes(ws.fixes_path)["pages"]["clinics"]["fixes"]  # the asks are recorded
    monkeypatch.setattr(guard, "with_current", real)
    _, update = step_9_moves(ws, {"clinics": [edit_fix(TOR, SHORTER)]})
    assert first and {_flatten(call["user"]) for call in update.calls} <= set(first)


def test_review_waiting_counts_only_pages_in_the_plan_with_claims(ws: SectionWorkspace) -> None:
    ws.move(MOVE)
    assert step_9_moves(ws, {"clinics": [edit_fix(TOR, SHORTER)]})[0]["review_waiting"] == 1
    payload = ws.effective_assignments()
    for record in payload["assignments"].values():
        record["pages"] = [page for page in record["pages"] if page != "clinics"]
    write_json_file(payload, ws.assignments_artifact.edited)
    assert step_8(ws)[0]["review_waiting"] == 0
    assert read_fixes(ws.fixes_path)["pages"]["clinics"]["fixes"][0]["status"] == PROPOSED


def test_the_last_fix_of_a_page_due_for_a_full_write_can_be_rejected(ws: SectionWorkspace
                                                                     ) -> None:
    ws.move(MOVE)
    step_9_moves(ws, {"clinics": [edit_fix(TOR, SHORTER)]})
    claims = ws.claims()
    for index in (2, 6, 9, 10):  # every claim of clinics changes: a full write is due
        claims[index]["supporter_count"] += 1
    ws.write_claims(claims)
    assert modes(ws)["clinics"] == "write"
    assert FixStore(ws.mover()).reject("clinics") == {"rejected": ["clinics:1.1"],
                                                        "finished": True}


def test_after_such_a_crash_code_stores_its_own_change_on_the_waiting_page(
        ws: SectionWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    import page_engine.runs.run_guard as guard

    withhold(monkeypatch, 10)
    other = f"משפט על בדיקות.[^{IDS[6]}]"
    real = guard.with_current
    monkeypatch.setattr(guard, "with_current", lambda *args: (_ for _ in ()).throw(OSError()))
    with pytest.raises(OSError):
        step_8(ws, {"clinics": [edit_fix(other, f"משפט על הבדיקות.[^{IDS[6]}]")]})
    assert IDS[10] in ws.pages()["pages"]["clinics"]["body_md"]  # the pages were not written
    monkeypatch.setattr(guard, "with_current", real)
    _, update = step_8(ws)
    assert update.calls == []  # clinics waits for the owner
    assert IDS[10] not in ws.pages()["pages"]["clinics"]["body_md"]  # code's change is stored
