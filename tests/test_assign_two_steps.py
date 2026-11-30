"""Step 7 places a claim in two steps, as the plan's coverage check does: the shortlist question
over every page (title + description, with the labels in the same request), then the page
question over the shortlisted pages (title + scope), most probable first, whose answer decides.
After a plan change both steps run for exactly the claims whose page is asked again. Synthetic
plan and claims, fake classifier; nothing is called."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

import pytest

from step_6_plan import coverage, operations
from step_6_plan.coverage import NONE
from step_7_assign.rules import ALL, ASSIGN_CONFIG, apply_plan_edit
from tests.assign_fixtures import FakeClassifier, Workspace, by_topic, topic
from tests.plan_fixtures import PAGE_IDS, FakeLLM, short_id_of

SHORTLIST = ASSIGN_CONFIG["shortlist"]


@pytest.fixture(autouse=True)
def shortlist_of_two(monkeypatch: pytest.MonkeyPatch) -> None:
    """The fixture plan's four pages are more than a shortlist of two."""

    monkeypatch.setitem(SHORTLIST, "size", 2)


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    workspace = Workspace(tmp_path)
    workspace.run()
    return workspace


def number(state: str) -> int:
    return int(state.split("number ")[1].split(" ")[0])


def steps(clf: FakeClassifier) -> dict[int, list[str]]:
    """Per claim number, its page questions in the order asked: ``shortlist`` or ``page:<ids>``
    (the page ids the page question offers, in order)."""

    found: dict[int, list[str]] = defaultdict(list)
    for state, questions in clf.items:
        for question in questions:
            if question.id == "page":
                found[number(state)].append(
                    "shortlist" if "described by its title and one sentence" in question.text
                    else "page:" + ",".join(question.options[:-1]))
    return dict(found)


def graded(state: str, options: Any) -> dict[str, float]:
    """The shortlist answer ranks "none" first, then hospital, clinics; the page answer puts
    the claim on clinics."""

    if len(options) == len(PAGE_IDS) + 1:
        return {NONE: 0.4, "hospital": 0.3, "clinics": 0.2, "agencies": 0.06, "costs": 0.04}
    return {"hospital": 0.2, "clinics": 0.7, NONE: 0.1}


def test_one_claim_gets_a_shortlist_then_the_page_question_most_probable_first(
    tmp_path: Path,
) -> None:
    ws = Workspace(tmp_path, claim_count=1)
    clf = FakeClassifier(page=graded)
    result = ws.run(clf, FakeLLM([]))
    (first_state, first), (second_state, second) = clf.items
    assert first_state == second_state and result["classifier_requests"] == 2
    assert [question.id for question in first] == ["page", "label:usa", "label:georgia"]
    plan = ws.plan()
    assert first[0] == coverage.shortlist_question(plan)
    assert first[0].options == (*PAGE_IDS, NONE)
    page, = second
    assert page.options == ("hospital", "clinics", NONE)  # "none" was most probable: not kept
    assert page == coverage.page_question(plan, ["hospital", "clinics"])
    assert plan["pages"]["clinics"]["scope"] in page.text
    assert plan["pages"]["costs"]["scope"] not in page.text
    record = ws.edited()["assignments"][short_id_of(0)]
    assert record["p"] == {"hospital": 0.2, "clinics": 0.7}  # the deciding (second) answer
    assert record["pages"] == ["clinics"]


def test_many_claims_two_requests_each_and_the_rule_decides_on_the_second_answer(
    tmp_path: Path,
) -> None:
    ws = Workspace(tmp_path)

    def split_on_page_question(state: str, options: Any) -> dict[str, float]:
        if len(options) == len(PAGE_IDS) + 1 or topic(state) != 1:
            return by_topic(state, options)
        return {"costs": 0.45, "agencies": 0.4, NONE: 0.15}  # a clear split

    clf = FakeClassifier(page=split_on_page_question)
    result = ws.run(clf)
    assert result["classifier_requests"] == len(clf.items) == 24
    asked = steps(clf)
    for index in range(12):
        shortlisted = [PAGE_IDS[index % 4], *(p for p in PAGE_IDS if p != PAGE_IDS[index % 4])][:2]
        assert asked[index] == ["shortlist", f"page:{','.join(shortlisted)}"]
    assignments = ws.edited()["assignments"]
    assert assignments[short_id_of(1)]["pages"] == ["costs", "agencies"]
    assert assignments[short_id_of(0)]["pages"] == ["agencies"]


def test_a_plan_no_larger_than_the_shortlist_asks_one_question(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(SHORTLIST, "size", len(PAGE_IDS))
    ws = Workspace(tmp_path)
    clf = FakeClassifier()
    ws.run(clf)
    assert len(clf.items) == 12
    assert all(asked == [f"page:{','.join(PAGE_IDS)}"] for asked in steps(clf).values())


def test_labels_ride_with_request_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(ASSIGN_CONFIG, "max_label_questions", 1)
    ws = Workspace(tmp_path)
    clf = FakeClassifier()
    ws.run(clf)
    claim_zero = [[question.id for question in questions] for state, questions in clf.items
                  if number(state) == 0]
    assert claim_zero == [["page", "label:usa"], ["label:georgia"], ["page"]]
    assert ws.edited()["assignments"][short_id_of(0)]["labels"] == ["usa"]


def test_a_new_label_asks_no_page_question(ws: Workspace) -> None:
    ws.write_plan(operations.add_label(ws.plan(), "canada", title_he="קנדה", description="קנדה.",
                                       kind="country").plan)
    clf = FakeClassifier()
    ws.run(clf)
    assert steps(clf) == {} and len(clf.items) == 12


def test_a_scope_change_places_its_claims_again_in_two_steps(ws: Workspace) -> None:
    ws.write_plan(operations.edit(ws.plan(), "costs", {"scope": "רק עלויות."}).plan)
    clf = FakeClassifier(screen=lambda state, page_id: 0.9 if "number 2 " in state else 0.0)
    result = ws.run(clf, after_plan_change="all")
    assert result["plan_changes"]["rescoped_pages"] == ["costs"]
    assert sorted(steps(clf)) == [1, 2, 5, 9]  # the costs claims + the one the screen let in
    assert all(asked[0] == "shortlist" and asked[1].startswith("page:") and len(asked) == 2
               for asked in steps(clf).values())


def test_a_description_change_counts_as_a_change_of_wording(ws: Workspace) -> None:
    edit = operations.edit(ws.plan(), "costs", {"description": "תיאור חדש לגמרי"})
    preview = apply_plan_edit(ws.edited()["assignments"], edit, ALL)
    assert preview.reask == (short_id_of(1), short_id_of(5), short_id_of(9))
    assert preview.screen_pages == ("costs",)
    ws.write_plan(edit.plan)
    clf = FakeClassifier()
    result = ws.run(clf, after_plan_change="all")
    assert result["plan_changes"]["rescoped_pages"] == ["costs"]
    assert {index: len(asked) for index, asked in steps(clf).items()} == {1: 2, 5: 2, 9: 2}
    assert len(clf.asked("screen")) == 12 - 3
    assert ws.run(FakeClassifier())["written"] is False


def test_an_alias_change_asks_nothing(ws: Workspace) -> None:
    ws.write_plan(operations.edit(ws.plan(), "costs", {"aliases": {"he": ["מחיר"], "en": []}}).plan)
    clf = FakeClassifier()
    ws.run(clf)
    assert clf.items == []


def test_a_new_page_places_the_unplaced_claims_again_in_two_steps(tmp_path: Path) -> None:
    ws = Workspace(tmp_path)

    def nowhere_for_3(state: str, options: Any) -> dict[str, float]:
        if topic(state) == 3 and "tax" not in options:
            return {o: (0.8 if o == NONE else 0.0) for o in options}
        if topic(state) == 3:
            return {**{o: 0.0 for o in options}, "tax": 0.9}
        return by_topic(state, options)

    ws.run(FakeClassifier(page=nowhere_for_3), FakeLLM([{"proposals": []}]))
    assert ws.edited()["metadata"]["summary"]["unplaced"] == 3
    ws.write_plan(operations.add_page(ws.plan(), "tax", parent_id="choosing", title_he="מס",
                                      description="מס", scope="מיסים.").plan)
    clf = FakeClassifier(page=nowhere_for_3)
    ws.run(clf, after_plan_change="all")
    assert {index: asked for index, asked in steps(clf).items()} == {
        index: ["shortlist", "page:tax,agencies"] for index in (3, 7, 11)}
    assert len(clf.asked("screen")) == 9
    assert ws.edited()["metadata"]["summary"]["page_sizes"]["tax"]["all"] == 3


def test_a_deleted_page_places_its_claims_again_without_it(ws: Workspace) -> None:
    ws.write_plan(operations.delete(ws.plan(), "hospital").plan)
    clf = FakeClassifier()
    ws.run(clf, FakeLLM([{"proposals": []}]))  # its claims fit no page left
    asked = steps(clf)
    assert sorted(asked) == [3, 7, 11]
    assert all(len(found) == 2 and "hospital" not in ",".join(found) for found in asked.values())
    assert clf.asked("screen") == []


def test_the_coverage_check_places_the_sample_in_two_steps(ws: Workspace) -> None:
    clf = FakeClassifier()
    report = coverage.coverage_check(ws.plan(), ws.claims(), clf)
    assert len(clf.items) == 24 and clf.tasks == ["plan-coverage", "plan-coverage"]
    assert all(len(asked) == 2 and asked[0] == "shortlist" for asked in steps(clf).values())
    assert report["confident_share"] == 1.0
    assert report["page_counts"] == {page_id: 3 for page_id in PAGE_IDS}
