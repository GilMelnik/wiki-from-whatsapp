"""Edits made to the docs files in the git repository taken into the store
(``step_12_site.repo_edits``): on a git repository made in the test's folder whose ``docs/`` step
12 built from the synthetic wiki of ``tests.editor_support``: nothing to take in, a text edit,
a deleted last reference, an edit the engine refuses, one that cannot be placed because the
store moved on, a front matter change, headings with and without an anchor of their own, and
the check after ``--apply``. No model, no network."""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path
from typing import Any

import pytest

from page_engine.model.points import EDITOR_REASON
from step_6_plan import operations
from step_12_site.agent_hook import split_page
from step_12_site.heading_anchors import load_records
from step_12_site.repo_take import (
    FAILED,
    GONE,
    IN_STORE,
    NOT_PLACED,
    REFUSED,
    TAKEN,
    WOULD_TAKE,
)
from tests.editor_support import Owner
from tests.pages_fixtures import IDS
from tests.repo_edits_support import NOTE, OPENING, Repository, clock, page_of
from tests.site_fixtures import mkdocs_build
from utils.config import PROJECT_ROOT


@pytest.fixture()
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Repository:
    monkeypatch.setattr("step_12_site.index.utc_now_z", clock())
    return Repository(Owner(tmp_path), tmp_path)


_page = page_of


def test_nothing_to_take_in(repo: Repository) -> None:
    theirs = repo.commit("nothing")
    files = repo.owner.files_now()
    result = repo.take(theirs, apply=True)
    assert result["pages"] == [] and result["other_files"] == [] and result["check"] == {}
    assert result["base"] == repo.base and result["commit"] == theirs
    assert repo.owner.files_now() == files


def test_a_text_edit_is_shown_then_taken_in_as_the_owners_edit(repo: Repository) -> None:
    repo.edit("clinics", OPENING, "פתיח קצר על מרפאות.")
    theirs = repo.commit("a shorter opening")
    files = repo.owner.files_now()
    shown = repo.take(theirs)
    assert repo.owner.files_now() == files  # without --apply nothing is written
    page = _page(shown, "clinics")
    assert page["status"] == WOULD_TAKE and page["edits"] == [{"old": "פתיח על ", "new": "פתיח קצר על "}]
    assert page["warnings"] == [] and page["leaving"] == [] and page["save"] is None
    result = repo.take(theirs, apply=True)
    page = _page(result, "clinics")
    assert page["status"] == TAKEN and page["save"] == "clinics:E1" and result["check"] == {}
    assert repo.owner.body("clinics").startswith(f"פתיח קצר על מרפאות.[^{IDS[2]}]")
    [save] = repo.owner.saves("clinics")
    assert save["repository"] == {"base": repo.base, "commit": theirs}
    assert save["note"] == NOTE.format(base=repo.base, commit=theirs) and theirs in save["note"]
    # step 12 on the data now writes THEIRS' file again, front matter aside (its summary follows)
    repo.build()
    assert split_page(repo.docs("clinics"), "built")[1] == split_page(repo.git("show", f"{theirs}:docs/clinics.md"), "theirs")[1]


def test_a_deleted_last_reference_leaves_its_claim_out_as_the_editor_does(repo: Repository) -> None:
    mark = f"[^{IDS[10]}]"
    repo.edit("clinics", f"משפט על תורים.{mark}", "משפט על תורים.")  # its definition stays
    theirs = repo.commit("a reference deleted")
    result = repo.take(theirs, apply=True)
    page = _page(result, "clinics")
    assert page["status"] == TAKEN and page["leaving"] == [IDS[10]] and result["check"] == {}
    stored = repo.owner.page("clinics")
    assert mark not in stored["body_md"]
    assert {"claim": IDS[10], "reason": EDITOR_REASON} in stored["left_out"]


def test_an_edit_the_engine_refuses_is_reported_and_not_stored(repo: Repository) -> None:
    repo.edit("clinics", OPENING, f"{OPENING}[^{IDS[3]}]")  # a reference the page does not hold
    (repo.root / "docs" / "clinics.md").write_text(repo.docs("clinics") + f"[^{IDS[3]}]: הגדרה\n", encoding="utf-8")
    theirs = repo.commit("a reference added")
    files = repo.owner.files_now()
    page = _page(repo.take(theirs, apply=True), "clinics")
    assert page["status"] == REFUSED and "did not hold" in " ".join(page["reasons"])
    assert repo.owner.files_now() == files


def test_an_edit_the_store_moved_away_from_is_not_placed(repo: Repository) -> None:
    repo.owner.save("clinics", repo.owner.replaced("clinics", OPENING, "פתיח אחר."))
    repo.edit("clinics", OPENING, "פתיח קצר על מרפאות.")
    theirs = repo.commit("the same sentence")
    files = repo.owner.files_now()
    page = _page(repo.take(theirs, apply=True), "clinics")
    assert page["status"] == NOT_PLACED and page["edits"] == []
    assert f"the store has «אחר.[^{IDS[2]}]», the published branch «קצר על מרפאות.[^{IDS[2]}]»" in page["reasons"][0]
    assert repo.owner.files_now() == files


def test_a_warning_is_stored_and_reported(repo: Repository) -> None:
    repo.edit("clinics", f"משפט על בדיקות.[^{IDS[6]}]", "משפט על בדיקות.")  # a contradicted claim's mark
    result = repo.take(repo.commit("a contradicted claim uncited"), apply=True)
    page = _page(result, "clinics")
    assert page["status"] == TAKEN and page["warnings"] and page["leaving"] == [IDS[6]]
    assert repo.owner.saves("clinics")[0]["warnings"] == page["warnings"]


def test_a_front_matter_change_is_reported_and_not_taken_in(repo: Repository) -> None:
    title = repo.owner.page("clinics")["front_matter"]["title"]
    repo.edit("clinics", f"title: {title}\n", "title: כותרת חדשה\n", front_matter=True)
    (repo.root / "docs" / "notes.md").write_text("---\ntitle: א\n---\n\nב\n", encoding="utf-8")
    theirs = repo.commit("a new title and a new file")
    files = repo.owner.files_now()
    result = repo.take(theirs, apply=True)
    page = _page(result, "clinics")
    assert page["status"] == IN_STORE and page["front_matter"] == ["title"] and page["edits"] == []
    assert result["other_files"] == ["docs/notes.md"]
    assert repo.owner.files_now() == files


def test_a_heading_with_its_own_anchor_keeps_it_and_one_without_is_reported(repo: Repository) -> None:
    repo.edit("clinics", OPENING, f"{OPENING}\n\n## שעות {{#opening-hours}}\n\nמשפט על השעות.\n\n### בלי עוגן\n\nעוד.")
    theirs = repo.commit("two new headings")
    result = repo.take(theirs, apply=True)
    page = _page(result, "clinics")
    assert page["status"] == TAKEN and page["anchors"] == ["שעות {#opening-hours}"] and result["check"] == {}
    assert page["unanchored"] == ["בלי עוגן"]
    [record] = [record for key, record in load_records(repo.build_files.anchors_path).items() if key == "clinics"]
    assert [(heading.text, heading.anchor) for heading in record.headings][:2] == [
        ("שעות", "opening-hours"), ("בדיקות", next(h.anchor for h in record.headings if h.text == "בדיקות"))]
    assert "\n## שעות\n" in repo.owner.body("clinics")  # the store holds the heading without it
    assert "## שעות {#opening-hours}" in (repo.build() and repo.docs("clinics"))


def test_a_reworded_heading_with_its_anchor_keeps_the_anchor(repo: Repository) -> None:
    line = next(line for line in repo.docs("clinics").splitlines() if line.startswith("## בדיקות {#"))
    anchor = line.split("{#")[1].rstrip("}")
    repo.edit("clinics", line, f"## בדיקות הדם {{#{anchor}}}")
    result = repo.take(repo.commit("a heading reworded"), apply=True)
    assert _page(result, "clinics")["status"] == TAKEN and result["check"] == {}
    assert f"## בדיקות הדם {{#{anchor}}}" in (repo.build() and repo.docs("clinics"))


def _twin_body(twin: str) -> str:
    """A wiki page's twin between its header and its closing lines (the front matter's date and
    counts change with a save)."""
    return twin.split("\n\n", 3)[3].rsplit("\n---\n", 1)[0]


def test_the_site_built_from_theirs_and_step_12_after_the_edit_is_taken_in_agree(repo: Repository) -> None:
    """The agents' copies the hook makes from THEIRS' docs file are the ones step 12 writes once
    the edit is taken in: a text changed, a mark deleted with its definition, one deleted with its
    definition left behind, and a definition deleted with its mark left behind."""
    shutil.copytree(PROJECT_ROOT / "docs" / "stylesheets", repo.root / "docs" / "stylesheets")
    repo.edit("clinics", OPENING, "פתיח קצר על מרפאות.")
    repo.edit("clinics", f"תורים.[^{IDS[10]}]", "תורים.")  # its definition stays
    docs = repo.docs("clinics")
    repo.edit("costs", f"מחירים.[^{IDS[5]}]", "מחירים.")  # and below, its definition
    repo.edit("costs", next(line for line in repo.docs("costs").splitlines() if line.startswith(f"[^{IDS[5]}]: ")), "")
    repo.edit("costs", next(line for line in repo.docs("costs").splitlines() if line.startswith(f"[^{IDS[9]}]: ")), "")
    assert docs.count(f"[^{IDS[10]}]") == 1  # its definition, left behind
    theirs = repo.commit("edited on the site of the repository")
    built = mkdocs_build(repo.root / "mkdocs.yml", repo.root.parent / "out")
    assert built.returncode == 0, built.stderr
    hook_index = json.loads((repo.root.parent / "out" / "wiki_index.json").read_text(encoding="utf-8"))
    result = repo.take(theirs, apply=True)
    assert [page["status"] for page in result["pages"]] == [TAKEN, TAKEN] and result["check"] == {}
    repo.build()
    index = json.loads((repo.root / "docs" / "wiki_index.json").read_text(encoding="utf-8"))
    for page_id in ("clinics", "costs"):
        hook_entry = next(entry for entry in hook_index["pages"] if entry["id"] == page_id)
        entry = next(entry for entry in index["pages"] if entry["id"] == page_id)
        assert (hook_entry["text"], hook_entry["out_links"]) == (entry["text"], entry["out_links"]), page_id
        twin = (repo.root / "docs" / "_agent" / page_id / "index.md").read_text(encoding="utf-8")
        hook_twin = (repo.root.parent / "out" / page_id / "index.md").read_text(encoding="utf-8")
        assert _twin_body(hook_twin) == _twin_body(twin), page_id
    # the index's text holds date tags, no mark: IDS[9]'s (10/2023) went with its definition, IDS[1]'s stays
    costs = index["pages"][1]["text"]
    assert "[^" not in costs and "[10/2023]" not in costs and "פתיח על עלויות.[2/2023–6/2024]\n" in costs


def test_a_new_anchor_for_a_heading_retires_the_old_and_one_that_is_no_anchor_is_refused(repo: Repository) -> None:
    line = next(line for line in repo.docs("clinics").splitlines() if line.startswith("## בדיקות {#"))
    old = line.split("{#")[1].rstrip("}")
    repo.edit("clinics", line, "## בדיקות {#blood-tests}")
    result = repo.take(repo.commit("a new anchor"), apply=True)
    assert _page(result, "clinics")["status"] == TAKEN and result["check"] == {}
    record = load_records(repo.build_files.anchors_path)["clinics"]
    assert ("בדיקות", "blood-tests") in [(heading.text, heading.anchor) for heading in record.headings]
    assert old in record.retired
    repo.edit("clinics", "## בדיקות {#blood-tests}", "## בדיקות {#Blood_Tests}")
    files = repo.owner.files_now()
    page = _page(repo.take(repo.commit("no anchor")), "clinics")
    assert page["status"] == REFUSED and "Blood_Tests" in page["reasons"][0]
    assert repo.owner.files_now() == files


# ------------------------------------------------------------------ review round (2026-12-19)

def _anchor_line(repo: Repository, page_id: str, heading: str) -> tuple[str, str]:
    """The docs line of ``heading`` and its anchor."""
    line = next(line for line in repo.docs(page_id).splitlines() if line.startswith(f"## {heading} {{#"))
    return line, line.split("{#")[1].rstrip("}")


def test_an_anchor_another_heading_of_the_page_has_is_refused(repo: Repository) -> None:
    tests_line, tests_anchor = _anchor_line(repo, "clinics", "בדיקות")
    queue_line, queue_anchor = _anchor_line(repo, "clinics", "תורים")
    files, anchors = repo.owner.files_now(), repo.build_files.anchors_path.read_bytes()
    # one anchor twice on the page
    repo.edit("clinics", OPENING, f"{OPENING}\n\n## שעות {{#{tests_anchor}}}\n\nמשפט על השעות.")
    page = _page(repo.take(repo.commit("twice"), apply=True), "clinics")
    assert page["status"] == REFUSED and "«שעות»" in page["reasons"][0] and "«בדיקות»" in page["reasons"][0]
    # the stored anchor of a heading the page still has (written there without it)
    repo.edit("clinics", f"## שעות {{#{tests_anchor}}}", f"## שעות {{#{queue_anchor}}}")
    repo.edit("clinics", queue_line, "## תורים")
    page = _page(repo.take(repo.commit("taken from another heading"), apply=True), "clinics")
    assert page["status"] == REFUSED and "«שעות»" in page["reasons"][0] and "«תורים»" in page["reasons"][0]
    assert repo.owner.files_now() == files and repo.build_files.anchors_path.read_bytes() == anchors
    assert tests_line in repo.docs("clinics")


def test_a_retired_anchor_is_not_given_to_another_heading(repo: Repository) -> None:
    line, old = _anchor_line(repo, "clinics", "בדיקות")
    repo.edit("clinics", line, "## בדיקות {#blood-tests}")
    first = repo.commit("a new anchor")
    assert _page(repo.take(first, apply=True), "clinics")["status"] == TAKEN
    repo.edit("clinics", OPENING, f"{OPENING}\n\n## שעות {{#{old}}}\n\nמשפט על השעות.")
    files = repo.owner.files_now()
    page = _page(repo.take(repo.commit("an old anchor again"), apply=True), "clinics")
    assert page["status"] == REFUSED and old in page["reasons"][0] and "«שעות»" in page["reasons"][0]
    assert repo.owner.files_now() == files


def _saves(repo: Repository) -> list[dict[str, Any]]:
    return repo.owner.saves("clinics")


def test_a_page_whose_stored_text_reads_as_theirs_is_already_in_the_store(repo: Repository) -> None:
    repo.owner.save("clinics", repo.owner.replaced("clinics", OPENING, "פתיח על כל מרפאות."))
    repo.edit("clinics", OPENING, "פתיח על כל מרפאות.")
    theirs = repo.commit("the same in both")
    files = repo.owner.files_now()
    for apply in (False, True):
        page = _page(repo.take(theirs, apply=apply), "clinics")
        assert page["status"] == IN_STORE
        assert repo.owner.files_now() == files


def test_a_body_that_would_not_read_as_theirs_is_not_placed(repo: Repository) -> None:
    """A link to a planned page nobody wrote is published as the page's title; the owner's word
    is found in the stored body only inside the link's id, so the edit would change the link,
    not the words: refused before anything is stored."""
    plan = repo.owner.ws.plan()
    repo.owner.ws.write_plan(operations.add_page(plan, "later", parent_id=plan["tree"][0]["children"][0]["id"],
                                                 title_he="דף later", description="ת", scope="ה").plan)
    repo.owner.set_page("clinics", body_md=repo.owner.replaced("clinics", OPENING, f"{OPENING[:-1]} ראו [[later]]."))
    repo.build()
    base = repo.commit("a link to a page nobody wrote")
    repo.edit("clinics", "דף later", "דף later2")
    files = repo.owner.files_now()
    page = _page(repo.take(repo.commit("the title in the link"), apply=True, base=base), "clinics")
    assert page["status"] == NOT_PLACED and "does not read as the merged text" in page["reasons"][0]
    assert repo.owner.files_now() == files


def test_one_page_that_fails_does_not_stop_the_others(repo: Repository) -> None:
    repo.edit("clinics", "title: כותרת clinics\n", "title: [כותרת\n", front_matter=True)
    repo.edit("costs", "פתיח על עלויות.", "פתיח קצר על עלויות.")
    result = repo.take(repo.commit("a broken file and a good one"), apply=True)
    clinics, costs = _page(result, "clinics"), _page(result, "costs")
    assert clinics["status"] == FAILED and "clinics.md at THEIRS" in clinics["reasons"][0]
    assert costs["status"] == TAKEN and "פתיח קצר על עלויות." in repo.owner.body("costs")


@pytest.mark.parametrize(("change", "said"), [
    (("mv", "docs/clinics.md", "docs/clinics-renamed.md"), "renamed to docs/clinics-renamed.md"),
    (("rm", "-q", "docs/clinics.md"), "deleted"),
])
def test_a_page_file_gone_or_renamed_on_theirs_is_named(repo: Repository, change: tuple[str, ...], said: str) -> None:
    repo.git(*change)
    result = repo.take(repo.commit("the file moved"))
    page = _page(result, "clinics")
    assert page["status"] == GONE and said in page["reasons"][0] and "docs/clinics.md" in page["reasons"][0]


def test_a_front_matter_change_says_what_the_publisher_must_do(repo: Repository,
                                                                caplog: pytest.LogCaptureFixture) -> None:
    repo.edit("clinics", "title: כותרת clinics\n", "title: כותרת חדשה\n", front_matter=True)
    with caplog.at_level(logging.INFO):
        repo.take(repo.commit("a new title"))
    line = next(message for message in caplog.messages if "front matter" in message)
    assert "title" in line and "in the plan" in line and "puts the line back on the published branch" in line


def test_the_stores_own_changes_since_base_are_kept_with_the_owners(repo: Repository) -> None:
    repo.owner.save("clinics", repo.owner.replaced("clinics", "משפט על תורים.", "משפט על התורים."))
    repo.edit("clinics", OPENING, "פתיח קצר על מרפאות.")
    result = repo.take(repo.commit("an opening"), apply=True)
    page = _page(result, "clinics")
    assert page["status"] == TAKEN and page["edits"] == [{"old": "פתיח על ", "new": "פתיח קצר על "}]
    assert result["check"] == {}
    body = repo.owner.body("clinics")
    assert "פתיח קצר על מרפאות." in body and "משפט על התורים." in body


def test_anchors_that_cannot_be_stored_leave_the_text_saved_and_the_next_run_stores_them(
        repo: Repository, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    def refuse(*args: Any, **kwargs: Any) -> bool:
        raise OSError("the disk is full")

    repo.edit("clinics", OPENING, f"{OPENING}\n\n## שעות {{#opening-hours}}\n\nמשפט על השעות.")
    theirs = repo.commit("a new heading")
    with monkeypatch.context() as patched:
        patched.setattr("step_12_site.repo_take.store_records", refuse)
        with caplog.at_level(logging.INFO):
            result = repo.take(theirs, apply=True)
    page = _page(result, "clinics")
    assert page["status"] == FAILED and "anchors NOT stored" in page["reasons"][0] and "disk is full" in page["reasons"][0]
    assert result["problems"] == 1 and "## שעות" in repo.owner.body("clinics")
    assert any(record.levelno == logging.ERROR and "clinics: failed" in record.message for record in caplog.records)
    assert "clinics" not in load_records(repo.build_files.anchors_path) or all(
        heading.anchor != "opening-hours" for heading in load_records(repo.build_files.anchors_path)["clinics"].headings)
    again = _page(repo.take(theirs, apply=True), "clinics")
    assert again["status"] == TAKEN and again["save"] is None and again["anchors"] == ["שעות {#opening-hours}"]
    assert ("שעות", "opening-hours") in [(heading.text, heading.anchor)
                                         for heading in load_records(repo.build_files.anchors_path)["clinics"].headings]
    assert len(repo.owner.saves("clinics")) == 1
