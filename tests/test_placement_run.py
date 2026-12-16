"""Step 9, the placement check's run (``step_9_review.run``) on the synthetic sectioned wiki with a
fake model: one batch of requests, the record over two runs, which pages are due (a new claim; a
moved section; a proofread page; a plan change; ``--rebuild``), a failed request, ``--sync`` and
the free estimate. Nothing here comes from real data."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from page_engine.model.paragraphs import Paragraph
from page_engine.model.sections import LAST, Place, UnitRef
from page_engine.runs.fix_store import FixStore
from page_engine.runs.language_store import LANGUAGE_EDITS
from step_9_review.section_move import MoveRequest
from step_9_review.outline import PLACEMENT_CONFIG
from step_9_review.prompt import SCHEMA, SYSTEM
from step_9_review.run import placement_usd
from step_11_proofread.run import run as proofread_run
from tests.pages_fixtures import IDS, FakeProofreader, FakeWriter
from tests.placement_support import FakePlacer, finding, place
from tests.section_fixtures import SectionWorkspace, request
from utils.json_io import read_json_file, write_json_file
from utils.paths import resolve

PAGES = ["agencies", "costs", "clinics", "hospital"]
# What the synthetic pages cite (section_fixtures.BODIES): every claim but 11, the unplaced one.
CITED = sorted(IDS[:11])


@pytest.fixture()
def ws(tmp_path: Path) -> SectionWorkspace:
    return SectionWorkspace(tmp_path)


def check(ws: SectionWorkspace, llm: FakePlacer | None = None, **kwargs: Any) -> dict[str, Any]:
    """Step 9 on the workspace; the owner's moves are embedded with an update stage that
    proposes no fix."""
    return place(ws.root, ws.artifact, ws.plan_path, llm, files=ws.page_files(),
                 update_llm=FakeWriter("fake-update"), count_update_tokens=lambda *args: 0,
                 **kwargs)


def record(ws: SectionWorkspace) -> dict[str, Any]:
    return read_json_file(ws.root / "placement.json")


def test_the_first_run_sends_every_page_in_one_batch_and_records_what_it_saw(
        ws: SectionWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(PLACEMENT_CONFIG, "pages_per_request", 3)
    placer = FakePlacer({"placement-1": [finding("S03.2", "hospital", near="S04.1"),
                                         finding("S09.1", "costs")],
                         "placement-2": [finding("S04.1", "hospital")]})
    result = check(ws, placer)
    assert placer.batches == [["placement-1", "placement-2"]]
    assert (result["pages_due"], result["calls"], result["findings"], result["usable"]) == (4, 2, 3, 1)
    assert [request["system"] for request in placer.requests] == [SYSTEM, SYSTEM]
    assert placer.requests[0]["schema"] == SCHEMA
    first, second = (request["user"].split("<outline>")[1] for request in placer.requests)
    assert all(f'id="{page_id}"' in first for page_id in PAGES[:3]) and 'id="hospital"' in second
    saved = record(ws)
    assert saved["claims_seen"] == CITED
    assert [(f["run"], f["request"], f["unit"]["ref"], f["problem"]) for f in saved["findings"]] == [
        (1, 1, "S03.2", ""), (1, 1, "S09.1", "unknown unit"),
        (1, 2, "S04.1", "the target is the unit's own page")]
    assert saved["findings"][0]["page_id"] == "clinics"
    assert saved["findings"][0]["near"] == {"ref": "S04.1", "heading": "לידה", "parent": None,
                                            "level": 2}
    (run,) = saved["runs"]
    assert (run["run"], run["pages_due"], run["batch"], run["model"]) == (1, 4, True, "fake-fable")
    assert [(r["request"], r["pages"], r["findings"], r["usable"]) for r in run["requests"]] == [
        (1, PAGES[:3], 2, 1), (2, ["hospital"], 1, 0)]
    meta = saved["metadata"]
    assert meta["stage"] == "review" and meta["config"] == PLACEMENT_CONFIG and meta["git_commit"]
    assert meta["summary"] == {"runs": 1, "findings": 3, "usable": 1, "claims_seen": 11}
    assert meta["sources"]["pages"] == str(ws.artifact.original)


def test_nothing_due_calls_nothing_and_writes_nothing(ws: SectionWorkspace) -> None:
    check(ws)
    before = (ws.root / "placement.json").read_bytes()
    placer = FakePlacer()
    result = check(ws, placer)
    assert (result["calls"], result["written"], placer.requests) == (0, False, [])
    assert (ws.root / "placement.json").read_bytes() == before


def test_a_page_that_cites_a_claim_not_seen_is_due_alone(ws: SectionWorkspace) -> None:
    check(ws)
    ws.edit_page("costs", "משפט על תשלומים.", f"משפט על תשלומים.[^{IDS[11]}]")
    placer = FakePlacer({"placement-1": [finding("S02.2", "agencies")]})
    result = check(ws, placer)
    assert result["pages_due"] == 1 and 'id="costs" title=' in placer.requests[0]["user"]
    assert placer.requests[0]["user"].count(' title="') == 1  # one page in the outline
    saved = record(ws)
    assert saved["claims_seen"] == sorted([*CITED, IDS[11]])
    assert [(f["run"], f["unit"]["ref"]) for f in saved["findings"]] == [(2, "S02.2")]
    assert [run["run"] for run in saved["runs"]] == [1, 2]


def test_a_moved_section_makes_no_page_due(ws: SectionWorkspace) -> None:
    check(ws)
    before = record(ws)
    ws.move(request("clinics", "תורים", "hospital", Place(LAST)))
    placer = FakePlacer()
    estimate = check(ws, placer, estimate=True)
    assert estimate["calls"] == 0
    assert [row["page"] for row in estimate["moves"]["estimate"]] == ["clinics", "hospital"]
    result = check(ws, placer)
    assert placer.requests == [] and result["calls"] == 0
    assert result["moves"]["asked"] == 2  # the move is embedded: both pages asked for fixes
    # the pages are newer than the record: it is written again, its content as it was
    assert result["written"] is True
    after = record(ws)
    assert {k: v for k, v in after.items() if k != "metadata"} == {
        k: v for k, v in before.items() if k != "metadata"}
    assert after["metadata"]["generated_at"] >= before["metadata"]["generated_at"]
    assert check(ws, placer)["written"] is False


def test_a_moved_paragraph_makes_no_page_due(ws: SectionWorkspace) -> None:
    placer = FakePlacer({"placement-1": [finding("S01.1", "costs", whole=False, paragraphs=[1],
                                                 heading="בחירה ועלויות")]})
    check(ws, placer)
    (found,) = record(ws)["findings"]
    move = MoveRequest("agencies", UnitRef(found["unit"]["heading"]), found["target"],
                       Place(LAST), Paragraph(tuple(found["blocks"]), found["heading"]))
    ws.move(move)
    assert "## בחירה ועלויות" in read_json_file(resolve(ws.artifact))["pages"]["costs"]["body_md"]
    again = FakePlacer()
    assert check(ws, again)["calls"] == 0 and again.requests == []


def test_a_hand_fix_a_proofread_page_and_a_plan_change_make_no_page_due(
        ws: SectionWorkspace) -> None:
    check(ws)
    ws.edit_page("agencies", "משפט על שאלות.", "משפט מתוקן על שאלות.")  # a hand fix
    proofread_run(**ws.step_record(11), pages_artifact=ws.artifact, record_path=ws.root / "proofread.json",
                  sources=ws.sources, plan_path=ws.plan_path, fixes_path=ws.fixes_path,
                  assignments_path=resolve(ws.assignments_artifact),
                  llm=FakeProofreader(lambda page_id, body: [
                      {"old": "משפט על לידה", "new": "משפט על הלידה", "kind": "grammar",
                       "why": "reads better"}] if page_id == "hospital" else []))
    FixStore(ws.mover(), LANGUAGE_EDITS).accept("hospital")  # the owner accepts the edit
    assert "משפט על הלידה" in ws.pages(edited=True)["pages"]["hospital"]["body_md"]
    plan = ws.plan()
    plan["pages"]["costs"]["scope"] = "היקף אחר לגמרי."
    write_json_file(plan, ws.plan_path)
    placer = FakePlacer()
    assert check(ws, placer)["calls"] == 0 and placer.requests == []


def test_rebuild_sends_every_page_and_keeps_the_history(ws: SectionWorkspace) -> None:
    check(ws, FakePlacer({"placement-1": [finding("S03.2", "hospital")]}))
    placer = FakePlacer({"placement-1": [finding("S03.2", "hospital", certainty="medium")]})
    assert check(ws, placer, rebuild=True, estimate=True)["pages_due"] == 4
    assert check(ws, placer, rebuild=True)["pages_due"] == 4 and len(placer.requests) == 1
    saved = record(ws)
    assert [(f["run"], f["certainty"]) for f in saved["findings"]] == [(1, "high"), (2, "medium")]
    assert [run["rebuild"] for run in saved["runs"]] == [False, True]
    assert saved["metadata"]["summary"]["usable"] == 2


def test_a_request_without_an_answer_sends_its_pages_again(
        ws: SectionWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(PLACEMENT_CONFIG, "pages_per_request", 2)
    result = check(ws, FakePlacer(fail={"placement-2"}))
    assert result["failed"] == [2]
    saved = record(ws)
    assert saved["runs"][0]["requests"][1]["failed"].startswith("no usable answer")
    clinics_and_hospital = {IDS[n] for n in (2, 3, 6, 7, 10)}
    assert set(saved["claims_seen"]) == set(CITED) - clinics_and_hospital
    placer = FakePlacer()
    again = check(ws, placer)
    assert again["pages_due"] == 2 and placer.batches == [["placement-1"]]
    assert 'id="clinics" title=' in placer.requests[0]["user"]
    assert record(ws)["claims_seen"] == CITED


def test_sync_sends_the_requests_one_by_one(
        ws: SectionWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(PLACEMENT_CONFIG, "pages_per_request", 2)
    placer = FakePlacer(fail={"placement-1"})
    result = check(ws, placer, use_batch=False)
    assert placer.batches == [] and placer.sent() == ["placement-1", "placement-2"]
    assert result["batch"] is False and result["failed"] == [1]


def test_the_estimate_is_free_and_priced(ws: SectionWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(PLACEMENT_CONFIG, "pages_per_request", 3)
    placer = FakePlacer()
    seen: list[str] = []

    def count(system: str, user: str) -> int:
        seen.append(user)
        return 1000

    result = check(ws, placer, estimate=True, count_tokens=count)
    assert placer.requests == [] and not (ws.root / "placement.json").exists()
    assert result["estimate"] == [{"request": 1, "pages": PAGES[:3], "input_tokens": 1000},
                                  {"request": 2, "pages": ["hospital"], "input_tokens": 1000}]
    assert (result["calls"], result["pages_due"], result["input_tokens"]) == (2, 4, 2000)
    assert result["usd"] == pytest.approx(placement_usd(2, 2000, True))
    assert placement_usd(2, 2000, True) == pytest.approx(placement_usd(2, 2000, False) / 2)
    assert len(seen) == 2 and result["written"] is False


def test_the_record_survives_json(ws: SectionWorkspace) -> None:
    """The record is plain 2-space JSON a later run reads back as it wrote it."""
    check(ws, FakePlacer({"placement-1": [finding("S03.2", "hospital")]}))
    text = (ws.root / "placement.json").read_text(encoding="utf-8")
    assert text.startswith('{\n  "claims_seen"') and json.loads(text)["findings"]


def test_a_claim_pinned_by_hand_counts_as_seen(ws: SectionWorkspace) -> None:
    """Task 98: the owner chose the page of a claim pinned by hand (``manual: true``); the check
    is not paid to check that page for it."""
    check(ws)
    payload = ws.pages()
    payload["pages"]["hospital"]["body_md"] += f"\nמשפט שהבעלים העביר.[^{IDS[11]}]\n"
    write_json_file(payload, ws.artifact.original)
    assert check(ws, estimate=True)["pages_due"] == 1
    assignments = ws.effective_assignments()
    assignments["assignments"][IDS[11]] = {**assignments["assignments"][IDS[11]],
                                           "pages": ["hospital"], "manual": True}
    write_json_file(assignments, ws.assignments_artifact.edited)
    effective = resolve(ws.assignments_artifact)
    assert check(ws, estimate=True, assignments_path=effective)["pages_due"] == 0
