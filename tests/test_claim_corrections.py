"""Correcting a claim's wording (``POST /api/pii/corrections/...``): what is written, undo, what
is refused, and how the Plan tool shows a corrected claim (synthetic data only)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from step_3_extract.corrections import CORRECTION, clean_names
from review_tool.tools.pii.store import PiiReviewStore
from tests.assign_fixtures import drop_texts
from tests.plan_fixtures import short_id_of
from tests.review_tool_support import locked_elsewhere
from tests.test_pii_tool import CLEAN, PHONE, PiiSetup
from tests.test_plan_tool_conversation import ConversationSetup
from tests.claim_fixtures import claim_record
from tests.same_complaint_support import set_backers
from utils.json_io import write_json_file
from utils.paths import BACKUPS_DIR

TEXT = "עורך הדין לדוגמה מומלץ לחוזה."


@pytest.fixture
def pii(tmp_path: Path) -> PiiSetup:
    return PiiSetup(tmp_path)


def correct(pii: PiiSetup, claim_id: str, text: str = TEXT, names: list[str] | None = None,
            status: int = 200) -> Any:
    body = {"text": text, "entities": ["Beta Law"] if names is None else names}
    return pii.post(f"/corrections/{claim_id}", body, status)


def backups() -> set[Path]:
    return set(BACKUPS_DIR.glob("claims_edited_*.json")) if BACKUPS_DIR.is_dir() else set()


def test_a_correction_writes_only_the_edited_file_with_its_review_field(pii: PiiSetup) -> None:
    original = pii.original.read_bytes()
    answer = correct(pii, CLEAN, f"  {TEXT}  ", ["Beta Law", " ", "Beta Law", " Gamma "])
    assert answer["claim_id"] == CLEAN and answer["claim_text"] == TEXT
    assert answer["entities"] == ["Beta Law", "Gamma"]
    assert answer["correction"]["text_before"] == "עורך דין מומלץ."
    assert answer["correction"]["entities_before"] == ["Alpha"]
    assert answer["correction"]["at"].endswith("+00:00")
    assert pii.original.read_bytes() == original
    claims = pii.edited_claims()
    assert claims[CLEAN]["claim_text"] == TEXT and claims[CLEAN][CORRECTION] == answer["correction"]
    assert set(claims) == {c["claim_id"] for c in json.loads(original)["claims"]}  # same ids
    edited = json.loads(pii.edited.read_text(encoding="utf-8"))
    assert edited["metadata"]["edited_by"] == "claim_correction"


def test_a_second_correction_keeps_the_first_before_and_each_save_is_backed_up(pii: PiiSetup) -> None:
    before = backups()
    first = correct(pii, CLEAN)["correction"]
    second = correct(pii, CLEAN, "נוסח שני.", ["Beta Law"])["correction"]
    assert (second["text_before"], second["entities_before"]) == (first["text_before"], first["entities_before"])
    assert len(backups() - before) == 1  # the first save had no edited file to back up
    back = correct(pii, CLEAN, "עורך דין מומלץ.", ["Alpha"])  # back to step 3's wording
    assert back["correction"] is None and CORRECTION not in pii.edited_claims()[CLEAN]
    assert len(backups() - before) == 2


def test_undo_puts_back_step_3s_wording_and_removes_the_field(pii: PiiSetup) -> None:
    correct(pii, CLEAN)
    correct(pii, CLEAN, "נוסח שני.", [])
    answer = pii.post(f"/corrections/{CLEAN}/undo")
    assert (answer["claim_text"], answer["entities"], answer["correction"]) == ("עורך דין מומלץ.", ["Alpha"], None)
    assert CORRECTION not in pii.edited_claims()[CLEAN]
    refused = pii.post(f"/corrections/{CLEAN}/undo", status=409)["detail"]
    assert refused == "The claim's text was not corrected, so there is nothing to undo."


@pytest.mark.parametrize(("claim_id", "text", "names", "detail"), [
    (CLEAN, "   ", ["Beta Law"], "The claim's text cannot be empty."),
    (CLEAN, "עורך דין מומלץ.", ["Alpha", ""], "Nothing to save: the text and the names are the same as now."),
    (PHONE, TEXT, ["Beta Law"], "This claim still has contact details waiting for a decision on the Privacy page. Decide there first, then correct the claim."),
])
def test_what_is_refused(pii: PiiSetup, claim_id: str, text: str, names: list[str], detail: str) -> None:
    assert correct(pii, claim_id, text, names, status=409)["detail"] == detail
    assert not pii.edited.exists()


def test_an_unknown_claim_is_404_and_a_locked_file_423(pii: PiiSetup) -> None:
    assert "There is no claim t-X-0 in the claims file" in correct(pii, "t-X-0", status=404)["detail"]
    with locked_elsewhere(pii.original):
        correct(pii, CLEAN, status=423)
    assert not pii.edited.exists()


def test_a_privacy_decision_on_a_corrected_claim_is_undone_only_after_the_correction(pii: PiiSetup) -> None:
    pii.post(f"/claims/{PHONE}/decision", {"decision": "accept"})
    correct(pii, PHONE)
    detail = pii.post(f"/claims/{PHONE}/undo", status=409)["detail"]
    assert detail.startswith(f"The text of claim {PHONE} was corrected by hand")
    pii.post(f"/corrections/{PHONE}/undo")
    assert pii.post(f"/claims/{PHONE}/undo")["claim"]["status"] == "pending"


def test_clean_names() -> None:
    assert clean_names([" A ", "", "B", "A", "  "]) == ["A", "B"]


# ------------------------------------------------------------------ the Plan tool's view


def correct_claim(setup: ConversationSetup, n: int, text: str | None = None,
                  names: list[str] | None = None) -> None:
    """Correct claim ``n`` of the Plan tool's made-up claims as the Privacy tool's store does."""
    record = claim_record(n)
    original = setup.sources.claims
    PiiReviewStore(original, original.with_name("claims_edited.json")).correct(
        record["claim_id"], text or record["claim_text"],
        record["entity_names"] if names is None else names)


@pytest.fixture
def plan(tmp_path: Path) -> ConversationSetup:
    made = ConversationSetup(tmp_path)
    made.write_threads()
    return made


def test_rows_mark_a_corrected_claim_and_the_dialog_shows_what_it_was(plan: ConversationSetup) -> None:
    correct_claim(plan, 0, "Corrected claim about topic 2.")
    rows = {row["short_id"]: row for row in plan.get("/assignments/claims", scope="page", id="agencies")["items"]}
    assert rows[short_id_of(0)]["corrected"] is True and rows[short_id_of(4)]["corrected"] is False
    answer = plan.dialog(0)
    assert answer["claim"]["claim_text"] == "Corrected claim about topic 2."
    assert answer["claim"]["correction"]["text_before"] == "Synthetic claim number 0 about topic 0."
    assert answer["claim"]["privacy_pending"] is False
    assert answer["next_run"] == {"assignment": "asked", "names_changed": False,
                                  "entities_pending": True, "lonely_entities": [],
                                  "same_complaint": []}
    assert plan.dialog(4)["next_run"] is None


def test_a_pinned_claim_stays_and_names_alone_leave_a_claim_where_it_is(plan: ConversationSetup) -> None:
    plan.edit([short_id_of(1)], {"action": "set_primary", "page_id": "hospital"})
    correct_claim(plan, 1, "Pinned claim reworded about topic 1.")
    assert plan.dialog(1)["next_run"]["assignment"] == "pinned"
    # Claim 5 names Entity1 with claims 1 and 9; claim 3 is made the only claim of Entity3.
    entities = json.loads(plan.sources.entities.read_text(encoding="utf-8"))
    for entity in entities["entities"]:
        for member in entity["members"]:
            member["claim_ids"] = [c for c in member["claim_ids"] if c not in {
                claim_record(7)["claim_id"], claim_record(11)["claim_id"]}]
    write_json_file(entities, plan.sources.entities)
    correct_claim(plan, 5, names=["Another body"])
    correct_claim(plan, 3, names=[])
    five, three = plan.dialog(5)["next_run"], plan.dialog(3)["next_run"]
    assert five["assignment"] == "unchanged" and five["names_changed"] and five["lonely_entities"] == []
    assert three["lonely_entities"] == ["Entity3"]


def test_a_negative_claim_says_which_lists_the_check_must_ask_again(plan: ConversationSetup) -> None:
    """Claims 1, 5 and 9 are negative and name Entity1; with claim 5 backed by one person the
    rule withholds it, so Entity1's list needs the check, which has no answer for it."""
    set_backers(plan.sources, {claim_record(5)["claim_id"]: ["p-SECRET-one"]})
    correct_claim(plan, 5, "Negative claim reworded about topic 1.")
    assert plan.dialog(5)["next_run"]["same_complaint"] == ["Entity1"]
    correct_claim(plan, 9, "Another negative claim reworded about topic 1.")
    assert plan.dialog(9)["next_run"]["same_complaint"] == ["Entity1"]
    correct_claim(plan, 0, "A positive claim reworded about topic 0.")
    assert plan.dialog(0)["next_run"]["same_complaint"] == []


def test_names_step_4_filed_leave_the_claim_where_it_is_while_its_text_is_the_same(
        plan: ConversationSetup) -> None:
    """Step 7 asks an older claim again only when its text changed: claim 5 corrected to new
    names, which step 4 has filed (its entity renamed), stays; a new wording is asked; a file
    of before ``metadata.texts`` still compares the names."""
    correct_claim(plan, 5, names=["Another body"])
    entities = json.loads(plan.sources.entities.read_text(encoding="utf-8"))
    for entity in entities["entities"]:
        if entity["canonical_name"] == "Entity1":
            entity["canonical_name"] = "Another body"
    write_json_file(entities, plan.sources.entities)
    assert plan.dialog(5)["claim"]["entity_names"] == ["Another body"]
    assert plan.dialog(5)["next_run"]["assignment"] == "unchanged"
    correct_claim(plan, 9, "Another negative claim reworded about topic 1.")
    assert plan.dialog(9)["next_run"]["assignment"] == "asked"
    drop_texts(plan.artifact.original, plan.artifact.edited)
    assert plan.dialog(5)["next_run"]["assignment"] == "asked"
