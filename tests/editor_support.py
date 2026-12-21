"""Helpers of the Editor's tests (task 127b): the synthetic wiki of ``section_fixtures`` and the
store that saves the owner's edits of it (``page_engine.runs.editor_store``), and the review
server with the Outline, the Proofreading and the Editor tools over it. Nothing here comes from
real data.

The pages (``section_fixtures.BODIES``): ``clinics`` tells claims 2, 6 and 10 (all main; claim 6
contradicts claim 3 of ``hospital``, so it must stay cited); ``costs`` tells claims 1, 5 and 9
(main and disputed) and mentions claim 4 (``agencies``' claim).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from page_engine.fixes.fixes_file import (
    EDITOR,
    LANGUAGE,
    REFINE,
    page_proposals,
    read_fixes,
    record_side,
    write_fixes,
)
from page_engine.fixes.owner_edit import EditCheck
from page_engine.runs.editor_store import EditorStore, checked_edit, edit_check
from page_engine.runs.fix_store import FixRefused, page_digest
from review_tool.artifacts import ArtifactGraph, ArtifactNode
from review_tool.events import EventBus
from review_tool.jobs import JOB_SETTINGS, JobRunner
from review_tool.steps import StepRegistry
from review_tool.tools.editor.tool import EditorTool
from review_tool.tools.outline.tool import OutlineTool
from review_tool.tools.proofreading.tool import ProofreadingTool
from step_11_proofread.run import run
from tests.fixes_support import MOVE, SHORTER, edit_fix, step_9_moves
from tests.pages_fixtures import IDS, FakeProofreader
from tests.review_tool_support import BASE_URL, build_app, new_bus
from tests.section_fixtures import SectionWorkspace
from utils.json_io import read_json_file, write_json_file
from utils.paths import resolve

TOR = f"משפט על תורים.[^{IDS[10]}]"
CHECKS = f"משפט על בדיקות.[^{IDS[6]}]"
_WORDS = "מילה אחת שתיים שלוש ארבע חמש שש שבע שמונה תשע עשר".split()


def long_body(sections: int = 12) -> str:
    """A made-up body of clinics of about 3,500 words (with 12 sections): sections of six
    paragraphs of four sentences, each sentence numbered ("משפט 17 …") and citing one of the
    page's claims."""
    parts, number = [f"פתיח על מרפאות.[^{IDS[2]}]"], 0
    for section in range(sections):
        parts.append(f"## חלק {section}")
        for _ in range(6):
            told = []
            for _ in range(4):
                number += 1
                words = " ".join(_WORDS[(number + at) % len(_WORDS)] for at in range(10))
                told.append(f"משפט {number} {words}.[^{IDS[(2, 6, 10)[number % 3]]}]")
            parts.append(" ".join(told))
    return "\n\n".join(parts) + "\n"


class Owner:
    """The workspace and the store of the owner's edits."""

    def __init__(self, root: Path) -> None:
        self.ws = SectionWorkspace(root)
        self.files = self.ws.mover()
        self.store = EditorStore(self.files)

    def page(self, page_id: str) -> dict[str, Any]:
        """The effective page now."""
        return read_json_file(resolve(self.ws.artifact))["pages"][page_id]

    def body(self, page_id: str) -> str:
        return self.page(page_id)["body_md"]

    def saves(self, page_id: str) -> list[dict[str, Any]]:
        return page_proposals(read_fixes(self.ws.fixes_path), page_id, EDITOR)

    def check(self, page_id: str) -> EditCheck:
        wiki = self.files.load()
        return edit_check(wiki, self.files.runner(wiki, wiki.corpus)[1].get(page_id), page_id)

    def digest(self, page_id: str) -> str:
        return page_digest(self.page(page_id), self.saves(page_id))

    def save(self, page_id: str, body: str | None = None, **kwargs: Any) -> dict[str, Any]:
        """Save ``body`` (or ``restores``) on the page as it is now, its warnings seen (the
        digest of those a check of it gives now, unless ``warnings_digest`` is given)."""
        if "warnings_digest" not in kwargs:
            try:
                kwargs["warnings_digest"] = checked_edit(
                    self.check(page_id), body, kwargs.get("restores")).warnings_digest
            except FixRefused:
                pass
        return self.store.save(page_id, self.digest(page_id), body=body, **kwargs)

    def replaced(self, page_id: str, old: str, new: str) -> str:
        """The page's body with ``old`` (found once) made ``new``."""
        body = self.body(page_id)
        assert body.count(old) == 1
        return body.replace(old, new)

    def step_11(self, **kwargs: Any) -> dict[str, Any]:
        """Step 11 on the workspace with a proofreader that proposes ``edits`` per page (none by
        default)."""
        edits = kwargs.pop("edits", {})
        return run(**self.ws.step_record(11), pages_artifact=self.ws.artifact,
                   record_path=self.ws.root / "proofread.json", sources=self.ws.sources,
                   plan_path=self.ws.plan_path, fixes_path=self.ws.fixes_path,
                   assignments_path=resolve(self.ws.assignments_artifact),
                   llm=FakeProofreader(lambda page_id, body: edits.get(page_id, [])), **kwargs)

    def waiting_proposals(self) -> None:
        """A fix of clinics from step 9 (after a move), a refined section and a language edit,
        all on «משפט על תורים», all proposed."""
        self.ws.move(MOVE)
        step_9_moves(self.ws, {"clinics": [edit_fix(TOR, SHORTER)]})
        payload = read_fixes(self.ws.fixes_path)
        ask = {"at": "2026-01-01T00:00:00Z", "model": "fake"}
        record_side(payload, "clinics", REFINE, ask,
                    [{"section": 2, "heading": "תורים", "kind": "refine", "why": "shorter",
                      "edits": [{"old": TOR, "new": SHORTER}], "joins": [], "points": [],
                      "left_out": [], "warnings": []}])
        record_side(payload, "clinics", LANGUAGE, ask,
                    [{"old": "משפט על תורים", "new": "משפט על התורים", "kind": "grammar",
                      "why": "reads better", "warning": None, "sentences": []}])
        write_fixes(self.ws.fixes_path, payload)

    def set_page(self, page_id: str, **fields: Any) -> None:
        """Store ``fields`` of the page (its body, points, left-out list) in the edited copy, as
        a hand edit of the file would."""
        payload = read_json_file(resolve(self.ws.artifact))
        payload["pages"][page_id].update(fields)
        write_json_file(payload, self.ws.artifact.edited)

    def files_now(self) -> dict[str, bytes | None]:
        paths = (self.ws.artifact.original, self.ws.artifact.edited, self.ws.fixes_path)
        return {path.name: path.read_bytes() if path.is_file() else None for path in paths}


class EditorSetup(Owner):
    """The Outline, the Proofreading and the Editor tools of one server over the workspace (the
    Editor and the Proofreading tool read the Outline's snapshot); ``runner``: the server's
    jobs, to say a step runs; ``graph``, ``bus`` and ``specs``: what a practice server over the
    same workspace is built from."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        ws = self.ws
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
        self.graph = graph
        self.bus: EventBus = new_bus()
        self.runner = JobRunner(StepRegistry((), graph), self.bus, cwd=root, data_dir=root,
                                settings=JOB_SETTINGS)
        self.specs = (outline.spec,
                      ProofreadingTool(outline.store_handle, outline.mover,
                                       reviews=root / "proofread_reviews.json").spec,
                      EditorTool(outline.store_handle, outline.mover).spec)
        self.client = TestClient(build_app(root, specs=self.specs, graph=graph, bus=self.bus,
                                           jobs=self.runner), base_url=BASE_URL)

    def get(self, path: str, status: int = 200, tool: str = "editor", **params: Any) -> Any:
        response = self.client.get(f"/api/{tool}{path}", params=params)
        assert response.status_code == status, response.text
        return response.json()

    def post(self, path: str, body: dict[str, Any], status: int = 200,
             tool: str = "editor") -> Any:
        response = self.client.post(f"/api/{tool}{path}", json=body)
        assert response.status_code == status, response.text
        return response.json()
