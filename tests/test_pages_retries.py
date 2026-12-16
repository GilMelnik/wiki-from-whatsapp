"""The page writer does not pay for retries that code can avoid (tasks 27c, 27d), fake model only.

A sentence may carry any number of marks; a dispute or a change may be told in more statements
than another point; the rendered prompts are pinned to the character. Every page here is
synthetic.
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Any

import pytest

from page_engine.fixes.update_prompt import ClaimDelta, update_prompt, update_request
from page_engine.model.checks import AnswerRules, problems, rules_for, statements
from page_engine.model.inputs import PAGES_CONFIG, Corpus, PageContext
from page_engine.model.points import point_report, told_cap
from step_8_write_pages.prompts import write_prompt
from step_8_write_pages.second_ask import edits_prompt, retry_prompt
from step_8_write_pages.writer import PageWriter
from tests.claim_fixtures import claim_record
from tests.pages_fixtures import IDS, FakeWriter, PagesWorkspace
from utils.llm_client import _flatten

LOGGER = logging.getLogger("test-retries")
LEAD = "A short lead.\n\n## Section\n\n"


def _m(*numbers: int) -> str:
    return "".join(f"[^{IDS[n]}]" for n in numbers)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _answer(body: str, points: list[dict[str, Any]]) -> dict[str, Any]:
    return {"points": points, "left_out": [], "body": body, "questions": ["q?"],
            "related": []}


def _points(*claims: tuple[str, list[int]]) -> list[dict[str, Any]]:
    return [{"kind": kind, "statement": f"point {index}", "claims": [IDS[n] for n in numbers]}
            for index, (kind, numbers) in enumerate(claims)]


@pytest.fixture()
def page(tmp_path: Path) -> tuple[Corpus, PageContext]:
    """``hospital`` with claims 1-9 as main claims, claim 6 disputed."""
    ws = PagesWorkspace(tmp_path)
    ws.write_claims([claim_record(n, opposer_count=int(n == 6), stance="positive")
                     for n in range(len(IDS))])
    payload = ws.assignments()
    for index, short_id in enumerate(IDS):
        payload["assignments"][short_id]["pages"] = ["hospital"] if 1 <= index <= 9 else []
    ws.write_assignments(payload)
    corpus = Corpus.load(ws.sources, ws.plan_path, ws.assignments_path)
    return corpus, corpus.context("hospital", corpus.catalogue())


def _rules(corpus: Corpus, context: PageContext, frozen: tuple[str, ...] = ()) -> AnswerRules:
    return rules_for(context.page_id, context.records, corpus.plan,
                     required=context.required_ids(), frozen=frozen)


# One statement of five marks (the disputed claim 6 among them), one of four.
MANY = LEAD + f"First point told.{_m(4, 2, 3, 1, 6)} Second point told.{_m(5, 7, 8, 9)}\n"
PAIR = _points(("fact", [1, 2, 3, 4, 6]), ("fact", [5, 7, 8, 9]))


# ------------------------------------------------------------------ no cap on the marks


def test_a_sentence_may_carry_any_number_of_marks(page: tuple[Corpus, PageContext]) -> None:
    corpus, context = page
    rules = _rules(corpus, context)
    assert context.required_ids() == [IDS[6]]
    assert problems(_answer(MANY, PAIR), rules) == []
    everything = LEAD + f"One sentence for all.{_m(*range(1, 10))}\n"
    assert problems(_answer(everything, _points(("fact", [1, 2, 3, 4, 6, 5, 7, 8, 9]))), rules) == []


def test_a_page_with_many_marks_per_sentence_is_written_in_one_call_and_untouched(
        page: tuple[Corpus, PageContext]) -> None:
    corpus, context = page
    llm = FakeWriter(respond=lambda system, user, task: _answer(MANY, PAIR))
    text = PageWriter(llm, corpus.plan, LOGGER).write(context)
    assert len(llm.calls) == 1 and text.report["calls"] == 1
    assert text.report["first_problems"] == [] and text.report["final_problems"] == []
    assert text.body == MANY and text.points == PAIR
    assert text.report["repairs"] == [] and text.report["uncited_required"] == []
    assert text.report["marks"] == 9


# ------------------------------------------------------------------ the cap per kind


def _told(kind: str, times: int, page_context: PageContext) -> dict[str, Any]:
    """Point 0 (claim 1, of ``kind``) told ``times`` statements after the lead."""
    told = " ".join(f"Said again {n}.{_m(1)}" for n in range(times))
    points = [{"kind": kind, "statement": "point", "claims": [IDS[1]]},
              {"kind": "fact", "statement": "rest", "claims": [IDS[n] for n in range(2, 10)]}]
    return _answer(f"{LEAD}{told}\nThe rest.{_m(2, 6)}\n", points)


@pytest.mark.parametrize("kind, passes, fails", [("dispute", 4, 5), ("change", 4, 5),
                                                 ("fact", 3, 4), ("condition", 3, 4)])
def test_a_dispute_and_a_change_may_be_told_in_four_statements(
        page: tuple[Corpus, PageContext], kind: str, passes: int, fails: int) -> None:
    corpus, context = page
    rules = _rules(corpus, context)
    assert problems(_told(kind, passes, context), rules) == []
    found = problems(_told(kind, fails, context), rules)
    cap = told_cap(kind)
    assert len(found) == 1 and found[0].startswith(
        f"these points are told in more than {cap} statements after the lead; say each point "
        "once, and after it only what adds something: «point» ")
    assert found[0].endswith(f"({fails} statements)")


def test_every_cap_in_play_is_named_in_its_own_problem(page: tuple[Corpus, PageContext]) -> None:
    corpus, context = page
    rules = _rules(corpus, context)
    told = " ".join(f"Said again {n}.{_m(1)}" for n in range(5))
    more = " ".join(f"Said once more {n}.{_m(2)}" for n in range(4))
    points = [{"kind": "dispute", "statement": "sides", "claims": [IDS[1]]},
              {"kind": "number", "statement": "prices", "claims": [IDS[2]]},
              {"kind": "fact", "statement": "rest", "claims": [IDS[n] for n in range(3, 10)]}]
    found = problems(_answer(f"{LEAD}{told} {more}\nThe rest.{_m(3, 6)}\n", points), rules)
    assert [p.split(" statements")[0] for p in found] == [
        "these points are told in more than 4", "these points are told in more than 3"]
    assert "«sides» (5 statements)" in found[0] and "«prices» (4 statements)" in found[1]
    assert statements(_answer(f"{LEAD}{told}\n", points)["body"])


def test_the_cap_is_a_default_with_exceptions_per_kind() -> None:
    config = PAGES_CONFIG["max_statements_per_point"]
    assert config == {"default": 3, "by_kind": {"dispute": 4, "change": 4}}
    assert PAGES_CONFIG["prompt_version"] == 8
    assert "max_marks_per_statement" not in PAGES_CONFIG
    assert [told_cap(kind) for kind in ("dispute", "change", "fact", "number", "unknown")] == [
        4, 4, 3, 3, 3]


# ------------------------------------------------------------------ a list tells a point once

LIST_POINTS = _points(("fact", [1, 2, 3, 4, 5, 6]), ("fact", [7, 8, 9]))
REST = f"The rest.{_m(7, 8, 9)}\n"


@pytest.mark.parametrize("items", [
    "\n".join(f"- Document {n}.{_m(n)}" for n in range(1, 7)),
    # numbered, loose (blank lines between the items), each item two sentences on two lines
    "\n\n".join(f"{n}. Step {n}.{_m(n)}\n   Its detail.{_m(n)}" for n in range(1, 7)),
])
def test_a_list_of_six_items_tells_its_point_once(page: tuple[Corpus, PageContext],
                                                  items: str) -> None:
    corpus, context = page
    rules = _rules(corpus, context)
    body = f"{LEAD}What to bring:\n\n{items}\n\n{REST}"
    assert problems(_answer(body, LIST_POINTS), rules) == []
    stated = statements(body)
    assert len({s.list_start for s in stated if IDS[7] not in s.marks}) == 1
    assert [s.list_start for s in stated if IDS[7] in s.marks] == [None]
    report = point_report(LIST_POINTS, [], stated, rules.main_ids)
    assert report["retold"] == 0 and report["statements"] == len(stated) > 6  # sentences


def test_four_sentences_or_a_list_and_three_sentences_still_tell_a_point_too_often(
        page: tuple[Corpus, PageContext]) -> None:
    corpus, context = page
    rules = _rules(corpus, context)
    chronicle = f"In 2022.{_m(1)} In 2023.{_m(2)} In 2024.{_m(3, 4)} In 2025.{_m(5, 6)}\n"
    found = problems(_answer(f"{LEAD}{chronicle}{REST}", LIST_POINTS), rules)
    assert len(found) == 1 and found[0].endswith("«point 0» (4 statements)")
    items = "\n".join(f"- Document {n}.{_m(n)}" for n in range(1, 5))
    two_lists = f"{LEAD}{items}\n\nBetween the lists.\n\n- More.{_m(5)}\n- Last.{_m(6)}\n\n{REST}"
    assert problems(_answer(two_lists, LIST_POINTS), rules) == []  # two lists: two statements
    fine = f"{LEAD}{items}\n\nAgain.{_m(5)} And again.{_m(6)}\n{REST}"
    assert problems(_answer(fine, LIST_POINTS), rules) == []  # a list and two sentences: three
    more = f"{LEAD}{items}\n\nAgain.{_m(5)} And again.{_m(6)} And once more.{_m(5)}\n{REST}"
    found = problems(_answer(more, LIST_POINTS), rules)
    assert len(found) == 1 and found[0].endswith("«point 0» (4 statements)")


# ------------------------------------------------------------------ the prompts are pinned


def test_the_rendered_prompts_are_pinned(tmp_path: Path) -> None:
    """The orchestrator re-runs pages on cached model answers; a cache hit needs every prompt
    to be the same text. All five hashes were retaken in task 71b (the prompts say "claim"
    where they said "claim group", ``pages.prompt_version`` 4, and the synthetic pages are
    built from claim records with their short ids); the two system prompts were retaken with
    ``pages.prompt_version`` 5 (rule 6: one pointer sentence to a page the scope sends a subject
    to) and again with ``pages.prompt_version`` 6 (rule 8: every provider the claims name is
    named, with the phone number, e-mail address or website a claim gives) and with
    ``pages.prompt_version`` 7 (rule 9: a mostly Hebrew sentence starts with a Hebrew word;
    rule 10, the fixed spellings, was added under the same version: no page had been written
    with it yet) and with ``pages.prompt_version`` 8 (rule 5: no relative time; rule 11:
    nothing tied to one place in one town, reason ``local``; more fixed spellings; the model
    writes no summary, so the update's ``<current_article>`` meta shows none). The sixth hash,
    the second ask by edits (task 92), was taken with ``pages.prompt_version`` 8; the whole
    answer's second ask (the fifth) is unchanged since 71b. The second and the fourth, the
    update's system and user prompts, were retaken in task 98: the update asks for fixes, never
    the page (the write prompt, the first and the third, did not change). The second was
    retaken once more on the owner's word before the first update ran (OWNER-REQUESTS 121/122):
    a fix is one problem with everything its solution needs, a fix may restructure a sentence
    that takes a change in, and the kinds ``repeat`` and ``new_claim`` merge a detail into the
    sentence that stays. And once after the first three pages (OWNER-REQUESTS 124): a claim
    that gets a sentence of its own is a new point, not a join. The two system prompts were
    retaken on 2026-12-14 on the owner's word (OWNER-REQUESTS 170): rule 5 says a caution
    names the time the information is from, never its age; ``pages.prompt_version`` stays 8,
    so no page is written again for it. The second was retaken on 2026-12-15 on the owner's
    word (OWNER-REQUESTS 171), after the first three pages of the second update: five more
    rules for every fix (when a thing was said is not when it happened, a date the article
    gives stays without a claim behind it, one member's report is told as one member's, a
    disagreeing claim is told next to the sentence it disagrees with, short sentences). And
    once more that day (OWNER-REQUESTS 172 to 174), after the second slice: a claim that
    repeats what the page says adds its mark and may bring the sentence's time up to date,
    never a sentence, and a report is not dated only because it is new."""
    ws = PagesWorkspace(tmp_path)
    corpus = Corpus.load(ws.sources, ws.plan_path, ws.assignments_path)
    context = corpus.context("agencies", corpus.catalogue())
    write_system, write_user = write_prompt(context)
    current = {"body": "גוף.\n", "questions": ["ש?"], "related": [], "points": [],
               "left_out": []}
    request = update_request(context, current, ClaimDelta(), [], {}, {})
    update_system, update_user = update_prompt(context, request)
    retry = retry_prompt(write_user, {"body": "x"}, ["a problem"])
    edits = edits_prompt(write_user, {"body": "x"}, ["a problem"])
    assert [_sha(text) for text in (write_system, update_system, _flatten(write_user),
                                    _flatten(update_user), _flatten(retry), _flatten(edits))] == [
        "97edcbf6afb3f94d5ed55b8b6655a60d1edfee2cc4d541c7c089e637a6b53520",
        "27d5599824eb54b929c36b7414cdb811ae062ac9fb4d922594397c9fa2e85fd6",
        "f25874c8d1915e974137fdee2adc3c26f9c8560b3e8c12900cde2ae9cbcba40d",
        "81a44eae38928fcce3873d1297d1c4198fd94db4897be36eaad9d85f1ca4ec69",
        "39445548c33567a2be9d4420ffe425200136ee062a1c629a6e80863161cfa548",
        "5d6fb83484122e00de1f386e35392297da47a10c3dceeb6d080bbaba36210e11"]
