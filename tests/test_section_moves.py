"""Section moves between written pages (``step_8_write_pages.section_move`` and
``section_store``) on synthetic pages: what moves, the preview, the store, and that step 8
keeps both pages and step 7 has nothing to ask afterwards."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from step_8_write_pages import section_move
from step_8_write_pages.checks import SENTENCES, sentences
from step_8_write_pages.section_move import MoveRefused
from step_8_write_pages.sections import Place
from tests.pages_fixtures import IDS
from tests.section_fixtures import SectionWorkspace, body_of, request
from utils.json_io import read_json_file
from utils.reconcile import fingerprint

CHOICE = "בחירת סוכנות"


@pytest.fixture()
def ws(tmp_path: Path) -> SectionWorkspace:
    return SectionWorkspace(tmp_path)


def _files(ws: SectionWorkspace) -> dict[str, bytes | None]:
    paths = (ws.artifact.original, ws.artifact.edited, ws.assignments_path,
             ws.assignments_artifact.edited, ws.moves_path)
    return {path.name: path.read_bytes() if path.is_file() else None for path in paths}


def _kept_by_step_8(ws: SectionWorkspace) -> None:
    """Step 8's estimate keeps every page, and its run makes no call and writes nothing."""
    assert ws.step_8(estimate=True)["modes"] == {"keep": 4}
    result = ws.step_8()
    assert result["calls"] == [] and result["written"] is False


def test_the_preview_shows_the_move_and_stores_nothing(ws: SectionWorkspace) -> None:
    before = _files(ws)
    plan = ws.mover().plan(request("agencies", CHOICE, "clinics", Place("last")))
    assert _files(ws) == before
    assert plan.claims == [IDS[4], IDS[8]]
    assert [p["claims"] for p in plan.points] == [[IDS[4]], [IDS[8]]]
    # the link to the target became its text; the link to another page stayed
    assert plan.unit.startswith(f"## {CHOICE}\n\nמשפט על הבחירה.[^{IDS[4]}] ראו גם מרפאות ו[[costs|")
    assert plan.unlinked == 1
    assert [(s.before, s.after) for s in plan.sentences] == [
        (f"עוד על הבחירה.[^{IDS[4]}]", None),
        (f"סיכום של הבחירה והפתיח.[^{IDS[4]}][^{IDS[0]}]", f"סיכום של הבחירה והפתיח.[^{IDS[0]}]")]
    source, target = plan.pages["agencies"], plan.pages["clinics"]
    assert source.before == body_of("agencies") and target.before == body_of("clinics")
    assert source.after == f"פתיח על סוכנויות.[^{IDS[0]}]\n\n## סיכום\n\nסיכום של הבחירה והפתיח.[^{IDS[0]}]\n"
    assert target.after == body_of("clinics") + "\n" + plan.unit
    assert plan.new_problems == {} and source.problems_after == [] and target.problems_after == []
    # claim 4 is mentioned on costs: its record there changes, costs is refreshed
    assert plan.others == ["costs"] and plan.pages["costs"].before == plan.pages["costs"].after
    summary = plan.summary()
    json.dumps(summary, ensure_ascii=False)
    assert summary["reverse"] == {"source": "clinics", "unit": {"heading": CHOICE, "parent": None},
                                  "target": "agencies",
                                  "place": {"at": "first", "heading": None, "parent": None}}


def test_a_stored_move_keeps_both_pages_and_leaves_nothing_to_ask(ws: SectionWorkspace) -> None:
    result = ws.store().store(request("agencies", CHOICE, "clinics", Place("last")))
    records = ws.effective_assignments()["assignments"]
    assert records[IDS[4]]["pages"] == ["clinics", "costs"] and records[IDS[4]]["manual"]
    assert records[IDS[8]]["pages"] == ["clinics"] and records[IDS[8]]["manual"]
    assert read_json_file(ws.assignments_path)["assignments"][IDS[8]]["pages"] == ["agencies"]
    pages = ws.pages()["pages"]
    assert pages["clinics"]["body_md"].endswith(result["unit"])
    assert [s["id"] for s in pages["clinics"]["front_matter"]["sources"]][-2:] == [IDS[4], IDS[8]]
    assert {sid for p in pages["clinics"]["points"] for sid in p["claims"]} == {
        IDS[2], IDS[6], IDS[10], IDS[4], IDS[8]}
    state = ws.pages()["metadata"]["pages"]["clinics"]
    assert state["mode"] == "section_move" and state["report"]["calls"] == 0
    assert set(result["backups"]) == {"assignments", "pages"}
    assert result["backups"]["assignments"] is None  # there was no edited file before
    _kept_by_step_8(ws)
    assert not ws.step_7_asks() & {IDS[4], IDS[8]}
    log = read_json_file(ws.moves_path)["moves"]
    assert [entry["claims"] for entry in log] == [[IDS[4], IDS[8]]]


@pytest.mark.parametrize(("place", "level", "parent"), [
    (Place("first"), "##", None),
    (Place("after", "מחירים"), "##", None),
    (Place("start_of", "מחירים"), "###", "מחירים"),
    (Place("end_of", "תשלומים"), "###", "תשלומים"),
])
def test_a_sub_section_moves_to_each_place(ws: SectionWorkspace, place: Place, level: str,
                                           parent: str | None) -> None:
    move = request("agencies", "שאלות לסוכנות", "costs", place, parent=CHOICE)
    result = ws.store().store(move)
    body = ws.pages()["pages"]["costs"]["body_md"]
    assert f"{level} שאלות לסוכנות\n\nמשפט על שאלות.[^{IDS[8]}]" in body
    assert result["reverse"]["unit"] == {"heading": "שאלות לסוכנות", "parent": parent}
    assert result["reverse"]["place"] == {"at": "start_of", "heading": CHOICE, "parent": None}
    assert "שאלות לסוכנות" not in ws.pages()["pages"]["agencies"]["body_md"]
    _kept_by_step_8(ws)


def test_after_a_sub_section_it_stays_one(ws: SectionWorkspace) -> None:
    ws.store().store(request("agencies", "שאלות לסוכנות", "clinics", Place("end_of", "בדיקות"),
                             parent=CHOICE))
    ws.store().store(request("hospital", "לידה", "clinics", Place("after", "שאלות לסוכנות", "בדיקות")))
    body = ws.pages()["pages"]["clinics"]["body_md"]
    assert body.index("### שאלות לסוכנות") < body.index("### לידה") < body.index("## תורים")


def test_the_reverse_move_puts_the_section_back(ws: SectionWorkspace) -> None:
    first = ws.store().store(request("agencies", "שאלות לסוכנות", "costs", Place("last"),
                                     parent=CHOICE))
    reverse = first["reverse"]
    assert reverse["place"] == {"at": "start_of", "heading": CHOICE, "parent": None}
    back = section_move.MoveRequest(reverse["source"],
                                    section_move.UnitRef(**reverse["unit"]),
                                    reverse["target"], Place(**reverse["place"]))
    ws.store().store(back)
    pages = ws.pages()["pages"]
    assert pages["agencies"]["body_md"] == body_of("agencies")
    assert pages["costs"]["body_md"] == body_of("costs")
    assert ws.effective_assignments()["assignments"][IDS[8]]["pages"] == ["agencies"]
    assert ws.pages()["metadata"]["inputs"]["agencies"] == ws.pages()["pages"]["agencies"][
        "input_fingerprint"]
    _kept_by_step_8(ws)


def test_a_point_with_moved_and_staying_claims_is_split(ws: SectionWorkspace) -> None:
    payload = ws.pages()
    payload["pages"]["agencies"]["points"] = [
        {"kind": "common_view", "statement": "נקודה משותפת", "claims": [IDS[0], IDS[4]]},
        {"kind": "fact", "statement": "נקודה", "claims": [IDS[8]]}]
    ws.artifact.original.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    plan = ws.mover().plan(request("agencies", CHOICE, "hospital", Place("last")))
    assert plan.split_points == [{"kind": "common_view", "statement": "נקודה משותפת",
                                  "kept": [IDS[0]], "moved": [IDS[4]]}]
    ws.store().store(plan.request)
    pages = ws.pages()["pages"]
    assert pages["agencies"]["points"] == [
        {"kind": "common_view", "statement": "נקודה משותפת", "claims": [IDS[0]]}]
    assert pages["hospital"]["points"][-2:] == [
        {"kind": "common_view", "statement": "נקודה משותפת", "claims": [IDS[4]]},
        {"kind": "fact", "statement": "נקודה", "claims": [IDS[8]]}]
    _kept_by_step_8(ws)


def test_the_owners_edits_are_the_text_that_moves_and_none_is_lost(ws: SectionWorkspace) -> None:
    ws.edit_page("agencies", "משפט על שאלות.", "משפט על שאלות, כפי שתוקן.")
    ws.edit_page("agencies", "פתיח על סוכנויות.", "פתיח מתוקן על סוכנויות.")
    ws.edit_page("hospital", "משפט על לידה.", "משפט מתוקן על לידה.")
    ws.edit_page("clinics", "משפט על תורים.", "משפט מתוקן על תורים.")
    ws.store().store(request("agencies", CHOICE, "clinics", Place("first")))
    for edited in (False, True):
        pages = ws.pages(edited=edited)["pages"]
        assert "משפט על שאלות, כפי שתוקן." in pages["clinics"]["body_md"]
        assert "משפט מתוקן על תורים." in pages["clinics"]["body_md"]
        assert pages["agencies"]["body_md"].startswith("פתיח מתוקן על סוכנויות.")
    assert ws.pages(edited=True)["pages"]["hospital"]["body_md"] == body_of("hospital").replace(
        "משפט על לידה.", "משפט מתוקן על לידה.")
    assert ws.pages()["pages"]["hospital"]["body_md"] == body_of("hospital")
    _kept_by_step_8(ws)


def test_proofread_sentences_stay_proofread_on_the_target(ws: SectionWorkspace) -> None:
    payload = ws.pages()
    done = sorted(fingerprint(s) for s in sentences(body_of("agencies")))
    payload["pages"]["agencies"]["language_edits"] = {"model": "fake", "applied": [],
                                                      "dropped": {}, SENTENCES: done}
    payload["pages"]["hospital"]["language_edits"] = {"model": "fake", "applied": [],
                                                      "dropped": {}, SENTENCES: ["x"]}
    ws.write_edited(payload)
    ws.store().store(request("agencies", "שאלות לסוכנות", "hospital", Place("last"), parent=CHOICE))
    pages = ws.pages(edited=True)["pages"]
    assert pages["agencies"]["language_edits"][SENTENCES] == done
    carried = pages["hospital"]["language_edits"][SENTENCES]
    assert fingerprint(f"משפט על שאלות.[^{IDS[8]}]") in carried and "x" in carried
    assert fingerprint("## שאלות לסוכנות") not in carried  # the heading changed level
    _kept_by_step_8(ws)


def test_cut_assigns_the_claims_and_leaves_the_target_to_step_8(ws: SectionWorkspace) -> None:
    plan = ws.mover().plan(request("costs", "תשלומים", "clinics", None))
    assert plan.request.cut and plan.target_due and plan.reverse is None
    assert set(plan.pages) == {"costs"}
    ws.store().store(plan.request)
    assert ws.effective_assignments()["assignments"][IDS[9]]["pages"] == ["clinics"]
    assert "תשלומים" not in ws.pages()["pages"]["costs"]["body_md"]
    assert ws.pages()["pages"]["clinics"]["body_md"] == body_of("clinics")
    estimate = ws.step_8(estimate=True)
    assert estimate["modes"] == {"keep": 3, "update": 1}
    assert [row["page"] for row in estimate["estimate"]] == ["clinics"]


def test_a_contradicting_claim_on_a_third_page_is_refreshed(ws: SectionWorkspace) -> None:
    plan = ws.mover().plan(request("clinics", "בדיקות", "agencies", Place("last")))
    assert plan.claims == [IDS[6]] and plan.others == ["hospital"]
    ws.store().store(plan.request)
    _kept_by_step_8(ws)


def test_moves_that_cannot_be_made_are_refused(ws: SectionWorkspace) -> None:
    mover = ws.mover()
    with pytest.raises(MoveRefused, match="no section"):
        mover.plan(request("agencies", "אין כזה", "clinics", Place("last")))
    with pytest.raises(MoveRefused, match="already on that page"):
        mover.plan(request("agencies", CHOICE, "agencies", Place("last")))
    ws.edit_page("agencies", "## סיכום", "## בדיקות")
    with pytest.raises(MoveRefused, match="already has a section «בדיקות»"):
        mover.plan(request("clinics", "בדיקות", "agencies", Place("last")))
    claims = ws.claims()
    claims[0]["supporter_count"] += 1  # agencies is due for step 8 now
    ws.write_claims(claims)
    with pytest.raises(MoveRefused, match="due for step 8"):
        mover.plan(request("agencies", CHOICE, "clinics", Place("last")))


def test_a_move_with_a_new_problem_is_stored_only_when_accepted(
        ws: SectionWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    found = section_move.problems

    def with_one_more(answer: dict, rules: object) -> list[str]:
        extra = ["a made-up problem"] if "שאלות לסוכנות" in answer["body"] and \
            rules.page_id == "costs" else []
        return found(answer, rules) + extra

    monkeypatch.setattr(section_move, "problems", with_one_more)
    move = request("agencies", "שאלות לסוכנות", "costs", Place("last"), parent=CHOICE)
    before = _files(ws)
    with pytest.raises(MoveRefused, match="new problems.*a made-up problem"):
        ws.store().store(move)
    assert _files(ws) == before
    result = ws.store().store(move, accept_problems=True)
    assert result["new_problems"] == {"costs": ["a made-up problem"]}
    assert read_json_file(ws.moves_path)["moves"][0]["accepted_problems"] == {
        "costs": ["a made-up problem"]}
