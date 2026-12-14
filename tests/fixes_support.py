"""Helpers of the page-fix tests (task 98): step 8 (pages whose claims changed) and step 9
(pages a move touched, task 105) on a ``section_fixtures.SectionWorkspace`` with a fake update
stage that answers the fixes a test gives per page, and a few fixes and moves of the synthetic
pages. Nothing here comes from real data."""

from __future__ import annotations

from typing import Any

from page_engine.model.sections import Place
from step_8_write_pages.run import run
from tests.pages_fixtures import IDS, FakeWriter, page_id_in
from tests.section_fixtures import SectionWorkspace, request
from utils.json_io import write_json_file
from utils.llm_client import _flatten
from utils.paths import resolve

TOR = f"משפט על תורים.[^{IDS[10]}]"
SHORTER = f"משפט קצר על תורים.[^{IDS[10]}]"
MOVE = request("costs", "תשלומים", "clinics", Place("last"))


def edit_fix(old: str, new: str, kind: str = "pointer", **accounting: Any) -> dict[str, Any]:
    return {"kind": kind, "why": "synthetic", "edits": [{"old": old, "new": new}],
            "joins": [], "points": [], "left_out": [], **accounting}


Answers = dict[str, list[dict[str, Any]]]


def fake_update(answers: Answers | None, asked: list[str] | None) -> FakeWriter:
    """An update stage that answers ``answers[page_id]`` (no fix for a page not named);
    ``asked`` gets each request's user text."""
    answers = answers or {}

    def respond(system: Any, user: Any, task: str) -> dict[str, Any]:
        if asked is not None:
            asked.append(_flatten(user))
        return {"fixes": answers.get(page_id_in(user), [])}

    return FakeWriter("fake-update", respond=respond)


def step_8(ws: SectionWorkspace, answers: Answers | None = None, *,
           asked: list[str] | None = None, **kwargs: Any) -> tuple[dict[str, Any], FakeWriter]:
    """Step 8 on the workspace; the update stage answers ``answers[page_id]`` (no fix for a
    page not named); ``asked`` gets each update request's user text (also when the run
    raises)."""
    update = fake_update(answers, asked)
    write = FakeWriter()
    dated = {**ws.step_record(8), **{key: kwargs.pop(key) for key in ("threads_path", "asks_path")
                                     if key in kwargs}}
    result = run(**dated, sources=ws.sources, plan_path=ws.plan_path,
                 assignments_path=resolve(ws.assignments_artifact), artifact=ws.artifact,
                 llm=write, update_llm=update, moves_path=ws.moves_path,
                 fixes_path=ws.fixes_path, use_batch=False, count_tokens=lambda *a: 0, **kwargs)
    assert write.calls == []
    return result, update


def step_9_moves(ws: SectionWorkspace, answers: Answers | None = None, *,
                 asked: list[str] | None = None, **kwargs: Any
                 ) -> tuple[dict[str, Any], FakeWriter]:
    """Step 9 on the workspace (the moves embedded, then the placement check); the update
    stage answers as in ``step_8``."""
    update = fake_update(answers, asked)
    return ws.step_9(update, **kwargs), update


def claims_block(user: Any) -> str:
    text = _flatten(user)
    return text[text.rindex("<claims"):]


def place_claim(ws: SectionWorkspace, index: int, page_id: str) -> None:
    payload = ws.effective_assignments()
    payload["assignments"][IDS[index]]["pages"] = [page_id]
    write_json_file(payload, ws.assignments_artifact.edited)
