"""Step 10, the refining (task 120), on the synthetic wiki written in two sections with a fake
refine stage: which pages are due, the request's parts, the answer turned into proposals, each
check and warning of a run, what a run drops, an answer that cannot be used, the estimate and
the record of what was read."""

from __future__ import annotations

import json
from functools import partial
from pathlib import Path

import pytest

from page_engine.fixes.fixes_file import (
    REFINE,
    language_edits,
    proposed_language,
    read_fixes,
    record_language,
    side_waiting,
    write_fixes,
)
from page_engine.fixes.refine import units
from page_engine.model.rules import SYSTEM_RULES
from review_tool.steps import SERVED_STEPS
from step_10_refine.proposals import new_unmarked, unmarked
from step_10_refine.refiner import SYSTEM
from step_10_refine.run import run
from tests.pages_fixtures import IDS
from tests.refine_support import (
    FakeRefiner,
    RefineWorkspace,
    left,
    repeated,
    section,
    told,
)
from update_run.estimate import Estimator
from utils.llm_client import _flatten
from utils.paths import PROJECT_ROOT, STEP_9, STEP_10, STEP_11

A, B, C = IDS[0], IDS[4], IDS[8]  # the claims of agencies (see refine_support)
RULES = PROJECT_ROOT / "step_10_refine" / "refine_rules.txt"


@pytest.fixture()
def ws(tmp_path: Path) -> RefineWorkspace:
    return RefineWorkspace(tmp_path)


def only_agencies(**sections: str) -> object:
    """An answer for agencies with the sections given as ``s1="…"``; nothing elsewhere."""

    def answer(page_id: str, given: dict[int, str]) -> dict[str, object]:
        if page_id != "agencies":
            return {"sections": [], "left_out": []}
        return {"sections": [section(int(key[1:]), body) for key, body in sections.items()],
                "left_out": []}

    return answer


def test_every_page_is_due_once_then_only_when_new_text_arrives(ws: RefineWorkspace) -> None:
    estimate = ws.estimate()
    assert [row["page"] for row in estimate["estimate"]] == ["agencies", "costs", "clinics",
                                                            "hospital"]
    assert {row["why"] for row in estimate["estimate"]} == {"never refined"}
    result, llm = ws.refine()
    assert llm.batches == [["agencies", "costs", "clinics", "hospital"]] and llm.calls == []
    assert result["refined"] == 4 and result["proposals"] == 0 and result["review_waiting"] == 0
    record = json.loads(ws.record_path.read_text(encoding="utf-8"))
    assert set(record["pages"]) == {"agencies", "costs", "clinics", "hospital"}
    assert ws.estimate()["estimate"] == []
    # the owner adds sentences to agencies by hand: 2 of 13 is under the share of 0.2, 3 of 14
    # is not
    added = [f"משפט חדש מספר {n} על הנושא.[^{A}]" for n in range(3)]
    payload = ws.pages()
    page = payload["pages"]["agencies"]
    page["body_md"] = page["body_md"].replace(repeated(C), f"{repeated(C)} {added[0]} {added[1]}")
    ws.write_edited(payload)
    assert ws.estimate()["estimate"] == []
    page["body_md"] = page["body_md"].replace(added[1], f"{added[1]} {added[2]}")
    ws.write_edited(payload)
    [row] = ws.estimate()["estimate"]
    assert row["page"] == "agencies" and row["why"] == "3 of its 14 sentences were never refined"
    # nothing due: no call, and the record is current, so nothing is written again
    second, llm = ws.refine(only=None)
    assert llm.pages() == ["agencies"]
    third, llm = ws.refine()
    assert llm.pages() == [] and third["written"] is False


def test_only_sends_the_pages_named_even_when_not_due(ws: RefineWorkspace) -> None:
    ws.refine()
    result, llm = ws.refine(only=["costs"], use_batch=False)
    assert llm.calls == ["costs"] and result["batch"] is False
    assert ws.estimate(only=["costs"])["estimate"][0]["why"] == "asked for (--only)"
    with pytest.raises(ValueError, match="nowhere"):
        ws.refine(only=["nowhere"])


def test_the_request_holds_the_rules_the_article_by_section_and_the_claims(
        ws: RefineWorkspace) -> None:
    assert SYSTEM == SYSTEM_RULES + RULES.read_text(encoding="utf-8").rstrip("\n")
    assert SYSTEM.endswith("each `main` claim that has a mark in the article now and has none "
                           "after your changes; `why` is a few English words.")
    _, llm = ws.refine(only=["agencies"])
    [request] = llm.requests
    assert request.system == SYSTEM and request.task == "refine:agencies"
    catalogue, tail = request.user
    assert catalogue.cache and catalogue.text.startswith("<catalogue>")
    text = tail.text
    assert text.index("<page>") < text.index("<current_article>") < text.index("<length>") \
        < text.index("<claims") < text.index("Return the refined sections.")
    assert '<section number="0" heading="(the opening paragraph)">' in text
    assert '<section number="2" heading="חלק שני">' in text
    words = 57
    assert f"<length>{words} words now; target: about 50 words</length>" in text
    assert set(request.response_schema["properties"]) == {"sections", "left_out"}
    assert _flatten(request.user).count(f"{C} |") == 1  # one claim line per record


def test_the_answer_becomes_one_proposal_per_changed_section(ws: RefineWorkspace) -> None:
    def answer(page_id: str, given: dict[int, str]) -> dict[str, object]:
        if page_id != "agencies":
            return {"sections": [], "left_out": []}
        return {"sections": [section(0, given[0]),  # unchanged
                             section(1, given[1].replace(repeated(C), "").strip(), "cut a repeat"),
                             section(2, given[2].replace(told(C), "").strip()),
                             section(2, "twice"), section(7, "no such section"),
                             {"note": "no number"}],
                "left_out": [left(C), left(IDS[1]), left(A, why="")]}

    result, _ = ws.refine(answer)
    first, second, missing = ws.proposals()
    assert first["id"] == "agencies:R1.1" and first["section"] == 1
    assert first["heading"] == "חלק ראשון" and first["kind"] == REFINE
    assert first["why"] == "cut a repeat" and first["joins"] == [] and first["points"] == []
    assert first["edits"] == [{"old": units(ws.page()["body_md"])[1].text,
                               "new": first["edits"][0]["new"]}]
    # the model's page-wide list, cut to the claims whose marks stand in each section
    assert [e["claim"] for e in first["left_out"]] == [C, A]
    assert [e["claim"] for e in second["left_out"]] == [C, A]
    assert first["status"] == "proposed" and first["problem"] == "" and first["decided_at"] is None
    assert missing["edits"] == [] and "section 7" in missing["problem"]
    ask = read_fixes(ws.fixes_path)["pages"]["agencies"][REFINE]["asks"][0]
    assert ask["proposals"] == 3 and ask["unchanged"] == 1 and ask["sections"] == 3
    assert ask["words"] == {"now": 57, "target": 50}
    assert any("given twice" in odd for odd in ask["odd"])
    assert any("no section number" in odd for odd in ask["odd"])
    assert any(IDS[1] in odd and "no main claim" in odd for odd in ask["odd"])
    assert "The model leaves out " + A + " with no reason text." in first["warnings"]
    assert result["review_waiting"] == 1 and result["waiting_for_owner"] == ["agencies"]
    summary = read_fixes(ws.fixes_path)["metadata"]["summary"][REFINE]
    assert summary == {"asks": 4, "proposed": 3, "accepted": 0, "rejected": 0,
                       "waiting_proposals": 3, "waiting_pages": 1}


def test_what_the_instructions_forbid_is_a_problem(ws: RefineWorkspace) -> None:
    body = units(ws.page()["body_md"])[1].text
    ws.refine(only_agencies(
        s0=f"פתיח קצר על הדף agencies.[^{A}]\n## כותרת חדשה",
        s1=body.replace("הראשון", "הראשון ב-2024"),
        s2=units(ws.page()["body_md"])[2].text + f" ועוד פרט.[^{IDS[1]}] ראו www.example.com"))
    heading, number, others = ws.proposals()
    assert heading["problem"] == "Its text holds a heading line of level 1 or 2."
    assert "«2024»" in number["problem"] and "the page does not hold now" in number["problem"]
    assert f"cites claims the page does not cite now: {IDS[1]}" in others["problem"]
    assert "«www.example.com»" in others["problem"]


def test_a_part_of_a_date_the_page_holds_is_not_new(ws: RefineWorkspace) -> None:
    payload = ws.pages()
    page = payload["pages"]["agencies"]
    page["body_md"] = page["body_md"].replace(repeated(C), f"נכון ל-1.1.2025 זה נכון.[^{C}]")
    ws.write_edited(payload)
    body = units(ws.page()["body_md"])[1].text
    ws.refine(only_agencies(s1=body.replace("נכון ל-1.1.2025", "נכון לינואר 2025")))
    [proposal] = ws.proposals()
    assert proposal["problem"] == ""


def test_a_section_that_breaks_step_8s_checks_cannot_be_accepted(ws: RefineWorkspace) -> None:
    """On costs every main claim is disputed: one may not lose its last mark."""
    body = units(ws.page("costs")["body_md"])[2].text
    gone = IDS[9]

    def answer(page_id: str, given: dict[int, str]) -> dict[str, object]:
        if page_id != "costs":
            return {"sections": [], "left_out": []}
        return {"sections": [section(2, body.replace(told(gone), "").strip())],
                "left_out": [left(gone)]}

    ws.refine(answer)
    [proposal] = ws.proposals("costs")
    assert proposal["problem"].startswith("It brings new problems to step 8's checks")


def test_the_warnings_of_a_run(ws: RefineWorkspace) -> None:
    payload = ws.pages()
    page = payload["pages"]["agencies"]
    page["body_md"] = page["body_md"].replace(
        repeated(C), f"{repeated(C)} אפשר להתקשר למספר 054-1234567.[^{C}]")
    ws.write_edited(payload)
    s1, s2 = (units(ws.page()["body_md"])[n].text for n in (1, 2))
    unmarked = "משפט בלי סימון. ועוד משפט ארוך בלי סימון בכלל ובלי שום מקור שמסביר אותו."
    ws.refine(only_agencies(
        s1=s1.replace(f"{repeated(C)} אפשר להתקשר למספר 054-1234567.[^{C}]", unmarked),
        s2=s2.replace(told(C), "")))
    first, second = ws.proposals()
    assert "«054-1234567»" in first["warnings"][0]
    assert ("These sentences are new and carry no reference mark: "
            "«משפט בלי סימון.»; «ועוד משפט ארוך בלי סימון בכלל …»." in first["warnings"])
    assert any(warning.startswith("It is longer than the section now") for warning in
               first["warnings"])
    # claim 8 has no mark once both sections are applied, and the model does not leave it out
    unlisted = f"{C} has no mark once every refined section is applied, and the model does " \
               "not leave it out."
    assert unlisted in first["warnings"] and unlisted in second["warnings"]
    # the link sentence stays in section 2: no warning for its link targets
    assert not any("«costs»" in warning for warning in second["warnings"])


def test_the_warning_names_each_new_sentence_without_a_mark(ws: RefineWorkspace) -> None:
    """A sentence split in two whose first half lost its mark is named; a sentence without a
    mark kept word for word, one that gained a mark, a pointer and a line that opens a list
    are not."""
    payload = ws.pages()
    page = payload["pages"]["agencies"]
    page["body_md"] = page["body_md"].replace(
        repeated(C), f"{repeated(C)} משפט ישן בלי סימון. משפט שנשאר בלי סימון.")
    ws.write_edited(payload)
    s1 = units(ws.page()["body_md"])[1].text
    first_of_a = f"הטענה {A} מספרת על הניסיון הראשון.[^{A}]"
    new = (s1.replace(first_of_a, f"הטענה {A} מספרת על הניסיון. הוא היה הראשון.[^{A}]")
             .replace("משפט ישן בלי סימון.", f"משפט ישן עם סימון.[^{A}]")
           + "\nעוד על כך בדף [[costs|דף אחר]].\n\nיש כאן שני דברים:\n\n"
           + f"- הדבר הראשון.[^{A}]\n- הדבר השני.[^{B}]")
    ws.refine(only_agencies(s1=new))
    [proposal] = ws.proposals()
    named = [warning for warning in proposal["warnings"] if "no reference mark" in warning]
    assert named == ["These sentences are new and carry no reference mark: "
                     f"«הטענה {A} מספרת על הניסיון.»."]


def test_a_link_inside_a_sentence_and_an_address_are_no_way_out_of_the_warning() -> None:
    """A statement with a link in its middle is named; a pointer that ends with its link is
    not; a dot or question mark inside an e-mail or web address ends no sentence, so sentences
    whose marks stand at their end are not named, in the text now or in the new text."""
    mail = f"הטפסים נשלחו אליה ל-name@office.gov.il עם ההגעה.[^{A}]"
    web = f"הפרטים באתר https://www.example.gov.il/info/page.aspx.[^{B}]"
    old = f"{mail} {web}"
    assert unmarked(old) == []
    statement = "המרפאה ([[costs|דף אחר]]) נותנת שירות טוב."
    new = (f"{mail.replace('ההגעה', 'הנחיתה')} "
           f"הטופס באתר https://www.example.gov.il/form.aspx?id=5 זמין.[^{B}] {statement} "
           "עוד על כך בדף [[costs|דף אחר]]. ראו גם ([[label:usa|ארה\"ב]]).")
    assert new_unmarked(old, new) == [statement]
    assert new_unmarked(new, old) == []


def test_a_lost_link_is_a_warning(ws: RefineWorkspace) -> None:
    s2 = units(ws.page()["body_md"])[2].text
    ws.refine(only_agencies(s2=s2.replace("ראו גם [[costs|דף אחר]] ו", "ראו ")))
    [proposal] = ws.proposals()
    assert "«costs»" in proposal["warnings"][0]


def test_an_answer_that_cannot_be_used_loses_only_its_page(ws: RefineWorkspace) -> None:
    def answer(page_id: str, given: dict[int, str]) -> dict[str, object] | None:
        if page_id == "costs":
            return None
        if page_id == "clinics":
            return {"sections": "not a list"}
        return {"sections": [], "left_out": []}

    result, _ = ws.refine(answer)
    assert sorted(result["failed"]) == ["clinics", "costs"] and result["refined"] == 2
    record = json.loads(ws.record_path.read_text(encoding="utf-8"))
    assert set(record["pages"]) == {"agencies", "hospital"}
    assert "failed" in record["last_run"]["costs"]
    assert [row["page"] for row in ws.estimate()["estimate"]] == ["costs", "clinics"]


def test_sending_a_page_again_drops_its_waiting_sections_and_language_edits(
        ws: RefineWorkspace) -> None:
    s1 = units(ws.page()["body_md"])[1].text.replace(repeated(C), "").strip()
    ws.refine(only_agencies(s1=s1))
    fixes = read_fixes(ws.fixes_path)
    record_language(fixes, "agencies", {"at": "now", "model": "m", "new_sentences": 1,
                                        "dropped": {}},
                    [{"old": "פתיח", "new": "פתיחה", "kind": "grammar", "why": "w",
                      "warning": None, "sentences": []}])
    write_fixes(ws.fixes_path, fixes)
    ws.refine(only_agencies(s1=s1), only=["agencies"])
    fixes = read_fixes(ws.fixes_path)
    assert [p["id"] for p in side_waiting(fixes, "agencies", REFINE)] == ["agencies:R2.1"]
    assert proposed_language(fixes, "agencies") == [] and language_edits(fixes, "agencies") == []
    assert fixes["pages"]["agencies"][REFINE]["asks"][1]["dropped_language"] == 1


def test_a_page_whose_fixes_wait_is_not_sent(ws: RefineWorkspace) -> None:
    fixes = read_fixes(ws.fixes_path)
    fixes["pages"]["costs"] = {"asks": [], "fixes": [{"id": "costs:1.1", "ask": 1,
                                                      "status": "proposed"}]}
    write_fixes(ws.fixes_path, fixes)
    result, llm = ws.refine()
    assert "costs" not in llm.pages() and result["waiting_for_fixes"] == ["costs"]


def test_the_estimate_and_the_reported_usage(ws: RefineWorkspace) -> None:
    estimate = ws.estimate()
    low, high = estimate["usd"]
    assert 0 < low < high and estimate["calls"] == 4 and estimate["batch"] is True
    assert estimate["input_tokens"] == sum(row["input_tokens"] for row in estimate["estimate"])
    assert not ws.record_path.exists()
    result, _ = ws.refine(llm=FakeRefiner(batch=False))
    # 4 pages, 1000 input and 500 output tokens each, at the sync price of claude-fable-5-2
    assert result["usage"]["input_tokens"] == 4000 and result["usd"] == pytest.approx(0.112)
    record = json.loads(ws.record_path.read_text(encoding="utf-8"))
    assert record["last_run"]["agencies"]["usd"] == pytest.approx(0.028)


def test_the_update_prices_step_10_and_runs_it_between_9_and_11(ws: RefineWorkspace) -> None:
    steps = [step.key for step in SERVED_STEPS.steps]
    assert steps.index(STEP_9) + 1 == steps.index(STEP_10) == steps.index(STEP_11) - 1
    step = SERVED_STEPS.step(STEP_10)
    assert step.spec.title == "Step 10 · Refine the text" and step.spec.paid
    assert step.spec.review_tool == "outline" and step.writes == ("refine", "page_fixes")
    estimate = Estimator(lambda step: partial(run, files=ws.files(),
                                              record_path=ws.record_path))(step)
    low, high = ws.estimate()["usd"]
    assert (estimate.paid_calls, estimate.usd) == (4, high)
    assert f"4 pages to refine (4 due; ${low:.2f} to ${high:.2f})" == estimate.what
    ws.refine()
    assert Estimator(lambda step: partial(run, files=ws.files(), record_path=ws.record_path))(
        step).what == "no call: no page is due for refining"
