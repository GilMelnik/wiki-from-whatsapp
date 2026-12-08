"""A move preview reuses the Outline's snapshot of the files while they stay as they are, and
loads again when one changed (``review_tool.tools.outline.tool``); the corpus works out its
pages' claims once (``step_8_write_pages.inputs.Corpus``). Synthetic pages; no model."""

from __future__ import annotations

import copy
from dataclasses import replace
from pathlib import Path

from review_tool.tools.outline.tool import MoveBody
from step_7_assign.rules import claims_on_page
from step_8_write_pages.section_move import moved_record
from tests.test_outline_tool import Setup, _move


def test_previews_reuse_the_snapshot_without_changing_it_and_match_a_fresh_plan(
        tmp_path: Path) -> None:
    setup = Setup(tmp_path)
    tool_view = setup.tool._get()
    kept = copy.deepcopy((tool_view.wiki.previous, tool_view.wiki.edited,
                          tool_view.wiki.assignments, tool_view.wiki.corpus.assignments))
    first = setup.post("/preview", _move())
    again = setup.post("/preview", _move(place={"at": "first"}))
    assert setup.tool._get() is tool_view  # nothing changed on disk: the same snapshot
    assert (tool_view.wiki.previous, tool_view.wiki.edited, tool_view.wiki.assignments,
            tool_view.wiki.corpus.assignments) == kept
    fresh = setup.ws.mover().plan(MoveBody(**_move()).request())
    assert first["digest"] == fresh.digest and again["digest"] != first["digest"]
    stored = setup.post("/move", _move(digest=first["digest"]))  # the store plans it again
    assert stored["id"] == 1


def test_a_file_changed_since_the_snapshot_is_read_again(tmp_path: Path) -> None:
    setup = Setup(tmp_path)
    old = setup.post("/preview", _move())
    setup.ws.edit_page("agencies", "סיכום של הבחירה", "סיכום חדש של הבחירה")
    new = setup.post("/preview", _move())
    assert "סיכום חדש" in new["pages"]["agencies"]["before"]
    assert new["digest"] != old["digest"]


def test_the_corpus_lists_each_pages_claims_as_the_assignments_do(tmp_path: Path) -> None:
    setup = Setup(tmp_path)
    corpus = setup.ws.mover().load().corpus
    pages = list(corpus.plan["pages"])
    for page_id in pages:
        assert corpus.page_claims(page_id) == claims_on_page(corpus.placed(), page_id)
    moved = next(iter(corpus.page_claims("agencies")))
    other = replace(corpus, assignments={
        **corpus.assignments, moved: moved_record(corpus.assignments[moved], "agencies", "clinics")})
    assert moved not in other.page_claims("agencies") and moved in other.page_claims("clinics")
    assert moved in corpus.page_claims("agencies")  # the first corpus keeps its own
    assert other.as_of == corpus.as_of
