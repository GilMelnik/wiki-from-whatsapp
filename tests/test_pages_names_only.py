"""A claim whose record changed only in its entity names is no change for a page (task 115):
the page is not due for it, the model is not told it changed, and the page's stored state
takes the record of today whenever the page is stored. A state stored before ``facts``
existed behaves as before. On the synthetic sectioned pages (``section_fixtures``): the entity
``e0001`` is named in claims 1, 5 and 9, all three on ``costs``; nothing here comes from real
data."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from page_engine.model.inputs import FACTS, claim_facts, known_facts, page_state
from page_engine.runs.fix_store import FixStore
from tests.fixes_support import MOVE, claims_block, place_claim, step_8
from tests.pages_fixtures import IDS
from tests.section_fixtures import SectionWorkspace
from utils.json_io import write_json_file

NAMED = (IDS[1], IDS[5], IDS[9])   # the claims that name e0001, all on costs
LEFT_OUT = {"claim": IDS[11], "reason": "off_scope"}


@pytest.fixture()
def ws(tmp_path: Path) -> SectionWorkspace:
    return SectionWorkspace(tmp_path)


def rename(ws: SectionWorkspace, entity_id: str = "e0001", name: str = "ישות בשם חדש",
           texts: dict[str, str] | None = None) -> None:
    """The entity ``entity_id`` takes the name ``name`` in every claim; ``texts``: claims (by
    short id) whose text changes too."""
    claims = ws.claims()
    for claim in claims:
        claim["entity_names"] = [name if eid == entity_id else old
                                 for eid, old in zip(claim["entity_ids"], claim["entity_names"])]
        claim["claim_text"] = (texts or {}).get(claim["short_id"], claim["claim_text"])
    ws.write_claims(claims)


def current_state(ws: SectionWorkspace, page_id: str) -> dict[str, Any]:
    """The state step 8 computes for ``page_id`` now."""
    files = ws.page_files()
    wiki = files.load()
    return files.runner(wiki, wiki.corpus)[1][page_id].state


def left_out_fix() -> dict[str, Any]:
    return {"kind": "new_claim", "why": "synthetic", "edits": [], "joins": [], "points": [],
            "left_out": [LEFT_OUT]}


def test_a_page_stores_the_records_without_their_names(ws: SectionWorkspace) -> None:
    state = ws.pages()["metadata"]["pages"]["costs"]
    assert set(state[FACTS]) == set(state["claims"])
    rename(ws)
    now = current_state(ws, "costs")
    assert [sid for sid in state["claims"] if state["claims"][sid] != now["claims"][sid]] == [
        *NAMED]
    assert now[FACTS] == state[FACTS]


def test_a_names_only_change_keeps_the_page_with_no_call(ws: SectionWorkspace) -> None:
    before = ws.pages()["pages"]["costs"]
    rename(ws)
    estimate = ws.step_8(estimate=True)
    assert estimate["modes"] == {"keep": 4} and estimate["estimate"] == []
    result = ws.step_8()
    assert result["calls"] == [] and result["names_changed"] == len(NAMED)
    assert ws.pages()["pages"]["costs"]["body_md"] == before["body_md"]
    assert ws.pages()["metadata"]["pages"]["costs"]["claims"] == current_state(ws, "costs")[
        "claims"]
    ws.assert_kept_by_step_8()  # kept on every later run too, step 9 included


def test_names_and_another_field_changed_is_a_changed_claim(ws: SectionWorkspace) -> None:
    rename(ws, texts={IDS[1]: "Synthetic claim number 1, worded again."})
    estimate = ws.step_8(estimate=True)
    assert estimate["modes"] == {"keep": 3, "update": 1}  # one of four changed: no full write
    asked: list[str] = []
    _, update = step_8(ws, asked=asked)
    assert update.tasks() == ["update:costs"]
    assert f"changed: {IDS[1]}\n" in asked[0]
    assert not any(f"changed: {sid}" in asked[0] for sid in NAMED[1:])
    assert claims_block(asked[0]).startswith('<claims count="1">')


def test_a_new_claim_is_asked_without_the_names_only_ones(ws: SectionWorkspace) -> None:
    place_claim(ws, 11, "costs")
    rename(ws)
    asked: list[str] = []
    _, update = step_8(ws, {"costs": [left_out_fix()]}, asked=asked)
    assert update.tasks() == ["update:costs"]
    assert f"new: {IDS[11]}\n" in asked[0] and "changed: " not in asked[0]
    block = claims_block(asked[0])
    assert block.startswith('<claims count="1">') and IDS[11] in block
    assert FixStore(ws.mover()).accept("costs")["finished"]
    stored = ws.pages()["metadata"]["pages"]["costs"]
    now = current_state(ws, "costs")
    assert stored["claims"] == now["claims"] and stored[FACTS] == now[FACTS]
    ws.assert_kept_by_step_8()


def test_a_names_only_change_does_not_ask_a_waiting_page_again(ws: SectionWorkspace) -> None:
    place_claim(ws, 11, "costs")
    step_8(ws, {"costs": [left_out_fix()]})   # its fix waits for the owner
    rename(ws)
    estimate = ws.step_8(estimate=True)
    assert estimate["modes"] == {"keep": 3, "waiting": 1} and estimate["estimate"] == []
    assert FixStore(ws.mover()).accept("costs")["finished"]
    assert ws.pages()["metadata"]["pages"]["costs"]["claims"] == current_state(ws, "costs")[
        "claims"]
    ws.assert_kept_by_step_8()


def test_names_only_claims_do_not_stop_a_page_from_being_settled(ws: SectionWorkspace) -> None:
    place_claim(ws, 11, "costs")
    step_8(ws, {"costs": [left_out_fix()]})
    assert FixStore(ws.mover()).accept("costs")["finished"]
    place_claim(ws, 11, "agencies")   # costs lost a claim it never told
    rename(ws)
    estimate = ws.step_8(estimate=True)
    assert estimate["modes"] == {"keep": 2, "settle": 1, "update": 1}
    result, update = step_8(ws)
    assert update.tasks() == ["update:agencies"] and result["settled"] == 1
    assert ws.pages()["metadata"]["pages"]["costs"]["claims"] == current_state(ws, "costs")[
        "claims"]


def test_a_section_move_stores_the_names_only_claims_as_they_are_now(ws: SectionWorkspace
                                                                     ) -> None:
    rename(ws)
    ws.move(MOVE)   # costs -> clinics: costs is movable, nothing it tells changed
    for page_id in ("costs", "clinics"):
        stored = ws.pages()["metadata"]["pages"][page_id]
        now = current_state(ws, page_id)
        assert stored["claims"] == now["claims"] and stored[FACTS] == now[FACTS]
    ws.assert_current_for_step_8()


def test_a_state_stored_before_facts_compares_as_before(ws: SectionWorkspace) -> None:
    payload = ws.pages()
    for state in payload["metadata"]["pages"].values():
        del state[FACTS]
    write_json_file(payload, ws.artifact.original)
    rename(ws)
    estimate = ws.step_8(estimate=True)
    # three of costs' four claims changed: more than the share an update covers
    assert estimate["modes"] == {"keep": 3, "write": 1}
    assert [row["page"] for row in estimate["estimate"]] == ["costs"]


def test_known_facts_fill_only_the_records_a_state_was_stored_with(ws: SectionWorkspace
                                                                   ) -> None:
    files = ws.page_files()
    wiki = files.load()
    context = wiki.corpus.context("costs", wiki.corpus.catalogue())
    stored = {key: value for key, value in page_state(context, "w").items() if key != FACTS}
    assert known_facts(stored, context.records) == claim_facts(context.records)
    other = {**stored, "claims": {**stored["claims"], IDS[5]: "another record"}}
    assert IDS[5] not in known_facts(other, context.records)
    assert list(known_facts(other, context.records)) == [
        sid for sid in stored["claims"] if sid != IDS[5]]
