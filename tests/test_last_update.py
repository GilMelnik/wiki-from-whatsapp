"""The one source of "Changed by the last update" (``update_run.last_update``): no update, an
update in progress, a completed one, a newer one replacing it. Synthetic state and messages."""

from __future__ import annotations

from pathlib import Path

import pytest

from update_run.last_update import LatestUpdate, latest_update
from update_run.state import UpdateState
from tests.last_update_support import write_update
from utils.json_io import write_json_file


def test_no_state_or_no_update_means_nothing_changed(tmp_path: Path) -> None:
    state = tmp_path / "state.json"
    assert latest_update(state) == LatestUpdate()
    write_json_file({"last_export": "export.json", "last_datetime": "2026-08-31T20:00:00",
                     "processed_message_count": 3}, state)
    update = latest_update(state)
    assert update.chat_until is None and update.message_ids == frozenset()
    assert update.summary() is None and update.brought(["m1"]) == 0


def test_an_update_in_progress_is_the_last_one(tmp_path: Path) -> None:
    state = tmp_path / "state.json"
    write_update(state, "20261212-1000", ["n1", "n2"], "2026-12-11", changed=["m7"],
                 completed=False)
    assert UpdateState.load(state).in_progress
    update = latest_update(state)
    assert update.chat_until == "2026-12-11"
    assert update.message_ids == {"n1", "n2", "m7"}
    assert update.summary() == {"chat_until": "2026-12-11"}
    assert update.brought(["m1", "n2", "m7"]) == 2


def test_a_completed_update_stays_the_last_until_a_newer_one_begins(tmp_path: Path) -> None:
    state = tmp_path / "state.json"
    write_update(state, "20261212-1000", ["n1"], "2026-12-11")
    assert not UpdateState.load(state).in_progress
    assert latest_update(state) == LatestUpdate("2026-12-11", frozenset({"n1"}))
    write_update(state, "20270301-1000", ["k1", "k2"], "2027-02-28", completed=False)
    assert latest_update(state) == LatestUpdate("2027-02-28", frozenset({"k1", "k2"}))


def test_an_update_of_changed_messages_only_is_dated_by_them(tmp_path: Path) -> None:
    state = tmp_path / "state.json"
    write_update(state, "20261212-1000", [], "2026-12-11", changed=["m3"])
    assert latest_update(state) == LatestUpdate("2026-12-10", frozenset({"m3"}))


def test_a_missing_messages_file_is_an_error_that_names_it(tmp_path: Path) -> None:
    state = tmp_path / "state.json"
    messages = write_update(state, "20261212-1000", ["n1"], "2026-12-11")
    messages.unlink()
    with pytest.raises(FileNotFoundError, match="20261212-1000_new_messages.json"):
        latest_update(state)
