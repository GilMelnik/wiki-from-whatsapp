"""What a fold of step 4 changed: the pure function, the record and the fold's runs (synthetic)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from step_4_entities import run as step_run
from step_4_entities.changes import ChangeRecord, fold_changes
from tests.test_entities_update import BASE, Step, _claim
from utils.config import ENTITIES_CONFIG

KEEP_RUNS = ENTITIES_CONFIG["update_changes"]["keep_runs"]
NOTHING = {"new": [], "gained_name": {}, "gained_look_alike": {}}
# A new name like two older entities (one flagged as look-alike), a name attached to an older
# entity, and a brand-new entity.
EXTRA = [
    _claim("t6-a", ["Delta Clinics"], "Delta Clinics runs the tests"),
    _claim("t7-a", ["Omega Lawyer"], "Omega Lawyer prepared the court order"),
    _claim("t8-a", ["Zeta Bank"], "Zeta Bank transfers the payment"),
]


def entity(entity_id: str, names: list[str], conflicts: list[str] = ()) -> dict[str, Any]:
    record: dict[str, Any] = {
        "entity_id": entity_id,
        "canonical_name": names[0],
        "members": [{"name": name, "claim_ids": [f"c-{name}"], "count": 1} for name in names],
    }
    if conflicts:
        record["conflict_with"] = list(conflicts)
    return record


# ------------------------------------------------------------------ the pure function


def test_fold_changes_names_new_entities_gained_names_and_look_alikes() -> None:
    before = [
        entity("e0001", ["Alpha"]),
        entity("e0002", ["Beta"], ["Gamma"]),
        entity("e0003", ["Delta"]),
        entity("e0004", ["Gone"]),
    ]
    grown = entity("e0003", ["Delta"])
    grown["members"][0].update(claim_ids=["c-1", "c-2"], count=2)  # only more claims
    after = [
        entity("e0002", ["Beta", "Beta Ltd"], ["Epsilon", "Gamma"]),
        entity("e0001", ["Alpha", "Alfa", "Alpha Co"]),
        grown,
        entity("e0009", ["Zeta"], ["Beta"]),
    ]
    assert fold_changes(before, after) == {
        "new": ["e0009"],
        "gained_name": {"e0001": ["Alfa", "Alpha Co"], "e0002": ["Beta Ltd"]},
        "gained_look_alike": {"e0002": ["Epsilon"]},
    }
    assert before[1]["conflict_with"] == ["Gamma"]  # nothing is changed in place


def test_fold_changes_of_the_same_entities_is_empty() -> None:
    same = [entity("e0001", ["Alpha"], ["Beta"])]
    assert fold_changes(same, json.loads(json.dumps(same))) == NOTHING


# ------------------------------------------------------------------ the record


def test_a_missing_or_empty_record_has_no_last_update(tmp_path: Path) -> None:
    record = ChangeRecord(tmp_path / "entity_changes.json")
    assert record.runs() == [] and record.last_update() == NOTHING
    record.clear()
    assert json.loads(record.path.read_text(encoding="utf-8")) == {"runs": []}
    assert record.last_update() == NOTHING


def test_a_run_with_nothing_is_not_added_and_old_runs_fall_off(tmp_path: Path) -> None:
    record = ChangeRecord(tmp_path / "entity_changes.json")
    assert not record.append(NOTHING)
    assert not record.path.exists()
    for day in range(KEEP_RUNS + 2):
        at = f"2026-01-{day + 1:02d}T10:00:00+00:00"
        assert record.append({**NOTHING, "new": [f"e{day:04d}"]}, at=at)
    runs = record.runs()
    assert len(runs) == KEEP_RUNS
    assert runs[0]["new"] == ["e0002"] and runs[-1]["new"] == [f"e{KEEP_RUNS + 1:04d}"]


def test_the_last_update_is_the_runs_close_to_the_newest(tmp_path: Path) -> None:
    record = ChangeRecord(tmp_path / "entity_changes.json")
    record.append({**NOTHING, "new": ["e0001"], "gained_name": {"e0005": ["Old"]}},
                  at="2026-01-01T10:00:00+00:00")  # an earlier update, weeks before
    record.append({**NOTHING, "new": ["e0002"], "gained_name": {"e0005": ["Slice"]}},
                  at="2026-02-01T09:00:00+00:00")  # the slice
    record.append({**NOTHING, "new": ["e0003"], "gained_name": {"e0005": ["Whole"]},
                   "gained_look_alike": {"e0006": ["Beta"]}},
                  at="2026-02-01T11:30:00")  # the whole step (no offset: read as UTC)
    assert record.last_update() == {
        "new": ["e0002", "e0003"],
        "gained_name": {"e0005": ["Slice", "Whole"]},
        "gained_look_alike": {"e0006": ["Beta"]},
    }


def test_a_run_without_a_time_is_an_informative_error(tmp_path: Path) -> None:
    path = tmp_path / "entity_changes.json"
    path.write_text(json.dumps({"runs": [{**NOTHING, "new": ["e1"]}]}), encoding="utf-8")
    with pytest.raises(ValueError, match="valid ISO time"):
        ChangeRecord(path).last_update()


# ------------------------------------------------------------------ the fold


@pytest.fixture
def step(tmp_path: Path) -> Step:
    s = Step(tmp_path)
    s.run(list(BASE))
    # The owner splits "Delta" out of "Delta Clinic": a new "Delta Clinics" is like both.
    s.store().move_member(s.entity_of("Delta")["entity_id"], "Delta", None)
    return s


def record_of(step: Step) -> list[dict[str, Any]]:
    return ChangeRecord(step.changes_path).runs()


def test_a_first_run_writes_the_record_with_no_runs(step: Step) -> None:
    assert json.loads(step.changes_path.read_text(encoding="utf-8")) == {"runs": []}


def test_a_fold_appends_what_it_changed_and_a_second_fold_adds_to_it(step: Step) -> None:
    older = {e["entity_id"] for e in step.edited()["entities"]}
    step.run([*BASE, *EXTRA[:2]], only=["t6-a", "t7-a"])  # the slice first
    [first] = record_of(step)
    omega, delta_clinic = (step.entity_of(n)["entity_id"] for n in ("Omega Lawyers", "Delta Clinic"))
    delta = step.entity_of("Delta")["entity_id"]
    assert first["new"] == [step.entity_of("Delta Clinics")["entity_id"]]
    assert first["gained_name"] == {omega: ["Omega Lawyer"]}
    assert first["gained_look_alike"] == {delta_clinic: ["Delta Clinics"], delta: ["Delta Clinics"]}
    assert set(first["new"]).isdisjoint(older)
    step.run([*BASE, *EXTRA])  # then the whole step
    runs = record_of(step)
    assert len(runs) == 2 and runs[0] == first
    assert runs[1]["new"] == [step.entity_of("Zeta Bank")["entity_id"]]
    assert ChangeRecord(step.changes_path).last_update()["new"] == sorted(
        [*first["new"], *runs[1]["new"]]
    )


def test_a_fold_that_only_adds_claims_records_nothing(step: Step) -> None:
    step.run([*BASE, _claim("t6-a", ["Delta"], "Delta opened a second branch")])
    assert record_of(step) == []


def test_rebuild_empties_the_record_and_estimate_writes_nothing(step: Step) -> None:
    step.run([*BASE, *EXTRA])
    assert len(record_of(step)) == 1
    before = step.changes_path.read_bytes()
    result = step.run([*BASE, *EXTRA, _claim("t9-a", ["Eta Fund"], "Eta Fund grants")],
                      estimate=True)
    assert result["written"] is False and step.changes_path.read_bytes() == before
    step.run([*BASE, *EXTRA], rebuild=True)
    assert record_of(step) == []


def test_the_record_is_a_side_product_of_the_fold(
    step: Step, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = (step.artifact.edited, step.artifact.original)
    before = {path: path.read_bytes() for path in files}
    step.run([*BASE, *EXTRA])
    recorded = {path: path.read_bytes() for path in files}
    assert len(record_of(step)) == 1
    for path, content in before.items():
        path.write_bytes(content)
    step.changes_path.unlink()
    monkeypatch.setattr(step_run, "fold_changes", lambda old, new: NOTHING)
    step.run([*BASE, *EXTRA])
    assert {path: path.read_bytes() for path in files} == recorded
    assert not step.changes_path.exists()
