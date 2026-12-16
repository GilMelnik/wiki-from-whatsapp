"""The owner's decisions on the language edits step 11 proposed (task 106), by the one store
(``FixStore`` with ``LANGUAGE_EDITS``) on the synthetic wiki: an accept applies the edit and
marks the sentences it made, a reject marks the sentence as it is so the edit is never
proposed again, neither marks text added after the run, two edits in one sentence, "accept
all" and the edits with a warning, an edit that no longer fits, the undo and a stale screen."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from page_engine.fixes.fixes_file import (
    MADE,
    language_edits,
    language_summary,
    proposed_language,
    read_fixes,
    summary,
)
from page_engine.model.checks import sentences
from page_engine.runs.fix_store import FixRefused, FixStore, page_digest
from page_engine.runs.language_store import LANGUAGE_EDITS
from step_11_proofread.run import run
from tests.pages_fixtures import FakeProofreader
from tests.written_fixtures import WrittenWorkspace
from utils.json_io import write_json_file
from utils.reconcile import fingerprint

LEAD = "פתיח קצר על הדף costs"
NEW = "משפט חדש ונוסף."
ORDERED = "שילמו 5000 בפעם הראשונה ו-3000 בפעם השנייה."


def edit(old: str, new: str) -> dict[str, str]:
    return {"old": old, "new": new, "kind": "grammar", "why": "reads better"}


@pytest.fixture()
def ws(tmp_path: Path) -> WrittenWorkspace:
    return WrittenWorkspace(tmp_path)


def proofread(ws: WrittenWorkspace, edits: list[dict[str, str]]) -> dict[str, Any]:
    """Step 11 with a fake editor that proposes ``edits`` for costs and nothing elsewhere."""
    return run(**ws.step_record(11), pages_artifact=ws.artifact, record_path=ws.root / "proofread.json",
               sources=ws.sources, plan_path=ws.plan_path, fixes_path=ws.fixes_path,
               assignments_path=ws.assignments_path,
               llm=FakeProofreader(lambda page_id, body: edits if page_id == "costs" else []))


def due(ws: WrittenWorkspace) -> list[str]:
    """The pages the next step-11 run would send."""
    return [row["page"] for row in run(
        pages_artifact=ws.artifact, record_path=ws.root / "proofread.json", sources=ws.sources,
        plan_path=ws.plan_path, fixes_path=ws.fixes_path, assignments_path=ws.assignments_path,
        estimate=True)["estimate"]]


def store(ws: WrittenWorkspace) -> FixStore:
    return ws.fix_store(LANGUAGE_EDITS)


def costs(ws: WrittenWorkspace) -> dict[str, Any]:
    return ws.pages(edited=True)["pages"]["costs"]


def read(ws: WrittenWorkspace) -> set[str]:
    return set(costs(ws)["language_edits"]["sentences"])


def edits(ws: WrittenWorkspace) -> list[dict[str, Any]]:
    return language_edits(read_fixes(ws.fixes_path), "costs")


def add_to_costs(ws: WrittenWorkspace, old: str, new: str) -> None:
    """The owner's hand edit of costs (its edited copy, made from step 8's file at first)."""
    payload = ws.pages(edited=ws.artifact.edited.is_file())
    page = payload["pages"]["costs"]
    page["body_md"] = page["body_md"].replace(old, new, 1)
    ws.write_edited(payload)


def test_an_accept_applies_the_edit_and_marks_the_sentence_it_made(ws: WrittenWorkspace) -> None:
    proofread(ws, [edit(LEAD, "פתיחה קצרה לדף costs")])
    assert due(ws) == [] and fingerprint(sentences(costs(ws)["body_md"])[0]) not in read(ws)
    answer = store(ws).accept("costs")
    assert answer == {"accepted": ["costs:L1.1"], "refused": {}, "accept": 1, "finished": True,
                      "left": []}
    page = costs(ws)
    assert page["body_md"].startswith("פתיחה קצרה לדף costs.[^")
    assert page["front_matter"]["summary"] == "פתיחה קצרה לדף costs."
    assert page["language_edits"]["applied"] == [edit(LEAD, "פתיחה קצרה לדף costs")]
    assert read(ws) == {fingerprint(s) for s in sentences(page["body_md"])}
    (accepted,) = edits(ws)
    assert accepted["status"] == "accepted" and accepted[MADE] == [
        fingerprint(sentences(page["body_md"])[0])]
    fixes = read_fixes(ws.fixes_path)
    assert fixes["accepts"][0]["kind"] == "language" and fixes["accepts"][0]["fixes"] == [
        "costs:L1.1"]
    assert fixes["metadata"]["summary"]["language"]["accepted"] == 1
    assert summary(fixes)["accepted"] == 0  # the content counts keep their meaning
    assert due(ws) == []


def test_a_reject_marks_the_sentence_and_the_edit_is_never_proposed_again(
        ws: WrittenWorkspace) -> None:
    proofread(ws, [edit(LEAD, "פתיחה קצרה לדף costs")])
    before = costs(ws)["body_md"]
    assert store(ws).reject("costs") == {"rejected": ["costs:L1.1"], "finished": True}
    assert costs(ws)["body_md"] == before
    assert read(ws) == {fingerprint(s) for s in sentences(before)} and due(ws) == []
    add_to_costs(ws, "ארה\"ב]].", f"ארה\"ב]].\n{NEW}")
    assert due(ws) == ["costs"]
    proofread(ws, [edit(LEAD, "פתיחה קצרה לדף costs"), edit("ונוסף", "נוסף")])
    assert [(e["old"], e["status"]) for e in edits(ws)] == [(LEAD, "rejected"), ("ונוסף", "proposed")]


def test_a_decision_never_marks_text_added_after_the_run(ws: WrittenWorkspace) -> None:
    proofread(ws, [edit("פתיח קצר", "פתיחה קצרה")])
    # the owner adds words to the very sentence and a new sentence elsewhere
    add_to_costs(ws, "על הדף costs.", "על הדף costs ועל עוד.")
    add_to_costs(ws, "ארה\"ב]].", f"ארה\"ב]].\n{NEW}")
    assert store(ws).accept("costs")["accepted"] == ["costs:L1.1"]
    body = costs(ws)["body_md"]
    assert body.startswith("פתיחה קצרה על הדף costs ועל עוד.")
    assert fingerprint(sentences(body)[0]) not in read(ws)
    assert fingerprint(NEW) not in read(ws)
    assert due(ws) == ["costs"]  # step 11 reads both


@pytest.mark.parametrize("one_by_one", [True, False])
def test_two_edits_in_one_sentence_mark_it_once_both_are_decided(ws: WrittenWorkspace,
                                                                  one_by_one: bool) -> None:
    proofread(ws, [edit("פתיח קצר", "פתיחה קצרה"), edit("על הדף", "לדף")])
    if one_by_one:
        store(ws).accept("costs", ["costs:L1.1"])
        assert costs(ws)["body_md"].startswith("פתיחה קצרה על הדף costs.")
        assert fingerprint(sentences(costs(ws)["body_md"])[0]) not in read(ws)
        assert due(ws) == []  # the sentence still waits on the second edit
        store(ws).reject("costs", ["costs:L1.2"])
    else:
        assert store(ws).accept("costs")["accepted"] == ["costs:L1.1", "costs:L1.2"]
    lead = sentences(costs(ws)["body_md"])[0]
    assert lead == ("פתיחה קצרה על הדף costs." if one_by_one else "פתיחה קצרה לדף costs.") + (
        lead[lead.index("[^"):])
    assert fingerprint(lead) in read(ws) and due(ws) == []


def test_accept_all_leaves_the_edits_with_a_warning(ws: WrittenWorkspace) -> None:
    add_to_costs(ws, "ארה\"ב]].", f"ארה\"ב]].\n{ORDERED}")
    reorder = edit("5000 בפעם הראשונה ו-3000", "3000 בפעם הראשונה ו-5000")
    proofread(ws, [edit(LEAD, "פתיחה קצרה לדף costs"), reorder])
    warned = edits(ws)[1]
    assert warned["warning"] == {"old": ["5000", "הראשונה", "3000"],
                                 "new": ["3000", "הראשונה", "5000"]}
    answer = store(ws).accept("costs")
    assert (answer["accepted"], answer["left"], answer["finished"]) == (
        ["costs:L1.1"], ["costs:L1.2"], False)
    with pytest.raises(FixRefused, match="decided one by one"):
        store(ws).accept("costs")
    assert store(ws).accept("costs", ["costs:L1.2"])["finished"]
    assert "שילמו 3000 בפעם הראשונה ו-5000 בפעם השנייה." in costs(ws)["body_md"]


def test_an_edit_that_no_longer_fits_is_refused_with_its_reason(ws: WrittenWorkspace) -> None:
    proofread(ws, [edit("פתיח קצר", "פתיחה קצרה")])
    add_to_costs(ws, "פתיח קצר", "פתיח ארוך")  # a hand edit under the edit
    answer = store(ws).accept("costs")
    assert answer["accepted"] == [] and answer["accept"] is None
    assert answer["refused"] == {"costs:L1.1": "Its text is not on the page exactly once as the "
                                               "page stands now."}
    assert due(ws) == ["costs"]  # its sentence changed: the next run reads it, and drops the edit
    proofread(ws, [])
    assert edits(ws) == [] and proposed_language(read_fixes(ws.fixes_path), "costs") == []


def test_an_undo_puts_the_files_back_and_the_edit_is_proposed_again(ws: WrittenWorkspace) -> None:
    proofread(ws, [edit(LEAD, "פתיחה קצרה לדף costs")])
    pages_before = ws.artifact.edited.read_bytes()
    original_before = ws.artifact.original.read_bytes()
    accept = store(ws).accept("costs")["accept"]
    assert ws.artifact.edited.read_bytes() != pages_before
    entry = store(ws).undo(accept)
    assert entry["kind"] == "language" and entry["undone"]
    assert ws.artifact.edited.read_bytes() == pages_before
    assert ws.artifact.original.read_bytes() == original_before
    (again,) = edits(ws)
    assert again["status"] == "proposed" and again["decided_at"] is None and MADE not in again
    with pytest.raises(FixRefused, match="Only the last accept"):
        store(ws).undo(accept)


def test_a_decision_on_an_old_screen_is_refused(ws: WrittenWorkspace) -> None:
    proofread(ws, [edit(LEAD, "פתיחה קצרה לדף costs")])
    digest = page_digest(costs(ws), edits(ws))
    add_to_costs(ws, "מאותה שיחה", "מאותה השיחה")
    with pytest.raises(FixRefused, match="or its language edits changed since"):
        store(ws).accept("costs", digest=digest)
    with pytest.raises(FixRefused, match="has no language edits"):
        store(ws).accept("agencies")
    assert store(ws).accept("costs", digest=page_digest(costs(ws), edits(ws)))["accept"] == 1


def test_a_fixes_file_from_before_is_read_as_it_is_and_not_rewritten(ws: WrittenWorkspace) -> None:
    old = {"pages": {"costs": {"asks": [], "fixes": []}}, "accepts": [],
           "metadata": {"summary": {"asks": 0, "proposed": 0, "accepted": 0, "rejected": 0,
                                    "waiting_fixes": 0, "waiting_pages": 0}}}
    write_json_file(old, ws.fixes_path)
    written = ws.fixes_path.read_bytes()
    payload = read_fixes(ws.fixes_path)
    assert language_edits(payload, "costs") == [] and language_summary(payload)["asks"] == 0
    assert due(ws) == ["agencies", "costs", "clinics", "hospital"]
    assert ws.fixes_path.read_bytes() == written
    proofread(ws, [])  # a pass that proposes nothing records its asks
    assert json.loads(ws.fixes_path.read_text(encoding="utf-8"))["pages"]["costs"]["language"][
        "asks"][0]["edits"] == 0
