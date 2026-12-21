"""The restore of an owner's save and the record a save keeps (task 127b, review round): a
restore undoes the save's change only where the save made it; it never leaves a cited claim out
of the page's account, nor brings back the mark of a claim withheld now or no longer the page's;
only words the owner typed are recorded as proofread; a restore of a restore moves each claim
once; a save is made only with the warnings the screen showed; a long page is checked and saved
fast; an edit followed by its restore leaves the page's body, points and left-out list exactly
as they were. Synthetic pages (``tests.editor_support``); no model."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import pytest

from page_engine.fixes.fixes_file import read_fixes
from page_engine.fixes.owner_claims import BACK, GONE
from page_engine.fixes.owner_edit import EditCheck
from page_engine.model.points import REASONS, account
from page_engine.runs import editor_store
from page_engine.runs.fix_store import FixRefused
from step_10_refine.run import read
from step_10_refine.run import run as refine
from tests.editor_support import CHECKS, TOR, Owner, long_body
from tests.fixes_support import place_claim
from tests.pages_fixtures import IDS
from tests.refine_support import FakeRefiner
from utils.file_lock import file_locks
from utils.json_io import read_json_file
from utils.reconcile import fingerprint

MAINS = [IDS[2], IDS[6], IDS[10]]


@pytest.fixture()
def owner(tmp_path: Path) -> Owner:
    return Owner(tmp_path)


def proofread(owner: Owner, page_id: str) -> set[str]:
    return set((owner.page(page_id).get("language_edits") or {}).get("sentences") or ())


def test_a_restore_puts_back_only_where_the_save_made_its_change(owner: Owner) -> None:
    owner.save("clinics", owner.replaced("clinics", "משפט על בדיקות.", "משפט על בדיקות דם."))
    [first] = owner.saves("clinics")
    body = owner.replaced("clinics", "משפט על בדיקות דם.", "משפט על בדיקות.")
    owner.save("clinics", body.replace("משפט על תורים.", "משפט על תורים ובדיקות דם."))
    check = owner.check("clinics")
    assert "changed since" in check.restorable(first) and check.restore_body(first) is None
    assert first["edits"][0]["passage"] == f"משפט על בדיקות דם.[^{IDS[6]}]"
    files = owner.files_now()
    with pytest.raises(FixRefused, match="changed since"):
        owner.save("clinics", restores=first["id"])
    assert owner.files_now() == files


def test_a_mark_brought_back_takes_its_claim_back_to_the_point_a_save_took_it_from(
        owner: Owner) -> None:
    second = f"ועוד על התורים.[^{IDS[10]}]"
    owner.set_page("clinics", body_md=owner.replaced("clinics", f"מרפאות.[^{IDS[2]}]",
                                                     f"מרפאות.[^{IDS[2]}] {second}"))
    before = owner.page("clinics")
    owner.save("clinics", owner.replaced("clinics", second, "ועוד על התורים."))
    assert owner.saves("clinics")[0]["claims"] == []  # the claim keeps a mark
    owner.save("clinics", owner.replaced("clinics", TOR, "משפט על תורים."))
    assert owner.page("clinics")["left_out"] == [{"claim": IDS[10], "reason": "editor_decided"}]
    answer = owner.save("clinics", restores="clinics:E1")
    assert [(move["claim"], move["mark"]) for move in answer["returning"]] == [(IDS[10], BACK)]
    page = owner.page("clinics")
    assert page["left_out"] == [] and page["points"] == before["points"]
    assert account(page["points"], page["left_out"], MAINS).problems() == []


def test_a_restore_is_refused_when_a_claim_it_cites_again_is_left_out_for_another_reason(
        owner: Owner) -> None:
    owner.save("clinics", owner.replaced("clinics", TOR, "משפט על תורים."))
    page = owner.page("clinics")
    owner.set_page("clinics", left_out=[{"claim": IDS[10], "reason": REASONS[0]}])
    assert page["left_out"] != owner.page("clinics")["left_out"]
    files = owner.files_now()
    with pytest.raises(FixRefused, match=f"{IDS[10]} is left out .*reason: {REASONS[0]}"):
        owner.save("clinics", restores="clinics:E1")
    assert owner.files_now() == files


def test_a_restore_never_brings_back_a_claim_that_left_the_page_or_is_withheld(
        owner: Owner) -> None:
    owner.save("clinics", owner.replaced("clinics", TOR, "משפט על תורים."))
    [save] = owner.saves("clinics")
    check = owner.check("clinics")
    withheld = EditCheck(check.parts, replace(check.context, withheld=frozenset({IDS[10]})),
                         check.plan, check.payload)
    [reason] = withheld.restored(save).refused
    assert IDS[10] in reason and "withheld" in reason
    place_claim(owner.ws, 10, "hospital")
    with pytest.raises(FixRefused, match=f"{IDS[10]}, which is no longer a claim of this page"):
        owner.save("clinics", restores=save["id"])


def test_only_the_words_the_owner_typed_are_recorded_as_proofread(owner: Owner) -> None:
    bare_tor = "משפט על תורים."
    answer = owner.save("clinics", owner.replaced("clinics", TOR, bare_tor))
    [save] = owner.saves("clinics")
    assert save["sentences"] == [] and save["marked"] == [[fingerprint(TOR),
                                                          fingerprint(bare_tor)]]
    assert answer["accepted"] and fingerprint(bare_tor) not in proofread(owner, "clinics")
    owner.step_11()
    assert owner.step_11(estimate=True)["estimate"] == []
    # a proofread sentence that only loses its mark stays proofread: the page is not sent
    owner.save("clinics", owner.replaced("clinics", CHECKS, "משפט על בדיקות."))
    assert fingerprint("משפט על בדיקות.") in proofread(owner, "clinics")
    assert owner.step_11(estimate=True)["estimate"] == []
    # two sentences joined are typed; a restore types nothing
    joined = owner.replaced("clinics", "משפט על בדיקות.\n\n## תורים\n\nמשפט על תורים.",
                            "משפט על בדיקות ועל תורים.")
    owner.save("clinics", joined)
    assert owner.saves("clinics")[-1]["sentences"] == [fingerprint("משפט על בדיקות ועל תורים.")]
    owner.save("clinics", restores=owner.saves("clinics")[-1]["id"])
    restore = owner.saves("clinics")[-1]
    assert restore["sentences"] == [] and restore["marked"] == []


def test_a_restore_keeps_the_proofread_state_of_a_sentence_whose_mark_alone_comes_back(
        owner: Owner) -> None:
    owner.step_11()
    owner.save("clinics", owner.replaced("clinics", TOR, "משפט על תורים."))
    hand = "משפט שהוקלד ביד."
    owner.ws.edit_page("clinics", "משפט על תורים.", f"משפט על תורים. {hand}")
    owner.step_11()  # it reads the page again: the record holds its sentences now only
    assert fingerprint(TOR) not in proofread(owner, "clinics")
    owner.save("clinics", owner.replaced("clinics", f" {hand}", ""))
    assert owner.step_11(estimate=True)["estimate"] == []
    owner.save("clinics", restores="clinics:E1")
    restore = owner.saves("clinics")[-1]
    assert restore["sentences"] == [] and restore["marked"] == [
        [fingerprint("משפט על תורים."), fingerprint(TOR)]]
    assert fingerprint(TOR) in proofread(owner, "clinics")
    assert owner.step_11(estimate=True)["estimate"] == []


def test_a_restore_of_a_restore_moves_each_claim_once(owner: Owner) -> None:
    owner.save("clinics", owner.replaced("clinics", TOR, "משפט על תורים."))
    owner.save("clinics", restores="clinics:E1")
    answer = owner.save("clinics", restores="clinics:E2")
    assert [(move["claim"], move["mark"]) for move in owner.saves("clinics")[-1]["claims"]] == [
        (IDS[10], GONE)]
    assert [move["claim"] for move in answer["leaving"]] == [IDS[10]]
    assert answer["returning"] == []


def test_a_save_is_refused_when_its_warnings_are_not_the_ones_the_screen_showed(
        owner: Owner) -> None:
    body = owner.replaced("clinics", f"מרפאות.[^{IDS[2]}]", "מרפאות.")
    shown = owner.check("clinics").edited(body)
    assert shown.warnings == []
    claims = owner.ws.claims()
    claims[2]["contradicts"], claims[7]["contradicts"] = [IDS[7]], [IDS[2]]
    owner.ws.write_claims(claims)
    files = owner.files_now()
    with pytest.raises(FixRefused, match="not the ones the screen showed"):
        owner.save("clinics", body, warnings_digest=shown.warnings_digest)
    assert owner.files_now() == files
    [warning] = owner.check("clinics").edited(body).warnings
    assert IDS[2] in warning["text"]
    owner.save("clinics", body)


def test_a_long_page_is_checked_and_saved_fast(owner: Owner) -> None:
    owner.set_page("clinics", body_md=long_body())
    body = owner.body("clinics").replace("משפט 17 ", "משפט שבע עשרה ").replace(
        "משפט 200 ", "משפט מאתיים ")
    check = owner.check("clinics")
    start = time.perf_counter()
    found = check.edited(body)
    checked = time.perf_counter() - start
    assert checked < 0.5 and len(found.edits) == 2 and found.refused == [], checked
    digest = owner.digest("clinics")
    start = time.perf_counter()
    owner.store.save("clinics", digest, body=body, warnings_digest=found.warnings_digest)
    saved = time.perf_counter() - start
    assert owner.body("clinics") == body
    assert saved < 1.0, saved


def _shared_point(owner: Owner) -> None:
    """Claims 6 and 10 in one point, first in the list; only 6 has a mark."""
    owner.set_page("clinics", body_md=owner.replaced("clinics", TOR, "משפט על תורים."),
                   points=[{"kind": "fact", "statement": "נקודה משותפת",
                            "claims": [IDS[6], IDS[10]]},
                           {"kind": "fact", "statement": f"נקודה {IDS[2]}", "claims": [IDS[2]]}])


@pytest.mark.parametrize(("prepare", "old", "new"), [
    (None, "פתיח על מרפאות.", "פתיח קצר על מרפאות."),
    (None, CHECKS, "משפט על בדיקות."),
    (None, f"מרפאות.[^{IDS[2]}]", "מרפאות."),
    (_shared_point, CHECKS, "משפט על בדיקות."),
])
def test_an_edit_followed_by_its_restore_leaves_the_page_exactly_as_it_was(
        owner: Owner, prepare: Callable[[Owner], None] | None, old: str, new: str) -> None:
    if prepare is not None:
        prepare(owner)
    before = owner.page("clinics")
    owner.save("clinics", owner.replaced("clinics", old, new))
    owner.save("clinics", restores="clinics:E1")
    after = owner.page("clinics")
    assert [after[key] for key in ("body_md", "points", "left_out")] == [
        before[key] for key in ("body_md", "points", "left_out")]


def test_step_10_reads_a_sentence_whose_mark_alone_went_as_it_read_it_before(
        owner: Owner) -> None:
    record = owner.ws.root / "refine.json"
    refine(files=owner.files, record_path=record, llm=FakeRefiner())
    hand = f"משפט על תורים בעיר.[^{IDS[10]}]"
    owner.ws.edit_page("clinics", TOR, hand)
    owner.save("clinics", owner.replaced("clinics", hand, "משפט על תורים בעיר."))
    owner.save("clinics", owner.replaced("clinics", CHECKS, "משפט על בדיקות."))
    known = read_json_file(record)["pages"]["clinics"]
    seen = read(read_fixes(owner.ws.fixes_path), "clinics", known)
    assert fingerprint("משפט על בדיקות.") in seen  # read before, it stays read
    assert fingerprint("משפט על תורים בעיר.") not in seen  # never read, it stays unread


def test_a_check_made_before_the_locks_holds_only_when_all_it_read_is_the_same_under_them(
        owner: Owner, monkeypatch: pytest.MonkeyPatch) -> None:
    body = owner.replaced("clinics", f"מרפאות.[^{IDS[2]}]", "מרפאות.")

    @contextmanager
    def changed_first(*paths: Path) -> Iterator[None]:
        claims = owner.ws.claims()  # the claims change while the save waits for the locks
        claims[2]["contradicts"], claims[7]["contradicts"] = [IDS[7]], [IDS[2]]
        owner.ws.write_claims(claims)
        with file_locks(*paths):
            yield

    monkeypatch.setattr(editor_store, "file_locks", changed_first)
    with pytest.raises(FixRefused, match="changed while it was saved"):
        owner.save("clinics", body)
    assert owner.saves("clinics") == []
