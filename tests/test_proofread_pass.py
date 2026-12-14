"""Step 10, proofreading after the placement check and the owner's moves, with fake models on
the synthetic wiki: one batch of the pages holding text never proofread, edits PROPOSED and no
text changed (task 106), the request unchanged, what waits and what is sent again, a failed
call, what an update, a move or the owner adds, and why nothing else becomes due."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from page_engine.fixes.fixes_file import (
    language_edits,
    proposed,
    proposed_language,
    read_fixes,
    summary,
)
from page_engine.fixes.language import PROOFREAD_CONFIG
from page_engine.model.checks import sentences
from page_engine.model.sections import LAST, Place
from page_engine.runs.fix_store import FixStore
from page_engine.runs.language_store import LANGUAGE_EDITS
from review_tool.steps import SERVED_STEPS
from step_10_proofread.proofreader import prompt_chars
from step_10_proofread.run import MOVED, run
from tests.pages_fixtures import IDS, FakeProofreader, FakeWriter, PagesWorkspace
from tests.placement_support import FakePlacer, place
from tests.section_fixtures import SectionWorkspace, request
from tests.site_fixtures import make_page, make_site_plan, run_site
from tests.written_fixtures import WrittenWorkspace, count_tokens, current_body
from update_run.estimate import Estimator
from utils.json_io import write_json_file
from utils.paths import STEP_10
from utils.reconcile import fingerprint

PAGES = ["agencies", "costs", "clinics", "hospital"]
NEW = "משפט חדש ונוסף."
NEW_EDIT = {"old": "ונוסף", "new": "נוסף", "kind": "grammar", "why": "reads better"}
# sha256 of [system, user, schema] of each page's request on the synthetic wiki. Recorded with
# the code before task 106 (8892faa) and taken again on 2026-12-12 for the one line the owner
# approved in the editor's instructions (a general word that stands in for something specific),
# and on 2026-12-13 for the wording the owner approved after deciding the first three pages'
# edits (what to leave alone, what is worth an edit): apart from those the request must not
# change by one byte.
RECORDED = {
    "agencies": "afdf5a20f53b35a88485e3a368cd97a47e5a854f49e60588202fb305c41911ec",
    "costs": "2d6476a5b416072bb158fab3eb25bd47c702bc4adaea4b0593597afb8bec6920",
    "clinics": "b725894ef23b6966c3077683ce4421ada5ac26f4cc9475e7e333ff2d5f852e06",
    "hospital": "71c08f60526ac72455aa8d005049a086667c742ec54c14ee7a50df3d87f1c969",
}


def edit(old: str, new: str) -> dict[str, str]:
    return {"old": old, "new": new, "kind": "grammar", "why": "reads better"}


def lead(page_id: str) -> str:
    return f"פתיח קצר על הדף {page_id}"


def proofread_lead(page_id: str) -> str:
    return f"פתיחה קצרה לדף {page_id}"


def lead_edit(page_id: str, body: str) -> list[dict[str, str]]:
    return [edit(lead(page_id), proofread_lead(page_id))]


def lead_and_new(page_id: str, body: str) -> list[dict[str, str]]:
    return [*lead_edit(page_id, body), NEW_EDIT]


@pytest.fixture()
def ws(tmp_path: Path) -> WrittenWorkspace:
    return WrittenWorkspace(tmp_path)


def record_path(ws: PagesWorkspace) -> Path:
    return ws.root / "proofread.json"


def proofread(ws: PagesWorkspace, llm: FakeProofreader | None = None, **kwargs: Any
              ) -> dict[str, Any]:
    return run(**ws.step_record(10), pages_artifact=ws.artifact, record_path=record_path(ws),
               sources=ws.sources, plan_path=ws.plan_path, fixes_path=ws.fixes_path,
               assignments_path=ws.assignments_path, llm=llm or FakeProofreader(), **kwargs)


def record(ws: WrittenWorkspace) -> dict[str, Any]:
    return json.loads(record_path(ws).read_text(encoding="utf-8"))


def language(ws: PagesWorkspace) -> FixStore:
    return ws.fix_store(LANGUAGE_EDITS)


def adds(sentence: str) -> Any:
    """A fake ``update`` model that proposes one fix: ``sentence`` added after the last line of
    the page it is given."""

    def respond(system: Any, user: Any, task: str) -> dict[str, Any]:
        last = current_body(user).strip().splitlines()[-1]
        return {"fixes": [{"kind": "new_claim", "why": "synthetic", "joins": [], "points": [],
                           "left_out": [], "edits": [{"old": last, "new": f"{last}\n{sentence}"}]}]}

    return respond


def test_every_page_never_proofread_goes_in_one_batch_and_its_edits_are_proposed(
        ws: WrittenWorkspace) -> None:
    original = ws.pages()
    estimate = proofread(ws, estimate=True)
    assert estimate["calls"] == 4 and not record_path(ws).exists()
    assert estimate["estimate"] == [
        {"page": pid, "chars": prompt_chars(len(original["pages"][pid]["body_md"])),
         "new_sentences": len(sentences(original["pages"][pid]["body_md"]))} for pid in PAGES]
    fake = FakeProofreader(lead_edit)
    result = proofread(ws, fake)
    assert fake.batches == [PAGES] and fake.calls == []
    assert (result["proofread"], result["language_edits"], result["left"]) == (4, 4, [])
    assert (result["review_waiting"], result["waiting_for_language"]) == (4, PAGES)
    assert ws.pages() == original  # step 8's own file is not touched
    for page_id, page in ws.pages(edited=True)["pages"].items():
        assert page["body_md"] == original["pages"][page_id]["body_md"]  # no text changed
        assert list(page)[-2:] == ["language_edits", "input_fingerprint"]
        record_ = page["language_edits"]
        assert record_ == {"model": "fake-proofread", "applied": [], "dropped": {},
                           "sentences": record_["sentences"]}
        pending = sentences(page["body_md"])[0]  # the lead, which the edit stands in
        assert record_["sentences"] == sorted(
            {fingerprint(s) for s in sentences(page["body_md"])} - {fingerprint(pending)})
    fixes = read_fixes(ws.fixes_path)
    (proposal,) = language_edits(fixes, "costs")
    lead_sentence = sentences(original["pages"]["costs"]["body_md"])[0]
    assert proposal == {"id": "costs:L1.1", "ask": 1, **lead_edit("costs", "")[0],
                        "warning": None, "sentences": [fingerprint(lead_sentence)],
                        "status": "proposed", "problem": "", "decided_at": None}
    ask = fixes["pages"]["costs"]["language"]["asks"][0]
    assert {key: ask[key] for key in ("ask", "model", "edits", "dropped")} == {
        "ask": 1, "model": "fake-proofread", "edits": 1, "dropped": {}}
    assert fixes["metadata"]["summary"]["language"] == {
        "asks": 4, "proposed": 4, "accepted": 0, "rejected": 0, "waiting_edits": 4,
        "waiting_pages": 4}
    assert record(ws)["pages"]["costs"] == {"new_sentences": ask["new_sentences"], "proposed": 1,
                                            "dropped": {}}
    assert record(ws)["metadata"]["waiting_pages"] == 4 and record(ws)["left"] == []
    # the proposals wait for the owner: nothing is sent again
    again = FakeProofreader(lead_edit)
    assert proofread(ws, again)["written"] is False and again.pages() == []
    assert proofread(ws, estimate=True)["calls"] == 0


def test_the_request_is_the_one_sent_before_proposals(ws: WrittenWorkspace) -> None:
    class Recording(FakeProofreader):
        def __init__(self) -> None:
            super().__init__()
            self.seen: dict[str, str] = {}

        def complete_batch_json(self, requests: Any) -> dict[str, Any]:
            for request_ in requests:
                self.seen[request_.request_id] = hashlib.sha256(json.dumps(
                    [request_.system, request_.user, request_.response_schema],
                    ensure_ascii=False, sort_keys=True).encode()).hexdigest()
            return super().complete_batch_json(requests)

    fake = Recording()
    proofread(ws, fake)
    assert fake.seen == RECORDED


def test_only_and_sync_and_an_unknown_page(ws: WrittenWorkspace) -> None:
    fake = FakeProofreader(lead_edit)
    proofread(ws, fake, only=["costs"], use_batch=False)
    assert fake.calls == ["costs"] and fake.batches == []
    assert record(ws)["left"] == ["agencies", "clinics", "hospital"]
    with pytest.raises(ValueError, match="nope"):
        proofread(ws, only=["nope"])


def test_proofreading_off_does_nothing(ws: WrittenWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(PROOFREAD_CONFIG, "enabled", False)
    fake = FakeProofreader(lead_edit)
    assert proofread(ws, fake)["written"] is False and fake.pages() == []
    assert not ws.artifact.edited.exists() and not record_path(ws).exists()
    assert not ws.fixes_path.exists()


def test_a_failed_call_loses_only_its_page_and_the_next_pass_sends_it_again(
        ws: WrittenWorkspace) -> None:
    result = proofread(ws, FakeProofreader(lead_edit, fail={"costs"}))
    assert result["failed"] == ["costs"] and result["left"] == ["costs"]
    assert "language_edits" not in ws.pages(edited=True)["pages"]["costs"]
    assert record(ws)["pages"]["costs"]["failed"]
    assert language_edits(read_fixes(ws.fixes_path), "costs") == []
    second = FakeProofreader(lead_edit)
    proofread(ws, second)
    assert second.batches == [["costs"]]
    assert [e["id"] for e in proposed_language(read_fixes(ws.fixes_path), "costs")] == [
        "costs:L1.1"]


def test_a_page_changed_while_the_editor_read_it_is_left_for_the_next_pass(
        ws: WrittenWorkspace) -> None:
    def owner_edits_meanwhile(page_id: str, body: str) -> list[dict[str, str]]:
        if page_id == "agencies":
            payload = ws.pages()
            payload["pages"]["agencies"]["body_md"] += "תוספת של הבעלים.\n"
            ws.write_edited(payload)
        return lead_edit(page_id, body)

    result = proofread(ws, FakeProofreader(owner_edits_meanwhile))
    assert result["failed"] == ["agencies"] and record(ws)["pages"]["agencies"]["failed"] == MOVED
    agencies = ws.pages(edited=True)["pages"]["agencies"]
    assert agencies["body_md"].endswith("תוספת של הבעלים.\n") and "language_edits" not in agencies
    assert language_edits(read_fixes(ws.fixes_path), "agencies") == []


def test_a_page_with_new_text_is_sent_again_and_its_waiting_edits_are_dropped(
        ws: WrittenWorkspace) -> None:
    proofread(ws, FakeProofreader(lead_edit))
    language(ws).reject("costs")  # decided: stays as history
    payload = ws.pages(edited=True)
    for page_id in ("clinics", "costs"):
        payload["pages"][page_id]["body_md"] += f"{NEW}\n"
    ws.write_edited(payload)
    fake = FakeProofreader(lead_and_new)
    result = proofread(ws, fake)
    assert fake.batches == [["costs", "clinics"]] and result["review_waiting"] == 4
    fixes = read_fixes(ws.fixes_path)
    # clinics: its waiting edit is dropped, the new request proposes for the lead and NEW
    assert [(e["id"], e["status"]) for e in language_edits(fixes, "clinics")] == [
        ("clinics:L2.1", "proposed"), ("clinics:L2.2", "proposed")]
    # costs: its rejected lead is proofread (frozen): only NEW is proposed
    assert [(e["id"], e["status"]) for e in language_edits(fixes, "costs")] == [
        ("costs:L1.1", "rejected"), ("costs:L2.1", "proposed")]
    assert fixes["pages"]["costs"]["language"]["asks"][1]["dropped"] == {"frozen": 1}
    assert len(fixes["pages"]["clinics"]["language"]["asks"]) == 2


def test_step_8_keeps_the_proofread_text_and_an_accepted_fix_sends_only_its_new_sentence(
        ws: WrittenWorkspace) -> None:
    proofread(ws, FakeProofreader(lead_edit))
    for page_id in PAGES:
        assert language(ws).accept(page_id)["finished"]
    edited = ws.pages(edited=True)["pages"]["costs"]
    assert edited["front_matter"]["summary"] == f"{proofread_lead('costs')}."  # its lead again
    writer = FakeWriter()
    # The proofread summary reaches step 8's own file (front matter only, no call), once.
    first = ws.run(llm=writer)
    assert first["written"] is True and first["kept"] == 4 and writer.calls == []
    assert ws.pages()["pages"]["costs"]["front_matter"] == edited["front_matter"]
    assert ws.pages()["pages"]["costs"]["body_md"].startswith(lead("costs"))  # its own body
    assert ws.run(llm=writer)["written"] is False and writer.calls == []
    assert ws.run(estimate=True, count_tokens=count_tokens)["estimate"] == []
    claims = ws.claims()
    claims[0]["supporter_count"] += 1  # agencies changes: an update
    ws.write_claims(claims)
    assert ws.run(update_llm=FakeWriter("fake-update", respond=adds(NEW)))["fixes"] == 1
    assert ws.fix_store().accept("agencies")["finished"]  # stored by the owner's accept
    agencies = ws.pages()["pages"]["agencies"]
    assert agencies["body_md"].startswith(proofread_lead("agencies"))  # from the effective text
    assert agencies["language_edits"]["applied"] == lead_edit("agencies", "")  # carried over
    fake = FakeProofreader(lambda page_id, body: [
        edit(proofread_lead(page_id), f"פתיחה לדף {page_id}"), NEW_EDIT])
    proofread(ws, fake)
    assert fake.batches == [["agencies"]]
    fixes = read_fixes(ws.fixes_path)
    assert [e["old"] for e in proposed_language(fixes, "agencies")] == ["ונוסף"]
    assert fixes["pages"]["agencies"]["language"]["asks"][1]["dropped"] == {"frozen": 1}


def placement(ws: PagesWorkspace, llm: FakePlacer | None = None, **kwargs: Any) -> dict[str, Any]:
    return place(ws.root, ws.artifact, ws.plan_path, llm, **kwargs)


def test_proofreading_makes_no_page_due_for_the_placement_check(ws: WrittenWorkspace) -> None:
    placement(ws)
    assert placement(ws, estimate=True)["calls"] == 0
    proofread(ws, FakeProofreader(lead_edit))
    language(ws).accept("costs")
    assert placement(ws, estimate=True)["calls"] == 0
    placer = FakePlacer()
    assert placement(ws, placer)["calls"] == 0 and placer.requests == []
    payload = ws.pages(edited=True)
    payload["pages"]["costs"]["body_md"] += "תוספת של הבעלים.\n"  # a hand fix: no new claim
    ws.write_edited(payload)
    assert placement(ws, estimate=True)["calls"] == 0
    payload["pages"]["costs"]["body_md"] += f"משפט על טענה חדשה.[^{IDS[11]}]\n"  # a new claim
    ws.write_edited(payload)
    assert placement(ws, estimate=True)["pages_due"] == 1


def test_the_new_order_check_move_then_proofread(tmp_path: Path) -> None:
    """Step 8 writes, step 9 checks, the owner moves, step 9 runs again (it asks the pages the
    move touched for fixes; here none), step 10 proposes and the owner accepts: the editor
    reads the moved text on the page it reached, and neither the move nor the proofreading
    makes the placement check due."""
    ws = SectionWorkspace(tmp_path)
    ws.step_9()
    ws.move(request("clinics", "תורים", "hospital", Place(LAST)))
    assert ws.step_9(estimate=True)["calls"] == 0
    assert sorted(ws.step_9()["update_calls"]) == ["update:clinics", "update:hospital"]
    fake = FakeProofreader(lambda page_id, body: [edit("משפט על תורים", "משפט על התורים")]
                           if page_id == "hospital" else [])
    proofread(ws, fake)
    assert fake.batches == [PAGES]
    assert FixStore(ws.mover(), LANGUAGE_EDITS).accept("hospital")["accepted"] == [
        "hospital:L1.1"]
    assert "משפט על התורים" in ws.pages(edited=True)["pages"]["hospital"]["body_md"]
    assert "תורים" not in ws.pages(edited=True)["pages"]["clinics"]["body_md"]
    assert ws.step_9(estimate=True)["calls"] == 0


def test_the_estimate_prices_proofreading_as_its_own_step(ws: WrittenWorkspace) -> None:
    estimator = Estimator(lambda step: lambda **kwargs: proofread(ws, **kwargs))
    first = estimator(SERVED_STEPS.step(STEP_10))
    assert first.paid_calls == 4 and first.usd > 0 and "4 pages" in first.what
    proofread(ws, FakeProofreader(lead_edit))
    after = estimator(SERVED_STEPS.step(STEP_10))
    assert after.paid_calls == 0 and after.usd == 0
    assert after.what == "no call: 4 pages wait for the owner's decisions on their language edits"
    for page_id in PAGES:
        language(ws).reject(page_id)
    assert estimator(SERVED_STEPS.step(STEP_10)).what == (
        "no call: no page holds text that was never proofread")
    write_json_file(ws.pages(), ws.artifact.edited)  # a rewrite of every page (no record)
    assert estimator(SERVED_STEPS.step(STEP_10)).paid_calls == 4


def test_the_site_names_the_pages_holding_text_never_proofread(
        tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    plan = make_site_plan()
    body = f"פתיח.\n\nמשפט אחד.[^{IDS[1]}]\n"
    done = make_page(plan, "costs", body)
    done["language_edits"] = {"model": "m", "applied": [], "dropped": {},
                              "sentences": sorted(fingerprint(s) for s in sentences(body))}
    pages = {"agencies": make_page(plan, "agencies", body), "costs": done}
    with caplog.at_level("WARNING"):
        result = run_site(tmp_path, plan, pages)
    assert result["unproofread"] == ["agencies"] and result["published"] == 2
    assert any("never proofread" in r.message and "agencies" in r.message for r in caplog.records)
    monkeypatch.setitem(PROOFREAD_CONFIG, "enabled", False)
    assert run_site(tmp_path, plan, pages)["unproofread"] == []


def test_a_page_whose_fixes_wait_is_left_alone_until_they_are_decided(
        ws: WrittenWorkspace, caplog: pytest.LogCaptureFixture) -> None:
    claims = ws.claims()
    claims[0]["supporter_count"] += 1  # agencies changes: an update proposes a fix
    ws.write_claims(claims)
    assert ws.run(update_llm=FakeWriter("fake-update", respond=adds(NEW)))["fixes"] == 1
    estimate = proofread(ws, estimate=True)
    assert estimate["waiting_for_fixes"] == ["agencies"] and estimate["calls"] == 3
    assert "agencies" not in [row["page"] for row in estimate["estimate"]]
    estimator = Estimator(lambda step: lambda **kwargs: proofread(ws, **kwargs))
    assert "1 pages wait for the owner's decisions" in estimator(SERVED_STEPS.step(STEP_10)).what
    before = ws.pages()["pages"]["agencies"]["body_md"]
    fake = FakeProofreader(lead_edit)
    with caplog.at_level("INFO"):
        result = proofread(ws, fake)
    assert fake.batches == [["costs", "clinics", "hospital"]]
    assert result["waiting_for_fixes"] == ["agencies"] and result["left"] == ["agencies"]
    assert ws.pages(edited=True)["pages"]["agencies"]["body_md"] == before
    assert "agencies" not in record(ws)["pages"] and record(ws)["left"] == ["agencies"]
    assert any("agencies: its fixes wait" in r.message for r in caplog.records)
    assert ws.fix_store().reject("agencies")["finished"]  # no fix waits any more
    second = FakeProofreader(lead_edit)
    result = proofread(ws, second)
    assert second.batches == [["agencies"]] and result["waiting_for_fixes"] == []
    assert [e["id"] for e in proposed_language(read_fixes(ws.fixes_path), "agencies")] == [
        "agencies:L1.1"]


def test_a_content_ask_drops_the_waiting_language_edits_and_nothing_else_sees_them(
        ws: WrittenWorkspace) -> None:
    proofread(ws, FakeProofreader(lead_edit))
    fixes = read_fixes(ws.fixes_path)
    # the planner, its WAITING and the content counts do not see language proposals
    assert summary(fixes) == {"asks": 0, "proposed": 0, "accepted": 0, "rejected": 0,
                              "waiting_fixes": 0, "waiting_pages": 0}
    assert not any(proposed(fixes, page_id) for page_id in PAGES)
    writer = FakeWriter()
    stored = ws.run(llm=writer)
    assert writer.calls == [] and stored["review_waiting"] == 0 and stored["waiting"] == 0
    claims = ws.claims()
    claims[0]["supporter_count"] += 1  # agencies changes: step 8 asks it for fixes
    ws.write_claims(claims)
    assert ws.run(update_llm=FakeWriter("fake-update", respond=adds(NEW)))["fixes"] == 1
    fixes = read_fixes(ws.fixes_path)
    assert proposed_language(fixes, "agencies") == [] and language_edits(fixes, "agencies") == []
    assert [len(proposed_language(fixes, pid)) for pid in PAGES[1:]] == [1, 1, 1]
    assert summary(fixes)["waiting_fixes"] == 1
    # once its fix is decided, step 10 reads the page's unproofread lead again
    ws.fix_store().reject("agencies")
    fake = FakeProofreader(lead_edit)
    proofread(ws, fake)
    assert fake.batches == [["agencies"]]
    assert [e["id"] for e in proposed_language(read_fixes(ws.fixes_path), "agencies")] == [
        "agencies:L2.1"]
