"""The review tool with repaired claims (task 90): the Privacy tool's restore and undo of a
repair, the Plan tool's rows and dialog, and its "Repaired claims" lists. Synthetic data only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from step_3_extract import corrections
from step_3_extract.corrections import CORRECTION, DROPPED, REPAIR_UNDONE
from step_3_extract.repair_apply import claims_payload
from tests.claim_fixtures import claim_record
from tests.plan_fixtures import short_id_of
from tests.test_pii_tool import CLEAN, PiiSetup
from tests.test_plan_tool_conversation import ConversationSetup
from utils.json_io import write_json_file
from utils.paths import Artifact


def repair_file(original: Path, rewrites: dict[str, tuple[str, list[str], list[str]]],
                drops: dict[str, list[str]]) -> Path:
    """Write the repair's marks as its apply does: ``rewrites[claim_id] = (text, names,
    faults)``, ``drops[claim_id] = faults``; returns the edited claims file."""

    edited = original.with_name("claims_edited.json")
    payload = claims_payload(Artifact(original, edited))
    claims = {c["claim_id"]: c for c in payload["claims"]}
    for claim_id, (text, names, faults) in rewrites.items():
        corrections.repair(claims[claim_id], text, names, "2026-12-01T10:00:00+00:00", faults,
                           "It left out which request.")
    for claim_id, faults in drops.items():
        corrections.drop(claims[claim_id], "2026-12-01T10:00:00+00:00", faults, "A call for volunteers.")
    write_json_file(payload, edited)
    return edited


# ------------------------------------------------------------------ the Privacy tool


@pytest.fixture
def pii(tmp_path: Path) -> PiiSetup:
    return PiiSetup(tmp_path)


def test_restore_brings_a_dropped_claim_back_for_good(pii: PiiSetup) -> None:
    repair_file(pii.original, {}, {CLEAN: ["dated"]})
    answer = pii.post(f"/corrections/{CLEAN}/restore")
    assert answer["dropped"] is None and answer["claim_id"] == CLEAN
    claim = pii.edited_claims()[CLEAN]
    assert DROPPED not in claim and claim[REPAIR_UNDONE]["undid"] == "drop"
    detail = pii.post(f"/corrections/{CLEAN}/restore", status=409)["detail"]
    assert detail == "The claim was not dropped, so there is nothing to restore."
    assert pii.post("/corrections/t-none/restore", status=404)


def test_undoing_a_repair_through_the_existing_route_is_final(pii: PiiSetup) -> None:
    repair_file(pii.original, {CLEAN: ("עורך הדין לדוגמה מומלץ.", ["לדוגמה"], ["provider_name_dropped"])}, {})
    answer = pii.post(f"/corrections/{CLEAN}/undo")
    assert answer["correction"] is None and answer["claim_text"] == "עורך דין מומלץ."
    assert pii.edited_claims()[CLEAN][REPAIR_UNDONE]["undid"] == "rewrite"


def test_a_dropped_claim_cannot_be_corrected_until_restored(pii: PiiSetup) -> None:
    repair_file(pii.original, {}, {CLEAN: ["empty"]})
    detail = pii.post(f"/corrections/{CLEAN}", {"text": "נוסח.", "entities": []}, 409)["detail"]
    assert "Restore it first" in detail


# ------------------------------------------------------------------ the Plan tool


@pytest.fixture
def plan(tmp_path: Path) -> ConversationSetup:
    made = ConversationSetup(tmp_path)
    made.write_threads()
    return made


def repair_plan(plan: ConversationSetup) -> None:
    """Claim 0 rewritten (context), claim 4 rewritten (provider name), claim 3 dropped (dated),
    claim 6 dropped (empty); claim 5 corrected by hand."""

    record = claim_record
    repair_file(plan.sources.claims, {
        record(0)["claim_id"]: ("Repaired claim about topic 0.", [], ["context_missing"]),
        record(4)["claim_id"]: ("Repaired claim about topic 4.", ["Agency Four"], ["provider_name_dropped"]),
    }, {record(3)["claim_id"]: ["dated"], record(6)["claim_id"]: ["empty", "irrelevant"]})
    edited = plan.sources.claims.with_name("claims_edited.json")
    payload = claims_payload(Artifact(plan.sources.claims, edited))
    claim = next(c for c in payload["claims"] if c["claim_id"] == record(5)["claim_id"])
    corrections.correct(claim, "Corrected by hand.", [], "now")
    write_json_file(payload, edited)


def repaired(plan: ConversationSetup, kind: str, **params: Any) -> dict[str, Any]:
    return plan.get("/repaired", kind=kind, **params)


def test_rows_say_repaired_or_corrected(plan: ConversationSetup) -> None:
    repair_plan(plan)
    rows = {row["short_id"]: row for row in plan.get("/assignments/claims", scope="page", id="agencies")["items"]}
    assert rows[short_id_of(0)]["repaired"] is True and rows[short_id_of(0)]["corrected"] is False
    assert rows[short_id_of(4)]["repaired"] is True
    assert short_id_of(3) not in rows  # dropped: no record any more


def test_the_rewritten_list_has_the_row_the_wording_before_and_the_faults(plan: ConversationSetup) -> None:
    repair_plan(plan)
    listing = repaired(plan, "rewritten")
    assert listing["counts"] == {"rewritten": 2, "dropped": 2}
    assert listing["faults"] == {"context_missing": 1, "provider_name_dropped": 1}
    first = listing["items"][0]
    assert first["short_id"] == short_id_of(0) and first["row"]["claim_text"] == "Repaired claim about topic 0."
    assert first["text_before"] == "Synthetic claim number 0 about topic 0."
    assert first["faults"] == ["context_missing"] and first["note"] == "It left out which request."
    only = repaired(plan, "rewritten", fault="provider_name_dropped")
    assert [item["short_id"] for item in only["items"]] == [short_id_of(4)] and only["total"] == 1


def test_the_rewritten_list_says_what_happened_to_the_names(plan: ConversationSetup) -> None:
    record = claim_record
    was = list(record(1)["entity_names"])
    repair_file(plan.sources.claims, {
        record(1)["claim_id"]: ("Repaired claim about another shop.", ["Another Shop"], ["not_faithful"]),
        record(4)["claim_id"]: ("Repaired claim about topic 4.", ["Agency Four"], ["provider_name_dropped"]),
    }, {record(3)["claim_id"]: ["dated"]})
    listing = repaired(plan, "rewritten")
    by_id = {item["short_id"]: item for item in listing["items"]}
    swapped, gained = by_id[short_id_of(1)], by_id[short_id_of(4)]
    assert was and swapped["entities_before"] == was and swapped["entities"] == ["Another Shop"]
    assert swapped["names_removed"] == was and swapped["names_added"] == ["Another Shop"]
    assert gained["names_removed"] == [] and gained["names_added"] == ["Agency Four"]
    assert listing["with_name_removed"] == 1 and listing["name_removed"] is False
    only = repaired(plan, "rewritten", name_removed=True)
    assert only["name_removed"] is True and only["total"] == 1
    assert [item["short_id"] for item in only["items"]] == [short_id_of(1)]
    assert repaired(plan, "rewritten", name_removed=True, fault="provider_name_dropped")["total"] == 0
    # the dropped list has no names to compare: the filter does not apply there
    dropped = repaired(plan, "dropped", name_removed=True)
    assert dropped["name_removed"] is False and dropped["total"] == 1 and dropped["with_name_removed"] == 1


def test_the_dropped_list_pages_and_filters(plan: ConversationSetup) -> None:
    repair_plan(plan)
    listing = repaired(plan, "dropped", limit=1)
    assert listing["total"] == 2 and len(listing["items"]) == 1
    assert listing["faults"] == {"dated": 1, "empty": 1, "irrelevant": 1}
    item = listing["items"][0]
    assert item["short_id"] == short_id_of(3)
    assert item["claim_text"] == "Synthetic claim number 3 about topic 3."
    assert item["faults"] == ["dated"] and "row" not in item
    second = repaired(plan, "dropped", offset=1, limit=1)["items"]
    assert [i["short_id"] for i in second] == [short_id_of(6)]
    assert repaired(plan, "dropped", fault="irrelevant")["total"] == 1
    plan.get("/repaired", 422, kind="other")


def test_the_dialog_shows_a_repair_and_opens_a_dropped_claim(plan: ConversationSetup) -> None:
    repair_plan(plan)
    rewritten = plan.dialog(0)
    assert rewritten["claim"]["correction"]["by"] == "repair"
    assert rewritten["claim"]["correction"]["faults"] == ["context_missing"]
    assert rewritten["next_run"]["assignment"] == "asked"
    dropped = plan.dialog(3)
    assert dropped["claim"]["dropped"]["faults"] == ["dated"]
    assert dropped["row"]["repair_dropped"] is True and dropped["row"]["record"] is False
    assert dropped["claim"]["claim_text"] == "Synthetic claim number 3 about topic 3."
    assert dropped["conversation"] is not None and dropped["next_run"] is None
    assert short_id_of(3) not in {row["short_id"] for row in plan.dialog(0)["siblings"]}
    assert CORRECTION not in dropped["claim"]["dropped"]
