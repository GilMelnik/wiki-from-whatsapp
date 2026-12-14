"""Synthetic written pages with sections, for the section moves (``step_9_review.
section_move``) and the Outline tool.

``SectionWorkspace`` is ``pages_fixtures.PagesWorkspace`` (claims, plan, assignments: claim
``i`` on page ``PAGE_IDS[i % 4]``, claim 4 also mentioned on ``costs``, claim 3 contradicts
claim 6, odd claims disputed) with the assignments as an artifact (original + edited) and
step 8 run once with ``SectionWriter``, which answers each page with the body of ``BODIES``
(``{n}`` is the short id of claim ``n``) and one point per main claim. Every page passes
step 8's checks. Nothing here comes from real data.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from page_engine.model.sections import Place, UnitRef
from page_engine.runs.page_files import PageFiles
from step_5_same_complaint.claim_records import load_claim_records
from step_7_assign.run import AssignmentRun
from step_8_write_pages.run import run
from step_9_review.section_move import MoveRequest, SectionMover
from step_9_review.section_store import SectionStore
from tests.pages_fixtures import IDS, FakeWriter, PagesWorkspace, main_ids_in, page_id_in, points_of
from tests.placement_support import place
from utils.json_io import read_json_file, write_json_file
from utils.paths import Artifact, resolve

BODIES = {
    "agencies": (
        "פתיח על סוכנויות.[^{0}] עוד על הבחירה.[^{4}]\n\n"
        "## בחירת סוכנות\n\n"
        "משפט על הבחירה.[^{4}] ראו גם [[clinics|מרפאות]] ו[[costs|עלויות]].\n\n"
        "### שאלות לסוכנות\n\n"
        "משפט על שאלות.[^{8}]\n\n"
        "## סיכום\n\n"
        "סיכום של הבחירה והפתיח.[^{4}][^{0}]\n"),
    "costs": (
        "פתיח על עלויות.[^{1}]\n\n"
        "## מחירים\n\n"
        "משפט על מחירים.[^{5}] הזכרה של סוכנות.[^{4}]\n\n"
        "## תשלומים\n\n"
        "משפט על תשלומים.[^{9}]\n"),
    "clinics": (
        "פתיח על מרפאות.[^{2}]\n\n"
        "## בדיקות\n\n"
        "משפט על בדיקות.[^{6}]\n\n"
        "## תורים\n\n"
        "משפט על תורים.[^{10}]\n"),
    "hospital": (
        "פתיח על בית חולים.[^{3}]\n\n"
        "## לידה\n\n"
        "משפט על לידה.[^{7}]\n"),
}


def body_of(page_id: str) -> str:
    """The body ``SectionWriter`` writes for ``page_id``."""
    return BODIES[page_id].format(*IDS)


def answer(system: Any, user: Any, task: str) -> dict[str, Any]:
    page_id = page_id_in(user)
    return {**points_of(main_ids_in(user)), "body": body_of(page_id), "questions": ["שאלה?"],
            "related": [{"page_id": "hospital" if page_id != "hospital" else "costs",
                         "relation": "see_also"}]}


class SectionWorkspace(PagesWorkspace):
    """The step-8 workspace with written, sectioned pages and an assignments artifact."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.assignments_artifact = Artifact(self.assignments_path,
                                             root / "assignments_edited.json")
        result = self.run(FakeWriter(respond=answer))
        assert result["write"] == 4
        for state in self.pages()["metadata"]["pages"].values():
            assert state["report"]["final_problems"] == []

    def mover(self) -> SectionMover:
        return SectionMover(**self._files())

    def page_files(self) -> PageFiles:
        """The workspace's files as step 9's embedding reads them (the fake writer's model)."""
        return PageFiles(**self._files())

    def _files(self) -> dict[str, Any]:
        return {"pages": self.artifact, "assignments": self.assignments_artifact,
                "sources": self.sources, "plan_path": self.plan_path,
                "model": FakeWriter().model, "moves": self.moves_path, "fixes": self.fixes_path}

    def store(self) -> SectionStore:
        return SectionStore(self.mover(), self.moves_path)

    def move(self, move: MoveRequest, *, accept_problems: bool = False) -> dict[str, Any]:
        """Preview ``move``, then store the previewed plan."""
        digest = self.mover().plan(move).digest
        return self.store().store(move, digest, accept_problems=accept_problems)

    def files(self, log: bool = True) -> dict[str, bytes | None]:
        """The bytes of every file a move writes (``None``: missing), by name; ``log``: with
        the moves' log."""
        paths = (self.artifact.original, self.artifact.edited, self.assignments_path,
                 self.assignments_artifact.edited, *((self.moves_path,) if log else ()))
        return {path.name: path.read_bytes() if path.is_file() else None for path in paths}

    def assert_current_for_step_8(self) -> None:
        """Step 8 writes no page in full and has no claim to ask any page about: a page a move
        touched is due only to be asked for fixes about the move, by step 9 (task 105)."""
        estimate = self.step_8(estimate=True)
        assert "write" not in estimate["modes"] and estimate["estimate"] == []
        moves = self.step_9(estimate=True)["moves"]["estimate"]
        assert moves and all(row["reasons"] == ["moves"] for row in moves)

    def assert_kept_by_step_8(self) -> None:
        """Step 8's estimate keeps every page, and its run makes no call and writes nothing (the
        moves log is not one of its inputs); step 9 has no page to ask about a move."""
        assert self.step_8(estimate=True)["modes"] == {"keep": 4}
        result = self.step_8()
        assert result["calls"] == [] and result["written"] is False
        assert self.step_9(estimate=True)["moves"]["estimate"] == []

    def effective_assignments(self) -> dict[str, Any]:
        return read_json_file(resolve(self.assignments_artifact))

    def step_8(self, **kwargs: Any) -> dict[str, Any]:
        """Step 8 on the effective assignments, with a writer that must not be called."""
        llm, update = FakeWriter(), FakeWriter("fake-update")
        result = run(**self.step_record(8), sources=self.sources, plan_path=self.plan_path,
                     assignments_path=resolve(self.assignments_artifact), artifact=self.artifact,
                     llm=llm, update_llm=update, count_tokens=lambda *args: 0,
                     moves_path=self.moves_path, fixes_path=self.fixes_path, **kwargs)
        return {**result, "calls": llm.tasks() + update.tasks()}

    def step_9(self, update: FakeWriter | None = None, **kwargs: Any) -> dict[str, Any]:
        """Step 9 on the workspace: the moves embedded with ``update`` (default: an update
        stage that proposes no fix; one sync call per page), then the placement check with a
        fake that finds nothing (its record and suggestions in the workspace's folder)."""
        update = update or FakeWriter("fake-update")
        result = place(self.root, self.artifact, self.plan_path,
                       assignments_path=resolve(self.assignments_artifact),
                       files=self.page_files(), update_llm=update,
                       count_update_tokens=lambda *args: 0, use_batch=False, **kwargs)
        return {**result, "update_calls": update.tasks()}

    def step_7_asks(self) -> set[str]:
        """The claims step 7 would ask the classifier about now (in full, the page again or
        labels only)."""
        work = AssignmentRun(load_claim_records(self.sources), self.plan(),
                             read_json_file(resolve(self.assignments_artifact)),
                             read_json_file(self.assignments_path), rebuild=False, only=None,
                             after_plan_change="unplaced",
                             logger=logging.getLogger(__name__)).questions()
        return set(work.full) | set(work.page_only) | set(work.labels)

    def edit_page(self, page_id: str, old: str, new: str) -> None:
        """The owner's edit of one page in the edited copy (created from step 8's file)."""
        payload = read_json_file(resolve(self.artifact))
        page = payload["pages"][page_id]
        assert old in page["body_md"]
        page["body_md"] = page["body_md"].replace(old, new, 1)
        write_json_file(payload, self.artifact.edited)


def request(source: str, heading: str, target: str, place: Place | None, parent: str | None = None
            ) -> MoveRequest:
    return MoveRequest(source, UnitRef(heading, parent), target, place)
