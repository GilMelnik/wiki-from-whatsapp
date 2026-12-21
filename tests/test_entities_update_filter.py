"""The Entities tab's "Changed by the last update": the filter, the reasons, the marks in the
detail, which update is the last (by the chat's date) and following step 4 while the tool is
up (synthetic data)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from step_4_entities.mentions import SimpleAnalyzer
from step_4_entities.run import run
from tests.entities_fixtures import CHAT_UNTIL, write_chat
from tests.entities_tool_support import EntitiesSetup, claim, claims_payload
from utils.json_io import write_json_file
from utils.paths import Artifact


def a_run(at: str, chat_until: str, **changes: Any) -> dict[str, Any]:
    return {"at": at, "chat_until": chat_until, "new": [], "gained_name": {},
            "gained_look_alike": {}, **changes}


# The update before (chat until 31 Aug), then this update's slice and, days later, its whole
# step (chat until 11 Dec). The fixture's e0000 holds "DavidShield", e0002's look-alike is
# "David Shield", e0001 holds no "Gone".
RUNS = [
    a_run("2026-09-01T10:00:00+00:00", "2026-08-31", new=["e0001"]),
    a_run("2026-12-12T09:00:00+00:00", "2026-12-11", gained_name={"e0000": ["DavidShield"]}),
    a_run(
        "2026-12-16T12:00:00+00:00",
        "2026-12-11",
        new=["e0099"],
        gained_name={"e0001": ["Gone"]},
        gained_look_alike={"e0002": ["David Shield"]},
    ),
]


@pytest.fixture
def tool(tmp_path: Path) -> EntitiesSetup:
    setup = EntitiesSetup(tmp_path)
    write_json_file({"runs": RUNS}, setup.changes)
    return setup


def ids(setup: EntitiesSetup, **params: object) -> list[str]:
    return [item["entity_id"] for item in setup.get("/entities", limit=10, **params)["items"]]


def reasons(setup: EntitiesSetup) -> dict[str, list[str]]:
    return {item["entity_id"]: item["update"] for item in setup.get("/entities", limit=10)["items"]}


def test_the_filter_shows_what_the_last_update_changed(tool: EntitiesSetup) -> None:
    # The update before (e0001 new, chat until 31 Aug), a vanished entity and a name e0001 no
    # longer holds count for nothing.
    assert reasons(tool) == {"e0000": ["name"], "e0001": [], "e0002": ["look_alike"]}
    assert tool.get("/summary")["last_update"] == {"chat_until": "2026-12-11"}
    assert ids(tool, flag="updated") == ["e0000", "e0002"]
    # It combines with the status, the search and every order; the sections do not change.
    assert ids(tool, flag="updated", status="ambiguous") == ["e0002"]
    assert ids(tool, flag="updated", q="tel") == ["e0002"]
    assert ids(tool, flag="updated", sort="id", order="desc") == ["e0002", "e0000"]
    items = tool.get("/entities", limit=10)["items"]
    assert [item["section"] for item in items] == ["review", "review", "accepted"]


def test_the_detail_marks_the_attached_name_and_the_new_look_alike(tool: EntitiesSetup) -> None:
    shield = tool.entity("e0000")
    assert shield["update"] == ["name"]
    marked = {m["name"]: m["attached_by_last_update"] for m in shield["members"]}
    assert marked == {"David Shield": False, "DavidShield": True}
    assert tool.member("e0000", "DavidShield")["attached_by"]  # the older flag stays as it is
    tel_aviv = tool.entity("e0002")
    assert [c["new_in_last_update"] for c in tel_aviv["conflicts"]] == [True]
    assert [a["new_in_last_update"] for a in tel_aviv["look_alikes"]] == [True]


def test_a_name_moved_out_or_a_look_alike_resolved_drops_out(tool: EntitiesSetup) -> None:
    tool.post("/entities/e0000/members/move", {"name": "DavidShield", "target_entity_id": None})
    tool.post("/entities/e0002/status", {"status": "accepted"})  # clears the look-alike
    assert ids(tool, flag="updated") == []
    assert all(not update for update in reasons(tool).values())
    assert not any(m["attached_by_last_update"] for m in tool.entity("e0000")["members"])


def test_a_missing_record_shows_nothing(tmp_path: Path) -> None:
    setup = EntitiesSetup(tmp_path)
    assert ids(setup, flag="updated") == []
    assert set(map(tuple, reasons(setup).values())) == {()}
    assert setup.get("/summary")["last_update"] is None


def test_a_new_record_is_picked_up_without_a_restart(tmp_path: Path) -> None:
    setup = EntitiesSetup(tmp_path)
    assert ids(setup, flag="updated") == []
    write_json_file({"runs": RUNS[1:2]}, setup.changes)  # as step 4 would, the tool being up
    assert ids(setup, flag="updated") == ["e0000"]


def test_a_fold_while_the_tool_is_up_shows_in_the_filter(tmp_path: Path) -> None:
    setup = EntitiesSetup(tmp_path, with_entities=False)

    def step_4() -> None:
        run(
            claims_path=setup.claims_path,
            artifact=Artifact(setup.original, setup.edited),
            analyzer=SimpleAnalyzer(),
            analysis_path=setup.cache,
            seed_path=tmp_path / "seed.json",
            changes_path=setup.changes,
            threads_path=write_chat(tmp_path / "threads.json"),
            match=False,
        )

    step_4()
    assert ids(setup, flag="updated") == []  # a first run: everything is new, nothing marked
    extra = [claim("t-N-0001", "Zeta Bank transfers the payment", ["Zeta Bank"])]
    write_json_file(claims_payload(extra), setup.claims_path)
    step_4()
    zeta = next(e["entity_id"] for e in setup.saved()["entities"]
                if e["canonical_name"] == "Zeta Bank")
    assert ids(setup, flag="updated") == [zeta]
    assert setup.entity(zeta)["update"] == ["new"]
    assert setup.get("/summary")["last_update"] == {"chat_until": CHAT_UNTIL}
