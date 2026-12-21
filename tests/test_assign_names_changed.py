"""Step 7 asks an older claim again only when its text changed (the owner's rule for an
update): a change of its entity names alone leaves it where it is (``metadata.texts``,
``step_7_assign.fingerprints``). Made-up claims and plan only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from step_6_plan import operations
from step_6_plan.coverage import NONE, claim_state
from step_7_assign.fingerprints import input_fingerprint
from tests.assign_fixtures import (
    NEW_ENTITY,
    FakeClassifier,
    Workspace,
    asked_numbers,
    by_topic,
    drop_texts,
    reworded,
    topic,
    with_new_name,
)
from tests.claim_fixtures import claim_records
from tests.plan_fixtures import FakeLLM, short_id_of
from utils.reconcile import fingerprint

@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    workspace = Workspace(tmp_path)
    workspace.run()
    return workspace


def test_the_first_run_writes_the_text_of_every_claim(ws: Workspace) -> None:
    meta = ws.edited()["metadata"]
    claims = ws.claims()
    assert list(meta)[:4] == ["source", "plan_source", "inputs", "texts"]
    assert meta["texts"] == {c["short_id"]: fingerprint(c["claim_text"]) for c in claims}
    assert meta["inputs"] == {c["short_id"]: fingerprint(claim_state(c)) for c in claims}
    assert meta["run"]["names_changed"] == 0


def test_names_alone_changed_leave_the_claim_where_it_is(ws: Workspace) -> None:
    before = ws.edited()
    ws.write_claims(with_new_name(claim_records(), 3, 4))
    clf = FakeClassifier(page=lambda state, options: {o: (0.9 if o == "costs" else 0.0)
                                                      for o in options})
    result = ws.run(clf)
    assert clf.items == [] and result["full"] == 0 and result["names_changed"] == 2
    after = ws.edited()
    assert after["assignments"] == before["assignments"]
    for key in ("inputs", "texts", "considered"):
        assert after["metadata"][key] == before["metadata"][key]
    assert after["metadata"]["run"]["names_changed"] == 2
    assert ws.run(FakeClassifier())["written"] is False


def test_a_changed_text_is_asked_in_full_with_its_names_of_today(ws: Workspace) -> None:
    before = ws.edited()["metadata"]
    ws.write_claims(reworded(with_new_name(claim_records(13), 3, 4), 3))
    clf = FakeClassifier()
    result = ws.run(clf)
    assert asked_numbers(clf) == [3, 12]  # the reworded one and the new one
    assert result["full"] == 2 and result["names_changed"] == 1  # claim 4
    claims = {c["short_id"]: c for c in ws.claims()}
    meta = ws.edited()["metadata"]
    three, four = short_id_of(3), short_id_of(4)
    assert meta["inputs"][three] == fingerprint(claim_state(claims[three]))
    assert meta["texts"][three] == fingerprint(claims[three]["claim_text"]) != before["texts"][three]
    assert meta["inputs"][four] == before["inputs"][four] != fingerprint(claim_state(claims[four]))
    assert short_id_of(12) in meta["texts"] and list(meta["texts"]) == list(claims)


def test_a_file_without_texts_compares_text_and_names_as_before(ws: Workspace) -> None:
    drop_texts(ws.artifact.original, ws.artifact.edited)
    ws.write_claims(with_new_name(claim_records(), 4))
    clf = FakeClassifier()
    result = ws.run(clf)
    assert asked_numbers(clf) == [4] and result["names_changed"] == 0
    meta = ws.edited()["metadata"]
    assert set(meta["texts"]) == set(meta["inputs"])  # every claim's text is written now
    assert ws.run(FakeClassifier())["written"] is False


def test_only_carries_the_stored_texts_of_the_other_claims(ws: Workspace) -> None:
    before = ws.edited()["metadata"]
    ws.write_claims(reworded(claim_records(), 2))
    clf = FakeClassifier()
    ws.run(clf, only=[short_id_of(4)])
    assert asked_numbers(clf) == [4]
    meta = ws.edited()["metadata"]
    assert meta["texts"] == before["texts"] and meta["inputs"] == before["inputs"]
    drop_texts(ws.artifact.original, ws.artifact.edited)
    ws.run(FakeClassifier(), only=[short_id_of(4)])
    assert list(ws.edited()["metadata"]["texts"]) == [short_id_of(4)]  # no entry is made up


def test_the_estimate_counts_by_the_same_rule(ws: Workspace) -> None:
    ws.write_claims(reworded(with_new_name(claim_records(), 3, 4, 5), 5))
    result = ws.run(estimate=True)
    assert result["claims_asked"] == 1 and result["written"] is False
    drop_texts(ws.artifact.original, ws.artifact.edited)
    assert ws.run(estimate=True)["claims_asked"] == 3


def test_an_unplaced_older_claim_is_not_proposed_again_for_new_names(tmp_path: Path) -> None:
    def nowhere_for_3(state: str, options: Any) -> dict[str, float]:
        if topic(state) == 3:
            return {o: (0.8 if o == NONE else 0.0) for o in options}
        return by_topic(state, options)

    ws = Workspace(tmp_path)
    ws.run(FakeClassifier(page=nowhere_for_3), FakeLLM([{"proposals": []}]))
    considered = ws.edited()["metadata"]["considered"]
    assert set(considered) == {short_id_of(3), short_id_of(7), short_id_of(11)}
    ws.write_claims(with_new_name(claim_records(), 3, 7, 11))
    llm = FakeLLM([])
    result = ws.run(FakeClassifier(page=nowhere_for_3), llm)
    assert llm.calls == [] and result["proposal_candidates"] == 0
    assert ws.edited()["metadata"]["considered"] == considered


def test_a_plan_change_asks_an_unplaced_claim_with_its_names_of_today(tmp_path: Path) -> None:
    """Mode ``unplaced``: the claim is asked its page again with today's state; its stored
    fingerprints stay (it was not asked in full)."""

    def nowhere_for_3(state: str, options: Any) -> dict[str, float]:
        if topic(state) == 3 and "tax" not in options:
            return {o: (0.8 if o == NONE else 0.0) for o in options}
        return by_topic(state, options) if topic(state) != 3 else {
            **{o: 0.0 for o in options}, "tax": 0.9}

    ws = Workspace(tmp_path)
    ws.run(FakeClassifier(page=nowhere_for_3), FakeLLM([{"proposals": []}]))
    before = ws.edited()["metadata"]
    ws.write_claims(with_new_name(claim_records(), 3))
    ws.write_plan(operations.add_page(ws.plan(), "tax", parent_id="choosing", title_he="מס",
                                      description="מס", scope="מיסים.").plan)
    clf = FakeClassifier(page=nowhere_for_3)
    result = ws.run(clf, after_plan_change="unplaced")
    assert asked_numbers(clf) == [3, 7, 11] and result["full"] == 0
    assert any(NEW_ENTITY[1] in state for state in clf.asked("page"))
    meta = ws.edited()["metadata"]
    assert meta["inputs"] == before["inputs"] and meta["texts"] == before["texts"]
    assert ws.edited()["assignments"][short_id_of(3)]["pages"] == ["tax"]


def test_input_fingerprint_keeps_the_stored_one_only_for_the_same_text() -> None:
    claim = claim_records(2)[1]
    sid = claim["short_id"]
    stored = {sid: "read-then"}
    same_text = {sid: fingerprint(claim["claim_text"])}
    today = fingerprint(claim_state(claim))
    assert input_fingerprint(claim, stored, same_text) == "read-then"
    assert input_fingerprint(claim, stored, {sid: "another text"}) == today
    assert input_fingerprint(claim, stored, {}) == today  # a file of before texts
    assert input_fingerprint(claim, {}, same_text) == today  # a new claim
