"""The fixes of steps 8 and 9 as a kind of proposal of ``proposal_readers``, before a round is
decided: the packets and the prompt, the check of an answer, a reader's suggestion as a version of
a fix, the orchestrator's files. Synthetic pages, fake readers; no model."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from page_engine.fixes.reviews_file import VERSIONS
from page_engine.fixes.update_prompt import UPDATE_SYSTEM
from proposal_readers.answers import checked
from proposal_readers.fix_versions import as_version, reason_code, suggestion_problem
from proposal_readers.kind import Packet
from proposal_readers.kinds import KINDS
from proposal_readers.panel import StageError
from proposal_readers.prepare import user_message
from step_11_proofread.proofreader import SYSTEM
from tests.fixes_support import SHORTER, TOR, edit_fix
from tests.pages_fixtures import IDS
from tests.readers_fixes_fixtures import (
    BIRTH,
    CHECKS,
    FLAGGED,
    INSURANCE,
    OPENING,
    POINT,
    QUEUE,
    SOUND,
    TOLD,
    FixesWorkspace,
    answer_of,
    by_reader,
    items_in,
    placed,
    suggestion,
)
from tests.readers_fixtures import ReadersWorkspace
from utils.config import PROJECT_ROOT
from utils.json_io import read_json_file, write_json_file

KIND = KINDS["fixes"]
ITEMS = ("p:1.1", "p:1.2")


@pytest.fixture()
def space(tmp_path: Path) -> FixesWorkspace:
    return FixesWorkspace(tmp_path)


# ------------------------------------------------------------------------------ prepare


def test_the_packet_of_a_page_has_the_article_the_fixes_and_the_fixes_for_a_machine(
        space: FixesWorkspace) -> None:
    stage = space.prepare()
    assert [(g["name"], g["pages"], g["items"]) for g in stage.groups] == [
        ("G01", ["clinics", "hospital"], 5)]
    assert list(stage.items) == [QUEUE, CHECKS, OPENING, INSURANCE, FLAGGED]
    folder = stage.packets / "G01"
    assert sorted(path.name for path in folder.iterdir()) == [
        f"{page}.{ending}" for page in ("clinics", "hospital")
        for ending in ("fixes.json", "fixes.md", "page.md")]
    article = (folder / "hospital.page.md").read_text(encoding="utf-8")
    assert article == space.body("hospital") and BIRTH in article
    text = (folder / "hospital.fixes.md").read_text(encoding="utf-8")
    assert items_in(text) == [INSURANCE, FLAGGED]
    for line in ("PAGE hospital: 2 proposed fixes; new claims of this update on the page: 1",
                 "WHY (the editor model's own words): synthetic", "--- edit 1 OLD:", BIRTH, TOLD,
                 f"NEW POINT (warning): {POINT} | claims ['{IDS[11]}']",
                 f"  {IDS[7]} [older; factual; backed by 2, disputed by 1; said 2023-08 to 2024-06]: "
                 "Synthetic claim number 7 about topic 3.",
                 f"  {IDS[11]} [NEW; factual; backed by 1, disputed by 1; said 2023-12 to 2024-06]: "
                 "Synthetic claim number 11 about topic 3."):
        assert line in text.split("\n"), line
    assert text.count("CODE FLAG") == 1
    assert text.index(FLAGGED) < text.index("CODE FLAG (the fix cannot be accepted as it is): It "
                                            "does not fit the page")
    told, flagged = json.loads((folder / "hospital.fixes.json").read_text(encoding="utf-8"))
    assert told == {"id": INSURANCE, "edits": [{"old": BIRTH, "new": TOLD}],
                    "accounts_for": [IDS[11]], "new_claims_marked": [IDS[11]], "code_flag": ""}
    assert flagged["id"] == FLAGGED and "not in the page" in flagged["code_flag"]


def test_joins_and_left_out_claims_are_shown_with_the_claims_they_name(tmp_path: Path) -> None:
    space = FixesWorkspace(tmp_path)
    fixes = read_json_file(space.ws.fixes_path)
    fixes["pages"]["hospital"]["fixes"][0].update(
        points=[], joins=[{"claim": IDS[11], "to": IDS[3]}],
        left_out=[{"claim": "g-00000000", "reason": "trivial"}])
    write_json_file(fixes, space.ws.fixes_path)
    text = space.prepare().items[INSURANCE]["text"]
    assert f"JOIN: {IDS[11]} joins the point of {IDS[3]}" in text
    assert "LEFT OUT: g-00000000 (trivial)" in text and f"  {IDS[3]} [older;" in text
    assert "  g-00000000: (not among the claims now)" in text


def test_the_prompt_holds_the_instructions_the_titles_and_each_page_s_three_parts(
        space: FixesWorkspace) -> None:
    stage = space.prepare()
    folder = stage.packets / "G01"
    titles = "\n".join(f"- `{page}` | כותרת {page} | תיאור {page}"
                       for page in ("agencies", "clinics", "costs", "hospital"))
    pages = "\n\n".join(
        f'<page id="{page}">\n'
        f"<article>\n{(folder / f'{page}.page.md').read_text(encoding='utf-8')}\n</article>\n"
        f"<fixes>\n{(folder / f'{page}.fixes.md').read_text(encoding='utf-8')}\n</fixes>\n"
        f"<fixes_json>\n{(folder / f'{page}.fixes.json').read_text(encoding='utf-8')}\n"
        "</fixes_json>\n</page>" for page in ("clinics", "hospital"))
    assert stage.prompt_path("G01").read_text(encoding="utf-8") == (
        f"<editor_instructions>\n{UPDATE_SYSTEM}\n</editor_instructions>\n\n"
        "<page_titles>\n# The wiki's pages: id | title | what it holds\n\n"
        f"{titles}\n</page_titles>\n\n{pages}\n")
    brief = PROJECT_ROOT / "proposal_readers" / "briefs" / "fixes.md"
    assert stage.system_path.read_bytes() == brief.read_bytes()
    assert [(r.model, r.effort) for r in stage.panel] == [
        ("claude-opus-5-5", "high"), ("claude-opus-5-5", "high"), ("claude-sonnet-5-5", "high")]


def test_the_language_kind_s_prompt_is_as_it_was(tmp_path: Path) -> None:
    packets = [Packet("a", "ONE.\n", "FIRST", {}, 1), Packet("b", "TWO.\n", "SECOND", {}, 1)]
    assert user_message("RULES", packets) == (
        "<editor_instructions>\nRULES\n</editor_instructions>\n\n"
        '<page id="a">\n<article>\nONE.\n\n</article>\n<edits>\nFIRST\n</edits>\n</page>\n\n'
        '<page id="b">\n<article>\nTWO.\n\n</article>\n<edits>\nSECOND\n</edits>\n</page>\n')
    stage = ReadersWorkspace(tmp_path).prepare()
    folder = stage.packets / "G01"
    assert sorted(path.name for path in folder.iterdir()) == [
        "clinics.edits.md", "clinics.page.md", "hospital.edits.md", "hospital.page.md"]
    pages = "\n\n".join(
        f'<page id="{page}">\n'
        f"<article>\n{(folder / f'{page}.page.md').read_text(encoding='utf-8')}\n</article>\n"
        f"<edits>\n{(folder / f'{page}.edits.md').read_text(encoding='utf-8')}\n</edits>\n"
        "</page>" for page in ("clinics", "hospital"))
    assert stage.prompt_path("G01").read_text(encoding="utf-8") == (
        f"<editor_instructions>\n{SYSTEM}\n</editor_instructions>\n\n{pages}\n")


def test_a_second_reading_of_fixes_is_refused(space: FixesWorkspace) -> None:
    space.prepare()
    with pytest.raises(StageError, match="fixes round cannot be a second reading"):
        space.prepare("again", refix_of="one")
    assert not space.round("again").folder.exists()


def test_a_page_without_text_or_claims_now_stops_prepare(space: FixesWorkspace) -> None:
    payload = space.ws.effective_assignments()
    for record in payload["assignments"].values():
        record["pages"] = [page for page in record["pages"] if page != "hospital"]
    write_json_file(payload, space.ws.assignments_artifact.edited)
    with pytest.raises(StageError, match="the page hospital has no text or no claims now"):
        space.prepare()


# --------------------------------------------------------------------------- the answer


def test_the_answer_is_checked_on_its_shape_only() -> None:
    anywhere = suggestion("not on the page", "", placed("g-0", "mark"))  # no `to`, no such text
    whole = answer_of({ITEMS[0]: SOUND, ITEMS[1]: ("repeat", "fault", "Said before.", anywhere)})
    found = checked(KIND, ITEMS, whole)
    assert found.problems == []
    assert found.reviews[ITEMS[1]] == {"new_information": "repeat", "verdict": "fault",
                                       "note": "Said before.", "suggestion": anywhere}

    def problem(**fields: Any) -> str:
        entry = {**whole["reviews"][1], **fields}
        [only] = checked(KIND, ITEMS, {**whole, "reviews": [whole["reviews"][0], entry]}).problems
        return only

    assert problem(new_information="old") == (
        "p:1.2: its new_information is not one of new, partly, repeat, mark")
    assert problem(verdict="good") == "p:1.2: its verdict is not one of sound, minor, fault"
    assert problem(note=" ") == "p:1.2: its note is empty"
    assert "exactly the fields" in problem(more=1)
    assert "a suggestion is {" in problem(suggestion="text")
    assert "an edit of a suggestion" in problem(suggestion={"edits": [{"old": "a"}], "claims": []})
    assert "a claim of a suggestion" in problem(suggestion=suggestion("a", "b", placed("g", "x")))
    assert checked(KIND, ITEMS, answer_of({ITEMS[0]: SOUND})).problems == ["p:1.2: no entry"]


def test_every_field_of_the_schema_is_required() -> None:
    entry = KIND.schema["properties"]["reviews"]["items"]
    version = entry["properties"]["suggestion"]["anyOf"][0]
    claim = version["properties"]["claims"]["items"]
    for shape, fields in ((entry, {"id", "new_information", "verdict", "note", "suggestion"}),
                          (version, {"edits", "claims"}),
                          (claim, {"claim", "as", "statement", "to", "reason"})):
        assert set(shape["required"]) == set(shape["properties"]) == fields
        assert shape["additionalProperties"] is False


# ----------------------------------------------------------------- a suggestion as a version


def test_a_suggestion_becomes_a_version_of_the_fix() -> None:
    fix = edit_fix("a", "b", points=[{"kind": "warning", "statement": "Of the model.",
                                      "claims": ["g-1", "g-2"]}])
    given = suggestion(
        "a", "c", placed("g-1", "sentence", statement=" Shared. "),
        placed("g-3", "sentence", statement="Shared."), placed("g-4", "sentence", statement="Shared."),
        placed("g-2", "sentence"), placed("g-5", "mark", to="g-9"),
        placed("g-6", "left_out", reason="The page already says it"),
        placed("g-7", "sentence", statement="A mention."))
    version = as_version(fix, given, ["g-1", "g-2", "g-3", "g-4", "g-5", "g-6"])
    assert version == {
        "why": "", "edits": [{"old": "a", "new": "c"}], "joins": [{"claim": "g-5", "to": "g-9"}],
        "points": [{"kind": "warning", "statement": "Shared.", "claims": ["g-1"]},
                   {"kind": "fact", "statement": "Shared.", "claims": ["g-3", "g-4"]},
                   {"kind": "warning", "statement": "Of the model.", "claims": ["g-2"]}],
        "left_out": [{"claim": "g-6", "reason": "repeats"}]}
    assert VERSIONS["fixes"].problem(version) == ""
    named = suggestion("a", "c", {"claim": "g-3", "as": "sentence", "statement": "S.",
                                  "kind": "dispute"})  # the orchestrator's: no null fields
    assert suggestion_problem(named) == ""
    assert as_version(fix, named, ["g-3"])["points"][0]["kind"] == "dispute"


def test_a_free_reason_takes_one_of_the_closed_codes() -> None:
    assert [reason_code(text) for text in (
        "local", "Already told above", "It belongs on another page", "Only one town", "", "Thanks")
            ] == ["local", "repeats", "off_scope", "local", "trivial", "trivial"]


# ------------------------------------------------------------------------------ collect


def test_the_orchestrator_reads_each_fix_with_what_the_others_said_and_would_write(
        space: FixesWorkspace) -> None:
    longer = f"משפט ארוך על תורים.[^{IDS[10]}]"
    other = suggestion(BIRTH, f"{BIRTH}[^{IDS[11]}]", placed(IDS[11], "mark", to=IDS[7]))
    stage = space.collected({
        QUEUE: (SOUND, ("mark", "minor", "Too short.", suggestion(TOR, longer)),
                ("mark", "fault", "Wrong.", suggestion(SHORTER, "", placed(IDS[10], "left_out",
                                                                          reason="trivial")))),
        INSURANCE: (SOUND, ("repeat", "fault", "A mark is enough.", other), SOUND)})
    outcome = read_json_file(stage.outcome_path)
    assert {item_id: entry["status"] for item_id, entry in outcome.items()} == {
        QUEUE: "wait", CHECKS: "keep", OPENING: "keep", INSURANCE: "mine", FLAGGED: "keep"}
    waits = (stage.folder / "wait" / "W01.md").read_text(encoding="utf-8").split("\n")
    for line in (f"################ {QUEUE}", f"=== FIX {QUEUE}", "--- edit 1 OLD:", TOR, SHORTER,
                 "--- reader-2 says MINOR (new information: mark): Too short.",
                 "reader-2 would write:", "    edit 1 OLD: = the model's edit 1 OLD",
                 f"    edit 1 NEW: {longer}", "    claims: none",
                 "--- reader-3 says FAULT (new information: mark): Wrong.",
                 f"    edit 1 OLD: {SHORTER}", f"    claims: {IDS[10]} left_out (trivial)"):
        assert line in waits, line
    assert not any("reader-1" in line for line in waits)
    mine = (stage.folder / "mine" / "M01.md").read_text(encoding="utf-8")
    assert f"    claims: {IDS[11]} mark->{IDS[7]}" in mine and QUEUE not in mine


def test_a_suggestion_that_does_not_fit_its_page_is_not_asked_again(space: FixesWorkspace) -> None:
    space.prepare()
    misfit = ("new", "fault", "Wrong.", suggestion("טקסט שאינו בדף", "חדש"))
    route = by_reader({QUEUE: (misfit,) * 3})
    assert space.read(route) == [] and len(route.asked) == 1
