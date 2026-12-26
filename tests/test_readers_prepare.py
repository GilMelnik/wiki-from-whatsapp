"""``proposal_readers`` before any reader is asked: the groups under both caps, a round's files
and stored prompts, a second reading's packets, what is refused. Synthetic pages; no model."""

from __future__ import annotations

from pathlib import Path

import pytest

from proposal_readers.kind import Packet
from proposal_readers.panel import READERS_CONFIG, StageError, panel_of
from proposal_readers.prepare import grouped
from proposal_readers.round import Round
from step_11_proofread.proofreader import SYSTEM
from tests.pages_fixtures import IDS
from tests.readers_fixtures import BIRTH, CHECKS, OPENING, OTHER, QUEUE, ReadersWorkspace, items_in
from utils.config import PROJECT_ROOT
from utils.json_io import read_json_file, write_json_file


@pytest.fixture()
def space(tmp_path: Path) -> ReadersWorkspace:
    return ReadersWorkspace(tmp_path)


def packet(page_id: str, words: int, items: int) -> Packet:
    return Packet(page_id, "", "", {f"{page_id}:L1.{n}": {"page": page_id} for n in range(items)},
                  words)


def test_a_group_holds_at_most_its_words_and_its_items() -> None:
    packets = [packet("a", 10, 2), packet("b", 60, 3), packet("c", 30, 1), packet("d", 20, 4)]
    by_words = grouped(packets, 80, 100)
    assert [(g["name"], g["pages"], g["words"], g["items"]) for g in by_words] == [
        ("G01", ["b", "d"], 80, 7), ("G02", ["c", "a"], 40, 3)]
    by_items = grouped(packets, 1000, 5)
    # d (4 items) does not fit beside b and c; a (2 items) goes to no group it would overfill
    assert [g["pages"] for g in by_items] == [["b", "c"], ["d"], ["a"]]
    alone = grouped([packet("big", 500, 1), packet("many", 1, 50), packet("small", 1, 1)], 100, 10)
    assert [g["pages"] for g in alone] == [["big"], ["many"], ["small"]]


def test_prepare_writes_the_packets_the_items_and_the_prompts(space: ReadersWorkspace) -> None:
    stage = space.prepare()
    assert [(g["name"], g["pages"], g["items"]) for g in stage.groups] == [
        ("G01", ["clinics", "hospital"], 4)]
    assert set(stage.items) == {QUEUE, OPENING, CHECKS, BIRTH}
    item = stage.items[QUEUE]
    assert item["page"] == "clinics" and item["group"] == "mistake"
    assert item["paragraph"] == f"⟦משפט על תורים⟧.[^{IDS[10]}]"
    assert item["after"].startswith("משפט על התורים.") and item["claims"] == [IDS[10]]
    folder = stage.packets / "G01"
    article = (folder / "clinics.page.md").read_text(encoding="utf-8")
    edits = (folder / "clinics.edits.md").read_text(encoding="utf-8")
    assert "## תורים" in article and items_in(edits) == [QUEUE, OPENING, CHECKS]
    assert "Synthetic claim number 10" in edits and item["claim_lines"][0] in edits
    message = stage.prompt_path("G01").read_text(encoding="utf-8")
    assert message.startswith(f"<editor_instructions>\n{SYSTEM}\n</editor_instructions>\n\n"
                              f'<page id="clinics">\n<article>\n{article}\n</article>\n'
                              f"<edits>\n{edits}\n</edits>\n</page>\n\n"
                              '<page id="hospital">\n<article>\n')
    brief = PROJECT_ROOT / "proposal_readers" / "briefs" / "language.md"
    assert stage.system_path.read_bytes() == brief.read_bytes()
    info = stage.info
    assert (info["kind"], info["round"], info["refix_of"]) == ("language", "one", None)
    assert info["config"] == READERS_CONFIG and info["git_commit"]
    assert info["counts"] == {"pages": 2, "items": 4, "groups": 1}
    assert [reader.name for reader in stage.panel] == ["reader-1", "reader-2", "reader-3"]
    assert [reader.letter for reader in stage.panel] == ["A", "B", "C"]


def test_the_caps_can_be_given_and_a_prepared_round_is_refused(space: ReadersWorkspace) -> None:
    assert len(space.prepare(max_items=3).groups) == 2
    assert len(space.prepare("two", max_words=1).groups) == 2
    before = space.round().groups_path.read_bytes()
    with pytest.raises(StageError, match="already has packets"):
        space.prepare()
    assert space.round().groups_path.read_bytes() == before


def test_an_edit_whose_text_left_the_page_stops_prepare(space: ReadersWorkspace) -> None:
    space.ws.edit_page("clinics", "משפט על תורים", "טקסט אחר")
    with pytest.raises(StageError, match=f"{QUEUE}: its old text is not on the page exactly once"):
        space.prepare()
    assert not space.round().folder.exists()


def test_a_second_reading_shows_the_corrected_edits_under_their_ids(space: ReadersWorkspace
                                                                    ) -> None:
    first = space.prepare()
    version = {"new": OTHER, "why": "Corrects the number.", "by": ["reader-2"]}
    write_json_file({QUEUE: version}, first.refix_path)
    second = space.prepare("one-again", refix_of="one")
    assert second.info["refix_of"] == "one" and second.first.folder == first.folder
    assert list(second.items) == [QUEUE] and second.items[QUEUE]["new"] == OTHER
    message = second.prompt_path("G01").read_text(encoding="utf-8")
    assert OTHER in message and "Corrects the number." in message and "orrected" not in message
    assert second.system_path.read_bytes() == first.system_path.read_bytes()
    for wrong, why in (({QUEUE: {**version, "new": "משפט על 3 תורים"}}, "a number in digits"),
                       ({"clinics:L9.9": version}, "not proposed now"),
                       ({QUEUE: {"new": OTHER, "why": "w"}}, "new, why and by")):
        write_json_file(wrong, first.refix_path)
        with pytest.raises(StageError, match=why):
            space.prepare("one-more", refix_of="one")
    assert not space.round("one-more").folder.exists()


def test_a_round_is_a_plain_folder_name_and_a_panel_has_three_readers(tmp_path: Path) -> None:
    for name in ("", "a/b", ".."):
        with pytest.raises(StageError, match="plain folder name"):
            Round(tmp_path, name)
    with pytest.raises(StageError, match="run the command before"):
        Round(tmp_path, "none").groups  # noqa: B018 - reading it is the test
    with pytest.raises(StageError, match="3 readers"):
        panel_of([{"model": "m", "effort": "high"}])


def test_the_panel_of_the_language_edits_is_the_owner_s() -> None:
    config = read_json_file(PROJECT_ROOT / "config.json")["readers"]
    assert config["route"] == "claude"
    assert [(r["model"], r["effort"]) for r in config["kinds"]["language"]["panel"]] == [
        ("claude-opus-5-5", "high"), ("claude-opus-5-5", "high"), ("claude-fable-5-2", "high")]
