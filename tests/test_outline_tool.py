"""The Outline page (``review_tool.tools.outline``): the written wiki as an outline, a section's
text, the move preview and the stored move, and the suggested section moves. Synthetic pages
(``tests.section_fixtures``); no model."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from review_tool.artifacts import ArtifactGraph, ArtifactNode
from review_tool.tools.outline.tool import OutlineTool
from tests.pages_fixtures import IDS
from tests.review_tool_support import BASE_URL, build_app
from tests.section_fixtures import SectionWorkspace, body_of
from utils.json_io import read_json_file, write_json_file

CHOICE = "בחירת סוכנות"


class Setup:
    def __init__(self, root: Path) -> None:
        self.ws = SectionWorkspace(root)
        ws = self.ws
        self.suggestions = root / "section_suggestions.json"
        graph = ArtifactGraph((
            ArtifactNode("claims", "Claims", ws.sources.claims),
            ArtifactNode("entities", "Entities", ws.sources.entities, upstream=("claims",)),
            ArtifactNode("plan", "Plan", ws.plan_path, upstream=("claims",)),
            ArtifactNode("assignments", "Assignments", ws.assignments_artifact.original,
                         ws.assignments_artifact.edited, upstream=("plan",)),
            ArtifactNode("pages", "Pages", ws.artifact.original, ws.artifact.edited,
                         upstream=("assignments",)),
        ))
        tool = OutlineTool(graph.files(*OutlineTool.READS), self.suggestions, ws.moves_path,
                           mover=ws.mover)
        self.tool = tool
        self.client = TestClient(build_app(root, specs=(tool.spec,), graph=graph), base_url=BASE_URL)

    def get(self, path: str, status: int = 200, **params: Any) -> Any:
        response = self.client.get(f"/api/outline{path}", params=params)
        assert response.status_code == status, response.text
        return response.json()

    def post(self, path: str, body: dict[str, Any], status: int = 200) -> Any:
        response = self.client.post(f"/api/outline{path}", json=body)
        assert response.status_code == status, response.text
        return response.json()


@pytest.fixture()
def setup(tmp_path: Path) -> Setup:
    return Setup(tmp_path)


def _move(source: str = "agencies", heading: str = CHOICE, target: str = "clinics",
          place: dict[str, Any] | None = None, **more: Any) -> dict[str, Any]:
    return {"source": source, "heading": heading, "parent": None, "target": target,
            "place": place if place is not None else {"at": "last"}, **more}


def test_the_outline_lists_every_page_with_its_sections(setup: Setup) -> None:
    answer = setup.get("/outline")
    pages = {page["id"]: page for page in answer["pages"]}
    assert list(pages) == ["agencies", "costs", "clinics", "hospital"]
    agencies = pages["agencies"]
    assert agencies["path"] and agencies["written"] and not agencies["due"]
    assert agencies["claims"] == 3 and agencies["lead"] == {"words": 6, "claims": 2}
    assert [(s["level"], s["heading"], s["parent"], s["claims"], s["subsections"])
            for s in agencies["sections"]] == [
        (2, CHOICE, None, 2, 1), (3, "שאלות לסוכנות", CHOICE, 1, 0), (2, "סיכום", None, 2, 0)]
    assert answer["suggestions"]["exists"] is False and answer["moves"] == 0
    unit = setup.get("/unit", page_id="agencies", heading="שאלות לסוכנות", parent=CHOICE)
    assert unit["text"] == f"### שאלות לסוכנות\n\nמשפט על שאלות.[^{IDS[8]}]\n"
    assert setup.get("/unit", page_id="agencies")["text"].startswith("פתיח על סוכנויות.")
    setup.get("/unit", 404, page_id="agencies", heading="אין כזה")


def test_preview_then_move_then_the_outline_shows_it(setup: Setup) -> None:
    before = setup.ws.artifact.original.read_bytes()
    preview = setup.post("/preview", _move())
    assert setup.ws.artifact.original.read_bytes() == before
    assert preview["claims"] == [IDS[4], IDS[8]] and preview["new_problems"] == {}
    assert preview["pages"]["agencies"]["before"] == body_of("agencies")
    setup.post("/move", _move(), status=422)  # only with the preview's digest
    stored = setup.post("/move", _move(digest=preview["digest"]))
    assert stored["backups"]["pages"]
    outline = setup.get("/outline")
    clinics = next(page for page in outline["pages"] if page["id"] == "clinics")
    assert [s["heading"] for s in clinics["sections"]][-2:] == [CHOICE, "שאלות לסוכנות"]
    assert outline["moves"] == 1 and outline["last_move"]["id"] == stored["id"]
    setup.post("/undo", {"id": stored["id"] + 1}, status=409)
    setup.post("/undo", {"id": stored["id"]})
    assert setup.ws.pages()["pages"]["clinics"]["body_md"] == body_of("clinics")
    assert setup.ws.artifact.original.read_bytes() == before
    assert setup.get("/outline")["last_move"] is None


def test_a_refused_move_says_why(setup: Setup) -> None:
    detail = setup.post("/preview", _move(heading="אין כזה"), status=409)["detail"]
    assert "no section" in detail
    detail = setup.post("/move", _move(place={"at": "after", "heading": "אין כזה"}, digest="x"),
                        status=409)["detail"]
    assert "no section" in detail
    digest = setup.post("/preview", _move())["digest"]
    setup.ws.edit_page("agencies", "סיכום של הבחירה", "סיכום מתוקן של הבחירה")
    detail = setup.post("/move", _move(digest=digest), status=409)["detail"]
    assert "preview again" in detail
    setup.post("/preview", _move(place={"at": "after"}), status=409)


def test_suggested_moves_show_as_marks_and_record_the_decision(setup: Setup) -> None:
    write_json_file({"groups": [{"id": "ss-01", "title": "Agencies", "why": "Fits better.", "items": [
        {"page_id": "agencies", "heading": CHOICE, "target_page_id": "clinics", "note": "n1"},
        {"page_id": "costs", "heading": "תשלומים", "target_page_id": "hospital",
         "place": {"at": "first"}},
        {"page_id": "costs", "heading": "אין כזה", "target_page_id": "hospital"}]}]},
        setup.suggestions)
    answer = setup.get("/outline")
    assert answer["suggestions"]["counts"] == {"waiting": 2, "moved": 0, "dismissed": 0,
                                               "unusable": 1}
    agencies = next(page for page in answer["pages"] if page["id"] == "agencies")
    marks = agencies["sections"][0]["marks"]
    assert [(m["target_page_id"], m["note"], m["group_id"]) for m in marks] == [
        ("clinics", "n1", "ss-01")]
    answer = setup.post("/suggestions/dismiss", {"page_id": "costs", "heading": "תשלומים"})
    assert answer["suggestions"]["counts"]["dismissed"] == 1
    setup.post("/suggestions/dismiss", {"page_id": "costs", "heading": "תשלומים"}, status=409)
    setup.post("/suggestions/restore", {"page_id": "costs", "heading": "תשלומים"})
    setup.post("/suggestions/restore", {"page_id": "costs", "heading": "תשלומים"}, status=409)
    digest = setup.post("/preview", _move(target="hospital"))["digest"]
    stored = setup.post("/move", _move(target="hospital", digest=digest))  # not the suggested page
    item = read_json_file(setup.suggestions)["groups"][0]["items"][0]
    assert (item["status"], item["moved_to"]) == ("moved", "hospital")
    assert setup.get("/outline")["suggestions"]["counts"]["moved"] == 1
    setup.post("/undo", {"id": stored["id"]})
    item = read_json_file(setup.suggestions)["groups"][0]["items"][0]
    assert "status" not in item and "moved_to" not in item
    assert setup.get("/outline")["suggestions"]["counts"]["waiting"] == 2


def test_a_broken_suggestions_file_is_named_not_fatal(setup: Setup) -> None:
    write_json_file({"groups": [{"id": "x", "title": "t", "why": "w", "items": [
        {"page_id": "agencies", "heading": CHOICE, "target": "clinics"}]}]}, setup.suggestions)
    answer = setup.get("/outline")
    assert "cannot be read" in answer["suggestions"]["problem"]
    assert len(answer["pages"]) == 4
