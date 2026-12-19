"""The owner's own edit of a page (task 127b): the check (``page_engine.fixes.owner_edit``) and
the save through the one store of the pages (``page_engine.runs.editor_store``): refusals,
warnings that do not stop a save, a deleted last mark, a disputed claim, the stored record and
the backups, the About page's numbers, the typed sentences recorded as proofread, a waiting
proposal that stops fitting, restore, and the store's undo. Synthetic pages
(``tests.editor_support``); no model."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from page_engine.fixes.fix import PageParts, fix_rules
from page_engine.fixes.fixes_file import read_fixes
from page_engine.fixes.owner_edit import GONE, UNTOLD, EditCheck, saved_parts
from page_engine.model.checks import problems
from page_engine.model.points import EDITOR_REASON, account
from page_engine.runs.fix_store import FixRefused, FixStore
from step_10_refine.run import run as refine
from step_12_site.process_numbers import NothingToShow, PipelineCounts, PipelineFiles
from tests.editor_support import CHECKS, TOR, Owner
from tests.pages_fixtures import IDS
from tests.refine_support import FakeRefiner
from utils.paths import resolve

NEW_TOR = "משפט חדש על התורים בעיר."


@pytest.fixture()
def owner(tmp_path: Path) -> Owner:
    return Owner(tmp_path)


def test_a_typed_sentence_is_saved_with_its_record_and_the_backups(owner: Owner) -> None:
    before = owner.page("clinics")
    body = owner.replaced("clinics", "פתיח על מרפאות.", "פתיח קצר על מרפאות.")
    answer = owner.save("clinics", body, note="  a shorter opening  ")
    assert answer["accepted"] == ["clinics:E1"] and answer["save"] == "clinics:E1"
    assert answer["leaving"] == [] and answer["warnings"] == [] and answer["stopped"] == []
    page = owner.page("clinics")
    assert page["body_md"] == body
    assert page["points"] == before["points"] and page["left_out"] == before["left_out"]
    assert page["front_matter"]["summary"].startswith("פתיח קצר")
    fixes = read_fixes(owner.ws.fixes_path)
    [save] = fixes["pages"]["clinics"]["editor"]["saves"]
    assert fixes["pages"]["clinics"]["asks"] == [] and fixes["pages"]["clinics"]["fixes"] == []
    assert save["kind"] == "edit" and save["note"] == "a shorter opening"
    assert save["edits"] == [{"old": "פתיח על ", "new": "פתיח קצר על ",
                              "passage": f"פתיח קצר על מרפאות.[^{IDS[2]}]"}]
    assert save["claims"] == [] and save["warnings"] == [] and save["restores"] is None
    assert save["status"] == "accepted" and save["decided_at"] and len(save["sentences"]) == 1
    [accept] = fixes["accepts"]
    assert accept["kind"] == "editor" and accept["fixes"] == ["clinics:E1"]
    assert accept["ask"] is None and Path(accept["backups"]["pages"]).is_file()
    # the page's state is the one it had: step 8 keeps every page, step 9 asks none
    owner.ws.assert_kept_by_step_8()


def test_the_refusals_store_nothing(owner: Owner) -> None:
    check = owner.check("clinics")
    body = owner.body("clinics")
    cases = {
        "": "may not be empty",
        body: "nothing to save",
        body.replace(TOR, f"משפט על תורים.[^{IDS[10]}][^{IDS[3]}]"): "did not hold",
        body + f"\n[^{IDS[10]}]: הגדרה\n": "footnote definition",
    }
    files = owner.files_now()
    for new, words in cases.items():
        found = check.edited(new)
        assert found.after is None and words in " ".join(found.refused), new
        with pytest.raises(FixRefused, match=words.split()[0]):
            owner.save("clinics", new)
    assert owner.files_now() == files


def test_a_warning_does_not_stop_a_save_the_owner_saw(owner: Owner) -> None:
    body = owner.replaced("clinics", TOR, TOR + " Abc היא מרפאה בעיר.")
    [warning] = owner.check("clinics").edited(body).warnings
    assert warning["text"].startswith("These open with a word in Latin letters")
    assert warning["where"] == [["תורים"]]
    files = owner.files_now()
    with pytest.raises(FixRefused, match="warnings"):
        owner.save("clinics", body, warnings_digest=None)
    assert owner.files_now() == files
    answer = owner.save("clinics", body)
    assert answer["warnings"] == [warning]
    assert owner.saves("clinics")[0]["warnings"] == [warning["text"]]


def test_a_heading_of_the_titles_level_is_a_warning(owner: Owner) -> None:
    body = owner.replaced("clinics", "## תורים", "# תורים")
    [warning] = owner.check("clinics").edited(body).warnings
    assert warning["text"].startswith("A line is a heading of level 1") and warning["where"] == [[
        "בדיקות"]]
    assert owner.check("clinics").edited(owner.replaced("clinics", "## תורים",
                                                        "## תורים בעיר")).warnings == []


def test_a_deleted_last_mark_leaves_the_claim_out_by_the_owners_decision(owner: Owner) -> None:
    body = owner.replaced("clinics", TOR, "משפט על תורים.")
    answer = owner.save("clinics", body)
    [leaving] = answer["leaving"]
    assert leaving == {"claim": IDS[10], "role": "main", "mark": GONE,
                       "from": {"point": {"kind": "fact", "statement": f"נקודה {IDS[10]}"},
                                "position": [2, 0]},
                       "to": {"left_out": EDITOR_REASON}}
    page = owner.page("clinics")
    assert {"claim": IDS[10], "reason": EDITOR_REASON} in page["left_out"]
    assert all(IDS[10] not in point["claims"] for point in page["points"])
    assert len(page["points"]) == 2
    mains = [IDS[2], IDS[6], IDS[10]]
    assert account(page["points"], page["left_out"], mains).problems() == []
    # no later run counts the claim as missing: step 8 keeps the page
    owner.ws.assert_kept_by_step_8()


def test_a_disputed_claim_that_loses_its_last_mark_is_a_warning(owner: Owner) -> None:
    body = owner.replaced("clinics", CHECKS, "משפט על בדיקות.")
    found = owner.check("clinics").edited(body)
    [warning] = found.warnings
    assert "must stay cited" in warning["text"] and IDS[6] in warning["text"]
    assert warning["where"] == [["בדיקות"]]
    owner.save("clinics", body)
    assert {"claim": IDS[6], "reason": EDITOR_REASON} in owner.page("clinics")["left_out"]


def test_a_moved_mark_and_a_mention_take_no_claim_out_of_the_account(owner: Owner) -> None:
    before = owner.page("costs")
    body = owner.replaced("costs", f"הזכרה של סוכנות.[^{IDS[4]}]", "הזכרה של סוכנות.")
    body = body.replace(f"משפט על מחירים.[^{IDS[5]}]", f"משפט על מחירים[^{IDS[5]}].")
    answer = owner.save("costs", body)
    assert [(move["claim"], move["role"]) for move in answer["leaving"]] == [(IDS[4], "mention")]
    page = owner.page("costs")
    assert page["points"] == before["points"] and page["left_out"] == before["left_out"]


def test_a_point_no_sentence_tells_any_more_is_dropped_and_its_claims_left_out(
        owner: Owner) -> None:
    check = owner.check("clinics")
    body = check.parts.body.replace(TOR, "משפט על תורים.")
    joined = [{"kind": "fact", "statement": "נקודה משותפת", "claims": [IDS[6], IDS[10]]},
              {"kind": "fact", "statement": "נקודת הפתיח", "claims": [IDS[2]]}]
    page = EditCheck(PageParts(body, joined, []), check.context, check.plan, check.payload)
    found = page.edited(body.replace(CHECKS, "משפט על בדיקות."))
    assert [(move["claim"], move["mark"]) for move in found.claims] == [(IDS[6], GONE),
                                                                        (IDS[10], UNTOLD)]
    assert found.after.points == [joined[1]]
    assert found.after.left_out == [{"claim": IDS[6], "reason": EDITOR_REASON},
                                    {"claim": IDS[10], "reason": EDITOR_REASON}]
    assert saved_parts(page.parts, found.record("")) == found.after
    rules = fix_rules(page.context, page.plan, page.parts.body)
    assert not any("in no point" in problem for problem in problems(found.after.answer(), rules))


def test_the_typed_sentences_are_proofread_and_step_11_does_not_send_the_page(
        owner: Owner) -> None:
    owner.step_11()
    assert owner.step_11(estimate=True)["estimate"] == []
    owner.save("clinics", owner.replaced("clinics", TOR, f"{NEW_TOR}[^{IDS[10]}]"))
    assert owner.step_11(estimate=True)["estimate"] == []
    # the same change typed into the pages file by hand is never proofread: step 11 sends it
    owner.ws.edit_page("costs", "פתיח על עלויות.", "פתיח חדש על עלויות.")
    assert [row["page"] for row in owner.step_11(estimate=True)["estimate"]] == ["costs"]


def test_step_10_does_not_send_a_page_again_for_the_owners_typing(owner: Owner) -> None:
    record = owner.ws.root / "refine.json"

    def step_10(**kwargs: Any) -> dict[str, Any]:
        return refine(files=owner.files, record_path=record, llm=FakeRefiner(), **kwargs)

    step_10()
    assert step_10(estimate=True)["estimate"] == []
    owner.save("clinics", owner.replaced("clinics", TOR, f"{NEW_TOR}[^{IDS[10]}]"))
    assert step_10(estimate=True)["estimate"] == []
    # the same change typed into the pages file by hand is new text: step 10 reads the page
    owner.ws.edit_page("hospital", "פתיח על בית חולים.", "פתיח חדש על בית החולים.")
    assert [row["page"] for row in step_10(estimate=True)["estimate"]] == ["hospital"]


def test_the_about_pages_numbers_do_not_count_an_owners_edit(owner: Owner) -> None:
    owner.step_11()
    counts = PipelineCounts(PipelineFiles(pages=resolve(owner.ws.artifact),
                                          fixes=owner.ws.fixes_path,
                                          proofread=owner.ws.root / "proofread.json"))
    before = (counts.fixes_proposed(), counts.fixes_accepted(), counts.proofread_changes())
    owner.save("clinics", owner.replaced("clinics", TOR, "משפט על תורים."))
    owner.save("costs", owner.replaced("costs", "פתיח על עלויות.", "פתיח קצר על עלויות."))
    assert (counts.fixes_proposed(), counts.fixes_accepted(),
            counts.proofread_changes()) == before == (0, 0, 0)
    with pytest.raises(NothingToShow):
        counts.refine_applied()


def test_the_waiting_proposals_the_edit_leaves_unfit_are_listed(owner: Owner) -> None:
    owner.waiting_proposals()
    other = owner.check("clinics").edited(
        owner.replaced("clinics", "פתיח על מרפאות.", "פתיח קצר על מרפאות."))
    assert other.stopped == []
    found = owner.check("clinics").edited(owner.replaced("clinics", TOR, f"{NEW_TOR}[^{IDS[10]}]"))
    assert found.stopped == [{"kind": "fixes", "id": "clinics:1.1"},
                             {"kind": "refine", "id": "clinics:R1.1"},
                             {"kind": "language", "id": "clinics:L1.1"}]
    owner.save("clinics", owner.replaced("clinics", TOR, f"{NEW_TOR}[^{IDS[10]}]"))
    # nothing crashes: each stays proposed and no longer fits
    store = FixStore(owner.files)
    answer = store.accept("clinics", ["clinics:1.1"])
    assert answer["accepted"] == [] and "not in the page" in answer["refused"]["clinics:1.1"]


def test_a_save_is_restored_with_its_marks_points_and_left_out(owner: Owner) -> None:
    before = owner.page("clinics")
    owner.save("clinics", owner.replaced("clinics", TOR, NEW_TOR))
    owner.save("clinics", owner.replaced("clinics", "פתיח על מרפאות.", "פתיח קצר על מרפאות."))
    first = owner.saves("clinics")[0]
    assert owner.check("clinics").restorable(first) == ""
    answer = owner.save("clinics", restores=first["id"], note="put it back")
    assert answer["save"] == "clinics:E3"
    page = owner.page("clinics")
    assert TOR in page["body_md"] and "פתיח קצר" in page["body_md"]
    key = sorted(point["statement"] for point in before["points"])
    assert sorted(point["statement"] for point in page["points"]) == key
    assert page["left_out"] == before["left_out"]
    restore = owner.saves("clinics")[2]
    assert restore["kind"] == "restore" and restore["restores"] == first["id"]
    assert [move["mark"] for move in restore["claims"]] == ["back"]
    # a restore is a save of its own: it can be restored, which takes the claim out again
    owner.save("clinics", restores=restore["id"])
    assert TOR not in owner.body("clinics")
    assert {"claim": IDS[10], "reason": EDITOR_REASON} in owner.page("clinics")["left_out"]


def test_a_restore_is_refused_when_the_text_changed_since(owner: Owner) -> None:
    owner.save("clinics", owner.replaced("clinics", TOR, NEW_TOR))
    owner.save("clinics", owner.replaced("clinics", NEW_TOR, "משפט אחר על תורים."))
    first = owner.saves("clinics")[0]
    assert "changed since" in owner.check("clinics").restorable(first)
    files = owner.files_now()
    with pytest.raises(FixRefused, match="changed since"):
        owner.save("clinics", restores=first["id"])
    with pytest.raises(FixRefused, match="no save"):
        owner.save("clinics", restores="clinics:E9")
    assert owner.files_now() == files


def test_the_stores_undo_takes_an_owners_save_back(owner: Owner) -> None:
    before = owner.files_now()
    answer = owner.save("clinics", owner.replaced("clinics", TOR, "משפט על תורים."))
    entry = FixStore(owner.files).undo(answer["accept"])
    assert entry["kind"] == "editor" and entry["undone"]
    after = owner.files_now()
    assert {name: after[name] for name in after if name != owner.ws.fixes_path.name} == {
        name: before[name] for name in before if name != owner.ws.fixes_path.name}
    [save] = owner.saves("clinics")
    assert save["status"] == "undone" and save["undone_at"]
    assert "undone" in owner.check("clinics").restorable(save)
    with pytest.raises(FixRefused, match="Only the last accept"):
        FixStore(owner.files).undo(answer["accept"])
