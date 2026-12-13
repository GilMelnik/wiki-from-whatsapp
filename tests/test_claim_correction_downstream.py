"""What a claim corrected by hand does in steps 3, 4, 5 and 7 (task 89): proven, not assumed.

Every correction here is saved the way the tool saves it (``PiiReviewStore.correct``: only
``claims_edited.json`` changes, created from the original on the first save), then the next
step runs as the owner would run it (never ``--rebuild``), with the fakes of the steps' own
tests. Nothing here comes from real data; no step is changed.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

from step_3_extract.corrections import CORRECTION
from review_tool.tools.pii.store import PiiReviewStore
from step_4_entities.records import claim_entity_index
from step_4_entities.run import run as run_entities
from step_5_same_complaint.claim_records import load_claim_records
from step_5_same_complaint.release import WAITING, Check
from step_5_same_complaint.run import run as run_same_complaint
from tests.assign_fixtures import FakeClassifier, Workspace
from tests.claim_fixtures import claim_record
from tests.entities_fixtures import write_chat
from tests.same_complaint_support import FakeModel, World, same_text
from tests.test_entities_update import BASE, CountingAnalyzer
from step_3_extract.claims import claim_id_for
from tests.test_extract_run import ALPHA, BETA, Corpus, FakeLLM, _claim, _message, answer_by_text
from utils.json_io import write_json_file
from utils.paths import Artifact

DAN = "97250000000@s.whatsapp.net"


def correct(original: Path, claim_id: str, text: str, names: list[str]) -> Path:
    """Correct one claim as the tool does; returns the edited claims file."""

    edited = original.with_name("claims_edited.json")
    PiiReviewStore(original, edited).correct(claim_id, text, names)
    return edited


def claims_of(path: Path) -> dict[str, dict[str, Any]]:
    return {c["claim_id"]: c for c in json.loads(path.read_text(encoding="utf-8"))["claims"]}


# ------------------------------------------------------------------ 1. step 3


def test_step_3_rerun_over_unchanged_conversations_keeps_the_correction(tmp_path: Path) -> None:
    corpus = Corpus(tmp_path)
    corpus.run(FakeLLM(answer_by_text))
    edited = correct(corpus.artifact.original, ALPHA, "Alpha Agency is recommended", ["Alpha Agency"])
    before = claims_of(edited)[ALPHA]
    # A reaction elsewhere changes counts only: still no model call.
    corpus.export["W5"] = {"reactions": [{"emoji": "👍", "senders": [{"user_name": DAN}]}]}
    llm = FakeLLM(answer_by_text)
    result = corpus.run(llm)
    assert llm.prompts == [] and not result["changes"]["superseded"]
    after = claims_of(edited)
    assert after[ALPHA] == before  # text, names, _correction and the claim id, all kept
    assert after[ALPHA][CORRECTION]["text_before"] == "Alpha is recommended"
    assert after[ALPHA][CORRECTION]["entities_before"] == ["Alpha"]
    assert corpus.claims()[ALPHA]["claim_text"] == "Alpha is recommended"  # the original: step 3's
    assert after[BETA]["supporter_count"] == 2  # an untouched claim follows the step


def test_step_3_update_of_the_conversation_keeps_the_correction(tmp_path: Path) -> None:
    """New messages join the claim's conversation: one update call, which lists the claim as
    step 3 wrote it (the original file), not as corrected; the correction stays in the edited
    file and its evidence is brought up to date."""

    corpus = Corpus(tmp_path)
    corpus.run(FakeLLM(answer_by_text))
    edited = correct(corpus.artifact.original, ALPHA, "Alpha Agency is recommended", ["Alpha Agency"])
    corpus.threads["t-1"].append(_message("W9", "2024-03-01", DAN, "alpha again"))
    llm = FakeLLM(answer_by_text)
    corpus.run(llm)
    assert len(llm.prompts) == 1 and "C1: Alpha is recommended" in llm.prompts[0]
    alpha = claims_of(edited)[ALPHA]
    assert alpha["claim_text"] == "Alpha Agency is recommended" and alpha[CORRECTION]
    assert alpha["supporting_message_ids"] == ["W1", "W9"]


def test_step_3_conversation_cut_anew_keeps_the_correction_only_for_the_same_wording(
        tmp_path: Path) -> None:
    """The owner re-splits the conversation: step 3 drops all its claims (C3/C14) and reads it
    afresh. When the model writes the claim again in the same words (the same claim id), the
    correction stays; when it words it otherwise, the old claim and its correction are gone
    (the edited file's backup keeps them) and the new claim is uncorrected."""

    reworded = {"claims": [_claim("Alpha is praised by one member", [1])]}
    for folder, llm in (("same", FakeLLM(answer_by_text)), ("other", FakeLLM(lambda *_: reworded))):
        corpus = Corpus(tmp_path / folder)
        corpus.root.mkdir()
        corpus.run(FakeLLM(answer_by_text))
        edited = correct(corpus.artifact.original, ALPHA, "Alpha Agency is recommended",
                         ["Alpha Agency"])
        corpus.threads["t-1"] = corpus.threads["t-1"][:1]
        result = corpus.run(llm)
        assert result["recut_threads"] == 1
        claims = claims_of(edited)
        if folder == "same":
            assert claims[ALPHA]["claim_text"] == "Alpha Agency is recommended" and claims[ALPHA][CORRECTION]
        else:
            assert ALPHA in result["changes"]["dropped_edited"] and ALPHA not in claims
            assert CORRECTION not in claims[claim_id_for("t-1", "Alpha is praised by one member")]


# ------------------------------------------------------------------ 2. claim records


def test_claim_records_give_the_corrected_text_under_the_same_short_id(tmp_path: Path) -> None:
    corpus = Corpus(tmp_path)
    corpus.run(FakeLLM(answer_by_text))
    sources_args = {"entities": tmp_path / "no_entities.json", "audit": corpus.audit}
    from step_5_same_complaint.claim_records import ClaimSources

    before = {r["claim_id"]: r for r in load_claim_records(
        ClaimSources(claims=corpus.artifact.original, **sources_args))}
    edited = correct(corpus.artifact.original, ALPHA, "Alpha Agency is recommended", ["Alpha Agency"])
    after = {r["claim_id"]: r for r in load_claim_records(ClaimSources(claims=edited, **sources_args))}
    assert after[ALPHA]["short_id"] == before[ALPHA]["short_id"]
    assert after[ALPHA]["claim_text"] == "Alpha Agency is recommended"
    assert {k: v for k, v in after[ALPHA].items() if k != "claim_text"} == {
        k: v for k, v in before[ALPHA].items() if k != "claim_text"}


# ------------------------------------------------------------------ 3. step 7


def test_step_7_asks_a_corrected_automatic_claim_again_and_leaves_a_pinned_one(tmp_path: Path) -> None:
    """Claim i is "about topic i % 4" for the fake classifier; correcting claim 0's text to
    topic 2 moves it from agencies to clinics at the next plain run. Claim 4, pinned by hand on
    hospital and corrected too, is not asked. Claim 1, whose entity names alone were corrected,
    is not asked either: step 7 reads the names step 4 filed, which change only at step 4's
    next run."""

    work = Workspace(tmp_path)
    work.run()
    pinned = work.edited()
    pinned["assignments"][claim_record(4)["short_id"]].update(pages=["hospital"], manual=True)
    work.write_edited(pinned)
    original = work.sources.claims
    for n, text, names in ((0, "Corrected claim about topic 2.", None),
                           (4, "Corrected pinned claim about topic 2.", None),
                           (1, None, ["Another body"])):
        record = claim_record(n)
        correct(original, record["claim_id"], text or record["claim_text"],
                names if names is not None else record["entity_names"])
    work.sources = replace(work.sources, claims=original.with_name("claims_edited.json"))
    classifier = FakeClassifier()
    result = work.run(classifier)
    asked = {state.split("\n")[0] for state, _ in classifier.items}
    assert asked == {"Corrected claim about topic 2."}
    assert result["full"] == 1 and result["written"]
    records = work.edited()["assignments"]
    assert records[claim_record(0)["short_id"]]["pages"] == ["clinics"]
    assert records[claim_record(4)["short_id"]] == pinned["assignments"][claim_record(4)["short_id"]]


# ------------------------------------------------------------------ 4. step 4


class Entities:
    """Step 4 on BASE (``test_entities_update``), spelling rules only, in ``root``."""

    def __init__(self, root: Path) -> None:
        self.original = root / "claims.json"
        write_json_file({"claims": list(BASE)}, self.original)
        self.artifact = Artifact(root / "entities.json", root / "entities_edited.json")
        self.root = root
        self.threads = write_chat(root / "threads.json")
        self.run(self.original)

    def run(self, claims: Path) -> dict[str, Any]:
        return run_entities(claims_path=claims, artifact=self.artifact, analyzer=CountingAnalyzer(),
                            analysis_path=self.root / "analysis.json",
                            seed_path=self.root / "no_seed.json",
                            changes_path=self.root / "entity_changes.json",
                            threads_path=self.threads, match=False)

    def edited(self) -> dict[str, Any]:
        return json.loads(self.artifact.edited.read_text(encoding="utf-8"))

    def entity(self, entity_id: str) -> dict[str, Any] | None:
        return next((e for e in self.edited()["entities"] if e["entity_id"] == entity_id), None)

    def id_of(self, name: str) -> str:
        return next(e["entity_id"] for e in self.edited()["entities"]
                    if any(m["name"] == name for m in e["members"]))

    def hand_edit(self, entity_id: str, **fields: Any) -> None:
        payload = self.edited()
        next(e for e in payload["entities"] if e["entity_id"] == entity_id).update(fields)
        write_json_file(payload, self.artifact.edited)


def test_step_4_moves_the_claim_to_its_new_names_and_keeps_the_owners_edits(tmp_path: Path) -> None:
    step = Entities(tmp_path)
    delta, sigma, omega, kappa = (step.id_of(n) for n in ("Delta", "Sigma Insurance", "Omega Lawyers", "Kappa"))
    step.hand_edit(delta, canonical_name="Delta (clinic)", canonical_manual=True, status="accepted")
    step.hand_edit(sigma, canonical_name="Sigma (insurer)", canonical_manual=True)
    step.hand_edit(omega, canonical_name="Omega (law firm)", canonical_manual=True)
    ids_before = {e["entity_id"] for e in step.edited()["entities"]}
    # t2-b named the wrong body; t2-a gets another name but its text still says "Delta Clinic";
    # t3-a was the only claim naming Omega Lawyers.
    correct(step.original, "t2-b", "Sigma Insurance pays for the tests quickly", ["Sigma Insurance"])
    correct(step.original, "t2-a", "Delta Clinic does the medical tests", ["Kappa"])
    edited_claims = correct(step.original, "t3-a", "Alpha Agency prepares the court order", ["Alpha Agency"])
    # Until step 4 runs, the claims still count under the old entities.
    index = claim_entity_index(step.edited()["entities"])
    assert index["t2-b"] == [delta] and index["t3-a"] == [omega]

    result = step.run(edited_claims)
    assert result["changed_claims"] == 3 and "new_entities" not in result
    after = step.edited()
    index = after["claim_entities"]
    assert index["t2-b"] == [sigma]
    assert index["t2-a"] == sorted([delta, kappa])  # the name in its text keeps it under Delta
    assert index["t3-a"] == [step.id_of("Alpha Agency")]
    assert step.entity(delta)["canonical_name"] == "Delta (clinic)" and step.entity(delta)["status"] == "accepted"
    assert step.entity(sigma)["canonical_name"] == "Sigma (insurer)"
    # The entity no claim names any more is removed, with the owner's name for it.
    assert step.entity(omega) is None
    assert {e["entity_id"] for e in after["entities"]} == ids_before - {omega}


# ------------------------------------------------------------------ 5. step 5


def test_step_5_asks_again_about_every_list_the_corrected_claim_is_in(tmp_path: Path) -> None:
    world = World(tmp_path)
    kept = world.add(["e0001"], [1], text="They kept my deposit.")
    lost = world.add(["e0001"], [2], text="The deposit never came back.")
    world.add(["e0001"], [3], text="Very slow answers.")
    world.add(["e0002"], [4], text="The clinic lost the deposit.")
    world.add(["e0002"], [5], text="The clinic kept the deposit too.")
    sources = world.write()
    model = FakeModel(same_text({"deposit": "did not return the deposit"}))
    run_same_complaint(sources=sources, llm=model)
    assert len(model.calls) == 2
    assert set(Check.load(load_claim_records(sources), sources).released) >= {kept, lost}

    claim_id = next(r["claim_id"] for r in world.records if r["short_id"] == kept)
    edited = correct(sources.claims, claim_id, "They kept my deposit for a year.", ["Agency One"])
    sources = replace(sources, claims=edited)
    waiting = Check.load(load_claim_records(sources), sources)
    assert waiting.states["e0001"] == WAITING and waiting.states["e0002"] != WAITING
    assert not {kept, lost} & set(waiting.released)  # withheld again until the check runs
    result = run_same_complaint(sources=sources, llm=model)
    assert result["due"] == 1 and model.calls[-1].request_id == "e0001" and len(model.calls) == 3
    assert set(Check.load(load_claim_records(sources), sources).released) >= {kept, lost}
