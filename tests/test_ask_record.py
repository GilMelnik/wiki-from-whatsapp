"""The records of what steps 8, 9 and 11 asked in each update (``page_engine.runs.ask_record``):
the pure comparisons, the record of one update, and the records the steps' runs write (a slice
and a full run add up, ``--estimate`` writes nothing, no chat date stops a run before any call,
the steps' own files are what they are without the record). Synthetic pages, no model."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from page_engine.fixes.fixes_file import FIXES, LANGUAGE, read_fixes
from page_engine.runs import ask_record
from page_engine.runs.ask_record import (
    ASKS,
    SUGGESTIONS,
    AskRecord,
    LastAsks,
    asks_added,
    suggestions_added,
)
from tests.entities_fixtures import CHAT_UNTIL
from tests.fixes_support import MOVE, SHORTER, TOR, edit_fix, place_claim, step_8, step_9_moves
from tests.section_fixtures import SectionWorkspace

LATER = "2027-02-28"


def fixes_file(asks: dict[str, list[int]], language: dict[str, list[int]] | None = None) -> dict:
    pages = {}
    for page_id, numbers in asks.items():
        pages[page_id] = {"asks": [{"ask": n} for n in numbers], "fixes": []}
    for page_id, numbers in (language or {}).items():
        pages.setdefault(page_id, {"asks": [], "fixes": []})["language"] = {
            "asks": [{"ask": n} for n in numbers], "edits": []}
    return {"pages": pages}


def test_the_asks_a_run_added_are_found_by_kind() -> None:
    before = fixes_file({"clinics": [1]}, {"costs": [1, 2]})
    after = fixes_file({"clinics": [1, 2], "hospital": [1]}, {"costs": [1, 2, 3]})
    assert asks_added(before, after) == {"clinics": [2], "hospital": [1]}
    assert asks_added(before, after, LANGUAGE) == {"costs": [3]}
    assert asks_added(after, after) == {}


def test_the_suggested_moves_a_run_added_are_found_by_key() -> None:
    old = {"page_id": "costs", "heading": "תשלומים", "target_page_id": "clinics"}
    new = {"page_id": "clinics", "heading": "תורים", "parent": "פתיח", "blocks": ["p-1"],
           "target_page_id": "costs"}
    before = {"groups": [{"id": "placement-high", "items": [old]}]}
    after = {"groups": [{"id": "placement-high", "items": [old, new]}]}
    assert suggestions_added(before, after) == [["clinics", "תורים", "פתיח", ["p-1"]]]
    assert suggestions_added({}, before) == [["costs", "תשלומים", None, None]]


def test_the_runs_of_one_update_together(tmp_path: Path) -> None:
    record = AskRecord(tmp_path / "asks.json", suggestions=True)
    assert record.append({ASKS: {"clinics": [1]}, SUGGESTIONS: []}, CHAT_UNTIL)
    assert record.append({ASKS: {"clinics": [2]}, SUGGESTIONS: [["costs", "ה", None, None]]},
                         CHAT_UNTIL)
    assert not record.append({ASKS: {}, SUGGESTIONS: []}, CHAT_UNTIL)  # nothing asked
    assert record.append({ASKS: {"hospital": [1]}}, LATER)
    last = record.last(CHAT_UNTIL)
    assert last.asks == {("clinics", 1), ("clinics", 2)} and last.pages == {"clinics"}
    assert last.holds_suggestion({"page_id": "costs", "heading": "ה"})
    assert not last.holds_suggestion({"page_id": "costs", "heading": "ה", "blocks": ["p-1"]})
    assert record.last(LATER).asks == {("hospital", 1)}
    assert record.last(None).asks == set()
    both = last.union(LastAsks([{ASKS: {"hospital": [3]}}]))
    assert both.holds_ask("hospital", 3) and both.holds_ask("clinics", 1)


@pytest.fixture
def ws(tmp_path: Path) -> SectionWorkspace:
    return SectionWorkspace(tmp_path)


def runs(ws: SectionWorkspace, step: int) -> list[dict]:
    path = ws.step_record(step)["asks_path"]
    return json.loads(path.read_text(encoding="utf-8"))["runs"] if path.is_file() else []


def test_step_9_records_the_asks_of_the_moves_and_step_8_its_own(ws: SectionWorkspace) -> None:
    ws.move(MOVE)
    step_9_moves(ws, {"clinics": [edit_fix(TOR, SHORTER)]})
    (run,) = runs(ws, 9)
    assert run["chat_until"] == CHAT_UNTIL and run[ASKS] == {"clinics": [1], "costs": [1]}
    assert run[SUGGESTIONS] == []
    asked = read_fixes(ws.fixes_path)["pages"]["clinics"]["asks"]
    assert [ask["ask"] for ask in asked] == [1]
    assert runs(ws, 8) == []  # step 8 has not run


def test_estimate_writes_no_record_and_a_run_without_a_chat_date_stops(
        ws: SectionWorkspace, tmp_path: Path) -> None:
    ws.move(MOVE)
    ws.step_9(estimate=True)
    assert runs(ws, 9) == []
    with pytest.raises(FileNotFoundError, match="no_threads.json"):
        step_8(ws, threads_path=tmp_path / "no_threads.json")


def test_the_record_is_a_pure_side_product(tmp_path: Path, monkeypatch: pytest.MonkeyPatch
                                           ) -> None:
    """The fixes file and the pages are the same with the record and without it."""

    outputs = []
    for name, record in (("with", True), ("without", False)):
        ws = SectionWorkspace(tmp_path / name)
        if not record:
            monkeypatch.setattr(ask_record.AskRecord, "append", lambda *args, **kwargs: False)
        ws.move(MOVE)
        step_9_moves(ws, {"clinics": [edit_fix(TOR, SHORTER)]})
        assert bool(runs(ws, 9)) == record
        fixes = read_fixes(ws.fixes_path)
        pages = json.loads(ws.artifact.original.read_text(encoding="utf-8"))
        outputs.append((
            {pid: [{k: v for k, v in ask.items() if k != "at"} for ask in page["asks"]]
             for pid, page in fixes["pages"].items()},
            {pid: page["fixes"] for pid, page in fixes["pages"].items()},
            {pid: page["body_md"] for pid, page in pages["pages"].items()}))
    assert outputs[0] == outputs[1]


def test_a_slice_and_the_full_run_of_one_update_add_up(ws: SectionWorkspace) -> None:
    place_claim(ws, 11, "agencies")
    place_claim(ws, 10, "hospital")
    step_8(ws, only=["agencies"])
    step_8(ws)
    first, second = runs(ws, 8)
    assert first[ASKS] == {"agencies": [1]} and second[ASKS]["hospital"] == [1]
    record = AskRecord(ws.step_record(8)["asks_path"])
    together = {(pid, n) for run in (first, second) for pid, numbers in run[ASKS].items()
                for n in numbers}
    assert record.last(CHAT_UNTIL).asks == together
    asked = read_fixes(ws.fixes_path)["pages"]
    assert together == {(pid, ask["ask"]) for pid, page in asked.items() for ask in page["asks"]}
    assert FIXES == "fixes"  # the kind steps 8 and 9 record
