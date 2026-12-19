"""The Proofreading page (task 107; the Outline's Language list of task 106 until then): the
language edits step 11 proposed, by page with their counts and the waiting edits of each group
(mistakes, rewordings), each drawn in its paragraph, with the start of what follows, by the
code that draws a fix, checked on the page as it stands; accept / reject one by one, accept
every mistake or reject every rewording of a page at once, undo, through the Outline's
proposal routes on the Outline's one snapshot. Synthetic pages (``tests.section_fixtures``); no model."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from page_engine.fixes.fixes_file import read_fixes, write_fixes
from page_engine.fixes.language import MISTAKE, REWORDING, edit_group
from review_tool.artifacts import ArtifactGraph, ArtifactNode
from review_tool.tools.outline.highlights import (
    ADDED,
    CHANGED,
    CLOSE,
    CONTEXT,
    OPEN,
    REMOVED,
)
from review_tool.tools.outline.fix_highlights import CUT, fix_passages
from review_tool.tools.outline.tool import OutlineTool
from review_tool.tools.proofreading.tool import ProofreadingTool
from step_11_proofread.run import run
from tests.pages_fixtures import IDS, FakeProofreader
from tests.review_tool_support import BASE_URL, build_app
from tests.section_fixtures import SectionWorkspace
from tests.test_outline_highlights import FIRST, PAGE, SECOND, SECTION, SUB
from utils.paths import resolve

THE_QUEUE = ("משפט על תורים", "משפט על התורים")
OPENING = ("פתיח על מרפאות", "פתיחה על מרפאות")
CHECKS = ("משפט על בדיקות", "משפט על הבדיקות")
BIRTH = ("משפט על לידה", "משפט על הלידה")
QUEUE_ID, OPENING_ID, CHECKS_ID = "clinics:L1.1", "clinics:L1.2", "clinics:L1.3"


def edit(old: str, new: str, kind: str = "grammar") -> dict[str, str]:
    return {"old": old, "new": new, "kind": kind, "why": "reads better"}


class Setup:
    """The Outline and the Proofreading tools of one server over the synthetic wiki, the second
    reading the first's snapshot, after step 11 proposed three edits for clinics (a grammar
    edit, a calque, an "other") and one for hospital."""

    def __init__(self, root: Path) -> None:
        self.ws = ws = SectionWorkspace(root)
        graph = ArtifactGraph((
            ArtifactNode("claims", "Claims", ws.sources.claims),
            ArtifactNode("entities", "Entities", ws.sources.entities, upstream=("claims",)),
            ArtifactNode("plan", "Plan", ws.plan_path, upstream=("claims",)),
            ArtifactNode("assignments", "Assignments", ws.assignments_artifact.original,
                         ws.assignments_artifact.edited, upstream=("plan",)),
            ArtifactNode("pages", "Pages", ws.artifact.original, ws.artifact.edited,
                         upstream=("assignments",)),
            ArtifactNode("page_fixes", "Proposed page fixes", ws.fixes_path),
            ArtifactNode("proofread", "Proofreading", root / "proofread.json",
                         upstream=("pages",)),
        ))
        outline = OutlineTool(graph.files(*OutlineTool.READS), root / "section_suggestions.json",
                              ws.moves_path, mover=ws.mover, **ws.update_paths())
        self.outline = outline
        self.reviews = root / "proofread_reviews.json"
        tools = (outline.spec, ProofreadingTool(outline.store_handle, outline.mover,
                                                reviews=self.reviews).spec)
        self.client = TestClient(build_app(root, specs=tools, graph=graph), base_url=BASE_URL)
        proposals = {"clinics": [edit(*THE_QUEUE), edit(*OPENING, "calque"),
                                 edit(*CHECKS, "other")],
                     "hospital": [edit(*BIRTH)]}
        run(**ws.step_record(11), pages_artifact=ws.artifact, record_path=root / "proofread.json",
            sources=ws.sources,
            plan_path=ws.plan_path, fixes_path=ws.fixes_path,
            assignments_path=resolve(ws.assignments_artifact),
            llm=FakeProofreader(lambda page_id, body: proposals.get(page_id, [])))

    def get(self, path: str, status: int = 200, tool: str = "proofreading", **params: Any) -> Any:
        response = self.client.get(f"/api/{tool}{path}", params=params)
        assert response.status_code == status, response.text
        return response.json()

    def post(self, path: str, body: dict[str, Any], status: int = 200,
             tool: str = "proofreading") -> Any:
        response = self.client.post(f"/api/{tool}{path}", json=body)
        assert response.status_code == status, response.text
        return response.json()

    def decide(self, route: str, page: dict[str, Any], ids: list[str] | None = None,
               group: str | None = None, status: int = 200) -> Any:
        return self.post(f"/edits/{route}", {"page_id": page["page_id"], "fix_ids": ids,
                                             "digest": page["digest"], "group": group}, status)

    def statuses(self, page_id: str) -> dict[str, str]:
        edits = read_fixes(self.ws.fixes_path)["pages"][page_id]["language"]["edits"]
        return {edit["id"]: edit["status"] for edit in edits}


@pytest.fixture()
def setup(tmp_path: Path) -> Setup:
    return Setup(tmp_path)


def test_the_group_of_every_kind_comes_from_the_config() -> None:
    assert [edit_group({"kind": kind}) for kind in ("grammar", "other")] == [MISTAKE, MISTAKE]
    assert [edit_group({"kind": kind}) for kind in ("calque", "loanword", "heavy")] == [
        REWORDING] * 3
    assert edit_group({"kind": "a_kind_nobody_knows"}) == REWORDING
    assert edit_group({}) == REWORDING


def test_the_list_shows_the_pages_with_their_counts_by_group_and_the_fixes_list_none(
        setup: Setup) -> None:
    listing = setup.get("/edits")
    assert listing["exists"] and listing["pages_waiting"] == 2 and listing["last_accept"] is None
    assert [(p["page_id"], p["proposed"], p["waiting"], p["done"]) for p in listing["pages"]] == [
        ("clinics", 3, {MISTAKE: 2, REWORDING: 1}, False),
        ("hospital", 1, {MISTAKE: 1, REWORDING: 0}, False)]
    assert listing["counts"] == {"proposed": 4, "accepted": 0, "rejected": 0}
    assert listing["waiting"] == {MISTAKE: 3, REWORDING: 1}
    assert listing["titles"]["clinics"] and set(listing["titles"]) >= {"clinics", "hospital"}
    assert setup.get("/fixes", tool="outline")["pages"] == []  # the Fixes list does not see them
    setup.get("/edits/page", 404, page_id="costs")


def test_the_outline_no_longer_answers_for_the_language_edits(setup: Setup) -> None:
    for path in ("/language", "/language/page"):
        setup.get(path, 404, tool="outline", page_id="clinics")
    response = setup.client.post("/api/outline/language/accept",
                                 json={"page_id": "clinics", "fix_ids": None, "digest": "x"})
    assert response.status_code in (404, 405)
    assert setup.statuses("clinics") == dict.fromkeys((QUEUE_ID, OPENING_ID, CHECKS_ID),
                                                      "proposed")


def test_an_edit_is_drawn_in_its_paragraph_with_its_kind_group_and_why(
        setup: Setup) -> None:
    page = setup.get("/edits/page", page_id="clinics")
    queue, opening, checks = page["fixes"]
    assert (queue["id"], queue["kind"], queue["why"]) == (QUEUE_ID, "grammar", "reads better")
    assert [edit["group"] for edit in page["fixes"]] == [MISTAKE, REWORDING, MISTAKE]
    assert queue["edits"] == [{"old": THE_QUEUE[0], "new": THE_QUEUE[1]}]
    assert queue["acceptable"] and queue["problem"] == "" and queue["warning"] is None
    assert queue["passages"] == [{"where": ["תורים"], "parts": [
        {"kind": CHANGED, "text": f"משפט על {OPEN}{ADDED}ה{CLOSE}תורים.[^{IDS[10]}]"}]}]
    assert opening["kind"] == "calque" and opening["passages"][0]["where"] == []
    assert checks["kind"] == "other" and checks["passages"] == [{"where": ["בדיקות"], "parts": [
        {"kind": CHANGED, "text": f"משפט על {OPEN}{ADDED}ה{CLOSE}בדיקות.[^{IDS[6]}]"},
        {"kind": CONTEXT, "text": f"## תורים\n\nמשפט על תורים.[^{IDS[10]}]"}]}]


def test_an_edit_whose_text_changed_cannot_be_accepted_and_says_why(setup: Setup) -> None:
    setup.ws.edit_page("clinics", "משפט על תורים", "משפט ארוך על תורים")
    page = setup.get("/edits/page", page_id="clinics")
    queue = page["fixes"][0]
    assert not queue["acceptable"] and "not on the page exactly once" in queue["problem"]
    answer = setup.decide("accept", page, [QUEUE_ID])
    assert answer["result"]["accepted"] == [] and list(answer["result"]["refused"]) == [QUEUE_ID]


def test_accept_reject_and_undo_one_by_one(setup: Setup) -> None:
    page = setup.get("/edits/page", page_id="clinics")
    setup.decide("accept", {**page, "digest": "old"}, [QUEUE_ID], status=409)
    answer = setup.decide("accept", page, [QUEUE_ID])
    assert answer["result"]["accepted"] == [QUEUE_ID] and answer["result"]["left"] == []
    assert answer["list"]["last_accept"]["fixes"] == [QUEUE_ID]
    assert answer["list"]["pages"][0]["waiting"] == {MISTAKE: 1, REWORDING: 1}
    assert setup.get("/fixes", tool="outline")["last_accept"] is None  # of the other kind
    assert [fix["status"] for fix in answer["page"]["fixes"]] == [
        "accepted", "proposed", "proposed"]
    assert THE_QUEUE[1] in setup.ws.pages(edited=True)["pages"]["clinics"]["body_md"]
    undone = setup.post("/edits/undo", {"id": answer["result"]["accept"]})
    assert undone["result"]["undone"] and undone["list"]["last_accept"] is None
    assert [fix["status"] for fix in undone["page"]["fixes"]] == ["proposed"] * 3
    page = undone["page"]
    rejected = setup.decide("reject", page, [QUEUE_ID, OPENING_ID, CHECKS_ID])
    assert rejected["result"] == {"rejected": [QUEUE_ID, OPENING_ID, CHECKS_ID],
                                  "finished": True}
    assert rejected["list"]["pages_waiting"] == 1
    assert set(setup.statuses("clinics").values()) == {"rejected"}


def test_accept_all_mistakes_takes_only_mistakes_without_a_warning_and_names_the_rest(
        setup: Setup) -> None:
    payload = read_fixes(setup.ws.fixes_path)
    checks = payload["pages"]["clinics"]["language"]["edits"][2]
    checks["warning"] = {"old": ["שלוש", "חמש"], "new": ["חמש", "שלוש"]}
    write_fixes(setup.ws.fixes_path, payload)
    page = setup.get("/edits/page", page_id="clinics")
    answer = setup.decide("accept", page, group=MISTAKE)
    assert answer["result"]["accepted"] == [QUEUE_ID] and answer["result"]["left"] == [CHECKS_ID]
    assert not answer["result"]["finished"]
    assert setup.statuses("clinics") == {QUEUE_ID: "accepted", OPENING_ID: "proposed",
                                         CHECKS_ID: "proposed"}
    # nothing of the group is left but the warned edit: a second bulk accept says so
    again = setup.decide("accept", answer["page"], group=MISTAKE, status=409)
    assert "decided one by one" in again["detail"]
    # one bulk accept is one accept record, undone as one
    undone = setup.post("/edits/undo", {"id": answer["result"]["accept"]})
    assert [fix["status"] for fix in undone["page"]["fixes"]] == ["proposed"] * 3


def test_accept_all_mistakes_on_a_page(setup: Setup) -> None:
    page = setup.get("/edits/page", page_id="clinics")
    answer = setup.decide("accept", page, group=MISTAKE)
    assert answer["result"]["accepted"] == [QUEUE_ID, CHECKS_ID] and answer["result"]["left"] == []
    assert answer["list"]["pages"][0]["waiting"] == {MISTAKE: 0, REWORDING: 1}
    assert answer["list"]["pages_waiting"] == 2  # its rewording still waits


def test_reject_all_rewordings_takes_only_rewordings(setup: Setup) -> None:
    page = setup.get("/edits/page", page_id="clinics")
    answer = setup.decide("reject", page, group=REWORDING)
    assert answer["result"]["rejected"] == [OPENING_ID] and not answer["result"]["finished"]
    assert setup.statuses("clinics") == {QUEUE_ID: "proposed", OPENING_ID: "rejected",
                                         CHECKS_ID: "proposed"}
    assert answer["list"]["waiting"] == {MISTAKE: 3, REWORDING: 0}
    hospital = setup.get("/edits/page", page_id="hospital")
    refused = setup.decide("reject", hospital, group=REWORDING, status=409)
    assert "No language edit (rewording) of the page hospital waits" in refused["detail"]


def test_no_bulk_decision_takes_both_groups_or_the_other_way_round(setup: Setup) -> None:
    page = setup.get("/edits/page", page_id="clinics")
    for route, group in (("accept", None), ("reject", None), ("accept", REWORDING),
                         ("reject", MISTAKE)):
        refused = setup.decide(route, page, group=group, status=422)
        assert "of a page takes the group" in refused["detail"]
    assert set(setup.statuses("clinics").values()) == {"proposed"}


def _language_drawn(body: str, old: str, new: str) -> list[dict[str, str]]:
    """The parts of the one passage of a language edit of ``body``."""
    drawn = fix_passages(body, [{"old": old, "new": new}], lambda link: link.text, around=False)
    assert drawn["undrawn"] == [] and len(drawn["passages"]) == 1
    return drawn["passages"][0]["parts"]


def test_a_language_edit_is_drawn_with_the_start_of_what_follows_and_nothing_before() -> None:
    edits = [{"old": "כמה מילים", "new": "מעט מילים"}]
    changed = {"kind": CHANGED, "text": f"פסקה ראשונה בסעיף עם {OPEN}{REMOVED}כמה{CLOSE}"
                                        f"{OPEN}{ADDED}מעט{CLOSE} מילים.[^g-00000001]"}
    compact = fix_passages(PAGE, edits, lambda link: link.text, around=False)
    assert compact == {"undrawn": [], "passages": [{"where": SECTION, "parts": [
        changed, {"kind": CONTEXT, "text": SECOND}]}]}  # a next paragraph of one sentence: whole
    full = fix_passages(PAGE, edits, lambda link: link.text)
    assert [part["kind"] for part in full["passages"][0]["parts"]] == [CONTEXT, CHANGED, CONTEXT]
    assert full["passages"][0]["parts"][0]["text"].endswith("## סעיף [[costs|עלויות]]")


def test_what_follows_a_language_edit_is_cut_after_its_first_sentence() -> None:
    body = (f"{FIRST}\n\nמשפט שני עם 3.5 אחוזים.[^g-00000002] משפט שלישי.\n\n{SUB}\n")
    after = _language_drawn(body, "כמה מילים", "מעט מילים")[1]
    assert after == {"kind": CONTEXT, "text": f"משפט שני עם 3.5 אחוזים.[^g-00000002]{CUT}"}
    # a heading on the way is kept whole, and a list is cut after its first item
    heading, items = _language_drawn(PAGE, "שנייה בסעיף", "שנייה של הסעיף")[1]["text"].split("\n\n")
    assert (heading, items) == ("### תת סעיף", f"- פריט אחד{CUT}")


def test_a_language_edit_in_the_last_paragraph_of_the_page_stands_alone() -> None:
    parts = _language_drawn(PAGE, "אחרונה של הדף", "האחרונה של הדף")
    assert [part["kind"] for part in parts] == [CHANGED]
