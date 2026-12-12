"""The rule "Hebrew first" in step 8's checks: the problem line, kept text, ``repair``'s questions,
the fix check, the second ask and step 10's proofreader. Every page here is synthetic."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest

from page_engine.fixes.fix import PageParts, checked
from page_engine.fixes.language import LanguageCheck
from page_engine.model.checks import AnswerRules, problems, repair, sentences
from page_engine.model.inputs import Corpus, PageContext
from step_8_write_pages.second_ask import EDITS_SCHEMA
from step_8_write_pages.writer import PageWriter
from step_10_proofread.proofreader import Proofreader, ProofreadJob
from tests.pages_fixtures import (
    IDS,
    FakeProofreader,
    FakeWriter,
    PagesWorkspace,
    article,
    edits_answer,
    main_ids_in,
    points_of,
)
from utils.llm_client import _flatten

LOGGER = logging.getLogger("test-hebrew-first")
HEAD = ("these open with a word in Latin letters though they hold Hebrew; start each with a "
        "Hebrew word that says what the name or term is, and keep the name itself as it is "
        "written: ")
A, B = IDS[0], IDS[1]


def _rules(**changes: Any) -> AnswerRules:
    return AnswerRules(page_id="p", allowed_ids=frozenset(IDS), main_ids=(A, B), required_ids=(),
                       page_targets=frozenset({"p"}), label_targets=frozenset(), **changes)


def _answer(body: str) -> dict[str, Any]:
    return {"body": body, **points_of([A, B])}


def _latin(found: list[str]) -> list[str]:
    return [problem for problem in found if problem.startswith(HEAD)]


OLD = f"Wise גובה עמלה.[^{A}]"
NEW = f"Revolut גובה פחות.[^{B}]"
BODY = f"פתיח על העמוד.[^{A}]\n\n## חלק\n\nמשפט על העמלה.[^{B}] {OLD}\n"


def test_a_first_write_lists_every_failing_unit_with_its_kind_in_one_line() -> None:
    body = f"פתיח.[^{A}]\n\n## Wise גובה עמלה\n\n- Wise בפריט\n\nמשפט.[^{B}] {OLD}\n"
    assert _latin(problems(_answer(body), _rules())) == [
        HEAD + f"«Wise גובה עמלה» (heading); «Wise בפריט» (list item); «{OLD}» (sentence)"]
    assert _latin(problems(_answer(BODY.replace(OLD, "")), _rules())) == []


def test_kept_text_is_not_held_to_the_rule_and_new_text_is() -> None:
    kept = _rules(frozen=frozenset(sentences(BODY)))
    assert _latin(problems(_answer(BODY), kept)) == []
    added = BODY.replace(f"[^{B}] ", f"[^{B}] {NEW} ")
    assert _latin(problems(_answer(added), kept)) == [HEAD + f"«{NEW}» (sentence)"]


def test_a_failing_question_is_dropped_and_recorded() -> None:
    answer = {**_answer(BODY.replace(OLD, "")), "related": [],
              "questions": ["כמה גובה Wise?", "Wise גובה עמלה?", "NIPT?"]}
    fixed, repairs = repair(answer, _rules())
    assert fixed["questions"] == ["כמה גובה Wise?", "NIPT?"]
    assert repairs == ["dropped a question that opens with a word in Latin letters: "
                       "«Wise גובה עמלה?»"]


# ------------------------------------------------------------------ fixes and the second ask


@pytest.fixture()
def agencies(tmp_path: Path) -> tuple[Corpus, PageContext]:
    space = PagesWorkspace(tmp_path)
    corpus = Corpus.load(space.sources, space.plan_path, space.assignments_path)
    return corpus, corpus.context("agencies", corpus.catalogue())


def _fix(old: str, new: str) -> dict[str, Any]:
    return {"kind": "pointer", "why": "synthetic", "edits": [{"old": old, "new": new}],
            "joins": [], "points": [], "left_out": []}


def test_the_fix_check_holds_only_what_a_fix_adds_or_changes(agencies: Any) -> None:
    corpus, context = agencies
    body = article(sorted(context.ids), "agencies")
    page = PageParts(body, **points_of(context.main_ids))
    adds = checked(page, _fix("פתיח קצר על הדף.", "פתיח קצר על הדף. Wise גובה עמלה."), context,
                   corpus.plan)
    assert not adds.acceptable
    assert adds.problem == ("It brings new problems to step 8's checks: " + HEAD
                            + "«Wise גובה עמלה.» (sentence)")
    old = PageParts(body.replace("פתיח קצר על הדף.", "Wise פותח את הדף."), page.points, [])
    elsewhere = checked(old, _fix("## חלק ראשון", "## החלק הראשון"), context, corpus.plan)
    assert elsewhere.acceptable, elsewhere.problem
    repairs = checked(old, _fix("Wise פותח", "השירות Wise פותח"), context, corpus.plan)
    assert repairs.acceptable, repairs.problem
    both = checked(old, _fix("## חלק ראשון", "## Revolut חלק"), context, corpus.plan)
    assert both.problem.endswith(HEAD + "«Revolut חלק» (heading)")


def test_the_second_ask_names_a_failing_heading(agencies: Any) -> None:
    corpus, context = agencies
    good = article(sorted(context.ids), "agencies")
    bad = good.replace("## חלק ראשון", "## Wise חלק")
    asked: list[str] = []

    def respond(system: Any, user: Any, task: str) -> dict[str, Any]:
        if "<previous_answer>" in _flatten(user):
            asked.append(_flatten(user))
            return edits_answer(("## Wise חלק", "## חלק ראשון"))
        return {**points_of(main_ids_in(user)), "body": bad, "questions": [], "related": []}

    write = FakeWriter(respond=respond)
    text = PageWriter(write, corpus.plan, LOGGER).write(context)
    assert [call["schema"] for call in write.calls][-1] == EDITS_SCHEMA
    assert f"\n- {HEAD}«Wise חלק» (heading)\n" in asked[0]
    assert text.body == good.strip() + "\n" and text.report["final_problems"] == []


# ------------------------------------------------------------------ step 10's proofreader


PROOFREAD = (f"פתיח.[^{A}]\n\n## Wise ראשון\n\n## Revolut שני\n\nמשפט על העמלה.[^{B}]\n")


def _job(body: str) -> ProofreadJob:
    return ProofreadJob("p", LanguageCheck(_answer(body), _rules()))


def _proofread(body: str, edits: list[tuple[str, str]]) -> Any:
    fake = FakeProofreader(lambda page_id, text: [
        {"old": old, "new": new, "kind": "language", "why": "synthetic"} for old, new in edits])
    return Proofreader(fake, LOGGER).run([_job(body)])["p"]


def test_an_edit_that_makes_a_sentence_open_with_latin_is_not_proposed() -> None:
    latin = ("משפט על העמלה.", "Wise משפט על העמלה.")
    outcome = _proofread(PROOFREAD, [latin])
    assert outcome.proposals == [] and outcome.language_edits["dropped"] == {"new_problems": 1}
    alone = _job(PROOFREAD).check.alone({"old": latin[0], "new": latin[1], "kind": "language",
                                         "why": "synthetic"})
    assert alone.problems == [
        HEAD + "«Wise ראשון» (heading); «Revolut שני» (heading); "
        f"«Wise משפט על העמלה.[^{B}]» (sentence)"]


def test_an_edit_that_repairs_one_of_two_failing_headings_is_proposed() -> None:
    outcome = _proofread(PROOFREAD, [("## Wise ראשון", "## השירות Wise הראשון")])
    assert [proposal["new"] for proposal in outcome.proposals] == ["## השירות Wise הראשון"]
    assert outcome.language_edits["dropped"] == {}
