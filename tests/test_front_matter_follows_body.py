"""A page's ``summary`` and ``entities`` follow its own stored text, whoever writes the pages
(task 128): after step 11's language edits were accepted on two pages (only in the edited
copy), every other writer of the pages keeps those two pages as they are, and each page's two
keys, in both files, are those made from that file's own body. Synthetic pages only
(``tests.editor_support``)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from page_engine.model.checks import strip_definitions
from page_engine.model.front_matter import lead_summary, page_entities
from page_engine.runs.fix_store import FixStore
from page_engine.runs.language_store import LANGUAGE_EDITS
from page_engine.runs.refine_store import REFINED_SECTIONS
from tests.editor_support import TOR, Owner
from tests.fixes_support import MOVE, step_9_moves
from tests.pages_fixtures import IDS, FakeWriter
from tests.section_fixtures import answer
from tests.test_language_decisions import edit
from tests.test_names_in_text import rename_entity
from utils.json_io import write_json_file

# agencies' lead (its summary) and a sentence of hospital that comes to name the entity of
# hospital's claims 3 and 7 (renamed: a language edit never adds a digit)
LEAD, NEW_LEAD = "פתיח על סוכנויות", "פתיחה קצרה על סוכנויות"
NAME = "Clinica Sol"
BIRTH, NAMED = "משפט על לידה", f"משפט על לידה אצל {NAME}"
OTHERS = ("agencies", "hospital")
NEW_TOR = f"משפט חדש על התורים בעיר.[^{IDS[10]}]"
REPOSITORY = {"base": "1" * 40, "commit": "2" * 40}


class Proofread(Owner):
    """The Editor's workspace where step 11's language edits were accepted on ``OTHERS``:
    agencies' lead (its summary changes) and a sentence of hospital that names ``NAME`` (its
    entities change), stored in the edited copy only; ``moved``: the section move ``MOVE``
    (costs to clinics) is made before, so step 9 has pages to ask about it."""

    def __init__(self, root: Path, moved: bool = False) -> None:
        super().__init__(root)
        rename_entity(self.ws, "e0003", NAME)
        self.ws.run(llm=FakeWriter(respond=answer),
                    update_llm=FakeWriter("fake-update", respond=answer))  # the pages catch up
        if moved:
            self.ws.move(MOVE)
        self.step_11(edits={"agencies": [edit(LEAD, NEW_LEAD)], "hospital": [edit(BIRTH, NAMED)]})
        language = FixStore(self.files, LANGUAGE_EDITS)
        for page_id in OTHERS:
            assert language.accept(page_id)["accepted"]
        edited, original = self.pages(edited=True), self.pages()
        assert edited["agencies"]["front_matter"]["summary"].startswith(NEW_LEAD)
        assert original["agencies"]["front_matter"]["summary"].startswith(LEAD)
        assert edited["hospital"]["front_matter"]["entities"] == [NAME]
        assert original["hospital"]["front_matter"]["entities"] == []
        self.before = {"edited": edited, "original": original}

    def pages(self, edited: bool = False) -> dict[str, Any]:
        return self.ws.pages(edited=edited)["pages"]

    def made(self, page_id: str, page: dict[str, Any]) -> tuple[str | None, list[str]]:
        """The summary (``None``: left out) and entities made from the page's own body."""
        corpus = self.files.load().corpus
        body = strip_definitions(page["body_md"])
        context = corpus.context(page_id, corpus.catalogue())
        return lead_summary(body, corpus.plan) or None, page_entities(context, corpus, body)

    def assert_follow(self) -> None:
        """Every page's summary and entities, in both files, are those of its own body."""
        for edited in (False, True):
            for page_id, page in self.pages(edited).items():
                found = (page["front_matter"].get("summary"), page["front_matter"]["entities"])
                assert found == self.made(page_id, page), (edited, page_id)

    def assert_others_kept(self) -> None:
        """The pages the write did not touch are in both files as they were."""
        for name, edited in (("edited", True), ("original", False)):
            pages = self.pages(edited)
            assert {page_id: pages[page_id] for page_id in OTHERS} == {
                page_id: self.before[name][page_id] for page_id in OTHERS}, name

    def pages_files(self) -> dict[str, bytes | None]:
        return {name: data for name, data in self.files_now().items()
                if name != self.ws.fixes_path.name}


@pytest.fixture()
def ws(tmp_path: Path) -> Proofread:
    return Proofread(tmp_path)


@pytest.mark.parametrize(("kind", "proposal"), [(None, "clinics:1.1"),
                                                (REFINED_SECTIONS, "clinics:R1.1")])
def test_an_accepted_fix_or_refined_section_keeps_the_other_pages(
        ws: Proofread, kind: Any, proposal: str) -> None:
    ws.waiting_proposals()  # a section move, step 9's run and the proposals on clinics
    ws.assert_others_kept()
    ws.assert_follow()
    files = ws.pages_files()
    store = FixStore(ws.files) if kind is None else FixStore(ws.files, kind)
    answer = store.accept("clinics", [proposal])
    assert answer["accepted"] == [proposal]
    ws.assert_others_kept()
    ws.assert_follow()
    store.undo(answer["accept"])
    assert ws.pages_files() == files


def test_an_editor_save_its_restore_and_their_undo_keep_the_other_pages(ws: Proofread) -> None:
    files = ws.pages_files()
    first = ws.save("clinics", ws.replaced("clinics", TOR, NEW_TOR))
    ws.assert_others_kept()
    ws.assert_follow()
    saved = ws.pages_files()
    restore = ws.save("clinics", restores=first["save"])
    assert TOR in ws.body("clinics")
    ws.assert_others_kept()
    ws.assert_follow()
    ws.store.undo(restore["accept"])
    assert ws.pages_files() == saved
    ws.store.undo(first["accept"])
    assert ws.pages_files() == files
    # the language accept made before them can still be undone
    entry = FixStore(ws.files, LANGUAGE_EDITS).undo(first["accept"] - 1)
    assert entry["page_id"] == "hospital"
    assert ws.page("hospital")["front_matter"]["entities"] == []


def test_a_save_taken_in_from_the_repository_keeps_the_other_pages(ws: Proofread) -> None:
    files = ws.pages_files()
    answer = ws.save("clinics", ws.replaced("clinics", TOR, NEW_TOR), repository=REPOSITORY)
    assert ws.saves("clinics")[-1]["repository"] == REPOSITORY
    ws.assert_others_kept()
    ws.assert_follow()
    ws.store.undo(answer["accept"])
    assert ws.pages_files() == files


def test_a_section_move_keeps_the_other_pages(ws: Proofread) -> None:
    files = ws.files_now()
    moved = ws.ws.move(MOVE)
    ws.assert_others_kept()
    ws.assert_follow()
    ws.ws.store().undo(moved["id"])
    assert ws.files_now() == files


def test_a_run_that_keeps_the_pages_keeps_their_summary_and_entities(tmp_path: Path) -> None:
    ws = Proofread(tmp_path, moved=True)
    result, _ = step_9_moves(ws.ws)  # stored through run_guard.store_run; agencies and
    assert result["moves"]["written"] is True  # hospital kept as step 8's file holds them
    ws.assert_others_kept()
    ws.assert_follow()


def test_the_other_keys_of_a_kept_page_still_come_from_the_steps_item(ws: Proofread) -> None:
    stored = ws.ws.pages()
    related = [{"slug": "clinics", "relation": "see_also"}]
    stored["pages"]["agencies"]["front_matter"]["related"] = related
    stored["pages"]["agencies"]["front_matter"]["claims"]["total"] += 1
    write_json_file(stored, ws.ws.artifact.original)
    ws.save("clinics", ws.replaced("clinics", TOR, NEW_TOR))
    agencies = ws.page("agencies")
    assert agencies["front_matter"]["related"] == related
    assert agencies["front_matter"]["claims"] == stored["pages"]["agencies"]["front_matter"]["claims"]
    assert agencies["body_md"] == ws.before["edited"]["agencies"]["body_md"]
    ws.assert_follow()


def _save(ws: Proofread) -> None:
    ws.save("clinics", ws.replaced("clinics", TOR, NEW_TOR))


def _move(ws: Proofread) -> None:
    ws.ws.move(MOVE)


def _run(ws: Proofread) -> None:
    ws.ws.move(MOVE)
    assert step_9_moves(ws.ws)[0]["moves"]["written"] is True


@pytest.mark.parametrize("write", [_save, _move, _run])
def test_an_edited_copy_already_stale_comes_out_right(ws: Proofread,
                                                       write: Callable[[Proofread], None]) -> None:
    """A kept page whose summary or entities were not its body's before the write."""
    stale = ws.ws.pages(edited=True)
    stale["pages"]["agencies"]["front_matter"]["summary"] = "סיכום ישן שאינו הפתיח."
    stale["pages"]["hospital"]["front_matter"]["entities"] = []
    write_json_file(stale, ws.ws.artifact.edited)
    write(ws)
    ws.assert_follow()
    edited = ws.pages(edited=True)
    assert {page_id: edited[page_id] for page_id in OTHERS} == {
        page_id: ws.before["edited"][page_id] for page_id in OTHERS}
