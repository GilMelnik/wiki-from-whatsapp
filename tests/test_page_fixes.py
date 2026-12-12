"""A fix applied to a page and checked (``step_8_write_pages.fixes``), on synthetic pages."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from step_8_write_pages.checks import new_problems
from step_8_write_pages.fixes import (
    FixMisfit,
    PageParts,
    accounted,
    base_page,
    checked,
    edited_body,
    fix_from,
)
from step_8_write_pages.inputs import Corpus, PageContext
from tests.pages_fixtures import IDS, PagesWorkspace

A, B, C = IDS[0], IDS[4], IDS[8]  # the main claims of the page agencies


def fix(kind: str = "new_claim", *, edits: list[tuple[str, str]] = (), joins: Any = (),
        points: Any = (), left_out: Any = ()) -> dict[str, Any]:
    return {"kind": kind, "why": "synthetic", "edits": [{"old": o, "new": n} for o, n in edits],
            "joins": list(joins), "points": list(points), "left_out": list(left_out)}


def point(*claims: str, statement: str = "נקודה") -> dict[str, Any]:
    return {"kind": "fact", "statement": statement, "claims": list(claims)}


@pytest.fixture()
def agencies(tmp_path: Path) -> tuple[PageContext, dict[str, Any]]:
    space = PagesWorkspace(tmp_path)
    corpus = Corpus.load(space.sources, space.plan_path, space.assignments_path)
    return corpus.context("agencies", corpus.catalogue()), corpus.plan


def page(body: str, *points: dict[str, Any]) -> PageParts:
    return PageParts(body, list(points), [])


BODY = (f"פתיח על סוכנויות.[^{A}]\n\n## בחירה\n\nמשפט על הבחירה.[^{B}] ראו גם "
        f"[[clinics|מרפאות]].\n")


def test_edits_are_found_once_and_never_overlap() -> None:
    assert edited_body("אחת. שתיים. שלוש.\n", [{"old": "שתיים.", "new": "2."}]) == "אחת. 2. שלוש.\n"
    with pytest.raises(FixMisfit, match="2 times"):
        edited_body("אותו משפט. אותו משפט.\n", [{"old": "אותו משפט.", "new": ""}])
    with pytest.raises(FixMisfit, match="not in the page"):
        edited_body("אחת.\n", [{"old": "שתיים.", "new": ""}])
    with pytest.raises(FixMisfit, match="same text"):
        edited_body("אחת שתיים שלוש.\n", [{"old": "אחת שתיים", "new": ""},
                                          {"old": "שתיים שלוש", "new": ""}])


def test_a_deleted_unit_leaves_no_run_of_blank_lines() -> None:
    body = "פתיח.\n\n## א\n\nטקסט א.\n\n## ב\n\nטקסט ב.\n"
    assert edited_body(body, [{"old": "## א\n\nטקסט א.", "new": ""}]) == "פתיח.\n\n## ב\n\nטקסט ב.\n"


def test_a_claim_named_by_a_fix_leaves_its_point_and_an_empty_point_is_dropped() -> None:
    points = [point(A, B, statement="ראשונה"), point(C, statement="שנייה")]
    after, left = accounted(points, [], fix("repeat", joins=[{"claim": C, "to": A}]))
    assert after == [point(A, B, C, statement="ראשונה")] and left == []
    after, left = accounted(points, [], fix("conflict", points=[point(B, C, statement="חדשה")]))
    assert after == [point(A, statement="ראשונה"), point(B, C, statement="חדשה")]
    after, left = accounted(points, [], fix(left_out=[{"claim": B, "reason": "trivial"}]))
    assert after == [point(A, statement="ראשונה"), point(C, statement="שנייה")]
    assert left == [{"claim": B, "reason": "trivial"}]
    with pytest.raises(FixMisfit, match="no point holds"):
        accounted(points, [], fix(joins=[{"claim": C, "to": "g-00000000"}]))


def test_a_fix_that_tells_a_new_claim_can_be_accepted(agencies: Any) -> None:
    context, plan = agencies
    before = page(BODY, point(A), point(B))
    told = fix(edits=[("משפט על הבחירה.[^" + B + "]",
                       f"משפט על הבחירה.[^{B}] משפט חדש.[^{C}]")], points=[point(C)])
    result = checked(before, told, context, plan)
    assert result.acceptable, result.problem
    assert f"משפט חדש.[^{C}]" in result.after.body and result.after.points[-1]["claims"] == [C]


def test_a_fix_whose_edit_is_found_twice_cannot_be_accepted(agencies: Any) -> None:
    context, plan = agencies
    body = BODY + f"\nמשפט על הבחירה.[^{B}]\n"
    result = checked(page(body, point(A), point(B), point(C)),
                     fix("repeat", edits=[(f"משפט על הבחירה.[^{B}]", "")]), context, plan)
    assert not result.acceptable and result.after is None and "2 times" in result.problem


def test_a_fix_that_drops_a_claims_last_mark_without_accounting_cannot_be_accepted(
        agencies: Any) -> None:
    context, plan = agencies
    body = BODY.replace(f"[^{B}]", f"[^{B}][^{C}]")
    before = page(body, point(A), point(B, C))
    dropped = fix("repeat", edits=[(f"[^{B}][^{C}]", f"[^{B}]")])
    result = checked(before, dropped, context, plan)
    assert not result.acceptable and C in result.problem
    accounted_for = fix("repeat", edits=[(f"[^{B}][^{C}]", f"[^{B}]")],
                        left_out=[{"claim": C, "reason": "repeats"}])
    assert checked(before, accounted_for, context, plan).acceptable


def test_a_fix_may_delete_the_only_sentence_of_a_mention_claim(tmp_path: Path) -> None:
    space = PagesWorkspace(tmp_path)
    corpus = Corpus.load(space.sources, space.plan_path, space.assignments_path)
    context = corpus.context("costs", corpus.catalogue())
    main = IDS[1]
    assert B in context.ids and B not in context.main_ids  # B lives on agencies
    body = f"פתיח על עלויות.[^{main}] עוד על כך ראו [[agencies|סוכנויות]].[^{B}]\n"
    before = page(body, point(main))
    pointer = fix("pointer", edits=[(f" עוד על כך ראו [[agencies|סוכנויות]].[^{B}]", "")])
    result = checked(before, pointer, context, corpus.plan)
    assert result.acceptable, result.problem
    assert B not in result.after.body and result.after.left_out == []


def test_a_problem_whose_list_only_shrank_is_not_new() -> None:
    before = ["these main claims are in no point and not in left_out; put each: g-1, g-2"]
    assert new_problems(before, ["these main claims are in no point and not in left_out; "
                                 "put each: g-2"]) == []
    assert new_problems(before, ["these main claims are in no point and not in left_out; "
                                 "put each: g-3"]) != []


def test_the_base_takes_out_the_marks_of_claims_that_left_the_page(agencies: Any) -> None:
    context, _ = agencies
    stranger = IDS[1]  # a claim of the page costs
    current = {"body": f"פתיח.[^{A}] משפט.[^{stranger}]\n",
               "points": [point(A), point(stranger)], "left_out": []}
    base = base_page(current, context)
    assert base.page.body == "פתיח.[^" + A + "] משפט.\n"
    assert base.stripped == (stranger,) and base.lost[0].unreferenced
    assert base.page.points == [point(A)] and base.gone == [point(stranger)]


def test_a_malformed_fix_is_not_kept() -> None:
    assert fix_from({"kind": "fit", "why": "", "edits": []}) is None
    assert fix_from({"kind": "repeat", "edits": [{"old": "x"}]}) is None
    assert fix_from(fix("pointer"))["kind"] == "pointer"
