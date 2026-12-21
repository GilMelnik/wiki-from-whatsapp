"""Proofreading never makes a page due for step 10: a sentence an accepted language edit of
step 11 reworded keeps the state it had for step 10 (``step_10_refine.run.carried``), so it
counts as tightened exactly when the sentence it was made from did. Synthetic pages only
(``tests.editor_support``); no model."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from page_engine.runs.fix_store import FixStore
from page_engine.runs.language_store import LANGUAGE_EDITS
from step_10_refine.run import run as refine
from tests.editor_support import TOR, Owner
from tests.pages_fixtures import IDS
from tests.refine_support import FakeRefiner
from tests.test_language_decisions import edit

BIRTH, SHORT_BIRTH = "משפט על לידה", "משפט קצר על לידה"
LEAD, HAND_LEAD, PROOFREAD_LEAD = "פתיח על בית חולים.", "פתיח חדש על בית החולים.", "פתיח קצר על בית החולים."


class Tightened(Owner):
    """The Editor's workspace after step 10 read every page (nothing proposed)."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.record = self.ws.root / "refine.json"
        self.step_10()

    def step_10(self, **kwargs: Any) -> dict[str, Any]:
        return refine(files=self.files, record_path=self.record, llm=FakeRefiner(), **kwargs)

    def due(self) -> list[str]:
        """The pages step 10 would send now."""
        return [row["page"] for row in self.step_10(estimate=True)["estimate"]]

    def proofread(self, page_id: str, old: str, new: str) -> None:
        """Step 11 proposes ``old`` → ``new`` on the page and the owner accepts it."""
        self.step_11(edits={page_id: [edit(old, new)]})
        assert FixStore(self.files, LANGUAGE_EDITS).accept(page_id)["accepted"]
        assert new in self.body(page_id)


@pytest.fixture()
def owner(tmp_path: Path) -> Tightened:
    return Tightened(tmp_path)


def test_an_accepted_language_edit_does_not_make_the_page_due(owner: Tightened) -> None:
    assert owner.due() == []
    # one of hospital's three sentences is reworded: a third of the page, over the share
    owner.proofread("hospital", BIRTH, SHORT_BIRTH)
    assert owner.due() == []


def test_a_new_sentence_stays_new_after_its_language_edit(owner: Tightened) -> None:
    # typed into the pages file by hand, the sentence is new text: step 10 reads the page
    owner.ws.edit_page("hospital", LEAD, HAND_LEAD)
    assert owner.due() == ["hospital"]
    # proofreading that sentence does not make it tightened
    owner.proofread("hospital", HAND_LEAD.rstrip("."), PROOFREAD_LEAD.rstrip("."))
    assert owner.due() == ["hospital"]


def test_a_mark_taken_out_of_a_proofread_sentence_keeps_its_state(owner: Tightened) -> None:
    # the language edit first, then the owner's save that only takes the sentence's mark out:
    # the changes are followed in whatever order they were made
    owner.proofread("clinics", "משפט על תורים", "משפט על התורים")
    unmarked = TOR.replace("תורים", "התורים").replace(f"[^{IDS[10]}]", "")
    owner.save("clinics", owner.replaced("clinics", TOR.replace("תורים", "התורים"), unmarked))
    [save] = owner.saves("clinics")
    assert save["sentences"] == [] and len(save["marked"]) == 1
    assert owner.due() == []
