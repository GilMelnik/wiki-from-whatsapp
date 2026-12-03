"""What a repaired or dropped claim does in steps 3, 4, 5 and 7 and in the claim records (task 90).

The repair's marks are written the way the repair writes them (``step_3_extract.repair`` run on
step 3's own test corpus, or ``corrections.repair`` / ``corrections.drop`` on a claims file),
then the next step runs as the owner would run it, with the fakes of the steps' own tests.
Synthetic data only.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

from step_3_extract import corrections
from step_3_extract.claims import DERIVED_KEYS, claim_id_for
from step_3_extract.corrections import CORRECTION, DROPPED
from step_3_extract.repair_apply import RepairFiles
from step_3_extract.short_ids import allocate_short_id
from step_5_same_complaint.claim_records import ClaimSources, load_claim_records
from step_5_same_complaint.release import Check
from step_5_same_complaint.run import run as run_same_complaint
from tests.assign_fixtures import FakeClassifier, Workspace
from tests.claim_fixtures import claim_record
from tests.repair_support import FakeRepairModel, by_text
from tests.same_complaint_support import FakeModel, World, same_text
from tests.test_claim_correction_downstream import Entities
from tests.test_extract_run import ALPHA, BETA, Corpus, FakeLLM, _claim, _message, answer_by_text
from step_3_extract.repair import run as run_repair
from utils.json_io import read_json_file, write_json_file

DAN = "97250000000@s.whatsapp.net"
REWORDED = "Alpha Agency in Tel Aviv is recommended for the surrogacy contract"
PLAN = {
    "Alpha is recommended": {"verdict": "rewrite", "faults": ["context_missing"],
                             "text": REWORDED, "entities": ["Alpha Agency"], "note": "Which."},
    "Beta costs 5": {"verdict": "drop", "faults": ["empty"], "note": "Says nothing."},
}


def repaired_corpus(root: Path) -> Corpus:
    """Step 3's test corpus, extracted, then repaired: ALPHA rewritten, BETA dropped."""

    corpus = Corpus(root)
    corpus.run(FakeLLM(answer_by_text))
    files = RepairFiles(claims=corpus.artifact, answers=root / "claim_repair.json",
                        assignments=root / "no_assignments.json", threads=root / "threads.json",
                        entities=root / "no_entities.json", export=root / "export.json",
                        tagged=root / "no_tagged.json")
    run_repair(files=files, llm=FakeRepairModel(by_text(PLAN)))  # type: ignore[arg-type]
    return corpus


def edited_of(corpus: Corpus) -> dict[str, dict[str, Any]]:
    return corpus.claims(edited=True)


# ------------------------------------------------------------------ 1. step 3


def test_step_3_rerun_over_unchanged_conversations_keeps_the_repair(tmp_path: Path) -> None:
    corpus = repaired_corpus(tmp_path)
    before = edited_of(corpus)
    assert before[ALPHA]["claim_text"] == REWORDED and before[BETA][DROPPED]
    corpus.export["W5"] = {"reactions": [{"emoji": "👍", "senders": [{"user_name": DAN}]}]}
    llm = FakeLLM(answer_by_text)
    result = corpus.run(llm)
    assert llm.prompts == [] and not result["changes"]["superseded"]
    after = edited_of(corpus)
    assert after[ALPHA] == before[ALPHA]
    assert {k: v for k, v in after[BETA].items() if k not in DERIVED_KEYS} == {
        k: v for k, v in before[BETA].items() if k not in DERIVED_KEYS}
    assert after[BETA]["supporter_count"] == 2  # derived fields still follow the step


def test_step_3_update_of_the_conversations_keeps_the_rewrite_and_the_drop(tmp_path: Path) -> None:
    corpus = repaired_corpus(tmp_path)
    corpus.threads["t-1"].append(_message("W9", "2024-03-01", DAN, "alpha again"))
    corpus.threads["t-2"].append(_message("W8", "2024-03-02", DAN, "beta again"))
    llm = FakeLLM(answer_by_text)
    corpus.run(llm)
    assert len(llm.prompts) == 2 and "C1: Alpha is recommended" in llm.prompts[0]
    after = edited_of(corpus)
    assert after[ALPHA]["claim_text"] == REWORDED and after[ALPHA][CORRECTION]["by"] == "repair"
    assert after[ALPHA]["supporting_message_ids"] == ["W1", "W9"]
    assert after[BETA][DROPPED]["by"] == "repair"
    # The new claims of the update were never judged: the repair asks both conversations again.
    model = FakeRepairModel(by_text({}))
    files = RepairFiles(claims=corpus.artifact, answers=tmp_path / "claim_repair.json",
                        assignments=tmp_path / "none.json", threads=tmp_path / "threads.json",
                        entities=tmp_path / "none.json", export=tmp_path / "export.json",
                        tagged=tmp_path / "none.json")
    assert run_repair(files=files, llm=model)["due"] == 2  # type: ignore[arg-type]


def test_step_3_conversation_cut_anew_keeps_the_marks_only_for_the_same_wording(
        tmp_path: Path) -> None:
    reworded = {"claims": [_claim("Alpha is praised by one member", [1])]}
    for folder, llm in (("same", FakeLLM(answer_by_text)), ("other", FakeLLM(lambda *_: reworded))):
        root = tmp_path / folder
        root.mkdir()
        corpus = repaired_corpus(root)
        corpus.threads["t-1"] = corpus.threads["t-1"][:1]
        result = corpus.run(llm)
        assert result["recut_threads"] == 1
        claims = edited_of(corpus)
        if folder == "same":
            assert claims[ALPHA]["claim_text"] == REWORDED and claims[ALPHA][CORRECTION]
        else:
            assert ALPHA in result["changes"]["dropped_edited"] and ALPHA not in claims
            assert CORRECTION not in claims[claim_id_for("t-1", "Alpha is praised by one member")]
        assert claims[BETA][DROPPED]  # t-2 was not cut


# ------------------------------------------------------------------ 2. claim records


def test_claim_records_leave_a_dropped_claim_out_and_keep_every_short_id(tmp_path: Path) -> None:
    corpus = repaired_corpus(tmp_path)
    sources = {"entities": tmp_path / "no_entities.json", "audit": corpus.audit,
               "contradictions": tmp_path / "no_pairs.json"}
    before = {r["claim_id"]: r for r in load_claim_records(
        ClaimSources(claims=corpus.artifact.original, **sources))}
    after = {r["claim_id"]: r for r in load_claim_records(
        ClaimSources(claims=corpus.artifact.edited, **sources))}
    assert set(after) == {ALPHA}
    assert after[ALPHA]["short_id"] == before[ALPHA]["short_id"]
    assert after[ALPHA]["claim_text"] == REWORDED


def test_a_dropped_claim_keeps_its_short_id_and_takes_none_from_another(tmp_path: Path) -> None:
    claims = [{"claim_id": cid, "thread_id": "t", "claim_text": cid} for cid in ("a", "b", "c")]
    claims[0][DROPPED] = {"at": "x", "by": "repair", "faults": [], "note": ""}
    write_json_file({"claims": claims}, tmp_path / "claims.json")
    write_json_file({"audit": []}, tmp_path / "audit.json")
    records = load_claim_records(ClaimSources(claims=tmp_path / "claims.json",
                                              entities=tmp_path / "none.json",
                                              audit=tmp_path / "audit.json",
                                              contradictions=tmp_path / "none.json"))
    assert [(r["claim_id"], r["short_id"]) for r in records] == [
        ("b", allocate_short_id("b", ())), ("c", allocate_short_id("c", ()))]


# ------------------------------------------------------------------ 3. step 4


def test_step_4_leaves_a_dropped_claim_out(tmp_path: Path) -> None:
    step = Entities(tmp_path)
    alpha = step.id_of("Alpha Agency")
    payload = read_json_file(step.original)
    dropped = payload["claims"][0]  # the only claim of "Alpha Agency"
    corrections.drop(dropped, "now", ["empty"], "Says nothing.")
    edited = tmp_path / "claims_edited.json"
    write_json_file(payload, edited)
    result = step.run(edited)
    after = step.edited()
    assert result["removed_claims"] == 1
    assert step.entity(alpha) is None  # an entity whose every claim was dropped goes
    assert dropped["claim_id"] not in after["claim_entities"]
    assert all(dropped["claim_id"] not in m["claim_ids"] for e in after["entities"] for m in e["members"])
    # restored by the owner: the claim is a claim again and its name is back
    corrections.restore(dropped, "later")
    write_json_file(payload, edited)
    assert step.run(edited)["new_claims"] == 1
    assert dropped["claim_id"] in step.entity(step.id_of("Alpha Agency"))["members"][0]["claim_ids"]


# ------------------------------------------------------------------ 4. step 7


def test_step_7_asks_a_rewritten_claim_again_keeps_a_pinned_one_and_drops_a_dropped_one(
        tmp_path: Path) -> None:
    work = Workspace(tmp_path)
    work.run()
    pinned = work.edited()
    pinned["assignments"][claim_record(4)["short_id"]].update(pages=["hospital"], manual=True)
    work.write_edited(pinned)
    payload = read_json_file(work.sources.claims)
    claims = {c["claim_id"]: c for c in payload["claims"]}
    for n in (0, 4):
        claim = claims[claim_record(n)["claim_id"]]
        corrections.repair(claim, f"Repaired claim {n} about topic 2.", claim["entities"], "now",
                           ["context_missing"], "Which.")
    corrections.drop(claims[claim_record(6)["claim_id"]], "now", ["dated"], "Old.")
    edited = work.sources.claims.with_name("claims_edited.json")
    write_json_file(payload, edited)
    work.sources = replace(work.sources, claims=edited)
    classifier = FakeClassifier()
    result = work.run(classifier)
    asked = {state.split("\n")[0] for state, _ in classifier.items}
    assert asked == {"Repaired claim 0 about topic 2."}
    assert result["written"]
    records = work.edited()["assignments"]
    assert records[claim_record(0)["short_id"]]["pages"] == ["clinics"]
    assert records[claim_record(4)["short_id"]] == pinned["assignments"][claim_record(4)["short_id"]]
    assert claim_record(6)["short_id"] not in records


# ------------------------------------------------------------------ 5. step 5


def test_step_5_asks_again_after_a_rewrite_and_no_longer_counts_a_dropped_claim(
        tmp_path: Path) -> None:
    world = World(tmp_path)
    kept = world.add(["e0001"], [1], text="They kept my deposit.")
    lost = world.add(["e0001"], [2], text="The deposit never came back.")
    world.add(["e0001"], [3], text="Very slow answers.")
    first = world.add(["e0002"], [4], text="The clinic lost the deposit.")
    second = world.add(["e0002"], [5], text="The clinic kept the deposit too.")
    sources = world.write()
    model = FakeModel(same_text({"deposit": "did not return the deposit"}))
    run_same_complaint(sources=sources, llm=model)
    assert len(model.calls) == 2
    payload = read_json_file(sources.claims)
    claims = {c["claim_id"]: c for c in payload["claims"]}
    short_to_claim = {r["short_id"]: r["claim_id"] for r in world.records}
    claim = claims[short_to_claim[kept]]
    corrections.repair(claim, "Agency One kept my deposit for a year.", claim["entities"], "now",
                       ["context_missing"], "Whose.")
    corrections.drop(claims[short_to_claim[second]], "now", ["empty"], "Nothing.")
    edited = sources.claims.with_name("claims_edited.json")
    write_json_file(payload, edited)
    sources = replace(sources, claims=edited)
    records = load_claim_records(sources)
    assert second not in {r["short_id"] for r in records}
    result = run_same_complaint(sources=sources, llm=model)
    assert result["due"] == 1 and model.calls[-1].request_id == "e0001" and len(model.calls) == 3
    released = set(Check.load(load_claim_records(sources), sources).released)
    assert {kept, lost} <= released and first not in released
    assert json.loads(edited.read_text(encoding="utf-8"))["claims"][0]["claim_text"].startswith("Agency")
