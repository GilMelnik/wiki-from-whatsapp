"""The page's points and the checks that replace the cited-share floor (task 27b), offline.

The owner's own example (2026-11-11: a paragraph that tells the same recommendation again and
again, and the reduction they asked for) is the test case of the "told once" check. Every
other claim is synthetic (``pages_fixtures``).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest

from page_engine.fixes.update_prompt import UPDATE_SCHEMA, UPDATE_SYSTEM
from page_engine.model.checks import prose_words, problems, repair, rules_for, statements
from page_engine.model.inputs import PAGES_CONFIG, Corpus, PageContext
from page_engine.model.points import KINDS, REASONS, account, point_report, tidy
from step_8_write_pages.prompts import WRITE_SCHEMA, WRITE_SYSTEM, write_prompt
from step_8_write_pages.writer import PageWriter
from tests.claim_fixtures import claim_record
from step_8_write_pages.second_ask import EDITS_SCHEMA
from tests.pages_fixtures import IDS, FakeWriter, PagesWorkspace, edits_answer
from utils.llm_client import _flatten

LOGGER = logging.getLogger("test-points")
LEAD = "פתיח קצר על הדף.\n\n## מתי להגיע ליעד לפני הלידה\n\n"


def _m(*numbers: int) -> str:
    return "".join(f"[^{IDS[n]}]" for n in numbers)


# The owner's paragraph (task 27b's brief), its footnotes 1-9 as marks of claims 1-9.
LONG = LEAD + (
    "ההמלצה הנפוצה בקבוצה היא להגיע ליעד סביב שבועות 36–37 להריון. בשנת 2022 חברים המליצו "
    f"להגיע כשלושה שבועות לפני התאריך המשוער{_m(1)}, ובמאי 2024 נאמרה אותה המלצה, עם הערה "
    f"שבלידה מוקדמת ייתכן צורך בהקדמה דחופה של הטיסות{_m(2)}. ביולי 2023 שלושה חברים ציינו טווח "
    "של שבוע 36 עד 38: שבוע 36 בהיריון תאומים ושבוע 38 בהיריון יחיד, בהתאם להיסטוריה הרפואית "
    f"של הפונדקאית{_m(3)}. באוקטובר 2023 חמישה חברים הדגישו שהמועד תלוי בסוג ההיריון, "
    "בהיסטוריית הלידות של הפונדקאית ובסיבוכים כמו רעלת היריון, והורים רבים בוחרים להגיע סביב "
    f"שבועות 36–37{_m(4)}. עוד ציינו חברים שבהריון יחיד אפשר להגיע בשבועות 36–38, וכך נמנעים "
    f"מהחלפת טיסות ודירות ברגע האחרון{_m(5)}. בהריון תאומים הוצע להגיע עד שבוע 35{_m(6)}, "
    f"ובאוקטובר 2024 חבר אחד המליץ על שבועות 36–37{_m(7)}.\n"
    "המלצה עדכנית יותר, מאפריל 2025 ובגיבוי שבעה חברים: להגיע לכל המאוחר בשבוע 37, ואף בשבוע "
    "36 למי שיכול לעבוד מרחוק, כדי להימנע מעלויות גבוהות של שינוי טיסות במקרה של לידה "
    f"מוקדמת{_m(8)}. בפברואר 2025 ארבעה חברים הזהירו שתכנון טיולים מורכבים או טיסות פנים "
    "בארה״ב בשבועות שלפני התאריך המשוער מסכן בהקפצה פתאומית, והציעו לשכור דירה כבסיס קבוע "
    f"ולצאת ממנה רק לגיחות קצרות בסופי שבוע{_m(9)}.\n"
)
# The reduction the owner asked for: the common view once, then only what adds something.
SHORT = LEAD + (
    f"ההמלצה הנפוצה בקבוצה היא להגיע ליעד סביב שבועות 36–37 להריון.{_m(8, 7, 1)} חברים הדגישו "
    "שהמועד תלוי בסוג ההיריון, בהיסטוריית הלידות של הפונדקאית ובסיבוכים כמו רעלת "
    f"היריון.{_m(4)} בהריון תאומים הוצע להגיע עד שבוע 35.{_m(6, 3)} חברים הזהירו שתכנון "
    "טיולים מורכבים או טיסות פנים בארה״ב בשבועות שלפני התאריך המשוער מסכן בהקפצה פתאומית, "
    f"והציעו לשכור דירה כבסיס קבוע ולצאת ממנה רק לגיחות קצרות בסופי שבוע.{_m(9)}\n"
)
POINTS = [
    {"kind": "common_view", "statement": "להגיע סביב שבועות 36–37",
     "claims": [IDS[8], IDS[7], IDS[1], IDS[2], IDS[5]]},
    {"kind": "condition", "statement": "המועד תלוי בסוג ההיריון ובסיבוכים", "claims": [IDS[4]]},
    {"kind": "number", "statement": "בתאומים מוקדם יותר, עד שבוע 35", "claims": [IDS[6], IDS[3]]},
    {"kind": "warning", "statement": "לא לתכנן טיולים מורכבים לפני התאריך", "claims": [IDS[9]]},
]


def _context(ws: PagesWorkspace, page_id: str) -> tuple[Corpus, PageContext]:
    corpus = Corpus.load(ws.sources, ws.plan_path, ws.assignments_path)
    return corpus, corpus.context(page_id, corpus.catalogue())


def _answer(body: str, points: list[dict[str, Any]],
            left_out: tuple[dict[str, str], ...] | list[dict[str, str]] = ()) -> dict[str, Any]:
    return {"points": points, "left_out": list(left_out), "body": body,
            "questions": ["ש?"], "related": []}


@pytest.fixture()
def example(tmp_path: Path) -> tuple[Corpus, PageContext]:
    """Claims 1-9 (no disputes) are the main claims of ``hospital``."""
    ws = PagesWorkspace(tmp_path)
    ws.write_claims([claim_record(n, opposer_count=0) for n in range(len(IDS))])
    payload = ws.assignments()
    for index, short_id in enumerate(IDS):
        payload["assignments"][short_id]["pages"] = ["hospital"] if 1 <= index <= 9 else []
    ws.write_assignments(payload)
    return _context(ws, "hospital")


@pytest.fixture()
def disputes(tmp_path: Path) -> tuple[Corpus, PageContext]:
    """``hospital``: claims 3 and 6 contradict each other (a linked pair), 7 is disputed by
    one member with no answering claim (a bare count)."""
    ws = PagesWorkspace(tmp_path)
    payload = ws.assignments()
    payload["assignments"][IDS[6]]["pages"] = ["hospital"]
    ws.write_assignments(payload)
    return _context(ws, "hospital")


def _rules(corpus: Corpus, context: PageContext, frozen: tuple[str, ...] = ()) -> Any:
    return rules_for(context.page_id, context.records, corpus.plan,
                     required=context.required_ids(), frozen=frozen)


# ------------------------------------------------------------------ schema and prompt


def test_the_answer_lists_the_points_before_the_body() -> None:
    assert list(WRITE_SCHEMA["properties"]) == ["points", "left_out", "body", "questions",
                                                "related"]
    assert list(UPDATE_SCHEMA["properties"]) == ["fixes"]
    fix = UPDATE_SCHEMA["properties"]["fixes"]["items"]
    assert fix["required"] == ["kind", "why", "edits", "joins", "points", "left_out"]
    assert fix["properties"]["left_out"] == WRITE_SCHEMA["properties"]["left_out"]
    point = WRITE_SCHEMA["properties"]["points"]["items"]
    assert point["required"] == ["kind", "statement", "claims"]
    assert point["properties"]["kind"]["enum"] == list(PAGES_CONFIG["points"]["kinds"]) == list(KINDS)
    reason = WRITE_SCHEMA["properties"]["left_out"]["items"]["properties"]["reason"]
    assert reason["enum"] == list(REASONS) == ["repeats", "trivial", "off_scope", "local"]


def test_the_system_prompt_carries_the_owners_rules() -> None:
    for system in (WRITE_SYSTEM, UPDATE_SYSTEM):
        assert all(f"`{kind}`" in system for kind in KINDS)
        assert "ONE statement per point" in system
        assert "there is no limit on the marks of a sentence" in system
        assert "per sentence" not in system
        assert "ONLY for prices" in system and "do NOT add or contrast their counts" in system
        assert "ההמלצה הנפוצה בקבוצה היא להגיע ליעד סביב שבועות 36–37 להיריון." in system
        assert "{" not in system.split("## What you return")[0]  # every placeholder filled
    assert "An empty list is the right answer for a page that needs nothing." in UPDATE_SYSTEM


def test_a_caution_names_the_time_never_an_age() -> None:
    """The owner's word of 2026-12-14: a caution that information may be out of date says the
    time it is from. The prompt version stays, so no page is written again for it."""
    assert PAGES_CONFIG["prompt_version"] == 8
    for system in (WRITE_SYSTEM, UPDATE_SYSTEM):
        rule_5 = system.split("\n5. ")[1].split("\n6. ")[0]
        assert ("say it may be out of date. Say that with the time the information is from, "
                'never with its age: "נכון לאוגוסט 2023, וייתכן שהמידע כבר אינו עדכני", never '
                '"המידע בן כשנתיים". Everything else carries no date') in rule_5


def test_six_rules_for_a_fix_on_repeats_dates_one_member_disagreement_and_length() -> None:
    """The owner's word of 2026-12-15, after the first three pages of the second update: five more
    rules for every fix (OWNER-REQUESTS 171). After the second slice (172 to 174) a sixth leads
    them: a claim that repeats what the page says adds its mark and may bring the sentence's time
    up to date, never a sentence; and a report is not dated only because it is new. They are in
    the update's instructions only."""
    rules = UPDATE_SYSTEM.split("Rules for every fix:\n")[1].split("\n\n## What you return")[0]
    assert rules.splitlines()[-7:-1] == [
        "- A new claim earns new text only for what the article does not yet say: another fact, "
        "number, condition, provider, change or disagreement. When the article already says it, "
        "in other words or from an earlier time, add only the claim's mark to that sentence. "
        "When that sentence gives a time and the claim is newer, also bring the time up to date, "
        'in as few words as you can: move "נכון ל..." to the claim\'s month, and take out a '
        "warning that the information may be out of date when writing rule 5 no longer asks for "
        "one. That a thing was said again is not news: it adds a mark and at most a newer date, "
        "never a sentence. In an update many claims add only a mark.",
        "- The month in a claim's line is when it was SAID, not when the thing happened: never "
        'date an event by it ("בספטמבר 2026 הקופה דחתה"), unless the claim\'s text itself gives '
        "the date of the event. A new sentence carries a date only where writing rule 5 asks for "
        "one; a report is not dated only because it is new.",
        '- Change a date the article already gives ("נכון ל...") only when a new or changed '
        "claim backs that very statement. A statement that no line of <changes> speaks about "
        "keeps its date.",
        '- One member\'s report is told as one member\'s ("חבר סיפר", "לפי חבר אחד"), never as '
        '"נמסר" and never as a plain fact.',
        "- When a new claim disagrees with what the article already says about the same thing, "
        "tell it next to that sentence and say which is newer. Do not leave the two apart, and "
        "do not set against each other two claims that are about different things.",
        "- Prefer a new short sentence to a longer old one. Do not add a clause to a sentence "
        "that already has two."]
    assert "when it was SAID" not in WRITE_SYSTEM


def test_revision_8_no_relative_time_nothing_local_and_the_pregnancy_spelling() -> None:
    """The owner's rules of 2026-12-05 (``pages.prompt_version`` 8), in both system prompts."""
    assert PAGES_CONFIG["prompt_version"] == 8
    for system in (WRITE_SYSTEM, UPDATE_SYSTEM):
        rule_5 = system.split("\n5. ")[1].split("\n6. ")[0]
        assert rule_5.endswith(
            'Never write a relative time ("לפני כארבע שנים", "בשנה שעברה", "לאחרונה", "בקרוב"), '
            "also when a claim's text has one. A relative time in a claim counts from the month "
            "the claim was said (field 6): work out the year, or the month and the year, and "
            'write that ("ב-2021", "מאז סוף 2023"). Where the time does not matter to the '
            "reader, leave it out.")
        assert ("\n11. Nothing tied to one place in one town. Do not name one branch, shop or "
                "venue in one town, and do not tell a tip that is useful only there.") in system
        assert "goes to `left_out` with the reason `local`." in system
        assert ("  - `local`: useful only in one place in one town (a branch, a shop, a venue or "
                "an activity there)") in system
        assert 'never "הריון"; its plural is "הריונות"' in system
        example = system.split("Example: nine")[1].split("## How to write")[0]
        assert "הריון" not in example and example.count("היריון") == 5
        # the lead is the page's summary; the model writes none
        assert ("Open with a short lead paragraph (no heading) that gives the page's main "
                "takeaways and can be read on its own: it is also what a search result shows "
                "for the page. Then `##`") in system
        assert "This holds for the body, the questions and each point's statement.\n" in system
        assert "summary" not in system
    assert account([], [{"claim": IDS[1], "reason": "local"}], [IDS[1]]).problems() == []


# ------------------------------------------------------------------ the owner's example


def test_the_owners_paragraph_fails_and_their_reduction_passes(example: tuple[Corpus, PageContext]
                                                                ) -> None:
    corpus, context = example
    rules = _rules(corpus, context)
    assert context.main_ids == [IDS[n] for n in range(1, 10)]
    found = problems(_answer(LONG, POINTS), rules)
    assert len(found) == 1 and "told in more than 3 statements" in found[0]
    assert "«להגיע סביב שבועות 36–37» (4 statements)" in found[0]
    assert problems(_answer(SHORT, POINTS), rules) == []
    report = point_report(POINTS, [], statements(SHORT), rules.main_ids)
    assert report == {"points": 4, "points_by_kind": {"common_view": 1, "condition": 1,
                                                      "number": 1, "warning": 1},
                      "left_out": 0, "left_out_share": 0.0, "left_out_by_reason": {},
                      "unaccounted": [], "statements": 4, "marks": 7,
                      "retold": 0, "uncarried": 0}
    assert prose_words(SHORT) < 0.4 * prose_words(LONG)


def test_the_retry_names_the_retold_point_and_the_reduction_is_kept(
        example: tuple[Corpus, PageContext]) -> None:
    corpus, context = example
    answers = iter([_answer(LONG, POINTS), edits_answer((LONG[len(LEAD):], SHORT[len(LEAD):]))])
    llm = FakeWriter(respond=lambda system, user, task: next(answers))
    text = PageWriter(llm, corpus.plan, LOGGER).write(context)
    retry = _flatten(llm.calls[1]["user"]).split("broke these rules:")[1]
    assert "told in more than 3 statements" in retry and "להגיע סביב שבועות 36–37" in retry
    assert llm.calls[1]["schema"] is EDITS_SCHEMA  # only the changes are asked for
    assert text.report["calls"] == 2 and text.report["final_problems"] == []
    assert text.report["second_ask"] == {"by": "edits", "usable": True, "applied": 1,
                                         "skipped": 0, "points_changed": False}
    assert text.body == SHORT and text.points == POINTS and text.left_out == []


# ------------------------------------------------------------------ each check


def test_accounting_names_missing_repeated_and_foreign_claims(example: tuple[Corpus, PageContext]
                                                              ) -> None:
    corpus, context = example
    rules = _rules(corpus, context)
    points = [{**POINTS[0], "claims": [IDS[8], IDS[7], IDS[1], IDS[2], "g-deadbeef"]},
              {**POINTS[1], "claims": [IDS[4], IDS[7]]}, {**POINTS[2], "claims": []}, POINTS[3]]
    found = problems(_answer(SHORT, points, [{"claim": IDS[3], "reason": "trivial"}]), rules)
    assert any("in no point" in p and IDS[5] in p and IDS[6] in p for p in found)
    assert any("more than once" in p and IDS[7] in p for p in found)
    assert any("not main claims" in p and "g-deadbeef" in p for p in found)
    assert any("have no claims" in p for p in found)
    assert any("cites claims listed in left_out" in p and IDS[3] in p for p in found)
    accounting = account(points, [{"claim": IDS[3], "reason": "bored"}], context.main_ids)
    assert accounting.reasons == ("bored",) and accounting.missing == (IDS[5], IDS[6])


def test_a_point_the_body_never_says_and_a_statement_with_many_marks(
        example: tuple[Corpus, PageContext]) -> None:
    corpus, context = example
    rules = _rules(corpus, context)
    heavy = SHORT.replace(_m(8, 7, 1), _m(8, 7, 1, 2))
    assert problems(_answer(heavy, POINTS), rules) == []
    silent = SHORT.replace(_m(9), "")
    found = problems(_answer(silent, POINTS), rules)
    assert len(found) == 1 and "carried by no statement" in found[0]
    assert f"«לא לתכנן טיולים מורכבים לפני התאריך» ({IDS[9]})" in found[0]


def test_kept_sentences_of_an_update_are_not_held_to_the_new_rules(
        example: tuple[Corpus, PageContext]) -> None:
    corpus, context = example
    old = SHORT.replace(f"להריון.{_m(8, 7, 1)}", f"להריון.{_m(8, 7, 1)} עוד פעם.{_m(2)} ועוד.{_m(5)} ושוב.{_m(7)}")
    assert problems(_answer(old, POINTS), _rules(corpus, context))
    frozen = tuple(s.text for s in statements(old))
    assert problems(_answer(old, POINTS), _rules(corpus, context, frozen)) == []
    added = f"{old.rstrip()} עוד משפט חדש.{_m(8)}\n"
    found = problems(_answer(added, POINTS), _rules(corpus, context, frozen))
    assert len(found) == 1 and "«להגיע סביב שבועות 36–37» (5 statements)" in found[0]


def test_left_out_claims_are_reported_and_a_large_share_is_warned_about(
        example: tuple[Corpus, PageContext], caplog: pytest.LogCaptureFixture) -> None:
    corpus, context = example
    left = [{"claim": IDS[n], "reason": "trivial"} for n in (1, 2, 5, 7)]
    left[0]["reason"] = "repeats"
    points = [{**POINTS[0], "claims": [IDS[8]]}, *POINTS[1:]]
    body = SHORT.replace(_m(8, 7, 1), _m(8))
    llm = FakeWriter(respond=lambda system, user, task: _answer(body, points, left))
    with caplog.at_level(logging.WARNING):
        text = PageWriter(llm, corpus.plan, LOGGER).write(context)
    assert text.report["final_problems"] == [] and text.left_out == left
    assert text.report["left_out_by_reason"] == {"repeats": 1, "trivial": 3}
    assert text.report["left_out_share"] == 0.444
    assert "44% of the main claims were left out" in caplog.text


def test_repair_keeps_only_main_claims_each_once(example: tuple[Corpus, PageContext]) -> None:
    corpus, context = example
    points = [{**POINTS[0], "claims": [*POINTS[0]["claims"], "g-deadbeef", IDS[8]]}, *POINTS[1:],
              {"kind": "fact", "statement": "ריקה", "claims": ["g-deadbeef"]}]
    fixed, repairs = repair(_answer(SHORT, points, [{"claim": IDS[9], "reason": "trivial"}]),
                            _rules(corpus, context))
    assert fixed["points"][0]["claims"] == POINTS[0]["claims"]
    assert fixed["points"][1:] == POINTS[1:] and fixed["left_out"] == []
    assert any("g-deadbeef" in r and IDS[9] in r for r in repairs)
    tidied = tidy(POINTS, [], [IDS[n] for n in range(1, 9)])
    assert len(tidied.points) == 3 and POINTS[3]["statement"] not in [
        point["statement"] for point in tidied.points]  # it lost all its claims


# ------------------------------------------------------------------ disputes


def test_a_linked_dispute_is_one_point_and_both_sides_are_cited(
        disputes: tuple[Corpus, PageContext]) -> None:
    corpus, context = disputes
    rules = _rules(corpus, context)
    assert context.main_ids == [IDS[3], IDS[6], IDS[7]]
    assert context.required_ids() == [IDS[3], IDS[6], IDS[7]]
    points = [{"kind": "dispute", "statement": "שני צדדים", "claims": [IDS[3], IDS[6]]},
              {"kind": "common_view", "statement": "המלצה", "claims": [IDS[7]]}]
    body = (f"פתיח.\n\n## א\n\nחבר המליץ על הדרך.{_m(3)} חבר אחר השיב שהיא נכשלה אצלו.{_m(6)} "
            f"רוב החברים ממליצים על המרפאה.{_m(7)}\n")
    assert problems(_answer(body, points), rules) == []
    one_side = body.replace(f" חבר אחר השיב שהיא נכשלה אצלו.{_m(6)}", "")
    found = problems(_answer(one_side, points), rules)
    assert any("disputed or contradicted but not cited" in p and IDS[6] in p for p in found)
    bare = body.replace(_m(7), "")  # a claim with one opposer and no answering claim
    found = problems(_answer(bare, points), rules)
    assert any("disputed or contradicted but not cited" in p and IDS[7] in p for p in found)
    user = _flatten(write_prompt(context)[1])
    assert f"{IDS[3]} | main |" in user and f"contradicts: {IDS[6]}" in user
