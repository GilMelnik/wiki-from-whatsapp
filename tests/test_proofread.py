"""The Hebrew language edit's own rules: which replacements code applies, the check that
sends a body back, a failed call, what a record says was proofread, the tested prompt and the
stage's model (synthetic text)."""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Any

import pytest

from page_engine.model.checks import AnswerRules, problems, sentences
from page_engine.model.rules import HEBREW_FIXED_SPELLINGS, HEBREW_WRITING_RULES
from step_8_write_pages.prompts import WRITE_SYSTEM
from step_8_write_pages.update_prompt import UPDATE_SYSTEM
from step_10_proofread.proofreader import (
    PROOFREAD_CONFIG,
    SCHEMA,
    SYSTEM,
    Proofreader,
    ProofreadJob,
    apply_edits,
    sentence_split,
    user_message,
)
from tests.pages_fixtures import FakeProofreader
from utils.config import LLM_CONFIG, section
from utils.llm_client import LLMClient
from utils.reconcile import fingerprint

BODY = ("פתיח קצר על הדף.\n\n## חלק\n\n"
        "בשנת 2023 חברים המליצו על סוכנות א.[^g-00000001] "
        "ראו [[costs|עלויות]] ו[[label:usa|ארה\"ב]].[^g-00000002]\n"
        "משפט אחרון כאן.\n")
LEAD = "פתיח קצר על הדף."
IDS = ["g-00000001", "g-00000002", "g-00000003", "g-00000004"]
LOGGER = logging.getLogger("test-proofread")


def edit(old: Any, new: Any) -> dict[str, Any]:
    return {"old": old, "new": new, "kind": "grammar", "why": "reads better"}


@pytest.mark.parametrize("edit_,reason", [
    (edit("קצר", "קצר"), "no_change"),
    (edit("לא נמצא בטקסט", "x"), "not_unique"),
    (edit("על", "אל"), "not_unique"),  # twice in the body
    (edit("בשנת 2023", "בשנת 2024"), "fixed_changed"),
    (edit("בשנת 2023 חברים", "לפני שנתיים חברים"), "fixed_changed"),
    (edit("סוכנות א.[^g-00000001]", "סוכנות א."), "fixed_changed"),
    (edit("[[costs|עלויות]]", "[[agencies|עלויות]]"), "fixed_changed"),
    (edit("costs|עלויות", "agencies|עלויות"), "fixed_changed"),  # cuts the link in two
    (edit("[[label:usa|", "[[label:georgia|"), "fixed_changed"),
    (edit("קצר", 5), "malformed"),
    ({"old": "קצר", "new": "קצרה"}, "malformed"),
    ("קצר", "malformed"),
])
def test_an_unsafe_edit_is_dropped_with_its_reason(edit_: Any, reason: str) -> None:
    edited = apply_edits(BODY, [edit_])
    assert edited.body == BODY and edited.applied == [] and edited.dropped == {reason: 1}


def test_marks_link_targets_and_numbers_stay_while_words_and_shown_text_change() -> None:
    edits = [edit("[[costs|עלויות]]", "[[costs|העלויות]]"),
             edit("חברים המליצו על סוכנות", "החברים המליצו על הסוכנות")]
    edited = apply_edits(BODY, edits)
    assert edited.applied == edits and not edited.dropped
    assert "בשנת 2023 החברים המליצו על הסוכנות א.[^g-00000001]" in edited.body
    assert "ראו [[costs|העלויות]] ו[[label:usa|ארה\"ב]].[^g-00000002]" in edited.body


def test_an_edit_never_touches_text_an_earlier_edit_wrote() -> None:
    edits = [edit("משפט אחרון", "המשפט האחרון"),
             edit("האחרון כאן", "האחרון פה"),       # inside the first edit's text
             edit("כאן", "פה"),                      # right after it: allowed
             edit(" על הדף", ""),                    # a deletion
             edit("קצר.", "קצרה."),                  # spans the deleted text
             edit("קצר", "קצרה")]                    # before it: allowed
    edited = apply_edits(BODY, edits)
    assert edited.applied == [edits[0], edits[2], edits[3], edits[5]]
    assert edited.dropped == {"overlap": 2}
    assert edited.body.startswith("פתיח קצרה.\n") and edited.body.endswith("המשפט האחרון פה.\n")


def test_a_sentence_the_update_kept_is_never_edited() -> None:
    edits = [edit("פתיח קצר", "פתיחה קצרה"), edit("\n\n## חלק", "\n\n## החלק"),
             edit("משפט אחרון כאן", "המשפט האחרון כאן")]
    edited = apply_edits(BODY, edits, frozen=[LEAD, "משפט אחרון כאן."])
    assert edited.applied == [edits[1]] and edited.dropped == {"frozen": 2}
    assert edited.body.startswith(f"{LEAD}\n\n## החלק\n")


def _rules(**changes: Any) -> AnswerRules:
    return AnswerRules(page_id="p", allowed_ids=frozenset(IDS), main_ids=tuple(IDS),
                       required_ids=(), page_targets=frozenset({"p", "costs"}),
                       label_targets=frozenset({"usa"}), **changes)


ANSWER = {"body": "פתיח.\n\nאחד.[^g-00000001][^g-00000002] שניים.[^g-00000003][^g-00000004]\n",
          "points": [{"kind": "fact", "statement": f"נקודה {sid}", "claims": [sid]} for sid in IDS],
          "left_out": []}


def test_edits_that_break_a_check_send_the_body_back() -> None:
    told = {"body": "פתיח.\n\nאפס.[^g-00000002] אחד.[^g-00000001] שניים[^g-00000002] וגם שלושה[^g-00000001]. "
                    "ארבע.[^g-00000003] חמש.[^g-00000004]\n",
            "points": [{"kind": "fact", "statement": "נקודה", "claims": IDS[:2]},
                       {"kind": "fact", "statement": "עוד", "claims": IDS[2:3]},
                       {"kind": "fact", "statement": "ועוד", "claims": IDS[3:]}],
            "left_out": []}
    assert problems(told, _rules()) == []
    split = edit("שניים[^g-00000002] וגם שלושה", "שניים[^g-00000002]. וגם שלושה")
    fake = FakeProofreader(lambda page_id, body: [edit("פתיח.", "פתיחה."), split])
    outcome = Proofreader(fake, LOGGER).run([ProofreadJob("p", told, _rules())])["p"]
    assert outcome.body == told["body"] and not outcome.failed
    assert outcome.language_edits["applied"] == [] and outcome.language_edits["dropped"] == {
        "reverted": 2}
    assert "told in more than 3 statements" in outcome.language_edits["reverted"][0]
    # recorded as proofread with nothing applied: none of its sentences is sent again
    assert sentence_split({"body_md": told["body"], "language_edits": outcome.language_edits}) == (
        sentences(told["body"]), [])


def test_a_failed_call_keeps_the_body_and_records_no_sentence() -> None:
    jobs = [ProofreadJob("p", ANSWER, _rules()), ProofreadJob("q", ANSWER, _rules())]
    fake = FakeProofreader(lambda page_id, body: [edit("שניים", "שתיים")], fail={"p"})
    outcomes = Proofreader(fake, LOGGER).run(jobs)
    assert fake.batches == [["p", "q"]]
    failed = outcomes["p"]
    assert failed.failed and failed.body == ANSWER["body"]
    assert failed.language_edits == {"model": "fake-proofread", "failed": failed.language_edits[
        "failed"]}
    done = outcomes["q"]
    assert "שתיים" in done.body and not done.failed
    assert done.language_edits["sentences"] == sorted({fingerprint(s) for s in sentences(done.body)})


def test_a_record_splits_a_body_into_proofread_and_new_sentences() -> None:
    record = {"sentences": [fingerprint(LEAD), fingerprint("משפט אחרון כאן.")]}
    done, new = sentence_split({"body_md": BODY, "language_edits": record})
    assert done == [LEAD, "משפט אחרון כאן."] and new and LEAD not in new
    assert sentence_split({"body_md": BODY}) == ([], sentences(BODY))
    assert sentence_split({"body_md": BODY, "language_edits": {"model": "m", "failed": "x"}})[0] == []


@pytest.mark.parametrize("provider_batch,asked", [(False, True), (True, False)])
def test_without_a_batch_api_or_when_asked_each_page_is_one_call(provider_batch: bool,
                                                                  asked: bool) -> None:
    fake = FakeProofreader(fail={"q"}, batch=provider_batch)
    proofreader = Proofreader(fake, LOGGER, batch=asked)
    outcomes = proofreader.run([ProofreadJob(pid, ANSWER, _rules()) for pid in "pq"])
    assert fake.calls == ["p", "q"] and fake.batches == []
    assert not outcomes["p"].failed and outcomes["q"].failed


def test_a_batch_that_cannot_start_fails_every_page_alone() -> None:
    class Broken(FakeProofreader):
        def complete_batch_json(self, requests: Any) -> dict[str, Any]:
            raise RuntimeError("the batch was not created")

    outcomes = Proofreader(Broken(), LOGGER).run([ProofreadJob(pid, ANSWER, _rules()) for pid in "pq"])
    assert all(o.failed and "not created" in o.language_edits["failed"] for o in outcomes.values())


def test_the_wiki_hebrew_rules_reach_the_writer_and_the_editor() -> None:
    """The owner's rules for Hebrew text on the wiki are two texts, each the same for the
    writer (rules 9 and 10, for a new page and an update) and for the language editor, who
    corrects what breaks them: Hebrew first, and the fixed spellings."""
    for rule in (HEBREW_WRITING_RULES, HEBREW_FIXED_SPELLINGS):
        assert all(rule in prompt for prompt in (WRITE_SYSTEM, UPDATE_SYSTEM, SYSTEM))
    assert "\n9. Hebrew first. " in WRITE_SYSTEM
    assert "\n10. Fixed spellings: " in WRITE_SYSTEM
    assert "only a name or a term in Latin letters stays as it is" in HEBREW_WRITING_RULES
    assert "or they break one of the wiki's two rules above" in SYSTEM
    assert "change only that word" in SYSTEM
    assert 'The word for pregnancy is written "היריון" in every singular form' in SYSTEM
    assert "Academy of the Hebrew Language's rules for spelling without vowel points" in SYSTEM


def test_the_prompt_and_schema_are_the_tested_ones() -> None:
    """Task 57's comparison of four models ran with this schema and with this prompt less two
    lines: the owner's rules of 2026-11-28 (a mostly Hebrew sentence starts with a Hebrew word)
    and of 2026-11-29 (the fixed spellings, extended on 2026-12-05: pregnancy, mother, chair,
    visa and the Academy's rules) were added after it and were not part of that comparison."""
    assert hashlib.sha256(SYSTEM.encode("utf-8")).hexdigest() == (
        "9db654b4cc936d82f7343776a46d62c924764903421eff2ba0e933b50a18b8fd")
    assert hashlib.sha256(json.dumps(SCHEMA, sort_keys=True).encode("utf-8")).hexdigest() == (
        "4b85bdd8eb3c4a7273fcff25e096b8355d61c709f923781b9811288a95fe5973")
    assert user_message("גוף") == "<article>\nגוף\n</article>"


@pytest.mark.parametrize("model", ["claude-opus-5-5", "claude-fable-5-2"])
def test_the_stage_sends_only_what_opus_and_fable_accept(model: str, tmp_path: Path,
                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    stage = LLM_CONFIG["stages"][PROOFREAD_CONFIG["stage"]]
    assert (stage["provider"], stage["model"], stage["thinking_param"]) == (
        "anthropic", "claude-fable-5-2", "high")
    monkeypatch.setitem(stage, "model", model)
    llm = LLMClient.for_stage(PROOFREAD_CONFIG["stage"], cache_dir=tmp_path,
                              max_tokens=PROOFREAD_CONFIG["max_output_tokens"])
    params = llm._provider._message_params(SYSTEM, user_message("גוף"), SCHEMA)
    assert params["model"] == model and params["max_tokens"] == 64000
    assert params["output_config"] == {"effort": "high",
                                       "format": {"type": "json_schema", "schema": SCHEMA}}
    assert not {"temperature", "top_p", "top_k", "thinking"} & set(params)
    assert model in section("update")["estimate"]["usd_per_million_tokens"]
