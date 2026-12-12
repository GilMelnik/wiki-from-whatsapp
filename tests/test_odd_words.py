"""Odd words (``page_engine.model.odd_words``): letters of two alphabets in one word, or a digit
inside a Hebrew word; the problem line in step 8's checks, kept text, a fix and a language edit
that bring one. Made-up Hebrew only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from page_engine.fixes.fix import PageParts, checked
from page_engine.fixes.language import LanguageCheck, kept_edits
from page_engine.model.checks import AnswerRules, problems, sentences
from page_engine.model.inputs import Corpus, PageContext
from page_engine.model.odd_words import odd_words
from tests.pages_fixtures import IDS, PagesWorkspace, article, points_of

HEAD = ("these words hold letters of two alphabets, or a digit inside a Hebrew word; write each "
        "as the word it is meant to be, in one alphabet: ")
A, B = IDS[0], IDS[1]
MIXED = "הס" + "ke" + "ם"
DIGIT = "הס" + "3" + "כם"
BODY = f"פתיח על העמוד.[^{A}]\n\n## חלק\n\nמשפט על ההסכם.[^{B}] משפט אחרון.\n"


@pytest.mark.parametrize("text,found", [
    (f"חתמנו על {MIXED} חדש", [MIXED]),
    (f"חתמנו על {DIGIT} חדש", [DIGIT]),
    (f"{MIXED} ועוד {MIXED} ו{DIGIT}", [MIXED, "ו" + DIGIT]),
    ("Cаre clinic", ["Cаre"]),  # a Cyrillic letter inside a Latin name
    ("ב2026, ב-2026, סעיף 101א, כ3000 דולר", []),  # digits at an end of the word
    ("בדיקת G6PD, טופס N600K, נגיף H1N1", []),  # Latin names with a digit inside
    ("ה-IVF, PGT-A, ארה״ב, צה\"ל, ג'ורג'יה", []),  # a hyphen or a quote mark ends a word
    ("400μg של חומצה פולית", []),  # a Greek letter used as a symbol
    ("שָׁלוֹם לכולם", []),  # vowel points are part of the word
    ("[^g-0a1b2c3d] [[costs|עלויות]] https://example.com/a1b2", []),
    ("", []),
])
def test_what_is_an_odd_word_and_what_is_not(text: str, found: list[str]) -> None:
    assert odd_words(text) == found


def _rules(**changes: Any) -> AnswerRules:
    return AnswerRules(page_id="p", allowed_ids=frozenset(IDS), main_ids=(A, B), required_ids=(),
                       page_targets=frozenset({"p"}), label_targets=frozenset(), **changes)


def _answer(body: str) -> dict[str, Any]:
    return {"body": body, **points_of([A, B])}


def _odd(found: list[str]) -> list[str]:
    return [problem for problem in found if problem.startswith(HEAD)]


def test_the_checks_name_every_odd_word_in_one_line() -> None:
    assert _odd(problems(_answer(BODY), _rules())) == []
    body = BODY.replace("ההסכם", MIXED).replace("## חלק", f"## חלק {DIGIT}")
    assert _odd(problems(_answer(body), _rules())) == [HEAD + f"{DIGIT}, {MIXED}"]


def test_kept_text_is_not_held_to_the_rule_and_new_text_is() -> None:
    old = BODY.replace("ההסכם", MIXED)
    kept = _rules(frozen=frozenset(sentences(old)))
    assert _odd(problems(_answer(old), kept)) == []
    added = old.replace("משפט אחרון.", f"משפט אחרון. עוד {DIGIT} אחד.")
    assert _odd(problems(_answer(added), kept)) == [HEAD + DIGIT]


def _edit(old: str, new: str) -> dict[str, str]:
    return {"old": old, "new": new, "kind": "calque", "why": "reads better"}


def test_a_language_edit_that_brings_an_odd_word_is_dropped() -> None:
    # A language edit may never add a digit (``fixed_changed``); it can move one into a word.
    check = LanguageCheck(_answer(BODY.replace("משפט אחרון", "חיכינו 3 שבועות")), _rules())
    kept, dropped = kept_edits(check, [
        _edit("משפט על ההסכם", f"משפט על {MIXED}"),
        _edit("חיכינו 3 שבועות", "חיכ3ינו שבועות"),
        _edit("פתיח על העמוד", "פתיח קצר על העמוד"),
    ])
    assert [item.edit["new"] for item in kept] == ["פתיח קצר על העמוד"]
    assert dict(dropped) == {"new_problems": 2}
    assert check.alone(_edit("משפט על ההסכם", f"משפט על {MIXED}")).problem == (
        "It brings new problems to step 8's checks: " + HEAD + MIXED)


def test_an_edit_that_puts_right_an_odd_word_is_kept() -> None:
    check = LanguageCheck(_answer(BODY.replace("ההסכם", MIXED)), _rules())
    kept, dropped = kept_edits(check, [_edit(MIXED, "ההסכם")])
    assert [item.edit["new"] for item in kept] == ["ההסכם"] and not dropped


@pytest.fixture()
def agencies(tmp_path: Path) -> tuple[Corpus, PageContext]:
    space = PagesWorkspace(tmp_path)
    corpus = Corpus.load(space.sources, space.plan_path, space.assignments_path)
    return corpus, corpus.context("agencies", corpus.catalogue())


def test_a_fix_that_brings_an_odd_word_cannot_be_accepted(agencies: Any) -> None:
    corpus, context = agencies
    page = PageParts(article(sorted(context.ids), "agencies"), **points_of(context.main_ids))
    fix = {"kind": "pointer", "why": "synthetic", "joins": [], "points": [], "left_out": [],
           "edits": [{"old": "פתיח קצר על הדף.", "new": f"פתיח קצר על {MIXED}."}]}
    result = checked(page, fix, context, corpus.plan)
    assert not result.acceptable
    assert result.problem == "It brings new problems to step 8's checks: " + HEAD + MIXED
