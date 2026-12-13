"""The Language list of the Outline page (task 106): the language edits step 10 proposed, by
page with their counts, each drawn in its paragraph alone by the code that draws a fix, checked
on the page as it stands; accept / reject / accept all / undo through thin routes that share
the Fixes routes' handlers. Synthetic pages (``tests.section_fixtures``); no model."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from page_engine.fixes.fixes_file import read_fixes
from review_tool.tools.outline.highlights import (
    ADDED,
    CHANGED,
    CLOSE,
    OPEN,
    REMOVED,
    fix_passages,
)
from step_10_proofread.run import run
from tests.pages_fixtures import IDS, FakeProofreader
from tests.test_outline_highlights import PAGE, SECTION
from tests.test_outline_tool import Setup
from utils.paths import resolve

THE_QUEUE = ("משפט על תורים", "משפט על התורים")
OPENING = ("פתיח על מרפאות", "פתיחה על מרפאות")
BIRTH = ("משפט על לידה", "משפט על הלידה")


def edit(old: str, new: str, kind: str = "grammar") -> dict[str, str]:
    return {"old": old, "new": new, "kind": kind, "why": "reads better"}


@pytest.fixture()
def setup(tmp_path: Path) -> Setup:
    """The Outline over the synthetic wiki after step 10 proposed two edits for clinics and
    one for hospital."""
    setup = Setup(tmp_path)
    ws = setup.ws
    proposals = {"clinics": [edit(*THE_QUEUE), edit(*OPENING, "calque")],
                 "hospital": [edit(*BIRTH)]}
    run(pages_artifact=ws.artifact, record_path=ws.root / "proofread.json", sources=ws.sources,
        plan_path=ws.plan_path, fixes_path=ws.fixes_path,
        assignments_path=resolve(ws.assignments_artifact),
        llm=FakeProofreader(lambda page_id, body: proposals.get(page_id, [])))
    return setup


def decide(setup: Setup, route: str, page: dict[str, Any], ids: list[str] | None = None,
           status: int = 200) -> Any:
    return setup.post(f"/language/{route}", {"page_id": page["page_id"], "fix_ids": ids,
                                             "digest": page["digest"]}, status)


def test_the_list_shows_the_pages_with_their_counts_and_the_fixes_list_none(setup: Setup) -> None:
    listing = setup.get("/language")
    assert listing["exists"] and listing["pages_waiting"] == 2 and listing["last_accept"] is None
    assert [(p["page_id"], p["proposed"], p["done"]) for p in listing["pages"]] == [
        ("clinics", 2, False), ("hospital", 1, False)]
    assert listing["counts"] == {"proposed": 3, "accepted": 0, "rejected": 0}
    assert setup.get("/fixes")["pages"] == []  # the Fixes list does not see them
    setup.get("/language/page", 404, page_id="costs")


def test_an_edit_is_drawn_in_its_paragraph_alone_with_its_kind_and_why(setup: Setup) -> None:
    page = setup.get("/language/page", page_id="clinics")
    queue, opening = page["fixes"]
    assert (queue["id"], queue["kind"], queue["why"]) == ("clinics:L1.1", "grammar", "reads better")
    assert queue["edits"] == [{"old": THE_QUEUE[0], "new": THE_QUEUE[1]}]
    assert queue["acceptable"] and queue["problem"] == "" and queue["warning"] is None
    assert queue["passages"] == [{"where": ["תורים"], "parts": [
        {"kind": CHANGED, "text": f"משפט על {OPEN}{ADDED}ה{CLOSE}תורים.[^{IDS[10]}]"}]}]
    assert opening["kind"] == "calque" and opening["passages"][0]["where"] == []


def test_an_edit_whose_text_changed_cannot_be_accepted_and_says_why(setup: Setup) -> None:
    setup.ws.edit_page("clinics", "משפט על תורים", "משפט ארוך על תורים")
    page = setup.get("/language/page", page_id="clinics")
    queue = page["fixes"][0]
    assert not queue["acceptable"] and "not on the page exactly once" in queue["problem"]
    answer = decide(setup, "accept", page, ["clinics:L1.1"])
    assert answer["result"]["accepted"] == [] and list(answer["result"]["refused"]) == [
        "clinics:L1.1"]


def test_accept_reject_and_undo_through_the_language_routes(setup: Setup) -> None:
    page = setup.get("/language/page", page_id="clinics")
    decide(setup, "accept", {**page, "digest": "old"}, ["clinics:L1.1"], status=409)
    answer = decide(setup, "accept", page, ["clinics:L1.1"])
    assert answer["result"]["accepted"] == ["clinics:L1.1"] and answer["result"]["left"] == []
    assert answer["list"]["last_accept"]["fixes"] == ["clinics:L1.1"]
    assert setup.get("/fixes")["last_accept"] is None  # an accept of the other kind
    assert [fix["status"] for fix in answer["page"]["fixes"]] == ["accepted", "proposed"]
    assert THE_QUEUE[1] in setup.ws.pages(edited=True)["pages"]["clinics"]["body_md"]
    undone = setup.post("/language/undo", {"id": answer["result"]["accept"]})
    assert undone["result"]["undone"] and undone["list"]["last_accept"] is None
    assert [fix["status"] for fix in undone["page"]["fixes"]] == ["proposed", "proposed"]
    page = undone["page"]
    rejected = decide(setup, "reject", page)
    assert rejected["result"] == {"rejected": ["clinics:L1.1", "clinics:L1.2"], "finished": True}
    assert rejected["list"]["pages_waiting"] == 1
    statuses = {e["status"] for e in read_fixes(setup.ws.fixes_path)["pages"]["clinics"][
        "language"]["edits"]}
    assert statuses == {"rejected"}


def test_accept_all_on_a_page(setup: Setup) -> None:
    page = setup.get("/language/page", page_id="clinics")
    answer = decide(setup, "accept", page)
    assert answer["result"]["accepted"] == ["clinics:L1.1", "clinics:L1.2"]
    assert answer["result"]["finished"] and answer["list"]["pages_waiting"] == 1


def test_a_language_edit_is_drawn_without_the_paragraphs_around_it() -> None:
    edits = [{"old": "כמה מילים", "new": "מעט מילים"}]
    compact = fix_passages(PAGE, edits, lambda link: link.text, context=False)
    assert compact == {"undrawn": [], "passages": [{"where": SECTION, "parts": [
        {"kind": CHANGED, "text": f"פסקה ראשונה בסעיף עם {OPEN}{REMOVED}כמה{CLOSE}"
                                  f"{OPEN}{ADDED}מעט{CLOSE} מילים.[^g-00000001]"}]}]}
    full = fix_passages(PAGE, edits, lambda link: link.text)
    assert len(full["passages"][0]["parts"]) == 3  # a fix keeps its context
