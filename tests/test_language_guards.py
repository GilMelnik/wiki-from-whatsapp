"""The rules a language edit is kept or refused by (``page_engine.fixes.language``): today's
reasons unchanged, now in the package, an edit that breaks a check alone, and the owner's rule
for numbers and dates (2026-12-12): the words around them may change, they may not; a changed
order is shown with a warning. Made-up Hebrew only."""

from __future__ import annotations

from typing import Any

import pytest

from page_engine.fixes.language import (
    LanguageCheck,
    kept_edits,
    number_warning,
    numbers,
    pending,
    read_sentences,
)
from page_engine.model.checks import AnswerRules, sentences
from utils.reconcile import fingerprint

BODY = ("פתיח קצר על הדף.\n\n## חלק\n\n"
        "בשנת 2023 חברים המליצו על סוכנות א.[^g-00000001] "
        "ראו [[costs|עלויות]] ו[[label:usa|ארה\"ב]].[^g-00000002]\n"
        "משפט אחרון כאן.\n")
LEAD = "פתיח קצר על הדף."
IDS = ["g-00000001", "g-00000002"]
NUMBERS = ("הטיפול נמשך שלושה חודשים ונגמר במרץ 2023.\n\n"
           "המתנו שבועיים לתשובה, ואחר כך עוד יומיים.\n\n"
           "הם שילמו 5000 דולר בפעם הראשונה ו-3000 בפעם השנייה.\n")


def edit(old: Any, new: Any) -> dict[str, Any]:
    return {"old": old, "new": new, "kind": "grammar", "why": "reads better"}


def check(body: str, frozen: tuple[str, ...] = ()) -> LanguageCheck:
    rules = AnswerRules(page_id="p", allowed_ids=frozenset(IDS), main_ids=tuple(IDS),
                        required_ids=(), page_targets=frozenset({"p", "costs"}),
                        label_targets=frozenset({"usa"}), frozen=frozenset(frozen))
    return LanguageCheck({"body": body, "points": [], "left_out": []}, rules)


def kept(body: str, edits: list[Any], frozen: tuple[str, ...] = ()) -> tuple[list[Any], dict]:
    found, dropped = kept_edits(check(body, frozen), edits)
    return [item.edit for item in found], dict(dropped)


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
    assert kept(BODY, [edit_]) == ([], {reason: 1})


def test_marks_link_targets_and_numbers_stay_while_words_and_shown_text_change() -> None:
    edits = [edit("[[costs|עלויות]]", "[[costs|העלויות]]"),
             edit("חברים המליצו על סוכנות", "החברים המליצו על הסוכנות")]
    assert kept(BODY, edits) == (edits, {})


def test_an_edit_never_touches_text_an_earlier_edit_wrote() -> None:
    edits = [edit("משפט אחרון", "המשפט האחרון"),
             edit("האחרון כאן", "האחרון פה"),       # inside the first edit's text
             edit("כאן", "פה"),                      # right after it: allowed
             edit(" על הדף", ""),                    # a deletion
             edit("קצר.", "קצרה."),                  # spans the deleted text
             edit("קצר", "קצרה")]                    # before it: allowed
    assert kept(BODY, edits) == ([edits[0], edits[2], edits[3], edits[5]], {"overlap": 2})


def test_a_sentence_proofread_before_is_never_edited() -> None:
    edits = [edit("פתיח קצר", "פתיחה קצרה"), edit("\n\n## חלק", "\n\n## החלק"),
             edit("משפט אחרון כאן", "המשפט האחרון כאן")]
    assert kept(BODY, edits, frozen=(LEAD, "משפט אחרון כאן.")) == ([edits[1]], {"frozen": 2})


def test_an_edit_that_breaks_a_check_alone_is_dropped() -> None:
    # A sentence that opens with a Latin word breaks the Hebrew-first rule: a new problem.
    edits = [edit("משפט אחרון כאן.", "Wise משפט אחרון כאן."), edit("פתיח קצר", "פתיחה קצרה")]
    assert kept(BODY, edits) == ([edits[1]], {"new_problems": 1})
    alone = check(BODY).alone(edits[0])
    assert alone.reason == "new_problems" and "step 8's checks" in alone.problem
    assert check(BODY).alone(edits[1]).problem == ""


def test_the_sentences_a_kept_edit_touches_wait_and_the_others_are_read() -> None:
    found, _ = kept_edits(check(BODY), [edit("משפט אחרון", "המשפט האחרון"), edit("כאן", "פה")])
    read = set(read_sentences(BODY, [item.place for item in found]))
    assert read == {fingerprint(s) for s in sentences(BODY)} - {fingerprint("משפט אחרון כאן.")}
    assert {BODY[a:b] for a, b in pending(BODY, [item.edit for item in found])} == {
        "משפט אחרון כאן."}
    assert pending(BODY, [edit("לא בדף", "x")]) == set()


# ------------------------------------------------------------------ numbers and dates


@pytest.mark.parametrize("old,new", [
    ("הטיפול נמשך שלושה חודשים", "הטיפול ארך שלושה חודשים"),     # words around a number
    ("ונגמר במרץ 2023", "ובמרץ 2023 הוא נגמר"),                   # word order around a date
    ("ונגמר במרץ", "ונגמר בחודש מרץ"),                            # a month with and without ב
    ("שלושה חודשים", "שלושת החודשים"),                            # a form of the same number
    ("המתנו שבועיים", "המתנו שני שבועות"),                       # the same number another way
    ("ואחר כך עוד יומיים", "ולאחר מכן עוד יומיים"),
    ("בפעם הראשונה", "בפעם הראשונה ממש"),                         # an ordinal kept
])
def test_the_words_around_numbers_and_dates_may_change(old: str, new: str) -> None:
    assert kept(NUMBERS, [edit(old, new)]) == ([edit(old, new)], {})
    assert number_warning(old, new) is None


@pytest.mark.parametrize("old,new,reason", [
    ("5000 דולר", "6000 דולר", "fixed_changed"),                  # a number in digits
    ("ונגמר במרץ", "ונגמר באפריל", "number_changed"),             # a month name changed
    ("ונגמר במרץ 2023", "ונגמר ב-2023", "number_changed"),       # a month name removed
    ("ונגמר במרץ", "ונגמר בתחילת מרץ ומאי", "number_changed"),   # a month name added
    ("שלושה חודשים", "ארבעה חודשים", "number_changed"),          # a number word's value
    ("ואחר כך עוד יומיים", "ואחר כך עוד קצת", "number_changed"),  # a number word removed
    ("לתשובה,", "לתשובה אחת,", "number_changed"),                 # a number word added
    ("בפעם הראשונה", "בפעם הקודמת", "number_changed"),            # an ordinal, with ה
    ("ושה חודשים", "ושים חודשים", "number_changed"),              # cuts a number word in two
])
def test_a_changed_number_or_month_is_refused(old: str, new: str, reason: str) -> None:
    assert kept(NUMBERS, [edit(old, new)]) == ([], {reason: 1})


@pytest.mark.parametrize("old,new,warning", [
    ("5000 דולר בפעם הראשונה ו-3000 בפעם השנייה", "3000 דולר בפעם הראשונה ו-5000 בפעם השנייה",
     {"old": ["5000", "הראשונה", "3000", "השנייה"], "new": ["3000", "הראשונה", "5000", "השנייה"]}),
    ("נמשך שלושה חודשים ונגמר במרץ", "נגמר במרץ אחרי שלושה חודשים",
     {"old": ["שלושה", "במרץ"], "new": ["במרץ", "שלושה"]}),
])
def test_numbers_in_another_order_are_kept_with_a_warning(old: str, new: str,
                                                          warning: dict[str, list[str]]) -> None:
    found, dropped = kept_edits(check(NUMBERS), [edit(old, new)])
    assert [item.warning for item in found] == [warning] and not dropped


def test_numbers_are_read_by_value_with_their_prefixes() -> None:
    values = [number.value for number in numbers(
        "ובשלושה כשבועיים המאה אשלושה בשנת 2024 ובמאי [^g-00000001] [[costs|עלויות]]")]
    assert values == ["3", "2", "100", "2024", "month 5"]  # no prefix א, no digits of a mark
    assert [n.value for n in numbers("שני שבועות")] == [n.value for n in numbers("שבועיים")]
    assert [n.value for n in numbers("שלוש")] == [n.value for n in numbers("שלושה")]
    assert [n.value for n in numbers("הראשון")] != [n.value for n in numbers("אחד")]
