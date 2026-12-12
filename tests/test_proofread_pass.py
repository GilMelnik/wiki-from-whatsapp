"""Step 10, proofreading after the placement check and the owner's moves, with fake models on
the synthetic wiki: one batch of the pages holding text never proofread, the record of what was
proofread, the edited file, what an update, a move or the owner adds, a failed call, and why
nothing else becomes due."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from page_engine.model.checks import sentences
from page_engine.model.sections import LAST, Place
from review_tool.steps import SERVED_STEPS
from step_10_proofread.run import MOVED, run
from step_10_proofread.proofreader import PROOFREAD_CONFIG, prompt_chars
from update_run.estimate import Estimator
from tests.pages_fixtures import IDS, FakeProofreader, FakeWriter, PagesWorkspace
from tests.placement_support import FakePlacer, place
from tests.section_fixtures import SectionWorkspace, request
from tests.site_fixtures import make_page, make_site_plan, run_site
from tests.written_fixtures import WrittenWorkspace, count_tokens, current_body
from utils.json_io import write_json_file
from utils.paths import STEP_10
from utils.reconcile import fingerprint

PAGES = ["agencies", "costs", "clinics", "hospital"]
NEW = "משפט חדש ונוסף."
NEW_EDIT = {"old": "ונוסף", "new": "נוסף", "kind": "grammar", "why": "reads better"}


def edit(old: str, new: str) -> dict[str, str]:
    return {"old": old, "new": new, "kind": "grammar", "why": "reads better"}


def lead(page_id: str) -> str:
    return f"פתיח קצר על הדף {page_id}"


def proofread_lead(page_id: str) -> str:
    return f"פתיחה קצרה לדף {page_id}"


def lead_edit(page_id: str, body: str) -> list[dict[str, str]]:
    return [edit(lead(page_id), proofread_lead(page_id))]


def both_edits(page_id: str, body: str) -> list[dict[str, str]]:
    """An edit of the (already proofread) lead and one of the new sentence."""
    return [edit(proofread_lead(page_id), f"פתיחה לדף {page_id}"), NEW_EDIT]


@pytest.fixture()
def ws(tmp_path: Path) -> WrittenWorkspace:
    return WrittenWorkspace(tmp_path)


def record_path(ws: PagesWorkspace) -> Path:
    return ws.root / "proofread.json"


def proofread(ws: PagesWorkspace, llm: FakeProofreader | None = None, **kwargs: Any
              ) -> dict[str, Any]:
    return run(pages_artifact=ws.artifact, record_path=record_path(ws),
               sources=ws.sources, plan_path=ws.plan_path,
               assignments_path=ws.assignments_path, llm=llm or FakeProofreader(), **kwargs)


def record(ws: WrittenWorkspace) -> dict[str, Any]:
    return json.loads(record_path(ws).read_text(encoding="utf-8"))


def adds(sentence: str) -> Any:
    """A fake ``update`` model that proposes one fix: ``sentence`` added after the last line of
    the page it is given."""

    def respond(system: Any, user: Any, task: str) -> dict[str, Any]:
        last = current_body(user).strip().splitlines()[-1]
        return {"fixes": [{"kind": "new_claim", "why": "synthetic", "joins": [], "points": [],
                           "left_out": [], "edits": [{"old": last, "new": f"{last}\n{sentence}"}]}]}

    return respond


def test_every_page_never_proofread_goes_in_one_batch_into_the_edited_file(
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
    assert ws.pages() == original  # step 8's own file is not touched
    edited = ws.pages(edited=True)
    for page_id, page in edited["pages"].items():
        assert page["body_md"].startswith(f"{proofread_lead(page_id)}.[^")
        assert list(page)[-2:] == ["language_edits", "input_fingerprint"]
        record_ = page["language_edits"]
        assert record_["applied"] == lead_edit(page_id, "") and record_["model"] == "fake-proofread"
        assert record_["sentences"] == sorted({fingerprint(s) for s in sentences(page["body_md"])})
    assert record(ws)["metadata"]["pages_due"] == 4 and record(ws)["left"] == []
    assert record(ws)["pages"]["costs"]["applied"] == 1
    again = FakeProofreader(lead_edit)
    assert proofread(ws, again)["written"] is False and again.pages() == []
    assert proofread(ws, estimate=True)["calls"] == 0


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


def test_a_failed_call_loses_only_its_page_and_the_next_pass_sends_it_again(
        ws: WrittenWorkspace) -> None:
    result = proofread(ws, FakeProofreader(lead_edit, fail={"costs"}))
    assert result["failed"] == ["costs"] and result["left"] == ["costs"]
    costs = ws.pages(edited=True)["pages"]["costs"]
    assert costs["body_md"].startswith(lead("costs")) and "language_edits" not in costs
    assert record(ws)["pages"]["costs"]["failed"]
    second = FakeProofreader(lead_edit)
    proofread(ws, second)
    assert second.batches == [["costs"]]
    assert ws.pages(edited=True)["pages"]["costs"]["body_md"].startswith(proofread_lead("costs"))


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
    assert agencies["body_md"].startswith(lead("agencies"))
    assert agencies["body_md"].endswith("תוספת של הבעלים.\n")


def test_a_sentence_the_owner_typed_is_proofread_alone_on_the_next_pass(
        ws: WrittenWorkspace) -> None:
    proofread(ws, FakeProofreader(lead_edit))
    payload = ws.pages(edited=True)
    payload["pages"]["clinics"]["body_md"] += f"{NEW}\n"
    ws.write_edited(payload)
    fake = FakeProofreader(both_edits)
    proofread(ws, fake)
    assert fake.batches == [["clinics"]]
    clinics = ws.pages(edited=True)["pages"]["clinics"]
    assert clinics["body_md"].startswith(proofread_lead("clinics"))  # frozen
    assert clinics["body_md"].endswith("משפט חדש נוסף.\n")
    assert clinics["language_edits"]["applied"] == [NEW_EDIT]
    assert clinics["language_edits"]["dropped"] == {"frozen": 1}


def test_step_8_keeps_the_proofread_text_and_an_accepted_fix_sends_only_its_new_sentence(
        ws: WrittenWorkspace) -> None:
    proofread(ws, FakeProofreader(lead_edit))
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
    assert ws.pages(edited=True)["pages"]["costs"]["body_md"].startswith(proofread_lead("costs"))
    claims = ws.claims()
    claims[0]["supporter_count"] += 1  # agencies changes: an update
    ws.write_claims(claims)
    assert ws.run(update_llm=FakeWriter("fake-update", respond=adds(NEW)))["fixes"] == 1
    assert ws.fix_store().accept("agencies")["finished"]  # stored by the owner's accept
    agencies = ws.pages()["pages"]["agencies"]
    assert agencies["body_md"].startswith(proofread_lead("agencies"))  # from the effective text
    assert agencies["language_edits"]["applied"] == lead_edit("agencies", "")  # carried over
    fake = FakeProofreader(both_edits)
    proofread(ws, fake)
    assert fake.batches == [["agencies"]]
    page = ws.pages(edited=True)["pages"]["agencies"]
    assert page["body_md"].startswith(proofread_lead("agencies"))
    assert page["body_md"].endswith("משפט חדש נוסף.\n")
    assert page["language_edits"]["applied"] == [NEW_EDIT]


def placement(ws: PagesWorkspace, llm: FakePlacer | None = None, **kwargs: Any) -> dict[str, Any]:
    return place(ws.root, ws.artifact, ws.plan_path, llm, **kwargs)


def test_proofreading_makes_no_page_due_for_the_placement_check(ws: WrittenWorkspace) -> None:
    placement(ws)
    assert placement(ws, estimate=True)["calls"] == 0
    proofread(ws, FakeProofreader(lead_edit))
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
    move touched for fixes; here none), step 10 proofreads: the editor reads the moved text on
    the page it reached, and neither the move nor the proofreading makes the placement check
    due."""
    ws = SectionWorkspace(tmp_path)
    ws.step_9()
    ws.move(request("clinics", "תורים", "hospital", Place(LAST)))
    assert ws.step_9(estimate=True)["calls"] == 0
    assert sorted(ws.step_9()["update_calls"]) == ["update:clinics", "update:hospital"]
    fake = FakeProofreader(lambda page_id, body: [edit("משפט על תורים", "משפט על התורים")]
                           if page_id == "hospital" else [])
    proofread(ws, fake)
    assert fake.batches == [PAGES]
    assert "משפט על התורים" in ws.pages(edited=True)["pages"]["hospital"]["body_md"]
    assert "תורים" not in ws.pages(edited=True)["pages"]["clinics"]["body_md"]
    assert ws.step_9(estimate=True)["calls"] == 0


def test_the_estimate_prices_proofreading_as_its_own_step(ws: WrittenWorkspace) -> None:
    estimator = Estimator(lambda step: lambda **kwargs: proofread(ws, **kwargs))
    first = estimator(SERVED_STEPS.step(STEP_10))
    assert first.paid_calls == 4 and first.usd > 0 and "4 pages" in first.what
    proofread(ws, FakeProofreader(lead_edit))
    after = estimator(SERVED_STEPS.step(STEP_10))
    assert after.paid_calls == 0 and after.usd == 0 and after.what.startswith("no call")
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
    estimate = proofread(ws, estimate=True, fixes_path=ws.fixes_path)
    assert estimate["waiting_for_fixes"] == ["agencies"] and estimate["calls"] == 3
    assert "agencies" not in [row["page"] for row in estimate["estimate"]]
    estimator = Estimator(lambda step: lambda **kwargs: proofread(
        ws, fixes_path=ws.fixes_path, **kwargs))
    assert "1 pages wait for the owner's decisions" in estimator(SERVED_STEPS.step(STEP_10)).what
    before = ws.pages()["pages"]["agencies"]["body_md"]
    fake = FakeProofreader(lead_edit)
    with caplog.at_level("INFO"):
        result = proofread(ws, fake, fixes_path=ws.fixes_path)
    assert fake.batches == [["costs", "clinics", "hospital"]]
    assert result["waiting_for_fixes"] == ["agencies"] and result["left"] == ["agencies"]
    assert ws.pages(edited=True)["pages"]["agencies"]["body_md"] == before
    assert "agencies" not in record(ws)["pages"] and record(ws)["left"] == ["agencies"]
    assert any("agencies: its fixes wait" in r.message for r in caplog.records)
    assert ws.fix_store().reject("agencies")["finished"]  # no fix waits any more
    second = FakeProofreader(lead_edit)
    result = proofread(ws, second, fixes_path=ws.fixes_path)
    assert second.batches == [["agencies"]] and result["waiting_for_fixes"] == []
    assert ws.pages(edited=True)["pages"]["agencies"]["body_md"].startswith(proofread_lead("agencies"))
