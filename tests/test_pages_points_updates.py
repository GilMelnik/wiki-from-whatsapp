"""Points stored with the page (C9) and updates that build on them (task 27b; since task 98 an
update proposes fixes the owner accepts), fake model."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from step_8_write_pages.inputs import PAGES_CONFIG
from tests.claim_fixtures import claim_record
from tests.pages_fixtures import IDS, FakeWriter, PagesWorkspace
from tests.plan_fixtures import short_id_of
from utils.json_io import write_json_file
from utils.llm_client import _flatten

PAGES = ["agencies", "costs", "clinics", "hospital"]
NEW = short_id_of(12)
EIGHT = f"משפט על הטענה {IDS[8]}.[^{IDS[8]}]"


@pytest.fixture()
def ws(tmp_path: Path) -> PagesWorkspace:
    workspace = PagesWorkspace(tmp_path)
    workspace.run()
    return workspace


def _add_new_claim(ws: PagesWorkspace) -> None:
    """Claim 12 (no dispute) joins ``agencies``."""
    ws.write_claims([*ws.claims(), claim_record(12)])
    payload = ws.assignments()
    payload["assignments"][NEW] = {"pages": ["agencies"], "labels": [], "p": {}, "label_p": {}}
    ws.write_assignments(payload)


def test_the_stored_points_are_the_repaired_answer(tmp_path: Path) -> None:
    def respond(system: Any, user: Any, task: str) -> dict[str, Any]:
        answer = FakeWriter().complete_json(system, user, task)
        answer["points"][0]["claims"] += ["g-deadbeef", IDS[4]]  # unknown; a mention on costs
        answer["left_out"] = [{"claim": "g-deadbeef", "reason": "trivial"}]
        return answer

    ws = PagesWorkspace(tmp_path)
    ws.run(FakeWriter(respond=respond))
    payload = ws.pages()
    costs = payload["pages"]["costs"]
    assert [p["claims"] for p in costs["points"]] == [[IDS[1]], [IDS[5]], [IDS[9]]]
    assert costs["left_out"] == []
    report = payload["metadata"]["pages"]["costs"]["report"]
    assert report["calls"] == 2 and any("not main claims" in p for p in report["first_problems"])
    assert any("g-deadbeef" in r and IDS[4] in r for r in report["repairs"])
    assert payload["metadata"]["summary"]["unaccounted"] == 0
    assert set(payload["metadata"]["summary"]["left_out_share"]) == set(PAGES)


def _fix(kind: str, *, edits: Any = (), **accounting: Any) -> dict[str, Any]:
    return {"kind": kind, "why": "synthetic", "edits": [{"old": o, "new": n} for o, n in edits],
            "joins": [], "points": [], "left_out": [], **accounting}


def _ask(ws: PagesWorkspace, *fixes: dict[str, Any]) -> FakeWriter:
    """Step 8 asks the due pages; the update stage answers ``fixes`` for each."""
    update = FakeWriter("fake-update", respond=lambda s, u, t: {"fixes": list(fixes)})
    ws.run(FakeWriter(), update)
    return update


def _accept(ws: PagesWorkspace, page_id: str = "agencies") -> dict[str, Any]:
    return ws.fix_store().accept(page_id)


def test_a_new_claim_that_repeats_a_point_joins_it_and_leaves_the_text_alone(
        ws: PagesWorkspace) -> None:
    before = ws.pages()["pages"]["agencies"]
    _add_new_claim(ws)
    update = _ask(ws, _fix("new_claim", joins=[{"claim": NEW, "to": IDS[0]}]))
    user = _flatten(update.calls[0]["user"])
    assert update.tasks() == ["update:agencies"]
    assert f"<current_points>\n- fact | נקודה {IDS[0]} | {IDS[0]}\n" in user
    assert f"new: {NEW}\n" in user
    assert ws.pages()["pages"]["agencies"] == before  # nothing reaches the page unaccepted
    assert _accept(ws)["finished"]
    after = ws.pages()["pages"]["agencies"]
    assert after["body_md"] == before["body_md"]
    assert after["front_matter"]["generated"] == before["front_matter"]["generated"]
    assert after["points"][0]["claims"] == [IDS[0], NEW] and len(after["points"]) == 3
    assert after["input_fingerprint"] != before["input_fingerprint"]
    third = FakeWriter("fake-update")
    assert ws.run(FakeWriter(), third)["written"] is False and third.calls == []


def test_a_new_claim_that_adds_something_becomes_a_point_worked_in(ws: PagesWorkspace) -> None:
    before = ws.pages()["pages"]["agencies"]["body_md"]
    _add_new_claim(ws)
    sentence = next(line for line in before.splitlines() if line.startswith("משפט על הטענה"))
    point = {"kind": "warning", "statement": f"נקודה {NEW}", "claims": [NEW]}
    _ask(ws, _fix("new_claim", edits=[(sentence, f"{sentence} אזהרה חדשה.[^{NEW}]")],
                  points=[point]))
    _accept(ws)
    page = ws.pages()["pages"]["agencies"]
    assert f"אזהרה חדשה.[^{NEW}]" in page["body_md"]
    assert page["body_md"].replace(f" אזהרה חדשה.[^{NEW}]", "") == before
    assert page["points"][-1] == point


def test_a_removed_claim_leaves_its_point_and_the_emptied_point_goes(ws: PagesWorkspace) -> None:
    payload = ws.assignments()
    payload["assignments"][IDS[8]]["pages"] = []
    ws.write_assignments(payload)
    unmarked = f"משפט על הטענה {IDS[8]}."
    update = _ask(ws, _fix("lost_mark", edits=[(f" {unmarked}", "")]))
    user = _flatten(update.calls[0]["user"])
    points_block = user.split("<current_points>")[1].split("</current_points>")[0]
    assert IDS[8] not in points_block and f"removed: {IDS[8]}" in user
    assert f"sentence that lost a mark: «{unmarked}» (it rests on no claim now)" in user
    assert (f"point gone (its last claim left the page): fact | נקודה {IDS[8]} | {IDS[8]}"
            in user)
    # code's own change is stored at the run (the mark out, every word kept); the model's fix
    # waits for the owner
    stored = ws.pages()["pages"]["agencies"]["body_md"]
    assert EIGHT not in stored and unmarked in stored
    _accept(ws)
    page = ws.pages()["pages"]["agencies"]
    assert [p["claims"] for p in page["points"]] == [[IDS[0]], [IDS[4]]]
    assert unmarked not in page["body_md"]
    report = ws.pages()["metadata"]["pages"]["agencies"]["report"]
    assert report["final_problems"] == [] and report["uncarried"] == 0


def test_a_page_stored_without_points_is_asked_with_none_stored(ws: PagesWorkspace) -> None:
    payload = ws.pages()
    for page in payload["pages"].values():  # as step 8 stored pages before task 27b
        del page["points"], page["left_out"]
    write_json_file(payload, ws.artifact.original)
    claims = ws.claims()
    claims[8]["supporter_count"] += 1
    ws.write_claims(claims)
    update = _ask(ws)
    assert "<current_points>\nnone stored\n</current_points>" in _flatten(update.calls[0]["user"])
    # no fix: the page is stored with the state it was asked about, and kept from then on
    again = FakeWriter("fake-update")
    assert ws.run(FakeWriter(), again, estimate=True, count_tokens=lambda *a: 0)["modes"] == {
        "keep": 4}


def test_the_points_never_change_a_fingerprint(tmp_path: Path) -> None:
    def merged(system: Any, user: Any, task: str) -> dict[str, Any]:
        answer = FakeWriter().complete_json(system, user, task)
        answer["points"] = [{**p, "kind": "common_view"} for p in reversed(answer["points"])]
        return answer

    first, second = PagesWorkspace(tmp_path / "a"), PagesWorkspace(tmp_path / "b")
    first.run()
    second.run(FakeWriter(respond=merged))
    a, b = first.pages(), second.pages()
    assert a["metadata"]["inputs"] == b["metadata"]["inputs"]
    assert all(a["pages"][pid]["points"] != b["pages"][pid]["points"]
               for pid in ("agencies", "costs"))
    assert {pid: p["input_fingerprint"] for pid, p in a["pages"].items()} == {
        pid: p["input_fingerprint"] for pid, p in b["pages"].items()}


def test_the_prompt_version_bump_writes_every_page_anew(ws: PagesWorkspace,
                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    llm, update = FakeWriter(), FakeWriter("fake-update")
    assert ws.run(llm, update)["written"] is False and llm.calls == []
    monkeypatch.setitem(PAGES_CONFIG, "prompt_version", PAGES_CONFIG["prompt_version"] + 1)
    result = ws.run(llm, update)
    assert sorted(llm.tasks()) == sorted(f"write:{pid}" for pid in PAGES) and update.calls == []
    assert result["write"] == 4
