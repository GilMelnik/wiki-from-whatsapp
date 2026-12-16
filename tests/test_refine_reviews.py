"""The reviews of the refined sections and the Outline's routes for them (task 120): the reviews
file of the kind ``refine`` (its shape, a suggestion's ``left_out`` with its ``why``),
``reviews_check`` against the refined sections, and under ``/api/outline/refine`` the list, a
page with each section checked and drawn and its reviews' versions drawn over the model's, and
the decisions: accept, reject, undo, accept a reviewer's version and accept the sound ones; a
problem stored at the run is not what the page shows or what an accept checks (task 123).
Synthetic pages (``tests.refine_support``); no model."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from page_engine.fixes.fixes_file import REFINE, read_fixes, side_proposals, write_fixes
from page_engine.fixes.refine import units
from page_engine.fixes.reviews_file import fix_of, read_reviews, shape_problems
from page_engine.runs.reviews_check import check, counts
from review_tool.artifacts import ArtifactGraph, ArtifactNode
from review_tool.tools.outline.tool import OutlineTool
from tests.pages_fixtures import IDS
from tests.refine_support import RefineWorkspace, repeated, section, told
from tests.review_tool_support import BASE_URL, build_app
from utils.json_io import write_json_file

A, B, C = IDS[0], IDS[4], IDS[8]
FIRST, SECOND = "agencies:R1.1", "agencies:R1.2"


class Setup:
    """The Outline over a workspace where step 10 proposed two sections of agencies that each
    drop claim 8 (the model forgot to leave it out)."""

    def __init__(self, root: Path) -> None:
        self.ws = ws = RefineWorkspace(root)
        parts = units(ws.page()["body_md"])
        self.s1, self.s2 = parts[1].text, parts[2].text
        new1 = self.s1.replace(repeated(C), "").strip()
        new2 = self.s2.replace(told(C), "").strip()
        ws.refine(lambda page_id, given: {
            "sections": [section(1, new1), section(2, new2)] if page_id == "agencies" else [],
            "left_out": []})
        graph = ArtifactGraph((
            ArtifactNode("claims", "Claims", ws.sources.claims),
            ArtifactNode("entities", "Entities", ws.sources.entities, upstream=("claims",)),
            ArtifactNode("plan", "Plan", ws.plan_path, upstream=("claims",)),
            ArtifactNode("assignments", "Assignments", ws.assignments_path,
                         root / "assignments_edited.json", upstream=("plan",)),
            ArtifactNode("pages", "Pages", ws.artifact.original, ws.artifact.edited,
                         upstream=("assignments",)),
        ))
        self.reviews = root / "refine_reviews.json"
        tool = OutlineTool(graph.files(*OutlineTool.READS), root / "section_suggestions.json",
                           ws.moves_path, mover=ws.files, reviews=root / "fix_reviews.json",
                           refine_reviews=self.reviews, **ws.update_paths())
        self.client = TestClient(build_app(root, specs=(tool.spec,), graph=graph),
                                 base_url=BASE_URL)

    def get(self, path: str, status: int = 200, **params: Any) -> Any:
        response = self.client.get(f"/api/outline{path}", params=params)
        assert response.status_code == status, response.text
        return response.json()

    def post(self, path: str, body: dict[str, Any], status: int = 200) -> Any:
        response = self.client.post(f"/api/outline{path}", json=body)
        assert response.status_code == status, response.text
        return response.json()

    def page(self) -> dict[str, Any]:
        return self.get("/refine/page", page_id="agencies")

    def write_reviews(self, entries: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
        stored = {proposal["id"]: proposal for proposal in self.ws.proposals()}
        payload = {"version": 1, "kind": REFINE, "pages": {"agencies": {
            pid: {"of": fix_of(stored[pid]), "reviews": reviews}
            for pid, reviews in entries.items()}}}
        write_json_file(payload, self.reviews)
        return payload


def review(by: str, verdict: str = "sound", suggestion: dict[str, Any] | None = None
           ) -> dict[str, Any]:
    return {"by": by, "verdict": verdict, "note": "A synthetic note.", "suggestion": suggestion}


def leaving_c_out(setup: Setup) -> dict[str, Any]:
    """A reader's version of the first section that leaves claim 8 out."""
    edits = next(p for p in setup.ws.proposals() if p["id"] == FIRST)["edits"]
    return {"why": "the reader's", "edits": edits, "joins": [], "points": [],
            "left_out": [{"claim": C, "reason": "repeats", "why": "said in section 2"}]}


@pytest.fixture()
def setup(tmp_path: Path) -> Setup:
    return Setup(tmp_path)


def test_the_file_of_refined_sections_names_its_kind() -> None:
    suggestion = {"why": "w", "edits": [{"old": "a", "new": "b"}], "joins": [], "points": [],
                  "left_out": [{"claim": "g-1", "reason": "trivial", "why": "a few words"}]}
    good = {"version": 1, "kind": REFINE, "pages": {"p": {"p:R1.1": {
        "of": "x", "reviews": [review("reader-1", suggestion=suggestion)]}}}}
    assert shape_problems(good) == [] and shape_problems(good, REFINE) == []
    assert shape_problems(good, "fixes") == ["the file holds reviews of refine, not of fixes"]
    as_fixes = {"version": 1, "pages": good["pages"]}
    assert shape_problems(as_fixes, REFINE) == ["the file holds reviews of fixes, not of refine"]
    # a fix's suggestion has no why in its left-out entries
    assert shape_problems(as_fixes) == ["p:R1.1: a suggestion's fields have the shape of a fix's"]
    assert shape_problems({**good, "kind": "other"})
    assert read_reviews(Path("/nonexistent/refine_reviews.json"), REFINE) == {
        "version": 1, "kind": REFINE, "pages": {}}


def test_check_reads_the_refined_sections_and_resolves_a_version(setup: Setup) -> None:
    payload = setup.write_reviews({FIRST: [review("reader-1", "minor", leaving_c_out(setup))],
                                   SECOND: [review("reader-2")]})
    assert check(payload, setup.ws.files()) == []
    assert counts(payload) == "1 pages, 2 refined sections, 2 reviews, 1 suggestions"
    forgetting = {**leaving_c_out(setup), "left_out": []}
    payload["pages"]["agencies"][FIRST]["reviews"].append(review("reader-3", "minor", forgetting))
    # alone, the first section keeps claim 8's mark in section 2: it fits
    assert check(payload, setup.ws.files()) == []
    setup.ws.store().accept("agencies", [SECOND])
    found = check(payload, setup.ws.files())
    assert found == [f"{FIRST}: reader-3's suggestion does not fit: It takes out the last mark "
                     f"of claims it does not leave out: {C}.",
                     f"{SECOND}: the fix is accepted, not proposed"]


def test_the_list_and_a_page_of_refined_sections(setup: Setup) -> None:
    listing = setup.get("/refine")
    [page] = listing["pages"]
    assert page["page_id"] == "agencies" and page["proposed"] == 2
    assert page["reviews"] == {"sound": 0, "suggestion": 0, "fault": 0, "unreviewed": 2}
    assert listing["reviews_problem"] is None and listing["last_accept"] is None
    assert setup.get("/fixes")["pages"] == []  # the fixes' list does not hold them
    shown = setup.page()
    first, second = shown["fixes"]
    assert (first["id"], first["section"], first["heading"]) == (FIRST, 1, "חלק ראשון")
    assert first["acceptable"] and first["problem"] == "" and first["passages"]
    assert any(warning.startswith(C) for warning in first["warnings"])
    assert shown["ask"]["words"] == {"now": 57, "target": 50}
    assert shown["sound_needs"] == 2 and shown["reviews_problem"] is None
    setup.get("/refine/page", 404, page_id="costs")


def test_a_stored_problem_is_worked_out_again_when_shown_and_when_accepted(setup: Setup
                                                                          ) -> None:
    """A refined section stored with a problem an older check found (the cap on statements per
    point, before task 123) shows and is accepted as the check finds it now."""
    fixes = read_fixes(setup.ws.fixes_path)
    stored = side_proposals(fixes, "agencies", REFINE)[0]
    stored["problem"] = ("It brings new problems to step 8's checks: these points are told in "
                         "more than 3 statements after the lead")
    write_fixes(setup.ws.fixes_path, fixes)
    shown = setup.page()
    first = shown["fixes"][0]
    assert first["id"] == FIRST and first["acceptable"] and first["problem"] == ""
    answer = setup.post("/refine/accept", {"page_id": "agencies", "fix_ids": [FIRST],
                                           "digest": shown["digest"]})
    assert answer["result"]["accepted"] == [FIRST]


def test_accept_reject_and_undo_through_the_routes(setup: Setup) -> None:
    digest = setup.page()["digest"]
    setup.post("/refine/accept", {"page_id": "agencies", "fix_ids": [FIRST]}, 422)
    answer = setup.post("/refine/accept", {"page_id": "agencies", "fix_ids": [SECOND],
                                           "digest": digest})
    assert answer["result"]["accepted"] == [SECOND]
    assert answer["list"]["last_accept"]["fixes"] == [SECOND]
    first, second = answer["page"]["fixes"]
    assert second["status"] == "accepted" and not first["acceptable"]
    assert C in first["problem"]  # it would now take out claim 8's last mark
    setup.post("/refine/accept", {"page_id": "agencies", "fix_ids": [FIRST], "digest": digest},
               409)  # the page changed since that digest
    undone = setup.post("/refine/undo", {"id": answer["result"]["accept"]})
    assert [fix["status"] for fix in undone["page"]["fixes"]] == ["proposed", "proposed"]
    rejected = setup.post("/refine/reject", {"page_id": "agencies", "fix_ids": None,
                                             "digest": undone["page"]["digest"]})
    assert rejected["result"] == {"rejected": [FIRST, SECOND], "finished": True}


def test_a_reviewers_version_drawn_over_the_models_and_accepted(setup: Setup) -> None:
    setup.write_reviews({FIRST: [review("reader-1", "minor", leaving_c_out(setup)),
                                 review("reader-2", "minor", leaving_c_out(setup))]})
    setup.ws.store().accept("agencies", [SECOND])
    shown = setup.page()
    first = shown["fixes"][0]
    assert not first["acceptable"]
    [one, _] = first["reviews"]["shown"]
    assert one["suggestion"]["acceptable"] and one["suggestion"]["against_model"]
    answer = setup.post("/refine/accept_version", {"page_id": "agencies", "fix_id": FIRST,
                                                   "by": "reader-1", "digest": shown["digest"]})
    assert answer["result"]["accepted"] == [FIRST]
    accepted = answer["page"]["fixes"][0]
    assert accepted["accepted_from"] == ["reader-1", "reader-2"]
    assert setup.ws.page()["left_out"] == [{"claim": C, "reason": "repeats"}]


def test_accept_the_sound_ones(setup: Setup) -> None:
    setup.write_reviews({FIRST: [review("reader-1"), review("reader-2")],
                         SECOND: [review("reader-1"), review("reader-2", "fault")]})
    shown = setup.page()
    assert [fix["reviews"]["sound"] for fix in shown["fixes"]] == [True, False]
    setup.post("/refine/accept_sound", {"page_id": "agencies", "fix_ids": [SECOND],
                                        "digest": shown["digest"]}, 409)
    answer = setup.post("/refine/accept_sound", {"page_id": "agencies", "fix_ids": [FIRST],
                                                 "digest": shown["digest"]})
    assert answer["result"]["accepted"] == [FIRST]
