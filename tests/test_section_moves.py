"""Section moves between written pages (``step_9_review.section_move`` and
``section_store``) on synthetic pages: what moves, the preview, the store, and that step 8
keeps both pages and step 7 has nothing to ask afterwards."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from page_engine.model.checks import SENTENCES, sentences
from page_engine.model.sections import Place
from step_9_review import section_move
from step_9_review.section_move import MoveRefused
from tests.pages_fixtures import IDS
from tests.section_fixtures import SectionWorkspace, body_of, request
from utils.json_io import read_json_file
from utils.reconcile import fingerprint

CHOICE = "בחירת סוכנות"


@pytest.fixture()
def ws(tmp_path: Path) -> SectionWorkspace:
    return SectionWorkspace(tmp_path)


def test_the_preview_shows_the_move_and_stores_nothing(ws: SectionWorkspace) -> None:
    before = ws.files()
    plan = ws.mover().plan(request("agencies", CHOICE, "clinics", Place("last")))
    assert ws.files() == before
    assert plan.claims == [IDS[4], IDS[8]]
    assert [p["claims"] for p in plan.points] == [[IDS[4]], [IDS[8]]]
    # the link to the target became its text; the link to another page stayed
    assert plan.unit.startswith(f"## {CHOICE}\n\nמשפט על הבחירה.[^{IDS[4]}] ראו גם מרפאות ו[[costs|")
    assert plan.unlinked == 1
    assert [(s.before, s.after, s.unreferenced) for s in plan.sentences] == [
        (f"עוד על הבחירה.[^{IDS[4]}]", "עוד על הבחירה.", True),
        (f"סיכום של הבחירה והפתיח.[^{IDS[4]}][^{IDS[0]}]", f"סיכום של הבחירה והפתיח.[^{IDS[0]}]",
         False)]
    source, target = plan.pages["agencies"], plan.pages["clinics"]
    assert source.before == body_of("agencies") and target.before == body_of("clinics")
    assert source.after == (f"פתיח על סוכנויות.[^{IDS[0]}] עוד על הבחירה.\n\n## סיכום\n\n"
                            f"סיכום של הבחירה והפתיח.[^{IDS[0]}]\n")
    assert target.after == body_of("clinics") + "\n" + plan.unit
    assert plan.new_problems == {} and source.problems_after == [] and target.problems_after == []
    # claim 4 is mentioned on costs: its record there changes, costs is refreshed
    assert plan.others == ["costs"] and plan.pages["costs"].before == plan.pages["costs"].after
    summary = plan.summary()
    json.dumps(summary, ensure_ascii=False)
    assert summary["digest"] == plan.digest and "reverse" not in summary


def test_a_stored_move_keeps_both_pages_and_leaves_nothing_to_ask(ws: SectionWorkspace) -> None:
    result = ws.move(request("agencies", CHOICE, "clinics", Place("last")))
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
    # a sentence the move left without a reference is not a problem of step 8's checks
    assert ws.pages()["pages"]["agencies"]["body_md"].startswith(
        f"פתיח על סוכנויות.[^{IDS[0]}] עוד על הבחירה.\n")
    assert ws.pages()["metadata"]["pages"]["agencies"]["report"]["final_problems"] == []
    assert set(result["backups"]) == {"assignments", "pages"}
    assert result["backups"]["assignments"] is None  # there was no edited file before
    ws.assert_current_for_step_8()
    assert not ws.step_7_asks() & {IDS[4], IDS[8]}
    log = read_json_file(ws.moves_path)["moves"]
    assert [entry["claims"] for entry in log] == [[IDS[4], IDS[8]]]
    assert log[0]["sentences"] == {"page_id": "agencies", "changed": 2, "unreferenced": 1}
    assert log[0]["written"]["pages_edited"]["sha1"] is None


@pytest.mark.parametrize(("place", "level", "parent"), [
    (Place("first"), "##", None),
    (Place("after", "מחירים"), "##", None),
    (Place("start_of", "מחירים"), "###", "מחירים"),
    (Place("end_of", "תשלומים"), "###", "תשלומים"),
])
def test_a_sub_section_moves_to_each_place(ws: SectionWorkspace, place: Place, level: str,
                                           parent: str | None) -> None:
    move = request("agencies", "שאלות לסוכנות", "costs", place, parent=CHOICE)
    ws.move(move)
    body = ws.pages()["pages"]["costs"]["body_md"]
    assert f"{level} שאלות לסוכנות\n\nמשפט על שאלות.[^{IDS[8]}]" in body
    assert parent is None or body.index(f"## {parent}") < body.index("### שאלות לסוכנות")
    assert "שאלות לסוכנות" not in ws.pages()["pages"]["agencies"]["body_md"]
    ws.assert_current_for_step_8()


def test_after_a_sub_section_it_stays_one(ws: SectionWorkspace) -> None:
    ws.move(request("agencies", "שאלות לסוכנות", "clinics", Place("end_of", "בדיקות"), parent=CHOICE))
    ws.move(request("hospital", "לידה", "clinics", Place("after", "שאלות לסוכנות", "בדיקות")))
    body = ws.pages()["pages"]["clinics"]["body_md"]
    assert body.index("### שאלות לסוכנות") < body.index("### לידה") < body.index("## תורים")


def test_undo_puts_every_file_back_byte_for_byte(ws: SectionWorkspace) -> None:
    # claim 4 is main on agencies and only mentioned on costs: the move makes it main on
    # agencies alone; the undo must give costs its mention back, nothing more
    before = ws.files(log=False)
    stored = ws.move(request("costs", "מחירים", "agencies", Place("last")))
    assert stored["claims"] == [IDS[5], IDS[4]]
    assert ws.effective_assignments()["assignments"][IDS[4]]["pages"] == ["agencies"]
    entry = ws.store().undo(stored["id"])
    assert entry["undone"]
    assert ws.files(log=False) == before
    assert read_json_file(ws.moves_path)["moves"][0]["undone"]
    ws.assert_kept_by_step_8()
    with pytest.raises(MoveRefused, match="there is none"):
        ws.store().undo(stored["id"])


def test_undo_with_an_owner_edited_copy_and_a_sub_section_with_its_own_headings(
        ws: SectionWorkspace) -> None:
    ws.edit_page("agencies", "משפט על שאלות.", "משפט על שאלות.\n\n#### פרט\n\nעוד פרט.")
    before = ws.files(log=False)
    stored = ws.move(request("agencies", "שאלות לסוכנות", "costs", Place("last"), parent=CHOICE))
    assert "## שאלות לסוכנות" in ws.pages(edited=True)["pages"]["costs"]["body_md"]
    ws.store().undo(stored["id"])
    assert ws.files(log=False) == before


def test_only_the_last_move_is_undone_and_only_while_its_files_are_unchanged(
        ws: SectionWorkspace) -> None:
    first = ws.move(request("hospital", "לידה", "clinics", Place("last")))
    second = ws.move(request("costs", "תשלומים", "clinics", Place("last")))
    with pytest.raises(MoveRefused, match="Only the last move"):
        ws.store().undo(first["id"])
    ws.store().undo(second["id"])
    third = ws.move(request("costs", "תשלומים", "agencies", Place("last")))
    ws.edit_page("hospital", "פתיח על בית חולים.", "פתיח מתוקן על בית חולים.")
    with pytest.raises(MoveRefused, match="wiki_pages_edited.json .pages_edited. was made"):
        ws.store().undo(third["id"])
    ws.artifact.edited.unlink()
    payload = ws.effective_assignments()
    payload["assignments"][IDS[1]]["labels"] = []
    ws.assignments_artifact.edited.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(MoveRefused, match="assignments_edited.json .assignments. changed"):
        ws.store().undo(third["id"])


def test_undo_of_a_cut(ws: SectionWorkspace) -> None:
    before = ws.files(log=False)
    stored = ws.move(request("costs", "תשלומים", "clinics", None))
    assert stored["cut"]
    ws.store().undo(stored["id"])
    assert ws.files(log=False) == before
    ws.assert_kept_by_step_8()


def test_the_stored_move_is_the_previewed_one(ws: SectionWorkspace) -> None:
    move = request("agencies", CHOICE, "clinics", Place("last"))
    digest = ws.mover().plan(move).digest
    assert ws.mover().plan(move).digest == digest  # the same files, the same plan
    ws.edit_page("agencies", "סיכום של הבחירה", "סיכום מתוקן של הבחירה")
    before = ws.files()
    with pytest.raises(MoveRefused, match="changed since the preview; preview again"):
        ws.store().store(move, digest)
    assert ws.files() == before


def test_a_point_with_moved_and_staying_claims_is_split(ws: SectionWorkspace) -> None:
    payload = ws.pages()
    payload["pages"]["agencies"]["points"] = [
        {"kind": "common_view", "statement": "נקודה משותפת", "claims": [IDS[0], IDS[4]]},
        {"kind": "fact", "statement": "נקודה", "claims": [IDS[8]]}]
    ws.artifact.original.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    plan = ws.mover().plan(request("agencies", CHOICE, "hospital", Place("last")))
    assert plan.split_points == [{"kind": "common_view", "statement": "נקודה משותפת",
                                  "kept": [IDS[0]], "moved": [IDS[4]]}]
    ws.store().store(plan.request, plan.digest)
    pages = ws.pages()["pages"]
    assert pages["agencies"]["points"] == [
        {"kind": "common_view", "statement": "נקודה משותפת", "claims": [IDS[0]]}]
    assert pages["hospital"]["points"][-2:] == [
        {"kind": "common_view", "statement": "נקודה משותפת", "claims": [IDS[4]]},
        {"kind": "fact", "statement": "נקודה", "claims": [IDS[8]]}]
    ws.assert_current_for_step_8()


def test_the_owners_edits_are_the_text_that_moves_and_none_is_lost(ws: SectionWorkspace) -> None:
    ws.edit_page("agencies", "משפט על שאלות.", "משפט על שאלות, כפי שתוקן.")
    ws.edit_page("agencies", "פתיח על סוכנויות.", "פתיח מתוקן על סוכנויות.")
    ws.edit_page("hospital", "משפט על לידה.", "משפט מתוקן על לידה.")
    ws.edit_page("clinics", "משפט על תורים.", "משפט מתוקן על תורים.")
    ws.move(request("agencies", CHOICE, "clinics", Place("first")))
    for edited in (False, True):
        pages = ws.pages(edited=edited)["pages"]
        assert "משפט על שאלות, כפי שתוקן." in pages["clinics"]["body_md"]
        assert "משפט מתוקן על תורים." in pages["clinics"]["body_md"]
        assert pages["agencies"]["body_md"].startswith("פתיח מתוקן על סוכנויות.")
    assert ws.pages(edited=True)["pages"]["hospital"]["body_md"] == body_of("hospital").replace(
        "משפט על לידה.", "משפט מתוקן על לידה.")
    assert ws.pages()["pages"]["hospital"]["body_md"] == body_of("hospital")
    ws.assert_current_for_step_8()


def test_proofread_sentences_stay_proofread_on_the_target(ws: SectionWorkspace) -> None:
    payload = ws.pages()
    done = sorted(fingerprint(s) for s in sentences(body_of("agencies")))
    payload["pages"]["agencies"]["language_edits"] = {"model": "fake", "applied": [],
                                                      "dropped": {}, SENTENCES: done}
    payload["pages"]["hospital"]["language_edits"] = {"model": "fake", "applied": [],
                                                      "dropped": {}, SENTENCES: ["x"]}
    ws.write_edited(payload)
    ws.move(request("agencies", "שאלות לסוכנות", "hospital", Place("last"), parent=CHOICE))
    pages = ws.pages(edited=True)["pages"]
    assert pages["agencies"]["language_edits"][SENTENCES] == done
    carried = pages["hospital"]["language_edits"][SENTENCES]
    assert fingerprint(f"משפט על שאלות.[^{IDS[8]}]") in carried and "x" in carried
    assert fingerprint("## שאלות לסוכנות") not in carried  # the heading changed level
    ws.assert_current_for_step_8()


def test_cut_assigns_the_claims_and_leaves_the_target_to_step_8(ws: SectionWorkspace) -> None:
    plan = ws.mover().plan(request("costs", "תשלומים", "clinics", None))
    assert plan.request.cut and plan.target_due
    assert set(plan.pages) == {"costs"}
    ws.store().store(plan.request, plan.digest)
    assert ws.effective_assignments()["assignments"][IDS[9]]["pages"] == ["clinics"]
    assert "תשלומים" not in ws.pages()["pages"]["costs"]["body_md"]
    assert ws.pages()["pages"]["clinics"]["body_md"] == body_of("clinics")
    estimate = ws.step_8(estimate=True)
    assert estimate["modes"] == {"keep": 2, "update": 2}
    # the target is asked by step 8 about its new claims, the source by step 9 about the move
    assert [(row["page"], row["reasons"]) for row in estimate["estimate"]] == [
        ("clinics", ["claims"])]
    assert [(row["page"], row["reasons"])
            for row in ws.step_9(estimate=True)["moves"]["estimate"]] == [("costs", ["moves"])]


def test_a_contradicting_claim_on_a_third_page_is_refreshed(ws: SectionWorkspace) -> None:
    plan = ws.mover().plan(request("clinics", "בדיקות", "agencies", Place("last")))
    assert plan.claims == [IDS[6]] and plan.others == ["hospital"]
    ws.store().store(plan.request, plan.digest)
    ws.assert_current_for_step_8()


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


def test_a_problem_whose_list_only_shrank_is_not_new_and_one_whose_list_grew_is(
        ws: SectionWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    found = section_move.problems

    def with_a_list(answer: dict, rules: object) -> list[str]:
        if rules.page_id not in ("agencies", "costs"):
            return found(answer, rules)
        items = "one, two" if "שאלות לסוכנות" in answer["body"] else "one"
        return found(answer, rules) + [f"a made-up list: {items}"]

    monkeypatch.setattr(section_move, "problems", with_a_list)
    plan = ws.mover().plan(request("agencies", "שאלות לסוכנות", "costs", Place("last"),
                                   parent=CHOICE))
    assert plan.pages["agencies"].problems_after[-1] == "a made-up list: one"  # it shrank
    assert plan.new_problems == {"costs": ["a made-up list: one, two"]}  # it grew


def test_a_move_with_a_new_problem_is_stored_only_when_accepted(
        ws: SectionWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    found = section_move.problems

    def with_one_more(answer: dict, rules: object) -> list[str]:
        extra = ["a made-up problem"] if "שאלות לסוכנות" in answer["body"] and \
            rules.page_id == "costs" else []
        return found(answer, rules) + extra

    monkeypatch.setattr(section_move, "problems", with_one_more)
    move = request("agencies", "שאלות לסוכנות", "costs", Place("last"), parent=CHOICE)
    before = ws.files()
    digest = ws.mover().plan(move).digest
    with pytest.raises(MoveRefused, match="new problems.*a made-up problem"):
        ws.store().store(move, digest)
    assert ws.files() == before
    result = ws.store().store(move, digest, accept_problems=True)
    assert result["new_problems"] == {"costs": ["a made-up problem"]}
    assert read_json_file(ws.moves_path)["moves"][0]["accepted_problems"] == {
        "costs": ["a made-up problem"]}
