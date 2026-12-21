"""Helpers of the refining tests (tasks 120 and 125): step 8's synthetic wiki written in two
``##`` sections per page, a fake ``refine`` stage that answers the tightening edits a test gives
per page, refined sections stored in the older form (one whole-section edit each, as the rewrite
form of step 10 stored them before task 125), and the page files the step and the store work
on. Nothing here comes from real data.

A page (``two_sections``): the opening cites the page's first claim; section 1 tells the first
two claims and repeats the third (when there is one); section 2 tells the others and holds a
sentence with links. On ``agencies`` (claims 0, 4 and 8, all main, none disputed) claim 4 stands
in section 1 only and claim 8 in sections 1 and 2.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from page_engine.fixes.fix import base_page
from page_engine.fixes.fixes_file import (
    REFINE,
    read_fixes,
    record_side,
    side_proposals,
    write_fixes,
)
from page_engine.fixes.refine import refine_checked, units
from page_engine.model.checks import cited_ids, prose_words
from page_engine.model.inputs import Corpus
from page_engine.model.text import current_text
from page_engine.runs.fix_store import FixStore
from page_engine.runs.refine_store import REFINED_SECTIONS
from review_tool.artifacts import ArtifactGraph, ArtifactNode
from review_tool.tools.outline.tool import OutlineTool
from step_10_refine.run import run
from step_9_review.section_move import SectionMover
from tests.pages_fixtures import (
    FakeWriter,
    PagesWorkspace,
    article_body,
    claim_ids_in,
    main_ids_in,
    page_id_in,
    points_of,
)
from tests.review_tool_support import BASE_URL, build_app
from utils.json_io import read_json_if_present
from utils.llm_client import BatchRequest
from utils.paths import Artifact

MODEL = "claude-opus-5-5"
OLDER_MODEL = "claude-fable-5-2"  # the model of the rewrite form
OLDER_TARGET = 50  # the words the rewrite form aimed at on a synthetic page


def told(sid: str) -> str:
    return f"הטענה {sid} מספרת על הניסיון הראשון.[^{sid}] עוד פרט על {sid} מאותה שיחה.[^{sid}]"


def repeated(sid: str) -> str:
    return f"גם כאן חוזרים על {sid}.[^{sid}]"


def two_sections(system: Any, user: Any, task: str) -> dict[str, Any]:
    """A write answer: the opening, then two ``##`` sections (see the module docstring)."""
    page_id = page_id_in(user)
    ids = claim_ids_in(user)
    other = "costs" if page_id != "costs" else "agencies"
    first, second = ids[:2], ids[2:]
    lines = [f"פתיח קצר על הדף {page_id}.[^{ids[0]}]", "", "## חלק ראשון", ""]
    lines += [told(sid) for sid in first] + ([repeated(second[0])] if second else [])
    lines += ["", "## חלק שני", ""] + [told(sid) for sid in second]
    lines.append(f"ראו גם [[{other}|דף אחר]] ו[[label:usa|ארה\"ב]].[^{ids[0]}]")
    return {**points_of(main_ids_in(user)), "body": "\n".join(lines),
            "questions": ["שאלה?"], "related": [{"page_id": other, "relation": "see_also"}]}


def edit(old: str, new: str, kind: str = "shorter", why: str = "shorter") -> dict[str, str]:
    """A tightening edit of an answer."""
    return {"old": old, "new": new, "kind": kind, "why": why}


Answer = Callable[[str, str], dict[str, Any] | None]


def edits_on(page_id: str, *edits: dict[str, str]) -> Answer:
    """An answer of ``edits`` for ``page_id``, and no edit for the other pages."""
    return lambda asked, body: {"edits": list(edits) if asked == page_id else []}


class FakeRefiner:
    """A fake ``LLMClient`` of the refine stage: ``answer(page_id, body)`` is a page's answer
    (``None``: no usable answer; default: no edit); records the batches, the sync calls and
    every request, and reports a usage row per answer."""

    def __init__(self, answer: Answer | None = None, *, batch: bool = True) -> None:
        self.model = MODEL
        self.answer = answer or (lambda page_id, body: {"edits": []})
        self.batch = batch
        self.batches: list[list[str]] = []
        self.calls: list[str] = []
        self.requests: list[BatchRequest] = []
        self.usage: list[dict[str, Any]] = []

    def supports_batch(self) -> bool:
        return self.batch

    def _answer(self, request: BatchRequest, batch: bool) -> dict[str, Any] | None:
        self.requests.append(request)
        self.usage.append({"request_id": request.request_id if batch else None,
                           "input_tokens": 1000, "output_tokens": 500,
                           "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0})
        return copy.deepcopy(self.answer(request.request_id, article_body(request.user)))

    def complete_batch_json(self, requests: Sequence[BatchRequest], *,
                            resumable: bool = False) -> dict[str, Any]:
        assert resumable, "the refining batch is resumable"
        self.batches.append([request.request_id for request in requests])
        answers = {request.request_id: self._answer(request, True) for request in requests}
        return {key: value for key, value in answers.items() if value is not None}

    def complete_json(self, system: Any, user: Any, task: str = "",
                      response_schema: dict | None = None) -> dict[str, Any]:
        page_id = task.removeprefix("refine:")
        self.calls.append(page_id)
        answer = self._answer(BatchRequest(page_id, system, user, task=task), False)
        if answer is None:
            raise RuntimeError("fake refusal")
        return answer

    def pages(self) -> list[str]:
        return [page_id for batch in self.batches for page_id in batch] + self.calls


def left(claim: str, reason: str = "trivial", why: str = "adds nothing") -> dict[str, str]:
    return {"claim": claim, "reason": reason, "why": why}


class RefineWorkspace(PagesWorkspace):
    """The step-8 workspace with its pages written in two sections (``two_sections``)."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.run(llm=FakeWriter(respond=two_sections))
        self.record_path = root / "refine.json"

    def files(self) -> SectionMover:
        """The workspace's page files (the section mover is one, as the Outline tool uses)."""
        return SectionMover(pages=self.artifact, sources=self.sources, plan_path=self.plan_path,
                         assignments=Artifact(self.assignments_path,
                                              self.root / "assignments_edited.json"),
                         model=FakeWriter().model, moves=self.moves_path,
                         fixes=self.fixes_path)

    def refine(self, answer: Answer | None = None, **kwargs: Any
               ) -> tuple[dict[str, Any], FakeRefiner]:
        """Step 10 on the workspace with a fake refiner that answers ``answer``."""
        llm = kwargs.pop("llm", None) or FakeRefiner(answer)
        return run(files=self.files(), record_path=self.record_path, llm=llm, **kwargs), llm

    def estimate(self, **kwargs: Any) -> dict[str, Any]:
        return run(files=self.files(), record_path=self.record_path, estimate=True, **kwargs)

    def record(self) -> dict[str, Any]:
        """Step 10's record."""
        return read_json_if_present(self.record_path) or {}

    def store(self) -> FixStore:
        return self.fix_store(REFINED_SECTIONS)

    def proposals(self, page_id: str = "agencies") -> list[dict[str, Any]]:
        return side_proposals(read_fixes(self.fixes_path), page_id, REFINE)

    def page(self, page_id: str = "agencies") -> dict[str, Any]:
        """The effective page."""
        edited = self.artifact.edited.is_file()
        return self.pages(edited=edited)["pages"][page_id]

    def outline_client(self, reviews: Path) -> TestClient:
        """A client of the review site with the Outline tool over the workspace (``reviews``:
        its file of reviews of refined sections)."""
        root = self.root
        graph = ArtifactGraph((
            ArtifactNode("claims", "Claims", self.sources.claims),
            ArtifactNode("entities", "Entities", self.sources.entities, upstream=("claims",)),
            ArtifactNode("plan", "Plan", self.plan_path, upstream=("claims",)),
            ArtifactNode("assignments", "Assignments", self.assignments_path,
                         root / "assignments_edited.json", upstream=("plan",)),
            ArtifactNode("pages", "Pages", self.artifact.original, self.artifact.edited,
                         upstream=("assignments",)),
        ))
        tool = OutlineTool(graph.files(*OutlineTool.READS), root / "section_suggestions.json",
                           self.moves_path, mover=self.files, reviews=root / "fix_reviews.json",
                           refine_reviews=reviews, **self.update_paths())
        return TestClient(build_app(root, specs=(tool.spec,), graph=graph), base_url=BASE_URL)

    def store_older(self, sections: Mapping[int, str], left_out: Sequence[Mapping[str, str]] = (),
                    page_id: str = "agencies", warnings: Sequence[str] = ()) -> None:
        """Refined sections of ``page_id`` stored in the OLDER form, as the rewrite form of step
        10 stored them: one proposal per section of ``sections`` (``{number: new text}``), its
        one edit the whole section as it stands → the new text, its ``left_out`` the entries of
        the page-wide ``left_out`` whose claim's mark stands in the section, its ``problem`` the
        check of an accept (the page's other sections not applied) and the ``warnings`` given;
        with an ask of that form."""
        corpus = Corpus.load(self.sources, self.plan_path, self.assignments_path)
        context = corpus.context(page_id, corpus.catalogue())
        base = base_page(current_text(self.page(page_id)), context).page
        parts = units(base.body)
        proposals = [{
            "section": number, "heading": parts[number].heading, "kind": REFINE,
            "why": "shorter", "edits": [{"old": parts[number].text, "new": new}], "joins": [],
            "points": [], "left_out": [dict(entry) for entry in left_out
                                       if entry["claim"] in cited_ids(parts[number].text)],
            "warnings": list(warnings)} for number, new in sections.items()]
        for proposal in proposals:
            others = [other for other in proposals if other is not proposal]
            proposal["problem"] = refine_checked(base, proposal, others, context,
                                                 corpus.plan).problem
        fixes = read_fixes(self.fixes_path)
        record_side(fixes, page_id, REFINE, {
            "at": "2026-12-16T00:00:00Z", "model": OLDER_MODEL, "sections": len(parts),
            "unchanged": len(parts) - len(proposals),
            "words": {"now": prose_words(base.body), "target": OLDER_TARGET},
            "dropped_language": 0, "odd": []}, proposals)
        write_fixes(self.fixes_path, fixes)
