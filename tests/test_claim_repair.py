"""The claim repair (``step_3_extract.repair``): the prompt, the requests, the answers, the
apply and every rule that keeps the owner's hand work, with a fake model. Synthetic Hebrew."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from step_3_extract import corrections
from step_3_extract.corrections import CORRECTION, DROPPED, REPAIR_UNDONE
from step_3_extract.repair import main
from step_3_extract.repair_prompt import (
    FAULTS,
    REPAIR_CONFIG,
    REPAIR_SYSTEM,
    SCHEMA,
    parse_answer,
)
from step_3_extract.short_ids import allocate_short_id
from tests.repair_support import FakeRepairModel, RepairWorld, by_text, entry, message
from utils.json_io import write_json_file
from utils.paths import BACKUPS_DIR

# The owner's list of what can be wrong with a claim (plan of task 90), each with its action.
OWNER_FAULTS = {"context_missing": "rewrite", "provider_name_dropped": "rewrite",
                "not_faithful": "rewrite", "dated": "drop", "irrelevant": "drop",
                "empty": "drop", "thin": "keep"}

VAGUE = "הבקשה אושרה תוך שבועיים."
FIXED = "הבקשה לדרכון לתינוק במשרד הפנים אושרה תוך שבועיים."
NAMELESS = "עורך דין מומלץ לחוזה הפונדקאות."
NAMED = "עורך הדין ישראל לדוגמה מומלץ לחוזה הפונדקאות."
VOLUNTEERS = "מחפשים מתנדבים לסקר ביום חמישי."
GOOD = "בקליניקה אלפא בקנדה ההמתנה לתור היא כשלושה חודשים."


def world_of(tmp_path: Path) -> RepairWorld:
    world = RepairWorld(tmp_path)
    world.conversation("t-1", message("W1", 0, "מישהו קיבל דרכון לתינוק ממשרד הפנים?"),
                       message("W2", 1, "הבקשה אושרה לנו תוך שבועיים"),
                       message("W3", 2, "ממליץ על עו״ד ישראל לדוגמה לחוזה"))
    world.conversation("t-2", message("W5", 3, "מחפשים מתנדבים לסקר ביום חמישי"),
                       message("W6", 4, "בקליניקה אלפא בקנדה מחכים שלושה חודשים לתור"))
    world.claim("t-1", VAGUE, supporting=["W2"])
    world.claim("t-1", NAMELESS, supporting=["W3"], stance="positive")
    world.claim("t-2", VOLUNTEERS, supporting=["W5"])
    world.claim("t-2", GOOD, ["קליניקה אלפא", "קנדה"], supporting=["W6"])
    world.write()
    return world


PLAN: dict[str, dict[str, Any]] = {
    VAGUE: {"verdict": "rewrite", "faults": ["context_missing"], "text": FIXED,
            "entities": ["משרד הפנים"], "note": "It did not say which request."},
    NAMELESS: {"verdict": "rewrite", "faults": ["provider_name_dropped"], "text": NAMED,
               "entities": ["ישראל לדוגמה"], "note": "The lawyer's name was left out."},
    VOLUNTEERS: {"verdict": "drop", "faults": ["dated"], "note": "A call for volunteers."},
}


@pytest.fixture
def world(tmp_path: Path) -> RepairWorld:
    return world_of(tmp_path)


def ids(world: RepairWorld) -> dict[str, str]:
    return {c["claim_text"]: c["claim_id"] for c in world.claims}


# ------------------------------------------------------------------ the prompt


@pytest.mark.parametrize("kind", sorted(OWNER_FAULTS))
def test_the_prompt_names_every_fault_and_what_to_do(kind: str) -> None:
    assert kind in FAULTS and FAULTS[kind][0] == OWNER_FAULTS[kind]
    assert f"{kind} -> {OWNER_FAULTS[kind]}. {FAULTS[kind][1]}" in REPAIR_SYSTEM
    assert SCHEMA["properties"]["claims"]["items"]["properties"]["faults"]["items"]["enum"] == list(FAULTS)


def test_the_prompt_names_providers_and_keeps_private_people_unnamed() -> None:
    assert "A provider is named, always" in REPAIR_SYSTEM
    assert "also when that person is a member of the group who offers a service" in REPAIR_SYSTEM
    assert "Private people stay unnamed, and only they" in REPAIR_SYSTEM
    assert "may be written when the conversation gives them" in REPAIR_SYSTEM
    assert "starts with a Hebrew word" in REPAIR_SYSTEM
    assert "When in doubt between drop and keep: keep." in REPAIR_SYSTEM
    assert "no phone numbers and no e-mail addresses in the text" not in REPAIR_SYSTEM.lower()


# ------------------------------------------------------------------ requests and answers


def test_one_request_per_conversation_shows_it_numbered_with_its_claims(world: RepairWorld) -> None:
    model = FakeRepairModel(by_text({}))
    world.run(model, apply=False)
    first = next(r for r in model.calls if r.request_id == "t-1")
    assert {r.request_id for r in model.calls} == {"t-1", "t-2"}
    assert first.system == REPAIR_SYSTEM and first.response_schema == SCHEMA
    lines = first.user.splitlines()
    assert lines[1].startswith("[1] 2024-03-01 משתתף 1: ")
    assert f"C1 [stance: factual; names: -; messages: 2]: {VAGUE}" in lines
    assert f"C2 [stance: positive; names: -; messages: 3]: {NAMELESS}" in lines
    for private in ("9725000000", "W1", "t-1"):
        assert private not in first.user


def test_many_claims_are_split_over_calls_each_with_the_whole_conversation(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from step_3_extract import repair

    monkeypatch.setitem(repair.REPAIR_CONFIG, "max_claims_per_call", 2)
    world = RepairWorld(tmp_path)
    world.conversation("t-9", message("W1", 0, "הודעה ארוכה"))
    for k in range(5):
        world.claim("t-9", f"טענה מספר {k}.")
    world.write()
    model = FakeRepairModel(by_text({}))
    result = world.run(model, apply=False)
    assert [r.request_id for r in model.calls] == ["t-9_1", "t-9_2", "t-9_3"]
    assert all("[1] 2024-03-01 משתתף 1: הודעה ארוכה" in r.user for r in model.calls)
    assert result["verdicts"] == {"keep": 5}
    assert len(world.answers()["conversations"]["t-9"]["claims"]) == 5


def test_a_request_that_cannot_fit_stops_the_run_before_any_call(
        world: RepairWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    from step_3_extract import repair

    monkeypatch.setitem(repair.REPAIR_CONFIG, "max_input_tokens", 10)
    model = FakeRepairModel(by_text({}))
    with pytest.raises(ValueError, match="more than repair.max_input_tokens"):
        world.run(model)
    assert model.calls == [] and not world.files.answers.exists()


@pytest.mark.parametrize(("answer", "problem"), [
    ({"claims": [entry(1)]}, "no answer for C2"),
    ({"claims": [entry(1), entry(2, "maybe")]}, "unknown verdict"),
    ({"claims": [entry(1), entry(2, "rewrite", text=" ")]}, "a rewrite without text"),
    ({"claims": [entry(1), entry(1)]}, "answered twice"),
    ({"claims": [entry(1), entry(3)]}, "names no claim"),
    ({"claims": [entry(1), entry(2, faults=["boring"])]}, "unknown fault"),
    ({}, "no list of claims"),
])
def test_an_answer_that_does_not_fit_has_a_problem(answer: dict, problem: str) -> None:
    parsed, found = parse_answer(answer, 2)
    assert parsed == [] and problem in found


def test_a_good_answer_parses_in_the_order_of_the_claims() -> None:
    answer = {"claims": [entry(2, "drop", ["dated", "dated"], note="old"),
                         entry(1, "rewrite", ["context_missing"], " טקסט  חדש ", ["א"], "n")]}
    parsed, problem = parse_answer(answer, 2)
    assert problem is None
    assert parsed == [
        {"verdict": "rewrite", "faults": ["context_missing"], "text": "טקסט חדש",
         "entities": ["א"], "note": "n"},
        {"verdict": "drop", "faults": ["dated"], "text": "", "entities": [], "note": "old"},
    ]


def test_an_unusable_answer_is_stored_with_its_problem_and_applies_to_nothing(
        world: RepairWorld) -> None:
    model = FakeRepairModel(lambda claims: {"claims": [entry(1, "rewrite", text="x")]})
    result = world.run(model)
    assert result["answers_with_problem"] == 2
    stored = world.answers()["conversations"]["t-1"]["claims"]
    assert all(answer["problem"] == "no answer for C2" for answer in stored.values())
    assert not world.files.claims.edited.exists()
    assert world.run(FakeRepairModel(by_text(PLAN)))["due"] == 0  # not asked again


def test_a_call_without_an_answer_stores_nothing_and_is_asked_again(world: RepairWorld) -> None:
    model = FakeRepairModel(lambda claims: None if VOLUNTEERS in claims.values() else
                            by_text(PLAN)(claims))
    result = world.run(model)
    assert result["calls_without_answer"] == 1
    assert set(world.answers()["conversations"]) == {"t-1"}
    again = FakeRepairModel(by_text(PLAN))
    assert world.run(again)["due"] == 1 and [r.request_id for r in again.calls] == ["t-2"]


# ------------------------------------------------------------------ apply


def test_apply_rewrites_drops_and_keeps(world: RepairWorld) -> None:
    original = world.files.claims.original.read_bytes()
    result = world.run(FakeRepairModel(by_text(PLAN)))
    claim = ids(world)
    assert world.files.claims.original.read_bytes() == original  # never claims.json
    edited = world.edited()
    fixed = edited[claim[VAGUE]]
    assert fixed["claim_text"] == FIXED and fixed["entities"] == ["משרד הפנים"]
    assert fixed[CORRECTION]["by"] == "repair" and fixed[CORRECTION]["faults"] == ["context_missing"]
    assert fixed[CORRECTION]["text_before"] == VAGUE and fixed[CORRECTION]["entities_before"] == []
    assert fixed[CORRECTION]["note"] == "It did not say which request."
    dropped = edited[claim[VOLUNTEERS]]
    assert dropped["claim_text"] == VOLUNTEERS  # the text stays
    assert dropped[DROPPED]["by"] == "repair" and dropped[DROPPED]["faults"] == ["dated"]
    assert set(dropped[DROPPED]) == {"at", "by", "faults", "note"}
    assert CORRECTION not in edited[claim[GOOD]] and DROPPED not in edited[claim[GOOD]]
    assert set(edited) == {c["claim_id"] for c in world.claims}  # nothing deleted, same ids
    assert result["apply"]["changed"]["rewritten"] == 2 and result["apply"]["changed"]["dropped"] == 1
    assert result["verdicts"] == {"rewrite": 2, "drop": 1, "keep": 1}
    assert result["faults"] == {"context_missing": 1, "provider_name_dropped": 1, "dated": 1}


def test_a_rewrite_may_add_replace_and_remove_names_and_the_lost_ones_are_listed(
        world: RepairWorld) -> None:
    plan = {GOOD: {"verdict": "rewrite", "faults": ["not_faithful"],
                   "text": "בקליניקה בטא בקנדה ההמתנה לתור היא כשלושה חודשים.",
                   "entities": ["קליניקה בטא", "קנדה"], "note": "Another clinic."}}
    world.run(FakeRepairModel(by_text({**PLAN, **plan})))
    claim = world.edited()[ids(world)[GOOD]]
    assert claim["entities"] == ["קליניקה בטא", "קנדה"]
    applied = world.answers()["metadata"]["applied"]
    assert applied["names_gone"] == ["קליניקה אלפא"]
    assert applied["gained_a_name"] == 3 and applied["lost_a_name"] == 1
    assert applied["rewritten"] == 3 and applied["dropped"] == 1


def test_a_second_run_asks_nothing_and_changes_nothing(world: RepairWorld) -> None:
    world.run(FakeRepairModel(by_text(PLAN)))
    edited = world.files.claims.edited.read_bytes()
    answers = world.files.answers.read_bytes()
    backups = sorted(BACKUPS_DIR.glob("claims_edited_*")) if BACKUPS_DIR.is_dir() else []
    model = FakeRepairModel(by_text(PLAN))
    result = world.run(model)
    assert model.calls == [] and result["due"] == 0 and not result["written"]
    assert not result["apply"]["written"]
    assert world.files.claims.edited.read_bytes() == edited
    assert world.files.answers.read_bytes() == answers
    assert (sorted(BACKUPS_DIR.glob("claims_edited_*")) if BACKUPS_DIR.is_dir() else []) == backups


def test_changed_messages_or_a_new_claim_ask_the_conversation_again(world: RepairWorld) -> None:
    world.run(FakeRepairModel(by_text(PLAN)))
    world.threads["t-2"].append(message("W7", 5, "עוד הודעה"))
    world.write()
    model = FakeRepairModel(by_text(PLAN))
    assert world.run(model)["due"] == 1 and [r.request_id for r in model.calls] == ["t-2"]
    assert VOLUNTEERS not in model.calls[0].user  # a dropped claim is not sent again
    world.claim("t-1", "טענה חדשה.")
    edited = world.edited()
    edited[world.claims[-1]["claim_id"]] = world.claims[-1]
    world.write_edited(edited)
    model = FakeRepairModel(by_text(PLAN))
    assert world.run(model)["due"] == 1 and [r.request_id for r in model.calls] == ["t-1"]
    # Messages unchanged: only the new claim is asked; the rewritten ones are not sent again.
    assert "טענה חדשה." in model.calls[0].user and FIXED not in model.calls[0].user
    assert "Claims (1):" in model.calls[0].user
    assert set(world.answers()["conversations"]["t-1"]["claims"]) == {
        ids(world)[VAGUE], ids(world)[NAMELESS], world.claims[-1]["claim_id"]}


def test_estimate_writes_nothing_and_counts_only_uncached_calls(world: RepairWorld) -> None:
    model = FakeRepairModel(by_text(PLAN))
    result = world.run(model, estimate=True)
    assert model.calls == [] and not world.files.answers.exists()
    assert not world.files.claims.edited.exists()
    estimate = result["estimate"]
    assert estimate["calls"] == 2 and estimate["claims"] == 4 and estimate["batch"] is True
    assert estimate["input_tokens"] > 0 and estimate["usd"][0] < estimate["usd"][1]


def test_only_and_limit_restrict_the_sample(world: RepairWorld) -> None:
    model = FakeRepairModel(by_text(PLAN))
    assert world.run(model, only=["t-2"], apply=False)["due"] == 1
    assert [r.request_id for r in model.calls] == ["t-2"]
    model = FakeRepairModel(by_text(PLAN))
    assert world.run(model, limit=1, apply=False)["due"] == 1
    assert [r.request_id for r in model.calls] == ["t-1"]
    assert set(world.answers()["conversations"]) == {"t-1", "t-2"}


def test_no_apply_then_apply_alone(world: RepairWorld) -> None:
    world.run(FakeRepairModel(by_text(PLAN)), apply=False)
    assert not world.files.claims.edited.exists()
    result = world.run(FakeRepairModel(by_text({})), apply_only=True)
    assert result["apply"]["changed"]["rewritten"] == 2
    assert world.edited()[ids(world)[VAGUE]]["claim_text"] == FIXED


def test_the_first_write_of_a_run_is_backed_up(world: RepairWorld) -> None:
    world.run(FakeRepairModel(by_text({})), apply=False)
    world.run(FakeRepairModel(by_text({})), apply_only=True)  # nothing to change: no file
    assert not world.files.claims.edited.exists()
    world.files.claims.edited.write_bytes(world.files.claims.original.read_bytes())
    before = set(BACKUPS_DIR.glob("claims_edited_*")) if BACKUPS_DIR.is_dir() else set()
    world.files.answers.unlink()
    result = world.run(FakeRepairModel(by_text(PLAN)))
    assert result["apply"]["backup"] is not None
    assert set(BACKUPS_DIR.glob("claims_edited_*")) - before


# ------------------------------------------------------------------ the owner's hand work


def test_a_hand_corrected_or_privacy_pending_claim_is_never_sent_nor_changed(
        world: RepairWorld) -> None:
    claim = ids(world)
    world.claims[0][CORRECTION] = {"at": "x", "text_before": "y", "entities_before": [],
                                   "by": "owner"}
    world.claims[2]["_redactions"] = [{"type": "phone", "value": "050-0000000"}]
    world.write()
    model = FakeRepairModel(by_text(PLAN))
    result = world.run(model)
    sent = "\n".join(r.user for r in model.calls)
    assert VAGUE not in sent and VOLUNTEERS not in sent
    assert result["skipped_for_hand_work"] == {"hand_correction": 1, "privacy_pending": 1}
    edited = world.edited()
    assert edited[claim[VAGUE]][CORRECTION]["by"] == "owner"
    assert DROPPED not in edited[claim[VOLUNTEERS]]


def test_answers_older_than_a_hand_correction_are_not_applied(world: RepairWorld) -> None:
    world.run(FakeRepairModel(by_text(PLAN)), apply=False)
    claim = ids(world)
    payload = {c["claim_id"]: dict(c) for c in world.claims}
    corrections.correct(payload[claim[VAGUE]], "נוסח של הבעלים.", [], "now")
    corrections.correct(payload[claim[VOLUNTEERS]], "נוסח אחר של הבעלים.", [], "now")
    world.files.claims.edited.write_bytes(world.files.claims.original.read_bytes())
    world.write_edited(payload)
    result = world.run(FakeRepairModel(by_text({})), apply_only=True)
    assert result["apply"]["skipped"] == {"hand_correction": 2}
    edited = world.edited()
    assert edited[claim[VAGUE]]["claim_text"] == "נוסח של הבעלים."
    assert DROPPED not in edited[claim[VOLUNTEERS]]


def test_a_claim_placed_by_hand_is_never_dropped_but_may_be_rewritten(world: RepairWorld) -> None:
    claim = ids(world)
    world.pin(allocate_short_id(claim[VOLUNTEERS], ()), allocate_short_id(claim[VAGUE], ()))
    result = world.run(FakeRepairModel(by_text(PLAN)))
    edited = world.edited()
    assert DROPPED not in edited[claim[VOLUNTEERS]]
    assert edited[claim[VAGUE]]["claim_text"] == FIXED
    assert result["apply"]["skipped"] == {"placed_by_hand": 1}
    assert world.answers()["metadata"]["applied"]["hand_placed_rewritten"] == [
        allocate_short_id(claim[VAGUE], ())]
    assert not (world.root / "assignments.json").exists()


def test_undo_and_restore_are_final(world: RepairWorld) -> None:
    world.run(FakeRepairModel(by_text(PLAN)))
    claim = ids(world)
    edited = world.edited()
    corrections.undo(edited[claim[VAGUE]], "later")
    corrections.restore(edited[claim[VOLUNTEERS]], "later")
    world.write_edited(edited)
    assert edited[claim[VAGUE]]["claim_text"] == VAGUE
    assert edited[claim[VAGUE]][REPAIR_UNDONE]["undid"] == "rewrite"
    assert edited[claim[VOLUNTEERS]][REPAIR_UNDONE]["undid"] == "drop"
    result = world.run(FakeRepairModel(by_text({})), apply_only=True)
    assert result["apply"]["skipped"] == {"undone_by_owner": 2}
    # Even when the conversation changes and is asked again, the claims stay as the owner left them.
    world.threads["t-1"].append(message("W8", 6, "עדכון"))
    world.threads["t-2"].append(message("W9", 6, "עדכון"))
    world.write()
    model = FakeRepairModel(by_text(PLAN))
    world.run(model)
    sent = "\n".join(r.user for r in model.calls)
    assert VAGUE not in sent and VOLUNTEERS not in sent
    after = world.edited()
    assert after[claim[VAGUE]]["claim_text"] == VAGUE and CORRECTION not in after[claim[VAGUE]]
    assert DROPPED not in after[claim[VOLUNTEERS]]


def test_a_hand_correction_that_replaced_a_repair_and_is_undone_is_final(world: RepairWorld) -> None:
    world.run(FakeRepairModel(by_text(PLAN)))
    claim = ids(world)
    edited = world.edited()
    corrections.correct(edited[claim[VAGUE]], "נוסח של הבעלים.", [], "later")
    assert edited[claim[VAGUE]][CORRECTION]["after_repair"] is True
    corrections.undo(edited[claim[VAGUE]], "later")
    world.write_edited(edited)
    assert edited[claim[VAGUE]]["claim_text"] == VAGUE
    world.run(FakeRepairModel(by_text({})), apply_only=True)
    assert world.edited()[claim[VAGUE]]["claim_text"] == VAGUE


# ------------------------------------------------------------------ contact details


def test_a_rewrite_with_a_new_phone_goes_to_the_privacy_page_and_undo_puts_all_back(
        world: RepairWorld) -> None:
    claim = ids(world)
    world.claims[1]["_pii_review"] = "accepted"
    world.claims[1]["_pii_reviewed_at"] = "earlier"
    world.write()
    plan = {NAMELESS: {**PLAN[NAMELESS], "text": f"{NAMED} טלפון 050-1234567."}}
    world.run(FakeRepairModel(by_text({**PLAN, **plan})))
    fixed = world.edited()[claim[NAMELESS]]
    assert fixed["claim_text"] == f"{NAMED} טלפון [הוסר]."
    assert fixed["_redactions"] == [{"type": "phone", "value": "050-1234567"}]
    assert fixed[CORRECTION]["scrub"]["privacy_before"] == {
        "_pii_review": "accepted", "_pii_reviewed_at": "earlier"}
    corrections.undo(fixed, "later")
    assert fixed["claim_text"] == NAMELESS and "_redactions" not in fixed
    assert fixed["_pii_review"] == "accepted" and fixed["_pii_reviewed_at"] == "earlier"


def test_a_new_name_that_is_a_contact_detail_is_left_out_of_the_names() -> None:
    claim = {"claim_id": "c", "claim_text": "עורך דין מומלץ.", "entities": ["info@old.example.com"]}
    corrections.repair(claim, "עורך הדין לדוגמה מומלץ, דואל lawyer@example.com.",
                       ["לדוגמה", "lawyer@example.com", "050-1234567", "info@old.example.com"],
                       "1", ["provider_name_dropped"], "")
    # the address is not a name; the one the claim already had stays as the owner has it
    assert claim["entities"] == ["לדוגמה", "info@old.example.com"]
    assert claim["_redactions"] == [{"type": "email", "value": "lawyer@example.com"}]


def test_a_phone_the_owner_already_restored_stays_in_the_rewrite(tmp_path: Path) -> None:
    world = world_of(tmp_path)
    shown = "עורך דין מומלץ לחוזה, טלפון 050-1234567."
    world.claims[1].update(claim_text=shown, _pii_review="restored", _pii_reviewed_at="x")
    world.write()
    plan = {shown: {**PLAN[NAMELESS], "text": f"{NAMED} טלפון 050-1234567."}}
    world.run(FakeRepairModel(by_text(plan)))
    fixed = world.edited()[world.claims[1]["claim_id"]]
    assert fixed["claim_text"] == f"{NAMED} טלפון 050-1234567."
    assert "_redactions" not in fixed and fixed["_pii_review"] == "restored"
    # The Privacy page sees the detail as restored in the current text.
    assert fixed[CORRECTION]["scrub"]["text"] == f"{NAMED} טלפון [הוסר]."
    assert fixed[CORRECTION]["scrub"]["redactions"] == [{"type": "phone", "value": "050-1234567"}]


def test_the_command_line_applies_alone(world: RepairWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    from step_3_extract import repair

    seen: dict[str, Any] = {}
    monkeypatch.setattr(repair, "run", lambda **kwargs: seen.update(kwargs))
    main(["--apply"])
    assert seen["apply_only"] is True
    main(["--only", "t-1", "t-2", "--limit", "3", "--sync", "--estimate"])
    assert seen == {"use_batch": False, "only": ["t-1", "t-2"], "limit": 3, "estimate": True,
                    "apply": True, "apply_only": False}
    for wrong in (["--estimate", "--apply"], ["--estimate", "--no-apply"], ["--limit", "0"],
                  ["--limit", "-2"], ["--apply", "--no-apply"]):
        with pytest.raises(SystemExit):
            main(wrong)
    monkeypatch.undo()
    with pytest.raises(ValueError, match="choose one"):
        repair.run(files=world.files, estimate=True, apply_only=True)
    assert not world.files.claims.edited.exists()


def test_a_dropped_claim_cannot_be_corrected_by_hand_until_restored(world: RepairWorld) -> None:
    world.run(FakeRepairModel(by_text(PLAN)))
    claim = world.edited()[ids(world)[VOLUNTEERS]]
    with pytest.raises(corrections.CorrectionRefused, match="Restore it first"):
        corrections.correct(claim, "נוסח חדש.", [], "now")
    corrections.restore(claim, "now")
    corrections.correct(claim, "נוסח חדש.", [], "now")
    assert claim[CORRECTION]["by"] == "owner" and DROPPED not in claim


# ------------------------------------------------------------------ round 2 (review)


def test_claims_deleted_on_the_entities_page_are_never_asked_changed_or_counted(
        world: RepairWorld) -> None:
    claim = ids(world)
    world.run(FakeRepairModel(by_text({})), apply=False)  # judged before the deletion
    stored = world.answers()
    for answer, cid in ((PLAN[VAGUE], claim[VAGUE]), (PLAN[VOLUNTEERS], claim[VOLUNTEERS])):
        thread = "t-1" if cid == claim[VAGUE] else "t-2"
        stored["conversations"][thread]["claims"][cid].update(
            {"verdict": "keep", "faults": [], "text": "", "entities": [], "note": "", **answer})
    write_json_file(stored, world.files.answers)
    write_json_file({"entities": [], "deleted_claims": [claim[VAGUE], claim[VOLUNTEERS]]},
                    world.files.entities)
    result = world.run(FakeRepairModel(by_text({})), apply_only=True)
    assert result["apply"]["skipped"] == {"deleted_by_owner": 2}
    assert not world.files.claims.edited.exists()
    # A fresh conversation does not send them either.
    world.files.answers.unlink()
    model = FakeRepairModel(by_text(PLAN))
    asked = world.run(model, apply=False)
    sent = "\n".join(r.user for r in model.calls)
    assert VAGUE not in sent and VOLUNTEERS not in sent
    assert asked["skipped_for_hand_work"] == {"deleted_by_owner": 2}


def test_the_summary_leaves_deleted_claims_out_and_counts_a_dropped_rewrite_as_dropped(
        world: RepairWorld) -> None:
    plan = {GOOD: {"verdict": "rewrite", "faults": ["not_faithful"],
                   "text": "בקליניקה בטא ההמתנה לתור היא כשלושה חודשים.",
                   "entities": ["קליניקה בטא"], "note": "Another clinic."}}
    world.run(FakeRepairModel(by_text({**PLAN, **plan})))
    claim = ids(world)
    applied = world.answers()["metadata"]["applied"]
    assert applied["rewritten"] == 3 and applied["names_gone"] == ["קליניקה אלפא", "קנדה"]
    # The owner deletes the clinic's rewritten claim; another claim is rewritten, then dropped.
    edited = world.edited()
    corrections.drop(edited[claim[VAGUE]], "later", ["dated"], "Old.")
    world.write_edited(edited)
    write_json_file({"entities": [], "deleted_claims": [claim[GOOD]]}, world.files.entities)
    world.run(FakeRepairModel(by_text({})), apply_only=True)
    applied = world.answers()["metadata"]["applied"]
    assert applied["rewritten"] == 1 and applied["dropped"] == 2
    assert applied["names_gone"] == []  # the deleted claim's lost names are not counted


def test_a_rewrite_that_holds_the_mark_is_not_applied(tmp_path: Path) -> None:
    world = world_of(tmp_path)
    shown = "עורך דין מומלץ, טלפון [הוסר], דואל lawyer@example.com."
    world.claims[1].update(claim_text=shown, _pii_review="partial", _pii_reviewed_at="x")
    world.write()
    plan = {
        # (a) the rewrite keeps the mark and the restored e-mail
        shown: {**PLAN[NAMELESS], "text": f"{NAMED} טלפון [הוסר], דואל lawyer@example.com."},
        # (b) the rewrite keeps a mark and adds a new e-mail
        VAGUE: {**PLAN[VAGUE], "text": f"{FIXED} [הוסר] new@example.com"},
    }
    result = world.run(FakeRepairModel(by_text(plan)))
    assert result["apply"]["skipped"] == {"rewrite_holds_mark": 2}
    assert not world.files.claims.edited.exists() or all(
        CORRECTION not in c for c in world.edited().values())
    with pytest.raises(corrections.CorrectionRefused, match="holds the mark"):
        corrections.repaired_wording(world.claims[0], "טקסט [הוסר].", [])


def test_a_decided_privacy_claim_is_asked_alone_and_merged(world: RepairWorld) -> None:
    claim = ids(world)
    world.claims[0]["_redactions"] = [{"type": "phone", "value": "050-0000000"}]
    world.write()
    world.run(FakeRepairModel(by_text(PLAN)))
    assert claim[VAGUE] not in world.answers()["conversations"]["t-1"]["claims"]
    first_rewrite = world.edited()[claim[NAMELESS]][CORRECTION]
    # The owner decides on the Privacy page; the next run asks that claim alone.
    edited = world.edited()
    del edited[claim[VAGUE]]["_redactions"]
    edited[claim[VAGUE]]["_pii_review"] = "accepted"
    world.write_edited(edited)
    model = FakeRepairModel(by_text(PLAN))
    result = world.run(model)
    assert [r.request_id for r in model.calls] == ["t-1"] and "Claims (1):" in model.calls[0].user
    assert NAMED not in model.calls[0].user  # the rewritten one is not sent again
    entry = world.answers()["conversations"]["t-1"]
    assert set(entry["claims"]) == {claim[VAGUE], claim[NAMELESS]}
    assert entry["prompt_version"] == REPAIR_CONFIG["prompt_version"]
    assert entry["model"] == "claude-opus-5-5"
    assert result["apply"]["changed"]["rewritten"] == 1
    assert world.edited()[claim[NAMELESS]][CORRECTION] == first_rewrite  # rewritten once only
    second = FakeRepairModel(by_text(PLAN))
    assert world.run(second)["due"] == 0 and second.calls == []


def test_an_unknown_only_id_is_logged_and_the_others_are_asked(
        world: RepairWorld, caplog: pytest.LogCaptureFixture) -> None:
    model = FakeRepairModel(by_text({}))
    with caplog.at_level("WARNING"):
        result = world.run(model, only=["t-2", "t-none"], apply=False)
    assert result["due"] == 1 and [r.request_id for r in model.calls] == ["t-2"]
    assert any("--only t-none" in record.message for record in caplog.records)


def test_a_later_rewrite_without_a_detail_refreshes_what_the_privacy_page_shows() -> None:
    claim = {"claim_id": "c", "claim_text": "עורך דין מומלץ.", "entities": [],
             "_pii_review": "accepted", "_pii_reviewed_at": "earlier"}
    corrections.repair(claim, "עורך הדין לדוגמה, טלפון 050-1234567.", ["לדוגמה"], "1", ["x"], "")
    assert claim["_redactions"] == [{"type": "phone", "value": "050-1234567"}]
    claim.pop("_redactions")
    claim.update(_pii_review="accepted", _pii_reviewed_at="decided")  # the owner decides
    corrections.repair(claim, "עורך הדין לדוגמה מומלץ לחוזה.", ["לדוגמה"], "2", ["x"], "")
    scrub = claim[CORRECTION]["scrub"]
    assert scrub["text"] == claim["claim_text"] and scrub["redactions"] == []
    assert scrub["privacy_before"] == {"_pii_review": "accepted", "_pii_reviewed_at": "earlier"}
    corrections.undo(claim, "3")
    assert claim["claim_text"] == "עורך דין מומלץ." and claim["_pii_reviewed_at"] == "earlier"
