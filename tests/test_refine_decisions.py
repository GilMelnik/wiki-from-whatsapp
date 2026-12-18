"""The owner's decisions on refined sections (task 120), by the one store (``FixStore`` with
``REFINED_SECTIONS``) on the synthetic wiki, on sections stored in the OLDER form (one
whole-section edit each, as the rewrite form of step 10 stored them before task 125, and as the
real data still holds them): the claims left out resolved in both orders of accepting two
sections, "accept section N first", an accept of several in an order that works, the undo, a
reviewer's version, a reject, a sentence split in two that step 8's cap on statements per point
would refuse (task 123), and how the other steps live with them (step 8 and 9 drop them, step 11
waits for them and reads what they wrote, of either form)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from page_engine.fixes.fix import base_page, checked
from page_engine.fixes.fixes_file import (
    MODEL,
    REFINE,
    read_fixes,
    record_ask,
    record_run,
    side_waiting,
)
from page_engine.fixes.refine import units
from page_engine.fixes.reviews_file import fix_of
from page_engine.model.inputs import Corpus
from page_engine.model.text import current_text
from page_engine.runs.fix_store import FixRefused, page_digest
from step_11_proofread.proofreader import sentence_split
from step_11_proofread.run import run as proofread
from tests.pages_fixtures import IDS, FakeProofreader
from tests.refine_support import RefineWorkspace, edit, edits_on, left, repeated, told
from utils.reconcile import fingerprint

A, B, C = IDS[0], IDS[4], IDS[8]  # the claims of agencies (see refine_support)


@pytest.fixture()
def ws(tmp_path: Path) -> RefineWorkspace:
    return RefineWorkspace(tmp_path)


def texts(ws: RefineWorkspace) -> tuple[str, str]:
    """Sections 1 and 2 of agencies as they stand."""
    parts = units(ws.page()["body_md"])
    return parts[1].text, parts[2].text


def refine_agencies(ws: RefineWorkspace, s1: str, s2: str,
                    left_out: list[dict[str, str]]) -> None:
    ws.store_older({1: s1, 2: s2}, left_out)


def both_drop_c(ws: RefineWorkspace) -> None:
    """Claim 8 stands in both sections; each new text drops it, and the model leaves it out."""
    s1, s2 = texts(ws)
    refine_agencies(ws, s1.replace(repeated(C), "").strip(), s2.replace(told(C), "").strip(),
                    [left(C)])


def claims_of(page: dict[str, Any]) -> tuple[list[str], list[dict[str, str]]]:
    return [sid for point in page["points"] for sid in point["claims"]], page["left_out"]


@pytest.mark.parametrize("order", [["agencies:R1.1", "agencies:R1.2"],
                                   ["agencies:R1.2", "agencies:R1.1"]])
def test_a_claim_is_left_out_only_with_its_last_mark(ws: RefineWorkspace, order: list[str]
                                                     ) -> None:
    both_drop_c(ws)
    first, second = order
    answer = ws.store().accept("agencies", [first])
    assert answer["accepted"] == [first] and answer["finished"] is False
    pointed, left_out = claims_of(ws.page())
    assert C in pointed and left_out == []  # its mark stands in the other section
    assert ws.store().accept("agencies", [second])["finished"] is True
    pointed, left_out = claims_of(ws.page())
    assert C not in pointed and left_out == [{"claim": C, "reason": "trivial"}]
    assert C not in ws.page()["body_md"]


def test_a_claim_that_would_lose_its_last_mark_unlisted_waits_for_the_other_section(
        ws: RefineWorkspace) -> None:
    """Claim 4 stands in section 1 only; the model moves its mark to section 2."""
    s1, s2 = texts(ws)
    refine_agencies(ws, s1.replace(told(B), "").strip(), f"{s2} משפט שמחבר את {B}.[^{B}]", [])
    first, second = ws.proposals()
    assert f"{B} (its mark stands in the new text of section 2: accept section 2 first)" in \
        first["problem"]
    answer = ws.store().accept("agencies", [first["id"]])
    assert answer["accepted"] == [] and "accept section 2 first" in answer["refused"][first["id"]]
    # both at once: the second is taken first, then the first
    answer = ws.store().accept("agencies", [first["id"], second["id"]])
    assert answer["accepted"] == [second["id"], first["id"]] and answer["refused"] == {}
    pointed, left_out = claims_of(ws.page())
    assert B in pointed and left_out == []


def test_accept_all_leaves_what_cannot_be_taken_proposed(ws: RefineWorkspace) -> None:
    s1, s2 = texts(ws)
    refine_agencies(ws, s1.replace(told(B), "").strip(), s2.replace(told(C), "").strip(),
                    [])
    answer = ws.store().accept("agencies")
    # section 2 alone keeps claim 8 in section 1; section 1 drops claim 4 with no entry
    assert answer["accepted"] == ["agencies:R1.2"]
    assert "It takes out the last mark of claims it does not leave out: " + B in \
        answer["refused"]["agencies:R1.1"]
    assert [p["id"] for p in side_waiting(read_fixes(ws.fixes_path), "agencies", REFINE)] == [
        "agencies:R1.1"]


def test_undo_puts_the_page_its_points_and_left_out_back(ws: RefineWorkspace) -> None:
    before = ws.page()
    both_drop_c(ws)
    answer = ws.store().accept("agencies")
    assert answer["accepted"] == ["agencies:R1.1", "agencies:R1.2"]
    assert read_fixes(ws.fixes_path)["accepts"][-1]["kind"] == REFINE
    ws.store().undo(answer["accept"])
    after = ws.page()
    assert (after["body_md"], after["points"], after["left_out"]) == (
        before["body_md"], before["points"], before["left_out"])
    assert [p["status"] for p in ws.proposals()] == ["proposed", "proposed"]


def test_a_reviewers_version_is_accepted_with_its_own_left_out(ws: RefineWorkspace) -> None:
    """The model drops claim 8 from both sections but forgets to leave it out: the second
    section accepted cannot be, until a reader's version leaves the claim out."""
    s1, s2 = texts(ws)
    refine_agencies(ws, s1.replace(repeated(C), "").strip(), s2.replace(told(C), "").strip(), [])
    first, second = ws.proposals()
    assert first["problem"] == second["problem"] == ""  # each alone keeps a mark of claim 8
    store = ws.store()
    assert store.accept("agencies", [second["id"]])["accepted"] == [second["id"]]
    assert C in store.accept("agencies", [first["id"]])["refused"][first["id"]]
    version = {"why": "the reader's", "edits": first["edits"], "joins": [], "points": [],
               "left_out": [{"claim": C, "reason": "repeats", "why": "said twice"}]}
    with pytest.raises(FixRefused, match="not the one that was reviewed"):
        store.accept_as("agencies", first["id"], version, "stale", ["reader-1"])
    answer = store.accept_as("agencies", first["id"], version, fix_of(first), ["reader-1"])
    assert answer["accepted"] == [first["id"]]
    accepted = next(p for p in ws.proposals() if p["id"] == first["id"])
    assert accepted["accepted_from"] == ["reader-1"] and accepted[MODEL]["left_out"] == []
    assert claims_of(ws.page())[1] == [{"claim": C, "reason": "repeats"}]
    store.undo(answer["accept"])
    undone = next(p for p in ws.proposals() if p["id"] == first["id"])
    assert undone["left_out"] == [] and "accepted_from" not in undone


def test_a_sentence_split_in_two_is_no_new_telling_of_its_point(ws: RefineWorkspace) -> None:
    """Claim 0 is told after the lead in section 1 twice and in section 2 once: a split of one
    of its sentences tells it a fourth time, over step 8's cap of 3 for a fact. Step 8's fix
    check still refuses that edit; a refined section and a reader's version of one are
    accepted."""
    s1, _ = texts(ws)
    whole = f"הטענה {A} מספרת על הניסיון הראשון.[^{A}]"
    split = s1.replace(whole, f"הטענה {A} מספרת על הניסיון.[^{A}] הוא היה הראשון.[^{A}]")
    other = s1.replace(whole, f"הטענה {A} מספרת על ניסיון.[^{A}] זה היה הראשון.[^{A}]")
    ws.store_older({1: split})
    [proposal] = ws.proposals()
    assert proposal["problem"] == ""
    corpus = Corpus.load(ws.sources, ws.plan_path, ws.assignments_path)
    context = corpus.context("agencies", corpus.catalogue())
    base = base_page(current_text(ws.page()), context).page
    as_a_fix = checked(base, proposal, context, corpus.plan)
    assert "these points are told in more than 3 statements after the lead" in as_a_fix.problem
    version = {"why": "the reader's", "edits": [{"old": s1, "new": other}], "joins": [],
               "points": [], "left_out": []}
    answer = ws.store().accept_as("agencies", proposal["id"], version, fix_of(proposal),
                                  ["reader-1"])
    assert answer["accepted"] == [proposal["id"]] and other in ws.page()["body_md"]


def test_a_reject_stores_nothing_on_the_page(ws: RefineWorkspace) -> None:
    both_drop_c(ws)
    before = ws.page()
    digest = page_digest(before, ws.proposals())
    assert ws.store().reject("agencies", digest=digest) == {
        "rejected": ["agencies:R1.1", "agencies:R1.2"], "finished": True}
    assert ws.page() == before
    with pytest.raises(FixRefused, match="waits for a decision"):
        ws.store().accept("agencies")


def test_step_11_waits_for_refined_sections_and_reads_what_they_wrote(
        ws: RefineWorkspace) -> None:
    proofreader = FakeProofreader()
    kwargs = {**ws.step_record(11), "pages_artifact": ws.artifact, "sources": ws.sources,
              "record_path": ws.root / "proofread.json", "plan_path": ws.plan_path,
              "fixes_path": ws.fixes_path, "assignments_path": ws.assignments_path}
    both_drop_c(ws)
    result = proofread(**kwargs, llm=proofreader)
    assert result["waiting_for_refine"] == ["agencies"] and "agencies" not in proofreader.pages()
    ws.store().reject("agencies")
    proofread(**kwargs, llm=proofreader)
    assert sentence_split(ws.page())[1] == []  # every sentence proofread
    shorter = f"בקצרה: הטענה {A} מספרת על הניסיון.[^{A}]"
    ws.refine(edits_on("agencies", edit(told(A), shorter),
                       edit(repeated(C), "", "repeats", "said in section 2")))
    assert ws.store().accept("agencies")["accepted"] == ["agencies:R2.1"]
    # step 11's own split: the sentence the refined section wrote was never proofread
    assert sentence_split(ws.page())[1] == [shorter]
    assert fingerprint(shorter) not in ws.page()["language_edits"]["sentences"]
    # and step 10 does not send the page again for the sentence it wrote itself
    assert ws.estimate()["estimate"] == []


def test_the_sentences_an_older_section_wrote_count_as_read(ws: RefineWorkspace) -> None:
    """A section of the older form, accepted, wrote sentences step 10 never read: they count
    as read, from its new text, so the page is not due for them."""
    ws.refine()
    s1, _ = texts(ws)
    written = [f"משפט {word} על הנושא.[^{A}]" for word in ("חדש", "אחר", "נוסף")]
    ws.store_older({1: s1.replace(told(A), " ".join(written))})
    assert ws.store().accept("agencies")["accepted"] == ["agencies:R2.1"]
    assert all(sentence in ws.page()["body_md"] for sentence in written)
    assert ws.estimate()["estimate"] == []


def test_step_8_or_9_asking_a_page_or_writing_it_drops_its_waiting_sections(
        ws: RefineWorkspace) -> None:
    both_drop_c(ws)
    fixes = read_fixes(ws.fixes_path)
    record_ask(fixes, "agencies", {"at": "now", "model": "m", "reasons": ["claims"],
                                   "delta": {}, "moves": [], "page_state": {}}, [], [])
    assert side_waiting(fixes, "agencies", REFINE) == []
    both_drop_c(ws)
    fixes = read_fixes(ws.fixes_path)
    assert record_run(fixes, {}, {"agencies": []}) is True
    assert side_waiting(fixes, "agencies", REFINE) == []
