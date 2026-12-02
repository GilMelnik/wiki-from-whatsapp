"""The plan tool's "Suggested moves": claims with a suggested page, listed with what each move is
now (waiting, moved, dismissed, cannot be used), dismissed and restored (only the move's status
is written, after a backup), accepted through the ordinary claim move and undone; no file, a
malformed file and the check command. The assignments are made by the real step 7 over the
synthetic plan of ``tests.test_plan_tool_assignments``; nothing here comes from real data."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from review_tool.tools.plan import move_suggestions
from review_tool.tools.plan.tool import PlanTool
from tests.claim_fixtures import claim_record, claim_records, write_claim_inputs
from tests.plan_fixtures import short_id_of
from tests.review_tool_support import BASE_URL, build_app, locked_elsewhere
from tests.test_plan_tool import SHORT_LOCK_TIMEOUT
from tests.test_plan_tool_assignments import AssignSetup
from utils.json_io import write_json_file
from utils.paths import BACKUPS_DIR, Artifact

# Claim 3 is on no page, 0 on agencies, 2 on clinics, 5 on costs + agencies (the fixture's topics).
WAITING_MOVES = [
    {"claim": short_id_of(3), "page_id": "hospital", "note": "Belongs with the hospital claims."},
    {"claim": short_id_of(7), "page_id": None, "note": "Too general for any page."},
    {"claim": short_id_of(0), "page_id": "costs"},
]
UNUSABLE_MOVES = [
    {"claim": "g-00000000", "page_id": "costs"},
    {"claim": short_id_of(2), "page_id": "no-such-page"},
    {"claim": short_id_of(12), "page_id": "costs"},
]


class SuggestionsSetup(AssignSetup):
    """The plan tool over step 7's assignments, with its suggestions file under ``root``."""

    def __init__(self, root: Path, *, with_assignments: bool = True) -> None:
        self.path = root / "move_suggestions.json"
        super().__init__(root, with_assignments=with_assignments)

    def new_client(self) -> TestClient:
        tool = PlanTool(self.graph, coverage_path=self.coverage, audit_path=self.sources.audit,
                        contradictions_path=self.sources.contradictions,
                        decisions_path=self.root / "entity_tag_decisions.json",
                        change_sets_path=self.root / "plan_change_sets.json",
                        move_suggestions_path=self.path, lock_timeout=SHORT_LOCK_TIMEOUT)
        return TestClient(build_app(self.root, specs=(tool.spec,), graph=self.graph),
                          base_url=BASE_URL)

    def write(self, *groups: dict[str, Any]) -> None:
        write_json_file({"groups": list(groups)}, self.path)

    def listing(self) -> dict[str, Any]:
        return self.get("/move-suggestions")

    def decide(self, group_id: str, claim: str, action: str, status: int = 200) -> Any:
        return self.post(f"/move-suggestions/{group_id}/{claim}/{action}", None, status)


def group(group_id: str, moves: list[dict[str, Any]]) -> dict[str, Any]:
    return {"id": group_id, "title": f"Group {group_id}", "why": "Because.", "moves": moves}


def moves_of(listing: dict[str, Any], group_id: str) -> dict[str, dict[str, Any]]:
    found = next(g for g in listing["groups"] if g["id"] == group_id)
    return {move["claim"]: move for move in found["moves"]}


def set_primary(setup: SuggestionsSetup, claim: str, page_id: str) -> Any:
    return setup.edit([claim], {"action": "set_primary", "page_id": page_id})


@pytest.fixture
def setup(tmp_path: Path) -> SuggestionsSetup:
    return SuggestionsSetup(tmp_path)


def test_without_a_file_there_is_nothing_to_show(setup: SuggestionsSetup) -> None:
    assert setup.listing() == {"file": str(setup.path), "exists": False, "problem": None,
                               "waiting": 0, "groups": []}
    setup.decide("ms-01", short_id_of(3), "dismiss", status=404)


def test_the_listing_shows_every_kind_of_move(setup: SuggestionsSetup) -> None:
    write_claim_inputs([*claim_records(), claim_record(12)], setup.root)  # newer than step 7's run
    setup.apply({"op": "merge", "survivor_id": "clinics", "merged_ids": ["hospital"]})
    setup.write(group("ms-01", WAITING_MOVES), group("ms-02", UNUSABLE_MOVES))
    set_primary(setup, short_id_of(0), "costs")
    setup.decide("ms-01", short_id_of(7), "dismiss")
    listing = setup.listing()
    assert listing["problem"] is None and listing["exists"] is True and listing["waiting"] == 1
    first = next(g for g in listing["groups"] if g["id"] == "ms-01")
    assert (first["title"], first["why"]) == ("Group ms-01", "Because.")
    assert first["counts"] == {"waiting": 1, "moved": 1, "placed": 0, "dismissed": 1, "unusable": 0}
    moves = moves_of(listing, "ms-01")
    merged = moves[short_id_of(3)]  # the page was merged away: its survivor is suggested
    assert merged["status"] == "waiting" and merged["page_id"] == "hospital"
    assert merged["page"] == {"id": "clinics", "title_he": "כותרת clinics"}
    assert merged["note"] == "Belongs with the hospital claims." and merged["reason"] is None
    assert merged["row"]["pages"] == [] and merged["row"]["claim_text"]  # where it is now: no page
    assert moves[short_id_of(7)]["status"] == "dismissed" and moves[short_id_of(7)]["page"] is None
    moved = moves[short_id_of(0)]
    assert moved["status"] == "moved" and moved["row"]["manual"] is True
    assert moved["row"]["pages"][0] == "costs" and moved["note"] is None
    unusable = moves_of(listing, "ms-02")
    assert {claim: move["status"] for claim, move in unusable.items()} == dict.fromkeys(unusable, "unusable")
    assert unusable["g-00000000"]["reason"] == "The claim is no longer among the claims (deleted or re-extracted)."
    assert unusable[short_id_of(2)]["reason"] == "The page no-such-page is no longer in the plan."
    assert unusable[short_id_of(12)]["reason"].startswith("The claim has no assignment yet")
    assert unusable[short_id_of(2)]["row"]["pages"] == ["clinics"]


def test_a_claim_placed_by_hand_another_way_is_decided_and_says_where_it_is(
        setup: SuggestionsSetup) -> None:
    setup.write(group("ms-01", WAITING_MOVES))
    set_primary(setup, short_id_of(3), "agencies")  # by hand, but not where suggested
    set_primary(setup, short_id_of(7), "costs")  # by hand, though "leave it on no page" was suggested
    listing = setup.listing()
    moves = moves_of(listing, "ms-01")
    assert moves[short_id_of(3)]["status"] == moves[short_id_of(7)]["status"] == "placed"
    assert moves[short_id_of(3)]["row"]["pages"] == ["agencies"]
    assert moves[short_id_of(3)]["row"]["manual"] is True
    assert listing["groups"][0]["counts"] == {"waiting": 1, "moved": 0, "placed": 2, "dismissed": 0,
                                              "unusable": 0}
    assert listing["waiting"] == 1
    response = setup.client.post(f"/api/plan/move-suggestions/ms-01/{short_id_of(3)}/dismiss")
    assert response.status_code == 409 and "already placed by hand" in response.json()["detail"]
    setup.post("/undo")  # the hand placement of claim 7 is taken back: its move waits again
    assert moves_of(setup.listing(), "ms-01")[short_id_of(7)]["status"] == "waiting"


def test_leave_it_on_no_page_is_done_when_the_claim_is_taken_off_every_page_by_hand(
        setup: SuggestionsSetup) -> None:
    setup.write(group("ms-01", [{"claim": short_id_of(0), "page_id": None},
                                {"claim": short_id_of(2), "page_id": "costs"}]))
    assert {move["status"] for move in moves_of(setup.listing(), "ms-01").values()} == {"waiting"}
    setup.edit([short_id_of(0), short_id_of(2)], {"action": "unplace"})
    moves = moves_of(setup.listing(), "ms-01")
    assert moves[short_id_of(0)]["status"] == "moved"  # as suggested: on no page, by hand
    assert moves[short_id_of(2)]["status"] == "placed"  # by hand, but not where suggested


def test_accepting_is_the_ordinary_claim_move_and_undo_makes_it_wait_again(setup: SuggestionsSetup) -> None:
    setup.write(group("ms-01", WAITING_MOVES))
    before = setup.path.read_bytes()
    answer = set_primary(setup, short_id_of(3), "hospital")
    assert answer["changed"] == 1
    assert moves_of(setup.listing(), "ms-01")[short_id_of(3)]["status"] == "moved"
    assert setup.listing()["waiting"] == 2
    setup.post("/undo")
    assert moves_of(setup.listing(), "ms-01")[short_id_of(3)]["status"] == "waiting"
    assert setup.path.read_bytes() == before  # the suggestions file is never touched by a move


def test_dismiss_and_restore_write_only_the_status(setup: SuggestionsSetup) -> None:
    setup.write(group("ms-01", WAITING_MOVES), group("ms-02", UNUSABLE_MOVES))
    before = setup.path.read_bytes()
    listing = setup.decide("ms-01", short_id_of(3), "dismiss")
    assert moves_of(listing, "ms-01")[short_id_of(3)]["status"] == "dismissed"
    assert listing["waiting"] == 2
    saved = json.loads(setup.path.read_text(encoding="utf-8"))
    expected = json.loads(before)
    expected["groups"][0]["moves"][0]["status"] = "dismissed"
    assert saved == expected
    assert list(BACKUPS_DIR.glob("move_suggestions_*.json"))
    setup.decide("ms-02", "g-00000000", "dismiss")  # a move that cannot be used can go too
    setup.decide("ms-01", short_id_of(3), "dismiss", status=409)
    setup.decide("ms-01", short_id_of(0), "restore", status=409)
    setup.decide("ms-01", "g-ffffffff", "dismiss", status=404)
    setup.decide("ms-09", short_id_of(3), "dismiss", status=404)
    listing = setup.decide("ms-01", short_id_of(3), "restore")
    assert moves_of(listing, "ms-01")[short_id_of(3)]["status"] == "waiting"
    setup.decide("ms-02", "g-00000000", "restore")
    assert setup.path.read_bytes() == before


def test_a_moved_one_cannot_be_dismissed(setup: SuggestionsSetup) -> None:
    setup.write(group("ms-01", WAITING_MOVES))
    set_primary(setup, short_id_of(0), "costs")
    response = setup.client.post(f"/api/plan/move-suggestions/ms-01/{short_id_of(0)}/dismiss")
    assert response.status_code == 409 and "already moved" in response.json()["detail"]


@pytest.mark.parametrize(("groups", "problem"), [
    ([group("ms-01", [{"claim": short_id_of(3), "pgae_id": "costs"}])],
     "group 1, move 1: the key 'page_id' is missing; group 1, move 1: the key 'pgae_id' is not "
     "one the file may have."),
    ([group("ms-01", WAITING_MOVES), group("ms-02", [{"claim": short_id_of(3), "page_id": "costs"}])],
     f"the claim {short_id_of(3)} is listed more than once."),
    ([group("ms-01", WAITING_MOVES), group("ms-01", UNUSABLE_MOVES)],
     "the group id ms-01 is used more than once."),
    ([{**group("ms-01", WAITING_MOVES), "status": "done"}],
     "group 1: the key 'status' is not one the file may have."),
])
def test_a_malformed_file_is_a_plain_problem_that_blocks_nothing_else(
        setup: SuggestionsSetup, groups: list[dict[str, Any]], problem: str) -> None:
    setup.write(*groups)
    listing = setup.listing()
    assert listing["problem"] == f"The suggested moves cannot be read: {problem}"
    assert listing["groups"] == [] and listing["waiting"] == 0
    response = setup.client.post(f"/api/plan/move-suggestions/ms-01/{short_id_of(3)}/dismiss")
    assert response.status_code == 409 and response.json()["detail"] == listing["problem"]
    assert setup.get("/plan")["assignments"]["exists"] is True
    set_primary(setup, short_id_of(3), "costs")


def test_a_file_that_is_not_json_is_a_problem(setup: SuggestionsSetup) -> None:
    setup.path.write_text("{", encoding="utf-8")
    assert setup.listing()["problem"].startswith("The suggested moves cannot be read: ")


def test_without_assignments_the_listing_says_why(tmp_path: Path) -> None:
    setup = SuggestionsSetup(tmp_path, with_assignments=False)
    setup.write(group("ms-01", WAITING_MOVES))
    listing = setup.listing()
    assert "run the assignment step" in listing["problem"] and listing["groups"] == []


def test_saves_are_refused_while_a_step_rewrites_the_assignments(setup: SuggestionsSetup) -> None:
    setup.write(group("ms-01", WAITING_MOVES))
    before = setup.path.read_bytes()
    with locked_elsewhere(setup.artifact.edited):
        response = setup.client.post(f"/api/plan/move-suggestions/ms-01/{short_id_of(3)}/dismiss")
        assert response.status_code == 423
        assert setup.listing()["waiting"] == 3  # reads still work
    assert setup.path.read_bytes() == before


# ------------------------------------------------------------------ check command


def test_the_check_command(setup: SuggestionsSetup, monkeypatch: pytest.MonkeyPatch,
                           caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setattr(move_suggestions, "PLAN", Artifact(setup.original, setup.edited))
    monkeypatch.setattr(move_suggestions, "ASSIGNMENTS", setup.artifact)
    monkeypatch.setattr(move_suggestions, "ClaimSources", lambda: setup.sources)
    caplog.set_level(logging.INFO)
    assert move_suggestions.main([str(setup.path)]) == 1  # no file
    setup.write(group("ms-01", WAITING_MOVES))
    set_primary(setup, short_id_of(0), "costs")
    caplog.clear()
    assert move_suggestions.main([str(setup.path)]) == 0
    assert ("ms-01 'Group ms-01': 2 waiting, 1 moved, 0 placed by hand another way, 0 dismissed, "
            "0 cannot be used") in caplog.text
    setup.write(group("ms-01", WAITING_MOVES), group("ms-02", UNUSABLE_MOVES[:2]))
    caplog.clear()
    assert move_suggestions.main([str(setup.path)]) == 1
    assert f"ms-02 {short_id_of(2)}: The page no-such-page is no longer in the plan." in caplog.text
    assert "2 suggested moves cannot be used" in caplog.text
    assert "claim_text" not in caplog.text and claim_record(3)["claim_text"] not in caplog.text
    setup.write(group("ms-01", [{"claim": short_id_of(3)}]))
    assert move_suggestions.main([str(setup.path)]) == 1
