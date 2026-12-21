"""Step 9 asks the pages a section move touched for fixes (task 105), on synthetic pages.

``SectionWorkspace``: four written pages (agencies, costs, clinics, hospital); ``MOVE`` takes
the section «תשלומים» from costs to clinics. The update stage is a fake (``fixes_support``).
Nothing here comes from real data.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

import page_engine.runs.run_guard as run_guard
import step_9_review.run as step_9_run
import utils.reconcile as reconcile
from page_engine.fixes.ask import FixAsker
from page_engine.fixes.fixes_file import read_fixes
from page_engine.model.inputs import WRITE_CONFIG
from page_engine.runs.engine import ask_updates, estimate_run, store_pages
from page_engine.runs.page_files import PageFiles
from page_engine.runs.page_run import PageRun
from page_engine.runs.planner import CLAIMS, MOVES, UPDATE, WRITE, Job
from step_8_write_pages.run import run as step_8_run
from step_9_review.embed import NOTHING_ASKED
from tests.fixes_support import (
    MOVE,
    SHORTER,
    TOR,
    edit_fix,
    fake_update,
    place_claim,
    step_8,
    step_9_moves,
)
from tests.pages_fixtures import IDS, FakeWriter
from tests.placement_support import place
from tests.section_fixtures import SectionWorkspace
from utils.file_lock import file_lock
from utils.llm_client import CacheSegment, _flatten
from utils.model_prices import stage_model
from utils.paths import resolve
from utils.token_counters import CharTokenCounter

LOGGER = logging.getLogger(__name__)
MOVED = ["clinics", "costs"]  # the pages MOVE touches


@pytest.fixture()
def ws(tmp_path: Path) -> SectionWorkspace:
    return SectionWorkspace(tmp_path)


def planned(ws: SectionWorkspace) -> PageRun:
    """The run over every page as step 8 plans it, and as step 8 planned it before task 105."""
    files = ws.page_files()
    wiki = files.load()
    return files.runner(wiki, wiki.corpus)[0]


def stored(ws: SectionWorkspace) -> dict[str, Any]:
    """The pages file as JSON, and the fixes file."""
    return {"pages": ws.pages(), "fixes": read_fixes(ws.fixes_path)}


def without_times(value: Any) -> Any:
    """``value`` without its timestamps (``at``, ``generated_at``, a page's ``stale_after``,
    which is worked out from ``at``) and run metadata."""
    if isinstance(value, dict):
        return {key: without_times(item) for key, item in value.items()
                if key not in ("at", "generated_at", "stale_after", "git_commit", "run", "batch")}
    if isinstance(value, list):
        return [without_times(item) for item in value]
    return value


def requests_of(update: FakeWriter) -> list[tuple[str, str, Any, Any, str]]:
    """Every request the fake update stage got, sorted: (task, system, user segments, schema,
    the flattened user text)."""
    return sorted((call["task"], call["system"], repr(call["user"]), call["schema"],
                   _flatten(call["user"])) for call in update.calls)


# ---------------------------------------------------------------------- who asks which page


def test_each_step_asks_the_pages_due_for_its_own_reason(ws: SectionWorkspace) -> None:
    ws.move(MOVE)
    place_claim(ws, 11, "agencies")
    run = planned(ws)
    assert [job.page_id for job in run.asked_for(CLAIMS)] == ["agencies"]
    assert [job.page_id for job in run.asked_for(MOVES)] == ["costs", "clinics"]
    _, update = step_8(ws)
    assert update.tasks() == ["update:agencies"]
    _, update = step_9_moves(ws)
    assert sorted(update.tasks()) == ["update:clinics", "update:costs"]
    assert step_9_moves(ws)[1].calls == []
    # no fix told claim 11: step 8 asks agencies about it again, and nothing else
    assert step_8(ws)[1].tasks() == ["update:agencies"]


@pytest.mark.parametrize("first", ["step 8", "step 9"])
def test_a_page_due_for_claims_and_moves_is_asked_once_about_both(ws: SectionWorkspace,
                                                                  first: str) -> None:
    ws.move(MOVE)
    place_claim(ws, 11, "clinics")  # clinics: a new claim and an arrived section
    assert [job.page_id for job in planned(ws).asked_for(CLAIMS)] == ["clinics"]
    told = {"clinics": [edit_fix(TOR, TOR + f" עוד.[^{IDS[11]}]", "new_claim",
                                 points=[{"kind": "fact", "statement": "עוד",
                                          "claims": [IDS[11]]}])]}
    asked: list[str] = []
    if first == "step 8":
        assert step_8(ws, told, asked=asked)[1].tasks() == ["update:clinics"]
        assert step_9_moves(ws)[1].tasks() == ["update:costs"]
    else:
        assert sorted(step_9_moves(ws, told, asked=asked)[1].tasks()) == ["update:clinics",
                                                                         "update:costs"]
        assert step_8(ws)[1].calls == []
    user = next(text for text in asked if "id: clinics" in text)
    assert f"new: {IDS[11]}" in user and any(line.startswith("arrived:")
                                             for line in user.splitlines())
    [ask] = read_fixes(ws.fixes_path)["pages"]["clinics"]["asks"]
    assert ask["reasons"] == [CLAIMS, MOVES] and ask["moves"] == [1]
    assert step_8(ws)[1].calls == [] and step_9_moves(ws)[1].calls == []


# ------------------------------------------------------------ an ask is the same whoever asks


def ask_as_step_8_did(ws: SectionWorkspace, update: FakeWriter) -> None:
    """The update half of step 8's run before task 105 (``d02df82``): every ``update`` job of
    the whole plan asked, and the run stored with the moves log as an input."""
    files = ws.page_files()
    wiki = files.load()
    run = files.runner(wiki, wiki.corpus)[0]
    ask_updates(run, FixAsker(update, LOGGER), [job for job in run.jobs if job.mode == UPDATE],
                batch=False)
    store_pages(run, {}, artifact=ws.artifact, previous=wiki.previous, effective=wiki.effective,
                inputs=[*wiki.corpus.sources.values(), ws.moves_path], rebuild=False,
                fixes_path=ws.fixes_path, models={"write": files.model, "update": update.model},
                batch=False)


def test_step_9_sends_the_requests_step_8_sent_and_stores_the_same_asks(tmp_path: Path) -> None:
    answers = {"clinics": [edit_fix(TOR, SHORTER)]}
    before, after = SectionWorkspace(tmp_path / "before"), SectionWorkspace(tmp_path / "after")
    for ws in (before, after):
        ws.move(MOVE)
    old = fake_update(answers, None)
    ask_as_step_8_did(before, old)
    _, new = step_9_moves(after, answers)
    assert sorted(old.tasks()) == sorted(new.tasks()) == ["update:clinics", "update:costs"]
    # same system, same user segments, same schema: the same cache key
    assert [request[:4] for request in requests_of(old)] == [
        request[:4] for request in requests_of(new)]
    assert without_times(read_fixes(before.fixes_path)["pages"]) == without_times(
        read_fixes(after.fixes_path)["pages"])
    old_pages, new_pages = before.pages(), after.pages()
    for page_id in MOVED:
        assert without_times(old_pages["pages"][page_id]) == without_times(
            new_pages["pages"][page_id])
        assert (old_pages["metadata"]["pages"][page_id]
                == new_pages["metadata"]["pages"][page_id])
        assert (old_pages["metadata"]["inputs"][page_id]
                == new_pages["metadata"]["inputs"][page_id])


def test_step_9_asks_through_the_batch_api_when_the_update_stage_has_one(
        ws: SectionWorkspace) -> None:
    ws.move(MOVE)
    update = FakeWriter("fake-update", batch=True)
    result = place(ws.root, ws.artifact, ws.plan_path, files=ws.page_files(), update_llm=update,
                   assignments_path=resolve(ws.assignments_artifact))
    assert [sorted(batch) for batch in update.batches] == [["update:clinics", "update:costs"]]
    assert result["moves"]["asked"] == 2 and result["review_waiting"] == 0


# --------------------------------------------------------------------------------- the risks


def test_step_9_plans_with_the_write_stage_model(ws: SectionWorkspace,
                                                 monkeypatch: pytest.MonkeyPatch,
                                                 caplog: pytest.LogCaptureFixture) -> None:
    """With any other model every page looks as if its writer changed: it is due for a full
    write, and step 9 would silently ask nothing."""
    seen: list[PageFiles] = []
    real = step_9_run.MovesEmbed

    def recording(files: PageFiles, *args: Any, **kwargs: Any) -> Any:
        seen.append(files)
        return real(files, *args, **kwargs)

    monkeypatch.setattr(step_9_run, "MovesEmbed", recording)
    step_9_run.run(path=ws.root / "placement.json", pages_artifact=ws.artifact,
                   plan_path=ws.plan_path, suggestions_path=ws.root / "suggestions.json",
                   estimate=True, count_tokens=lambda *args: 0)
    assert seen[0].model == stage_model(WRITE_CONFIG["stage"])  # step 8's default writer
    ws.move(MOVE)
    other = PageFiles(pages=ws.artifact, assignments=ws.assignments_artifact,
                      sources=ws.sources, plan_path=ws.plan_path, model="another-model",
                      moves=ws.moves_path, fixes=ws.fixes_path)
    update = FakeWriter("fake-update")
    with caplog.at_level(logging.WARNING):
        result = place(ws.root, ws.artifact, ws.plan_path, files=other, update_llm=update,
                       use_batch=False)
    assert update.calls == [] and result["moves"] == NOTHING_ASKED
    assert "Step 8 is to write these pages in full" in caplog.text
    assert sorted(step_9_moves(ws)[1].tasks()) == ["update:clinics", "update:costs"]


@contextmanager
def recorded_locks(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """The files whose lock the pages' store takes, in order."""
    taken: list[str] = []

    @contextmanager
    def recording(path: Path, **kwargs: Any) -> Iterator[None]:
        taken.append(path.name)
        with file_lock(path, **kwargs):
            yield

    with monkeypatch.context() as patch:
        patch.setattr(run_guard, "file_lock", recording)
        patch.setattr(reconcile, "file_lock", recording)
        yield taken


def test_step_9_takes_the_fixes_lock_then_the_pages_locks_as_step_8_does(
        ws: SectionWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    ws.move(MOVE)
    ws.edit_page("agencies", "פתיח על סוכנויות.", "פתיח ערוך על סוכנויות.")
    with recorded_locks(monkeypatch) as by_step_9:
        step_9_moves(ws, {"clinics": [edit_fix(TOR, SHORTER)]})
    place_claim(ws, 11, "agencies")
    with recorded_locks(monkeypatch) as by_step_8:
        step_8(ws)
    fixes, pages = ws.fixes_path.name, [ws.artifact.original.name, ws.artifact.edited.name]
    embed, check = by_step_9[:3], by_step_9[3:]
    assert embed == by_step_8[:3] == [fixes, *pages]
    assert embed == sorted(embed)  # the stores' order (``file_locks`` sorts the paths)
    # then the placement check's record, and last each step's record of asks
    assert set(check) == {"placement.json", "asks_step_9.json"} and check[-1] == "asks_step_9.json"
    assert by_step_8[3:] == ["asks_step_8.json"]


# ------------------------------------------------------------------ the estimate trade


def counted_run(ws: SectionWorkspace, **kwargs: Any) -> dict[str, Any]:
    return step_8_run(**ws.step_record(8), sources=ws.sources, plan_path=ws.plan_path,
                      assignments_path=resolve(ws.assignments_artifact), artifact=ws.artifact,
                      llm=FakeWriter(), update_llm=FakeWriter("fake-update"),
                      count_tokens=CharTokenCounter(), moves_path=ws.moves_path,
                      fixes_path=ws.fixes_path, estimate=True, **kwargs)


def test_step_8_loses_exactly_the_moves_only_rows_and_step_9_has_them(
        ws: SectionWorkspace, caplog: pytest.LogCaptureFixture) -> None:
    ws.move(MOVE)
    place_claim(ws, 11, "agencies")
    run = planned(ws)
    asker = FixAsker(FakeWriter("fake-update"), LOGGER)

    def prompt_of(job: Job) -> tuple[str, list[CacheSegment]]:
        call = run.update_call(asker, job)
        return call.system, call.user

    # step 8's estimate before task 105: every page it wrote or asked
    before = estimate_run(run, [job for job in run.jobs if job.mode in (WRITE, UPDATE)],
                          prompt_of, CharTokenCounter(), batch=False)["estimate"]
    with caplog.at_level(logging.INFO):
        step_8_rows = counted_run(ws)["estimate"]
    assert "2 pages are due for fixes another step asks for ['costs', 'clinics']" in caplog.text
    moves = place(ws.root, ws.artifact, ws.plan_path, files=ws.page_files(),
                  update_llm=FakeWriter("fake-update"), count_update_tokens=CharTokenCounter(),
                  estimate=True)["moves"]
    moves_only = [row for row in before if row["reasons"] == [MOVES]]
    assert [row["page"] for row in moves_only] == ["costs", "clinics"]
    assert step_8_rows == [row for row in before if row not in moves_only]
    assert moves["estimate"] == moves_only  # the same rows, the same tokens
    assert moves["input_tokens"] == sum(row["input_tokens"] for row in moves_only)


# ------------------------------------------------------- what step 9 leaves alone


def test_step_9_with_nothing_moved_makes_no_call_and_writes_nothing_for_moves(
        ws: SectionWorkspace) -> None:
    before = ws.files(log=False)
    result = ws.step_9()
    assert result["update_calls"] == [] and result["moves"] == NOTHING_ASKED
    assert result["review_waiting"] == 0
    assert ws.files(log=False) == before and not ws.fixes_path.exists()
    assert ws.step_9(estimate=True)["moves"] == {"estimate": [], "input_tokens": 0,
                                                 "batch": False, "waiting": 0}
    ws.move(MOVE)
    step_9_moves(ws)
    after_ask = {**ws.files(log=False), "fixes": ws.fixes_path.read_bytes()}
    assert ws.step_9()["update_calls"] == []  # asked already: nothing again
    assert {**ws.files(log=False), "fixes": ws.fixes_path.read_bytes()} == after_ask


def add_page_that_left_the_plan(ws: SectionWorkspace) -> None:
    """A stored page no longer in the plan, and corpus-wide metadata a step-8 run would
    rewrite (as if the plan and the claims had changed since step 8 ran)."""
    payload = ws.pages()
    payload["pages"]["gone"] = payload["pages"]["hospital"]
    meta = payload["metadata"]
    meta["pages"]["gone"] = meta["pages"]["hospital"]
    meta["inputs"]["gone"] = meta["inputs"]["hospital"]
    meta.update(as_of="2000-01-01", withheld=[{"claim": "g-old"}], run={"by": "step 8"})
    ws.artifact.original.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def test_step_9_stores_only_the_pages_it_asked(ws: SectionWorkspace) -> None:
    add_page_that_left_the_plan(ws)
    ws.edit_page("agencies", "פתיח על סוכנויות.", "פתיח ערוך על סוכנויות.")
    ws.move(MOVE)
    before, edited = ws.pages(), ws.pages(edited=True)
    result, _ = step_9_moves(ws, {"clinics": [edit_fix(TOR, SHORTER)]})
    assert result["moves"]["written"] is True and result["review_waiting"] == 1
    after = ws.pages()
    others = set(before["pages"]) - set(MOVED)
    assert others == {"agencies", "hospital", "gone"}
    for page_id in others:
        assert after["pages"][page_id] == before["pages"][page_id]
        assert after["metadata"]["pages"][page_id] == before["metadata"]["pages"][page_id]
        assert after["metadata"]["inputs"][page_id] == before["metadata"]["inputs"][page_id]
    assert ({key: value for key, value in after["metadata"].items()
             if key not in ("pages", "inputs")}
            == {key: value for key, value in before["metadata"].items()
                if key not in ("pages", "inputs")})
    assert ws.pages(edited=True)["pages"]["agencies"] == edited["pages"]["agencies"]
    assert TOR in after["pages"]["clinics"]["body_md"]  # the fix waits for the owner


def test_a_touched_page_step_8_must_write_in_full_is_not_asked_and_kept(
        ws: SectionWorkspace, caplog: pytest.LogCaptureFixture) -> None:
    ws.move(MOVE)
    claims = ws.claims()
    for index in (2, 6, 9, 10):  # every claim of clinics changes: a full write is due
        claims[index]["supporter_count"] += 1
    ws.write_claims(claims)
    before = ws.pages()
    with caplog.at_level(logging.WARNING):
        result, update = step_9_moves(ws)
    assert update.tasks() == ["update:costs"] and result["moves"]["asked"] == 1
    assert "['clinics']" in caplog.text
    after = ws.pages()
    assert after["pages"]["clinics"] == before["pages"]["clinics"]
    assert after["metadata"]["pages"]["clinics"] == before["metadata"]["pages"]["clinics"]


def test_step_8_keeps_a_page_due_only_for_a_move_as_stored(ws: SectionWorkspace) -> None:
    ws.move(MOVE)
    place_claim(ws, 11, "agencies")  # step 8 has a page to ask: it writes the pages file
    before = ws.pages()
    result, update = step_8(ws)
    assert update.tasks() == ["update:agencies"] and result["written"] is True
    after = ws.pages()
    for page_id in MOVED:
        assert after["pages"][page_id] == before["pages"][page_id]
        assert after["metadata"]["pages"][page_id] == before["metadata"]["pages"][page_id]
    files = ws.page_files()
    wiki = files.load()
    jobs = files.runner(wiki, wiki.corpus)[1]
    assert all(jobs[page_id].movable and jobs[page_id].reasons == [MOVES] for page_id in MOVED)
    assert sorted(step_9_moves(ws)[1].tasks()) == ["update:clinics", "update:costs"]


def test_step_9_reports_only_its_own_waiting_fixes(ws: SectionWorkspace) -> None:
    place_claim(ws, 11, "agencies")
    told = edit_fix(f"משפט על הבחירה.[^{IDS[4]}]", f"משפט על הבחירה.[^{IDS[4]}][^{IDS[11]}]",
                    "new_claim", joins=[{"claim": IDS[11], "to": IDS[4]}])
    assert step_8(ws, {"agencies": [told]})[0]["review_waiting"] == 1
    ws.move(MOVE)
    result, _ = step_9_moves(ws)  # asked about the move, no fix: step 8's fix still waits
    assert result["moves"]["asked"] == 2 and result["review_waiting"] == 0

