"""Tightening edits inside the proofreading call (task 124), with fake models on the synthetic
two-section wiki (``tests.refine_support``): the switch off changes nothing, the instructions
and the schema with it on, each reason an edit is dropped for, the kept edits grouped into one
refined section per section with the claims left out worked out by code, the stored shape as
the Outline's Refining view reads it, and the "due" rule with the two sentence records.
Nothing here comes from real data."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from page_engine.fixes.fixes_file import (
    REFINE,
    latest_of,
    proposed_language,
    read_fixes,
    side_proposals,
)
from page_engine.fixes.fix import edited_body
from page_engine.fixes.refine import units
from page_engine.model.checks import cited_ids
from page_engine.runs.refine_store import REFINED_SECTIONS
from step_11_proofread.proofreader import (
    SCHEMA,
    SCOPED,
    SYSTEM,
    TIGHTEN_RULES,
    instructions,
    prompt_chars,
    schema,
)
from step_11_proofread.run import run
from step_11_proofread.tighten import KINDS, TIGHTEN_CONFIG, TIGHTENED, added
from tests.pages_fixtures import IDS, FakeProofreader, article_body
from tests.refine_support import RefineWorkspace, repeated, told
from tests.test_proofread_pass import RECORDED
from tests.written_fixtures import WrittenWorkspace
from utils.llm_client import BatchRequest
from utils.reconcile import fingerprint

A, B, C = IDS[0], IDS[4], IDS[8]
OPEN = f"פתיח קצר על הדף agencies.[^{A}]"
LINKS = "ראו גם [[costs|"
Edits = Callable[[str, str], list[dict[str, Any]]]


def edit(old: str, new: str, kind: str = "shorter", why: str = "shorter") -> dict[str, str]:
    return {"old": old, "new": new, "kind": kind, "why": why}


def lead_edit(page_id: str, body: str) -> list[dict[str, str]]:
    return [edit(f"פתיח קצר על הדף {page_id}", f"פתיחה קצרה לדף {page_id}", "grammar")]


class FakeTightener(FakeProofreader):
    """The fake proofreader, with a ``tighten`` list in its answer (``tighten(page_id, body)``)
    and every request it was sent."""

    def __init__(self, tighten: Edits | None = None, edits: Edits | None = None) -> None:
        super().__init__(edits)
        self.tighten = tighten or (lambda page_id, body: [])
        self.requests: list[BatchRequest] = []

    def _answer(self, request: BatchRequest) -> dict[str, Any]:
        self.requests.append(request)
        tighten = copy.deepcopy(self.tighten(request.request_id, article_body(request.user)))
        return {**super()._answer(request), "tighten": tighten}


@pytest.fixture()
def on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(TIGHTEN_CONFIG, "enabled", True)


@pytest.fixture()
def ws(tmp_path: Path) -> RefineWorkspace:
    return RefineWorkspace(tmp_path)


def proofread(ws: RefineWorkspace | WrittenWorkspace, llm: FakeProofreader, **kwargs: Any
              ) -> dict[str, Any]:
    return run(**ws.step_record(11), pages_artifact=ws.artifact,
               record_path=ws.root / "proofread.json", sources=ws.sources,
               plan_path=ws.plan_path, fixes_path=ws.fixes_path,
               assignments_path=ws.assignments_path, llm=llm, **kwargs)


def refined(ws: RefineWorkspace, page_id: str = "agencies") -> list[dict[str, Any]]:
    return side_proposals(read_fixes(ws.fixes_path), page_id, REFINE)


def forget(ws: RefineWorkspace, page_id: str, kept: set[str]) -> None:
    """Keep only ``kept`` in the page's record of tightened sentences (as if the others had
    come since)."""
    payload = ws.pages(edited=True)
    payload["pages"][page_id]["language_edits"][TIGHTENED] = sorted(kept)
    ws.write_edited(payload)


def every_reason(page_id: str, body: str) -> list[dict[str, Any]]:
    """On agencies: two kept edits in section 1, one in section 2, and one edit dropped for
    each reason a first run can drop one."""
    if page_id != "agencies":
        return []
    second_of_b = f" עוד פרט על {B} מאותה שיחה.[^{B}]"
    return [
        edit(repeated(C), "", "repeats", "said again in section 2"),
        edit(told(B), "", "trivial", "a story without a lesson"),
        {"old": "x"},                                                    # malformed
        edit(OPEN, OPEN),                                                # no_change
        edit("מספרת על הניסיון הראשון", "מספרת"),                        # not_unique
        edit("## חלק שני", "## חלק ב"),                                  # heading
        edit(f"{repeated(C)}\n\n## חלק שני", "## חלק שני"),             # two_sections
        edit(OPEN, f"פתיח על הדף agencies.[^{A}]"),                     # overlap (language)
        edit(second_of_b, ""),                                           # overlap (tightening)
        edit(f"הניסיון הראשון.[^{A}]", f"הניסיון הראשון.[^{A}][^{B}]"),  # added: a mark
        edit(f"עוד פרט על {A}", f"עוד שני פרטים על {A}"),                # added: a number
        edit(f"הטענה {C} מספרת על הניסיון הראשון.[^{C}]",
             f"הטענה {C} מספרת. היא על הניסיון הראשון.[^{C}]"),          # unmarked
        edit(f"עוד פרט על {C} מאותה שיחה", f"עוד פרט על {C} מאותה שיחة"),  # odd_word
        edit(LINKS, "ראו [[costs|"),
    ]


def test_the_switch_off_sends_and_stores_what_it_did(tmp_path: Path) -> None:
    assert TIGHTEN_CONFIG["enabled"] is False
    assert instructions(False) is SYSTEM and schema(False) is SCHEMA
    assert prompt_chars(10) == prompt_chars(10, False)
    ws = WrittenWorkspace(tmp_path)
    fake = FakeTightener(every_reason, lead_edit)
    result = proofread(ws, fake)
    seen = {request.request_id: hashlib.sha256(json.dumps(
        [request.system, request.user, request.response_schema], ensure_ascii=False,
        sort_keys=True).encode()).hexdigest() for request in fake.requests}
    assert seen == RECORDED
    assert "tighten" not in result and "refined_sections" not in result
    fixes = read_fixes(ws.fixes_path)
    assert all(REFINE not in page for page in fixes["pages"].values())
    for page in ws.pages(edited=True)["pages"].values():
        assert set(page["language_edits"]) == {"model", "applied", "dropped", "sentences"}
    stored = json.loads((ws.root / "proofread.json").read_text(encoding="utf-8"))
    assert all("tighten" not in row for row in stored["pages"].values())
    assert "refined_sections" not in stored["metadata"]


def test_the_instructions_with_the_switch_on() -> None:
    text = instructions(True)
    before, after = SYSTEM.split(SCOPED[0])
    # the language part as it is but for its one scoped sentence, then the tightening part
    assert text.startswith(before + SCOPED[1] + after + "\n\n## Tightening the article\n")
    assert text.count(SCOPED[0]) == 0 and SYSTEM.count(SCOPED[0]) == 1
    assert all(f"`{kind}` ({line})" in text for kind, line in KINDS.items())
    assert text.endswith("- why: one short sentence in English.")
    assert prompt_chars(10, True) - prompt_chars(10) == len(text) - len(SYSTEM)
    on = schema(True)
    assert on["required"] == ["edits", "tighten"]
    assert on["properties"]["edits"] == SCHEMA["properties"]["edits"]
    assert on["properties"]["tighten"]["items"]["properties"]["kind"]["enum"] == list(KINDS)


def test_the_depth_target_is_kept_without_the_sections_note() -> None:
    assert ("How much. Aim at about two thirds of the article's words. Reach that, by "
            "importance, in this order:\n1. delete what is said twice;") in TIGHTEN_RULES
    assert ("5. shorten what stays.\nA claim that only held something dropped in step 4 is left "
            "out as `trivial`. Stop cutting when what remains is what a reader needs in order to "
            "decide and to act. If reaching the target would cost such a point, end above the "
            "target; do not pad to keep a claim either.\n\nExample (ids shortened). Now:\n"
            ) in TIGHTEN_RULES
    assert "note" not in TIGHTEN_RULES


def test_the_worked_example_in_edit_form_gives_step_10s_refined_text() -> None:
    lines = TIGHTEN_RULES.split("\n")
    start = lines.index("Example (ids shortened). Now:")
    now = lines[start + 1]
    assert lines[start + 2] == "Tightening edits:"
    found = [re.fullmatch(r'- old: "(.*)"; new: "(.*)"; kind: `(\w+)`; why: (.*)', line)
             for line in lines[start + 3:start + 7]]
    assert lines[start + 7] == "The article then reads:"
    refined_text = lines[start + 8]
    assert lines[start + 10].startswith("Give the tightening edits in a second list")
    # the owner's own paragraphs, as step 10's file has them
    step_10 = Path("step_10_refine/refine_rules.txt").read_text(encoding="utf-8").split("\n")
    assert now == step_10[step_10.index("Example (ids shortened). Now:") + 1]
    assert refined_text == step_10[step_10.index("Refined:") + 1]
    edits = [{"old": match.group(1), "new": match.group(2), "kind": match.group(3),
              "why": match.group(4)} for match in found]
    assert [item["kind"] for item in edits] == ["shorter", "trivial", "trivial", "shorter"]
    assert edited_body(now, edits) == refined_text
    lost = [set(cited_ids(item["old"])) - set(cited_ids(item["new"])) for item in edits]
    assert lost == [set(), {"g-4"}, {"g-5", "g-6"}, set()]
    assert not any(added(item["old"], item["new"]) for item in edits)


def test_each_edit_is_judged_alone_and_dropped_for_its_reason(ws: RefineWorkspace,
                                                               on: None) -> None:
    fake = FakeTightener(every_reason, lead_edit)
    result = proofread(ws, fake, only=["agencies"])
    assert result["refined_sections"] == 2 and result["language_edits"] == 1
    [request] = fake.requests
    assert request.system == instructions(True) and request.response_schema == schema(True)
    ask = latest_of(read_fixes(ws.fixes_path), "agencies", REFINE)
    assert ask["dropped"] == {"malformed": 1, "no_change": 1, "not_unique": 1, "heading": 1,
                              "two_sections": 1, "overlap": 2, "added": 2, "unmarked": 1,
                              "odd_word": 1}
    assert ask["odd"] == [f"tightening edits dropped by code: {ask['dropped']}"]
    assert ask["sections"] == 3 and ask["unchanged"] == 1 and ask["proposals"] == 2
    assert ask["words"]["target"] < ask["words"]["now"]
    row = json.loads((ws.root / "proofread.json").read_text(encoding="utf-8"))["pages"]
    assert row["agencies"]["tighten"] == {"proposed": 2, "dropped": ask["dropped"]}
    # the language edit is stored beside them: the refine ask did not drop it
    assert len(proposed_language(read_fixes(ws.fixes_path), "agencies")) == 1


def test_the_kept_edits_of_a_section_are_one_refined_section(ws: RefineWorkspace,
                                                             on: None) -> None:
    proofread(ws, FakeTightener(every_reason, lead_edit), only=["agencies"])
    first, second = refined(ws)
    assert [first["id"], second["id"]] == ["agencies:R1.1", "agencies:R1.2"]
    assert (first["section"], first["heading"], second["section"]) == (1, "חלק ראשון", 2)
    assert first["kind"] == REFINE and first["status"] == "proposed"
    assert first["edits"] == [{"old": repeated(C), "new": ""}, {"old": told(B), "new": ""}]
    assert first["why"] == "(repeats) said again in section 2 (trivial) a story without a lesson"
    assert second["edits"] == [{"old": LINKS, "new": "ראו [[costs|"}]
    assert first["joins"] == first["points"] == []
    # claim B loses its last mark: left out by code with its edit's reason; C keeps its mark
    # in section 2, so it is not left out
    assert first["left_out"] == [{"claim": B, "reason": "trivial",
                                  "why": "a story without a lesson"}]
    assert second["left_out"] == []
    assert first["problem"] == second["problem"] == ""
    assert first[TIGHTENED]["sentences"] and first[TIGHTENED]["made"] == []


def test_a_claim_whose_mark_another_section_still_holds_is_left_out_by_neither(
        ws: RefineWorkspace, on: None) -> None:
    def both(page_id: str, body: str) -> list[dict[str, Any]]:
        if page_id != "agencies":
            return []
        return [edit(repeated(C), "", "repeats", "said in section 2"),
                edit(told(C), "", "trivial", "a story")]

    proofread(ws, FakeTightener(both), only=["agencies"])
    first, second = refined(ws)
    # with both applied, C has no mark: each section leaves it out with its own reason
    assert first["left_out"] == [{"claim": C, "reason": "repeats", "why": "said in section 2"}]
    assert second["left_out"] == [{"claim": C, "reason": "trivial", "why": "a story"}]
    # the first accepted keeps C (its mark stands in the other); the second leaves it out
    store = ws.fix_store(REFINED_SECTIONS)
    store.accept("agencies", [first["id"]])
    assert all(entry["claim"] != C for entry in ws.page()["left_out"])
    store.accept("agencies", [second["id"]])
    assert {"claim": C, "reason": "trivial"} in ws.page()["left_out"]


def test_a_shorter_edit_that_takes_a_claims_last_mark_is_dropped_alone(
        ws: RefineWorkspace, on: None) -> None:
    def edits(page_id: str, body: str) -> list[dict[str, Any]]:
        if page_id != "agencies":
            return []
        return [edit(told(B), ""),                                      # B's last mark: dropped
                edit(repeated(C), "", "repeats", "said in section 2"),  # kept, same section
                edit(f" עוד פרט על {A} מאותה שיחה.[^{A}]", "")]          # A keeps a mark: kept

    proofread(ws, FakeTightener(edits), only=["agencies"])
    ask = latest_of(read_fixes(ws.fixes_path), "agencies", REFINE)
    assert ask["dropped"] == {"last_mark": 1}
    [section] = refined(ws)
    assert section["edits"] == [{"old": repeated(C), "new": ""},
                                {"old": f" עוד פרט על {A} מאותה שיחה.[^{A}]", "new": ""}]
    # the section is not blocked: nothing loses its last mark, nothing is left out
    assert section["left_out"] == [] and section["problem"] == ""
    # the dropped edit's sentence was not touched by a kept edit: it counts as tightened
    agencies = ws.page()
    assert fingerprint(f"הטענה {B} מספרת על הניסיון הראשון.[^{B}]") in set(
        agencies["language_edits"][TIGHTENED])


def test_a_stored_page_loads_in_the_refining_view(ws: RefineWorkspace, on: None) -> None:
    proofread(ws, FakeTightener(every_reason, lead_edit), only=["agencies"])
    client = ws.outline_client(ws.root / "refine_reviews.json")
    response = client.get("/api/outline/refine/page", params={"page_id": "agencies"})
    assert response.status_code == 200, response.text
    shown = response.json()
    assert [item["id"] for item in shown["fixes"]] == ["agencies:R1.1", "agencies:R1.2"]
    assert all(item["acceptable"] and item["passages"] for item in shown["fixes"])
    assert shown["ask"]["proposals"] == 2 and shown["ask"]["odd"]
    listed = client.get("/api/outline/refine").json()
    assert [page["page_id"] for page in listed["pages"]] == ["agencies"]


def test_the_due_rule_with_the_two_sentence_records(ws: RefineWorkspace, on: None) -> None:
    def one(page_id: str, body: str) -> list[dict[str, Any]]:
        return [edit(LINKS, "ראו [[costs|")] if page_id == "agencies" else []

    # first pass: every page is due (never proofread, never tightened)
    first = proofread(ws, FakeTightener(one))
    assert first["calls"] == 4 and first["refined_sections"] == 1
    assert first["review_waiting"] == 1 and first["waiting_for_tightening"] == ["agencies"]
    agencies = ws.page()
    tightened = set(agencies["language_edits"][TIGHTENED])
    links = [line for line in agencies["body_md"].splitlines() if LINKS in line]
    assert len(links) == 1
    # nothing new: no page is due; agencies waits for its refined section
    again = FakeTightener(one)
    second = proofread(ws, again)
    assert again.requests == [] and second["calls"] == 0
    assert second["waiting_for_tightening"] == ["agencies"]
    # rejected: its sentence counts as tightened, so the page is not sent again
    ws.fix_store(REFINED_SECTIONS).reject("agencies")
    rejected = FakeTightener(one)
    assert proofread(ws, rejected)["calls"] == 0
    # a sentence never tightened (but proofread) makes the page due again
    loose = f"הטענה {A} מספרת על הניסיון הראשון.[^{A}]"
    forget(ws, "agencies", tightened - {fingerprint(loose)})
    due = FakeTightener(lambda page_id, body: [
        edit("פתיח קצר על הדף", "פתיח על הדף"),
        edit(f"הטענה {A} מספרת על הניסיון הראשון", f"הטענה {A} מספרת")])
    result = proofread(ws, due)
    assert result["calls"] == 1 and result["refined_sections"] == 1
    assert result["language_edits"] == 0  # every sentence was proofread
    ask = latest_of(read_fixes(ws.fixes_path), "agencies", REFINE)
    # an edit that touches only sentences tightened before is dropped
    assert ask["dropped"] == {"tightened": 1}
    [section] = [item for item in refined(ws) if item["status"] == "proposed"]
    assert section["edits"] == [{"old": f"הטענה {A} מספרת על הניסיון הראשון",
                                 "new": f"הטענה {A} מספרת"}]


def test_an_accepted_section_counts_its_new_sentences_as_tightened(ws: RefineWorkspace,
                                                                   on: None) -> None:
    def merge(page_id: str, body: str) -> list[dict[str, Any]]:
        sentence = f"הטענה {A} מספרת על הניסיון הראשון.[^{A}] עוד פרט על {A} מאותה שיחה.[^{A}]"
        return [edit(sentence, f"הטענה {A} מספרת על הניסיון הראשון ועל פרט נוסף.[^{A}]",
                     "repeats", "one statement")] if page_id == "agencies" else []

    proofread(ws, FakeTightener(merge))
    [section] = refined(ws)
    assert section[TIGHTENED]["made"]
    ws.fix_store(REFINED_SECTIONS).accept("agencies")
    assert units(ws.page()["body_md"])[1].text.startswith(
        f"הטענה {A} מספרת על הניסיון הראשון ועל פרט נוסף.[^{A}]")
    # the new sentence was never proofread: the page is sent for its language, and the merged
    # sentence is tightened already, so an edit of it alone is dropped
    again = FakeTightener(lambda page_id, body: [edit("ועל פרט נוסף", "ועוד")])
    assert proofread(ws, again)["calls"] == 1
    ask = latest_of(read_fixes(ws.fixes_path), "agencies", REFINE)
    assert ask["dropped"] == {"tightened": 1}


def test_estimate_counts_the_longer_instructions(ws: RefineWorkspace, on: None) -> None:
    rows = proofread(ws, FakeTightener(), estimate=True)["estimate"]
    body = ws.page()["body_md"]
    agencies = next(row for row in rows if row["page"] == "agencies")
    assert agencies["chars"] == prompt_chars(len(body), True) > prompt_chars(len(body))
    assert agencies["untightened_sentences"] > 0


def test_a_step_level_run_with_both_lists(ws: RefineWorkspace, on: None) -> None:
    result = proofread(ws, FakeTightener(every_reason, lead_edit))
    assert result["proofread"] == 4 and result["language_edits"] == 4
    assert result["refined_sections"] == 2 and result["failed"] == []
    fixes = read_fixes(ws.fixes_path)
    assert {pid for pid, page in fixes["pages"].items() if REFINE in page} == {"agencies"}
    assert fixes["metadata"]["summary"]["refine"]["proposed"] == 2
    for page in ws.pages(edited=True)["pages"].values():
        assert page["language_edits"][TIGHTENED]
    # an answer without its tighten list is no usable answer: nothing is stored for the page
    class Broken(FakeTightener):
        def _answer(self, request: BatchRequest) -> dict[str, Any]:
            return {"edits": []}

    forget(ws, "costs", set())
    broken = proofread(ws, Broken())
    assert broken["failed"] == ["costs"] and broken["proofread"] == 0
    assert ws.page("costs")["language_edits"][TIGHTENED] == []
