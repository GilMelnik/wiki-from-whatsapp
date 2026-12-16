"""The one-time move to the step numbers of task 119 (``update_run.renumber``) on a made-up data
folder with the old layout: the dry run, the move, a second run, the refusals, and an update
that goes on afterwards under the new ids. No API call, no real data."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.update_support import PAID_STEPS, World, newer_chat
from update_run.driver import COMPLETED, STOPPED
from update_run.renumber import DONE, REFUSED, Renumbering
from utils.paths import STEP_8, STEP_9, STEP_10, STEP_11, STEP_12
from utils.step_lease import StepLease

OLD_PROOFREAD, OLD_SITE = "step_10_proofread", "step_11_site"
STOP_MESSAGE = ("Stopped after Step 10 · Proofread the Hebrew: review it, then run "
                "`python -m update_run.run --pay step_10_proofread` to go on.")
# Files the move must leave exactly as they are (path under the data folder: text).
UNTOUCHED = {
    f"shared/backups/{OLD_PROOFREAD}__proofread.json": "{}",
    "updates/2026_01_01_report.json": json.dumps({"events": [{"step": OLD_SITE}]}),
    "update_run/step_10_update.log": "an older name of the update run's log",
}
# The old layout's files of the two folders, by where they are after the move.
MOVED = {
    f"{OLD_PROOFREAD}/proofread.json": f"{STEP_11}/proofread.json",
    f"{OLD_PROOFREAD}/proofread.json.lock": f"{STEP_11}/proofread.json.lock",
    f"{OLD_PROOFREAD}/{OLD_PROOFREAD}.log": f"{STEP_11}/{STEP_11}.log",
    f"{OLD_PROOFREAD}/{OLD_PROOFREAD}.log.1": f"{STEP_11}/{STEP_11}.log.1",
    f"{OLD_SITE}/{OLD_SITE}.log": f"{STEP_12}/{STEP_12}.log",
    f"{OLD_SITE}/entity_tag_decisions.json": f"{STEP_12}/entity_tag_decisions.json",
}


def old_state() -> dict[str, Any]:
    steps = {key: {"runs": 1, "gate_passed": True, "changed": True, "at": "x"}
             for key in (STEP_8, STEP_9, OLD_PROOFREAD)}
    return {"last_export": "x", "update": {
        "stamp": "2026_01_01", "completed_at": None, "steps": steps,
        "stopped": {"kind": "review", "step": OLD_PROOFREAD, "message": STOP_MESSAGE, "at": "x"},
        "failed": None}}


def snapshot(root: Path) -> dict[str, tuple[int, bytes] | None]:
    """Every path under ``root`` (a folder: ``None``) with its file time and bytes."""
    return {str(path.relative_to(root)): (None if path.is_dir() else
                                          (path.stat().st_mtime_ns, path.read_bytes()))
            for path in sorted(root.rglob("*")) if path.name != "running.json"}


@pytest.fixture
def data(tmp_path: Path) -> Path:
    """A made-up data folder with the layout before task 119."""
    for name, text in {**UNTOUCHED, **{old: f"content of {old}" for old in MOVED}}.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    (tmp_path / "update_run" / "state.json").write_text(json.dumps(old_state()), encoding="utf-8")
    return tmp_path


def renumbering(root: Path, busy: str | None = None) -> Renumbering:
    return Renumbering(root, state_path=root / "update_run" / "state.json",
                       lease_path=root / "update_run" / "running.json", server_check=lambda: busy)


def test_the_dry_run_changes_nothing(data: Path) -> None:
    before = snapshot(data)
    assert renumbering(data).run(dry_run=True) == DONE
    assert snapshot(data) == before


def test_the_move_renames_the_folders_and_their_logs_and_rewrites_the_state(data: Path) -> None:
    before = snapshot(data)
    assert renumbering(data).run(dry_run=False) == DONE
    after = snapshot(data)
    assert not (data / OLD_PROOFREAD).exists() and not (data / OLD_SITE).exists()
    for old, new in MOVED.items():
        assert after[new] == before[old]  # the same bytes and the same file time
    for name in UNTOUCHED:
        assert after[name] == before[name]
    update = json.loads((data / "update_run" / "state.json").read_text(encoding="utf-8"))["update"]
    assert list(update["steps"]) == [STEP_8, STEP_9, STEP_11]
    assert update["stopped"]["step"] == STEP_11
    assert update["stopped"]["message"] == (
        "Stopped after Step 11 · Proofread the Hebrew: review it, then run "
        f"`python -m update_run.run --pay {STEP_11}` to go on.")


def test_a_second_run_finds_nothing_to_do(data: Path) -> None:
    assert renumbering(data).run(dry_run=False) == DONE
    once = snapshot(data)
    assert renumbering(data).run(dry_run=False) == DONE
    assert renumbering(data).run(dry_run=True) == DONE
    assert snapshot(data) == once


def test_it_refuses_while_an_update_holds_the_lease_or_the_server_runs_a_job(data: Path) -> None:
    before = snapshot(data)
    with StepLease(data / "update_run" / "running.json").hold():
        assert renumbering(data).run(dry_run=True) == REFUSED
        assert renumbering(data).run(dry_run=False) == REFUSED
    assert renumbering(data, busy="the review server is running Step 3").run(dry_run=False) == REFUSED
    assert snapshot(data) == before


def test_it_refuses_when_an_old_folder_and_its_new_one_both_exist(data: Path) -> None:
    (data / STEP_12).mkdir()
    before = snapshot(data)
    assert renumbering(data).run(dry_run=False) == REFUSED
    assert snapshot(data) == before


def test_it_refuses_a_state_that_names_a_step_under_both_ids(data: Path) -> None:
    state = old_state()
    state["update"]["steps"][STEP_11] = {"runs": 1, "gate_passed": False, "changed": True, "at": "y"}
    (data / "update_run" / "state.json").write_text(json.dumps(state), encoding="utf-8")
    before = snapshot(data)
    assert renumbering(data).run(dry_run=False) == REFUSED
    assert snapshot(data) == before


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def back_to_old_ids(world: World) -> None:
    """Put the World's proofreading folder and its state back as they were before task 119."""
    (world.root / STEP_11).rename(world.root / OLD_PROOFREAD)
    state = world.state()
    update = state["update"]
    update["steps"] = {OLD_PROOFREAD if key == STEP_11 else key: record
                       for key, record in update["steps"].items()}
    if update["stopped"]["step"] == STEP_11:
        update["stopped"]["step"] = OLD_PROOFREAD
    world.write_json(world.paths.state, state)


def test_an_update_stopped_after_step_8_goes_on_after_the_move(world: World) -> None:
    """The real update's place: step 8's fixes wait; proofreading's record is from before."""
    world.write_json(world.node("proofread").original, {"items": ["older"], "metadata": {}})
    world.run(world.export(newer_chat()), pay=PAID_STEPS)
    while world.state()["update"]["stopped"]["step"] != STEP_8:
        world.run(pay=PAID_STEPS)
    back_to_old_ids(world)
    assert renumbering(world.root).run(dry_run=False) == DONE
    world.calls.clear()
    world.review_waiting[STEP_9] = 0
    outcome = world.run(pay=PAID_STEPS)  # stops at step 9's review of its findings
    assert outcome.status == STOPPED and world.calls == [STEP_9]
    assert world.run(pay=PAID_STEPS).status == COMPLETED
    assert world.calls == [STEP_9, STEP_10, STEP_11, STEP_12]  # the new step 10 runs too


def test_an_update_stopped_after_proofreading_goes_on_with_the_site_only(world: World) -> None:
    world.review_waiting[STEP_11] = 3
    world.run(world.export(newer_chat()), pay=PAID_STEPS, through=STEP_9)
    assert world.run(pay=PAID_STEPS).status == STOPPED
    back_to_old_ids(world)
    assert renumbering(world.root).run(dry_run=False) == DONE
    world.calls.clear()
    assert world.run(pay=PAID_STEPS).status == COMPLETED
    assert world.calls == [STEP_12]
