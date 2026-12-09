"""Paragraph moves between written pages (``step_8_write_pages.section_move`` with a
``Paragraph``, stored and undone by ``section_store``) on synthetic pages: the same move, store
and undo as a section's, with a heading the request carries."""

from __future__ import annotations

from pathlib import Path

import pytest

from step_8_write_pages.paragraphs import Paragraph, own_blocks
from step_8_write_pages.section_move import MoveRefused, MoveRequest
from step_8_write_pages.sections import Place, SectionError, UnitRef, find_unit
from step_8_write_pages.writer import current_text
from tests.pages_fixtures import IDS
from tests.section_fixtures import SectionWorkspace, body_of
from utils.json_io import read_json_file

PRICES = "מחירים"
# The owner's copy of costs gives «מחירים» four blocks: a sentence, a list's lead, the list
# (citing claim 9, a main claim of costs) and a last sentence.
OLD = f"משפט על מחירים.[^{IDS[5]}] הזכרה של סוכנות.[^{IDS[4]}]\n"
NEW = OLD + f"\nהמחיר כולל:\n\n- פריט אחד.[^{IDS[9]}]\n- פריט שני.\n\nסוף המחירים.\n"
RUN = f"המחיר כולל:\n\n- פריט אחד.[^{IDS[9]}]\n- פריט שני."


@pytest.fixture()
def ws(tmp_path: Path) -> SectionWorkspace:
    ws = SectionWorkspace(tmp_path)
    ws.edit_page("costs", OLD, NEW)
    return ws


def _blocks(ws: SectionWorkspace, page_id: str = "costs", heading: str = PRICES) -> list[str]:
    body = current_text(ws.pages(edited=ws.artifact.edited.is_file())["pages"][page_id])["body"]
    return [block.id for block in own_blocks(body, find_unit(body, UnitRef(heading)))]


def _request(blocks: list[str], heading: str = "מה כלול במחיר", target: str = "clinics",
             place: Place | None = Place("last"), source: str = "costs",
             unit: str = PRICES) -> MoveRequest:
    return MoveRequest(source, UnitRef(unit), target, place, Paragraph(tuple(blocks), heading))


def test_a_run_with_a_list_moves_under_its_new_heading(ws: SectionWorkspace) -> None:
    blocks = _blocks(ws)
    plan = ws.mover().plan(_request(blocks[1:3]))
    assert plan.unit == f"## מה כלול במחיר\n\n{RUN}\n"
    assert plan.claims == [IDS[9]] and [p["claims"] for p in plan.points] == [[IDS[9]]]
    source, target = plan.pages["costs"], plan.pages["clinics"]
    assert source.after == (f"פתיח על עלויות.[^{IDS[1]}]\n\n## מחירים\n\n{OLD}\nסוף המחירים.\n\n"
                            "## תשלומים\n\nמשפט על תשלומים.\n")
    assert target.after == body_of("clinics") + "\n" + plan.unit
    # the mark of claim 9 elsewhere on costs goes, every word stays
    assert [(s.before, s.after, s.unreferenced) for s in plan.sentences] == [
        (f"משפט על תשלומים.[^{IDS[9]}]", "משפט על תשלומים.", True)]
    assert plan.new_problems == {}
    assert plan.summary()["request"]["paragraph"] == {"blocks": tuple(blocks[1:3]),
                                                     "heading": "מה כלול במחיר"}


def test_a_paragraph_becomes_a_sub_section_at_a_sub_section_place(ws: SectionWorkspace) -> None:
    blocks = _blocks(ws)
    ws.move(_request(blocks[1:3], place=Place("start_of", "בדיקות")))
    body = ws.pages()["pages"]["clinics"]["body_md"]
    assert f"## בדיקות\n\nמשפט על בדיקות.[^{IDS[6]}]\n\n### מה כלול במחיר\n\n{RUN}\n\n## תורים" in body
    ws.assert_current_for_step_8()
    assert IDS[9] not in ws.step_7_asks()


def test_a_stored_paragraph_move_is_undone_byte_for_byte(ws: SectionWorkspace) -> None:
    before, blocks = ws.files(log=False), _blocks(ws)[1:3]
    stored = ws.move(_request(blocks))
    records = ws.effective_assignments()["assignments"]
    assert records[IDS[9]]["pages"] == ["clinics"] and records[IDS[9]]["manual"]
    for edited in (False, True):
        assert "המחיר כולל:" not in ws.pages(edited=edited)["pages"]["costs"]["body_md"]
        assert "## מה כלול במחיר" in ws.pages(edited=edited)["pages"]["clinics"]["body_md"]
    state = ws.pages()["metadata"]["pages"]["clinics"]
    assert state["report"]["section_move"]["paragraph"]["heading"] == "מה כלול במחיר"
    entry = read_json_file(ws.moves_path)["moves"][0]
    assert entry["request"]["paragraph"]["blocks"] == blocks and entry["claims"] == [IDS[9]]
    ws.assert_current_for_step_8()
    ws.store().undo(stored["id"])
    assert ws.files(log=False) == before
    ws.assert_kept_by_step_8()


def test_the_log_says_what_moved(ws: SectionWorkspace, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("INFO"):
        ws.move(_request(_blocks(ws)[3:]))
    assert "a paragraph of 1 block(s) of «מחירים» as «מה כלול במחיר» from costs to clinics" in caplog.text


def test_a_paragraph_changed_since_it_was_named_is_not_moved(ws: SectionWorkspace) -> None:
    move = _request(_blocks(ws)[1:3])
    digest = ws.mover().plan(move).digest
    ws.edit_page("costs", "- פריט שני.", "- פריט שני, מתוקן.")
    before = ws.files()
    with pytest.raises(MoveRefused, match="does not hold that paragraph as it reads now"):
        ws.store().store(move, digest)
    assert ws.files() == before


def test_the_previewed_heading_is_the_stored_one(ws: SectionWorkspace) -> None:
    blocks = _blocks(ws)[1:3]
    digest = ws.mover().plan(_request(blocks)).digest
    assert ws.mover().plan(_request(blocks, heading=" מה כלול במחיר ")).digest == digest
    with pytest.raises(MoveRefused, match="preview again"):
        ws.store().store(_request(blocks, heading="כותרת אחרת"), digest)


def test_paragraph_moves_that_cannot_be_made_are_refused(ws: SectionWorkspace) -> None:
    mover = ws.mover()
    with pytest.raises(MoveRefused, match="already has a section «בדיקות»"):
        mover.plan(_request(_blocks(ws)[1:2], heading="בדיקות"))
    # a ### of the same name under another ## is another section
    assert mover.plan(_request(_blocks(ws)[1:2], heading="בדיקות", place=Place("end_of", "תורים")))
    with pytest.raises(MoveRefused, match="move the whole section instead"):
        mover.plan(_request(_blocks(ws, heading="תשלומים"), unit="תשלומים"))
    with pytest.raises(MoveRefused, match="not next to each other"):
        mover.plan(_request([_blocks(ws)[1], _blocks(ws)[3]]))
    with pytest.raises(MoveRefused, match="does not hold"):
        mover.plan(_request(_blocks(ws)[1:2], unit="תשלומים"))
    with pytest.raises(SectionError, match="a #"):
        _request(_blocks(ws)[1:2], heading="### כותרת")
