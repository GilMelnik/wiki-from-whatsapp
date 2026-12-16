"""The Proofreading tab's "Changed by the last update": the pages step 11 asked in the last
update and the language edits of those asks (proposed and decided), from step 11's record
(``page_engine.runs.ask_record``). Synthetic pages; the update of the made-up chat until
``CHAT_UNTIL``; no model."""

from __future__ import annotations

from pathlib import Path

from tests.test_outline_update_filter import updated
from tests.test_proofreading_tool import Setup as ProofreadingSetup


def test_the_proofreading_list_marks_the_pages_and_edits_of_the_last_update(
        tmp_path: Path) -> None:
    setup = ProofreadingSetup(tmp_path)  # step 11 proposed edits for clinics and hospital
    updated(tmp_path)
    listing = setup.get("/edits")
    assert {page["page_id"]: (page["update"], page["update_count"]) for page in listing["pages"]
            } == {"clinics": (["asked"], 3), "hospital": (["asked"], 1)}
    assert listing["updated"] == 4
    page = setup.get("/edits/page", page_id="hospital")
    assert [edit["update"] for edit in page["fixes"]] == [["new"]]
    updated(tmp_path, "2027-02-28", "20270301-1000")
    assert setup.get("/edits")["updated"] == 0
