"""Step 10's tightening edits (task 125; the judging first built inside step 11 by task 124),
with a fake refine stage on the synthetic two-section wiki (``tests.refine_support``): the
owner's approved texts pinned, the worked example of the rules, each reason an edit is dropped
for, the kept edits grouped into one refined section per section with the claims left out
worked out by code, an edit that would take one side of a disagreement off the page, the stored
shape as the Outline's Refining view reads it, an accept, and the sentences that have been
through tightening. Nothing here comes from real data."""

from __future__ import annotations

import hashlib
import re
from typing import Any

import pytest

from page_engine.fixes.fix import edited_body
from page_engine.fixes.fixes_file import REFINE, latest_of, read_fixes
from page_engine.fixes.refine import units
from page_engine.model.checks import cited_ids
from page_engine.model.rules import HEBREW_FIXED_SPELLINGS, HEBREW_WRITING_RULES
from page_engine.runs.refine_store import REFINED_SECTIONS
from step_10_refine.refiner import HEAD, KINDS, RULES, SYSTEM
from step_10_refine.tighten import added
from tests.pages_fixtures import IDS
from tests.refine_support import RefineWorkspace, edit, edits_on, repeated, told
from utils.paths import PROJECT_ROOT
from utils.reconcile import fingerprint

A, B, C = IDS[0], IDS[4], IDS[8]  # the claims of agencies (see refine_support)
OPEN = f"פתיח קצר על הדף agencies.[^{A}]"
LINKS = "ראו גם [[costs|"
HERE = PROJECT_ROOT / "step_10_refine"
# The owner's approved wording (2026-12-18), byte for byte.
HEAD_SHA256 = "6dae9f418f35b710f990097216f9fec84704c6548d366309a25862f3a9ce73f3"
RULES_SHA256 = "728600bbc53098b518e07b90f18cc18e47d8ba8fc5f082ff91c0e398ad9b8b61"


@pytest.fixture()
def ws(tmp_path: Any) -> RefineWorkspace:
    return RefineWorkspace(tmp_path)


def sha256(path: str) -> str:
    return hashlib.sha256((HERE / path).read_bytes()).hexdigest()


def every_reason(page_id: str, body: str) -> dict[str, Any]:
    """On agencies: two kept edits in section 1, one in section 2, and one edit dropped for
    each reason a first run can drop one."""
    if page_id != "agencies":
        return {"edits": []}
    second_of_b = f" עוד פרט על {B} מאותה שיחה.[^{B}]"
    return {"edits": [
        edit(repeated(C), "", "repeats", "said again in section 2"),
        edit(told(B), "", "trivial", "a story without a lesson"),
        {"old": "x"},                                                    # malformed
        edit(OPEN, OPEN),                                                # no_change
        edit("מספרת על הניסיון הראשון", "מספרת"),                        # not_unique
        edit("## חלק שני", "## חלק ב"),                                  # heading
        edit(f"{repeated(C)}\n\n## חלק שני", "## חלק שני"),             # two_sections
        edit(second_of_b, ""),                                           # overlap
        edit(f"הניסיון הראשון.[^{A}]", f"הניסיון הראשון.[^{A}][^{B}]"),  # added: a mark
        edit(f"עוד פרט על {A}", f"עוד שני פרטים על {A}"),                # added: a number
        edit(f"הטענה {C} מספרת על הניסיון הראשון.[^{C}]",
             f"הטענה {C} מספרת. היא על הניסיון הראשון.[^{C}]"),          # unmarked
        edit(f"עוד פרט על {C} מאותה שיחה", f"עוד פרט על {C} מאותה שיחة"),  # odd_word
        edit(LINKS, "ראו [[costs|"),
    ]}


def test_the_approved_texts_are_pinned_and_make_the_system_text() -> None:
    assert sha256("system_head.txt") == HEAD_SHA256
    assert sha256("tighten_rules.txt") == RULES_SHA256
    head = (HERE / "system_head.txt").read_text(encoding="utf-8")
    assert HEAD == head.removesuffix("\n").replace(
        "{HEBREW_WRITING_RULES}", HEBREW_WRITING_RULES).replace(
        "{HEBREW_FIXED_SPELLINGS}", HEBREW_FIXED_SPELLINGS)
    assert SYSTEM.startswith(HEAD + "\n\n" + RULES) and RULES.startswith("## Tightening")
    assert SYSTEM.endswith(
        "- new: the replacement (empty to delete);\n- kind: one of "
        + ", ".join(f"`{kind}` ({text})" for kind, text in KINDS.items())
        + ";\n- why: one short sentence in English.")


def test_the_worked_example_in_edit_form_gives_the_text_it_shows() -> None:
    lines = RULES.split("\n")
    start = lines.index("Example (ids shortened). Now:")
    now = lines[start + 1]
    assert lines[start + 2] == "Tightening edits:"
    found = [re.fullmatch(r'- old: "(.*)"; new: "(.*)"; kind: `(\w+)`; why: (.*)', line)
             for line in lines[start + 3:start + 7]]
    assert lines[start + 7] == "The article then reads:"
    edits = [{"old": match.group(1), "new": match.group(2), "kind": match.group(3),
              "why": match.group(4)} for match in found]
    assert [item["kind"] for item in edits] == ["shorter", "trivial", "trivial", "repeats"]
    assert edited_body(now, edits) == lines[start + 8]
    lost = [set(cited_ids(item["old"])) - set(cited_ids(item["new"])) for item in edits]
    assert lost == [set(), {"g-4"}, {"g-5", "g-6"}, set()]
    assert not any(added(item["old"], item["new"]) for item in edits)


def test_each_edit_is_judged_alone_and_dropped_for_its_reason(ws: RefineWorkspace) -> None:
    result, _ = ws.refine(every_reason)
    assert result["proposals"] == 2
    ask = latest_of(read_fixes(ws.fixes_path), "agencies", REFINE)
    assert ask["dropped"] == {"malformed": 1, "no_change": 1, "not_unique": 1, "heading": 1,
                              "two_sections": 1, "overlap": 1, "added": 2, "unmarked": 1,
                              "odd_word": 1}
    assert (ask["returned"], ask["kept"]) == (13, 3)
    assert ask["odd"] == [f"tightening edits dropped by code: {ask['dropped']}"]
    assert ask["sections"] == 3 and ask["unchanged"] == 1 and ask["proposals"] == 2
    assert ask["words"]["target"] < ask["words"]["now"]


def test_the_kept_edits_of_a_section_are_one_refined_section(ws: RefineWorkspace) -> None:
    ws.refine(every_reason)
    first, second = ws.proposals()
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


def test_a_claim_whose_mark_another_section_still_holds_is_left_out_by_neither(
        ws: RefineWorkspace) -> None:
    ws.refine(edits_on("agencies", edit(repeated(C), "", "repeats", "said in section 2"),
                       edit(told(C), "", "trivial", "a story")))
    first, second = ws.proposals()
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
        ws: RefineWorkspace) -> None:
    ws.refine(edits_on("agencies",
                       edit(told(B), ""),                                      # B's last mark
                       edit(repeated(C), "", "repeats", "said in section 2"),  # kept
                       edit(f" עוד פרט על {A} מאותה שיחה.[^{A}]", "")))         # A keeps a mark
    ask = latest_of(read_fixes(ws.fixes_path), "agencies", REFINE)
    assert ask["dropped"] == {"last_mark": 1}
    [section] = ws.proposals()
    assert section["edits"] == [{"old": repeated(C), "new": ""},
                                {"old": f" עוד פרט על {A} מאותה שיחה.[^{A}]", "new": ""}]
    # the section is not blocked: nothing loses its last mark, nothing is left out
    assert section["left_out"] == [] and section["problem"] == ""


def test_an_edit_that_takes_one_side_of_a_disagreement_off_the_page_is_dropped_alone(
        ws: RefineWorkspace) -> None:
    """On costs the odd claims are disputed: claim 9 stands in section 2 only, claim 5 in
    sections 1 and 2. An edit of any kind that takes claim 9's last mark is dropped under
    ``both_sides``; the section's other edits are kept and the section can be accepted."""
    disputed, other = IDS[9], IDS[5]
    ws.refine(edits_on("costs",
                       edit(told(disputed), "", "trivial", "a story"),            # both_sides
                       edit(f" עוד פרט על {other} מאותה שיחה.[^{other}]", ""),    # kept
                       edit(f"עוד פרט על {disputed} מאותה שיחה.[^{disputed}]",
                            "", "repeats", "said before")))                       # overlap
    ask = latest_of(read_fixes(ws.fixes_path), "costs", REFINE)
    assert ask["dropped"] == {"both_sides": 1, "overlap": 1}
    [section] = ws.proposals("costs")
    assert section["section"] == 2 and section["problem"] == ""
    assert section["edits"] == [{"old": f" עוד פרט על {other} מאותה שיחה.[^{other}]",
                                 "new": ""}]
    assert ws.store().accept("costs")["accepted"] == [section["id"]]
    # a shorter edit that takes it is dropped under the same reason, not under last_mark
    ws.refine(edits_on("costs", edit(f"הטענה {disputed} מספרת על הניסיון הראשון.[^{disputed}] "
                                     f"עוד פרט על {disputed} מאותה שיחה.[^{disputed}]", "")),
              only=["costs"])
    assert latest_of(read_fixes(ws.fixes_path), "costs", REFINE)["dropped"] == {"both_sides": 1}


def test_a_stored_page_loads_in_the_refining_view_and_is_accepted(ws: RefineWorkspace) -> None:
    ws.refine(every_reason)
    client = ws.outline_client(ws.root / "refine_reviews.json")
    response = client.get("/api/outline/refine/page", params={"page_id": "agencies"})
    assert response.status_code == 200, response.text
    shown = response.json()
    assert [item["id"] for item in shown["fixes"]] == ["agencies:R1.1", "agencies:R1.2"]
    assert all(item["acceptable"] and item["passages"] for item in shown["fixes"])
    assert shown["ask"]["proposals"] == 2 and shown["ask"]["odd"]
    listed = client.get("/api/outline/refine").json()
    assert [page["page_id"] for page in listed["pages"]] == ["agencies"]
    answer = ws.store().accept("agencies")
    assert answer["accepted"] == ["agencies:R1.1", "agencies:R1.2"] and answer["finished"]
    page = ws.page()
    assert told(B) not in page["body_md"] and "ראו [[costs|" in page["body_md"]
    assert {"claim": B, "reason": "trivial"} in page["left_out"]


def test_a_page_sent_again_gets_edits_on_its_new_sentences_only(ws: RefineWorkspace) -> None:
    ws.refine()
    # the owner adds three sentences: the page is due again
    added_ = [f"משפט {word} על הנושא.[^{A}]" for word in ("חדש", "אחר", "נוסף")]
    payload = ws.pages()
    payload["pages"]["agencies"]["body_md"] = payload["pages"]["agencies"]["body_md"].replace(
        repeated(C), f"{repeated(C)} {' '.join(added_)}")
    ws.write_edited(payload)
    result, llm = ws.refine(edits_on("agencies", edit(LINKS, "ראו [[costs|"),
                                     edit(f"{added_[0]} {added_[1]}", added_[1], "repeats",
                                          "said twice")))
    assert llm.pages() == ["agencies"] and result["proposals"] == 1
    ask = latest_of(read_fixes(ws.fixes_path), "agencies", REFINE)
    # an edit that touches only sentences read before is dropped
    assert ask["dropped"] == {"tightened": 1}
    [section] = [item for item in ws.proposals() if item["status"] == "proposed"]
    assert section["section"] == 1
    # sent by --only though not due, the page is read whole
    ws.store().reject("agencies")
    ws.refine(edits_on("agencies", edit(LINKS, "ראו [[costs|")), only=["agencies"])
    ask = latest_of(read_fixes(ws.fixes_path), "agencies", REFINE)
    assert ask["dropped"] == {} and ask["kept"] == 1


def test_an_accepted_section_counts_its_new_sentences_as_read(ws: RefineWorkspace) -> None:
    sentence = f"הטענה {A} מספרת על הניסיון הראשון.[^{A}] עוד פרט על {A} מאותה שיחה.[^{A}]"
    merged = f"הטענה {A} מספרת על הניסיון הראשון ועל פרט נוסף.[^{A}]"
    ws.refine(edits_on("agencies", edit(sentence, merged, "repeats", "one statement")))
    record = ws.record()
    [section] = ws.proposals()
    assert record["pages"]["agencies"]["made"] == {section["id"]: [fingerprint(merged)]}
    ws.store().accept("agencies")
    assert units(ws.page()["body_md"])[1].text.startswith(merged)
    # the merged sentence was never sent, but the page is not due for it
    assert ws.estimate()["estimate"] == []
    # sent with new sentences beside it, an edit of the merged sentence alone is dropped
    payload = ws.pages(edited=ws.artifact.edited.is_file())
    payload["pages"]["agencies"]["body_md"] = payload["pages"]["agencies"]["body_md"].replace(
        merged, f"{merged} " + " ".join(f"משפט {word} על הנושא.[^{A}]"
                                        for word in ("חדש", "אחר", "נוסף")))
    ws.write_edited(payload)
    ws.refine(edits_on("agencies", edit("ועל פרט נוסף", "ועוד")))
    assert latest_of(read_fixes(ws.fixes_path), "agencies", REFINE)["dropped"] == {
        "tightened": 1}
