"""What a fold of step 4 changed: the pure function, the record and the fold's runs (synthetic)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from step_4_entities import run as step_run
from step_4_entities.changes import EntityChangeRecord, chat_until_of, fold_changes
from tests.entities_fixtures import CHAT_UNTIL, write_chat
from tests.test_entities_update import BASE, Step, _claim
from utils.config import ENTITIES_CONFIG

KEEP_UPDATES = ENTITIES_CONFIG["update_changes"]["keep_updates"]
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
    record = EntityChangeRecord(tmp_path / "entity_changes.json")
    assert record.runs() == [] and record.last_update() == {"chat_until": None, **NOTHING}
    record.clear()
    assert json.loads(record.path.read_text(encoding="utf-8")) == {"runs": []}
    assert record.last_update() == {"chat_until": None, **NOTHING}


def test_a_run_with_nothing_is_not_added(tmp_path: Path) -> None:
    record = EntityChangeRecord(tmp_path / "entity_changes.json")
    assert not record.append(NOTHING, chat_until="2026-12-11")
    assert not record.path.exists()


def test_folds_days_apart_of_one_chat_date_are_one_update(tmp_path: Path) -> None:
    record = EntityChangeRecord(tmp_path / "entity_changes.json")
    record.append({**NOTHING, "new": ["e0001"], "gained_name": {"e0005": ["Old"]}},
                  chat_until="2026-08-31", at="2026-09-02T10:00:00+00:00")  # the update before
    record.append({**NOTHING, "new": ["e0002"], "gained_name": {"e0005": ["Slice"]}},
                  chat_until="2026-12-11", at="2026-12-12T09:00:00+00:00")  # the slice
    record.append({**NOTHING, "new": ["e0003"], "gained_name": {"e0005": ["Whole"]},
                   "gained_look_alike": {"e0006": ["Beta"]}},
                  chat_until="2026-12-11", at="2026-12-19T18:00:00+00:00")  # a week later
    assert record.runs()[-1]["chat_until"] == "2026-12-11"
    assert record.last_update() == {
        "chat_until": "2026-12-11",
        "new": ["e0002", "e0003"],
        "gained_name": {"e0005": ["Slice", "Whole"]},
        "gained_look_alike": {"e0006": ["Beta"]},
    }


def test_a_newer_chat_date_replaces_the_last_update(tmp_path: Path) -> None:
    record = EntityChangeRecord(tmp_path / "entity_changes.json")
    record.append({**NOTHING, "new": ["e0001"]}, chat_until="2026-08-31")
    record.append({**NOTHING, "new": ["e0002"]}, chat_until="2027-03-01")
    # Recorded late (the fold that ran before the record existed): still an older update.
    record.append({**NOTHING, "new": ["e0003"]}, chat_until="2026-12-11")
    assert [run["chat_until"] for run in record.runs()] == ["2026-08-31", "2026-12-11", "2027-03-01"]
    assert record.last_update() == {"chat_until": "2027-03-01", **NOTHING, "new": ["e0002"]}


def test_trimming_keeps_every_run_of_the_last_updates(tmp_path: Path) -> None:
    record = EntityChangeRecord(tmp_path / "entity_changes.json")
    days = [f"2026-{month:02d}-01" for month in range(1, KEEP_UPDATES + 2)]
    for day in days:
        for fold in range(5):  # many folds of one update are never cut
            record.append({**NOTHING, "new": [f"e{day}-{fold}"]}, chat_until=day)
    kept = [run["chat_until"] for run in record.runs()]
    assert kept == [day for day in days[1:] for _ in range(5)]


def test_a_run_without_a_chat_date_is_an_informative_error(tmp_path: Path) -> None:
    path = tmp_path / "entity_changes.json"
    path.write_text(json.dumps({"runs": [{**NOTHING, "at": "2026-12-12T09:00:00+00:00"}]}),
                    encoding="utf-8")
    with pytest.raises(ValueError, match="chat_until"):
        EntityChangeRecord(path).last_update()
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        EntityChangeRecord(tmp_path / "other.json").append({**NOTHING, "new": ["e1"]},
                                                     chat_until="11.12.26")


def test_the_chat_date_is_the_day_of_the_latest_message(tmp_path: Path) -> None:
    assert chat_until_of(write_chat(tmp_path / "threads.json", "2026-12-11")) == "2026-12-11"
    with pytest.raises(FileNotFoundError, match="nothing.json"):
        chat_until_of(tmp_path / "nothing.json")
    empty = tmp_path / "empty.json"
    empty.write_text(json.dumps({"threads": [{"thread_id": "t-1", "messages": []}]}),
                     encoding="utf-8")
    with pytest.raises(ValueError, match="empty.json"):
        chat_until_of(empty)


# ------------------------------------------------------------------ the fold


@pytest.fixture
def step(tmp_path: Path) -> Step:
    s = Step(tmp_path)
    s.run(list(BASE))
    # The owner splits "Delta" out of "Delta Clinic": a new "Delta Clinics" is like both.
    s.store().move_member(s.entity_of("Delta")["entity_id"], "Delta", None)
    return s


def record_of(step: Step) -> list[dict[str, Any]]:
    return EntityChangeRecord(step.changes_path).runs()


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
    assert [run["chat_until"] for run in runs] == [CHAT_UNTIL, CHAT_UNTIL]
    assert runs[1]["new"] == [step.entity_of("Zeta Bank")["entity_id"]]
    assert EntityChangeRecord(step.changes_path).last_update()["new"] == sorted(
        [*first["new"], *runs[1]["new"]]
    )


def test_a_fold_that_only_adds_claims_records_nothing(step: Step) -> None:
    step.run([*BASE, _claim("t6-a", ["Delta"], "Delta opened a second branch")])
    assert record_of(step) == []


def test_a_fold_without_the_chat_date_stops_before_anything_is_analyzed_or_asked(
    step: Step,
) -> None:
    entities = step.artifact.edited.read_bytes()
    step.threads_path.unlink()
    step.analyzer.calls = 0
    # The model stages on, with the configured (network-guarded) clients: never reached.
    with pytest.raises(FileNotFoundError, match="threads.json"):
        step.run([*BASE, *EXTRA], match=True)
    assert step.analyzer.calls == 0
    assert step.artifact.edited.read_bytes() == entities
    assert record_of(step) == []


def test_estimate_and_a_first_run_need_no_chat_date(tmp_path: Path) -> None:
    fresh = Step(tmp_path)
    fresh.threads_path.unlink()
    fresh.run(list(BASE))  # a first run records no update
    assert record_of(fresh) == []
    result = fresh.run([*BASE, *EXTRA], estimate=True)
    assert result["estimate"] is True and result["written"] is False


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
