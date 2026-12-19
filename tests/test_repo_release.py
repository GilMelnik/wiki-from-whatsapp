"""The take-in of the edits made in the git repository across release cycles
(``step_12_site.repo_edits``, ``step_12_site.repo_take``): a pipeline branch ``v2`` and a
published branch ``main`` in a repository of the test's folder (``tests.repo_edits_support``),
the command run as the routine runs it (the default BASE), the published branch's ``docs/``
made exactly step 12's at each publish. No model, no network."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from page_engine.fixes.fixes_file import read_fixes
from step_12_site import repo_edits
from step_12_site.repo_take import IN_STORE, LEFT_OUT, NOT_PLACED, REFUSED, TAKEN, UP_TO_DATE
from tests.editor_support import Owner
from tests.pages_fixtures import IDS
from tests.repo_edits_support import OPENING, PIPELINE, PUBLISHED, Repository, clock, page_of

ALL = "פתיח על כל מרפאות."
SHORT_ALL = "פתיח קצר על כל מרפאות."
QUEUE, SHORT_QUEUE = "משפט על תורים.", "משפט קצר על תורים."


@pytest.fixture()
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Repository:
    monkeypatch.setattr("step_12_site.index.utc_now_z", clock())
    return Repository(Owner(tmp_path), tmp_path)


def _clinics(result: dict) -> dict:
    return page_of(result, "clinics")


def _saves(repo: Repository) -> list[dict]:
    return repo.owner.saves("clinics")


def test_the_same_commits_twice_are_taken_in_once(repo: Repository) -> None:
    repo.owner_commit("all the clinics", ("clinics", OPENING, ALL))
    assert _clinics(repo.take_published(apply=True))["status"] == TAKEN
    files = repo.owner.files_now()
    for apply in (False, True):  # a dry run after an apply says what the apply does: nothing
        page = _clinics(repo.take_published(apply=apply))
        assert page["status"] == IN_STORE and page["edits"] == []
        assert repo.owner.files_now() == files
    assert len(_saves(repo)) == 1 and repo.owner.body("clinics").count("כל") == 1


@pytest.mark.parametrize(("first", "second", "texts"), [
    ((OPENING, ALL), (QUEUE, SHORT_QUEUE), (ALL, SHORT_QUEUE)),  # two sentences
    ((OPENING, "פתיח קצר על מרפאות."), ("מרפאות.", "המרפאות."), ("פתיח קצר על המרפאות.",)),  # two words apart
])
def test_edits_a_then_b_with_a_run_after_each(repo: Repository, first: tuple[str, str], second: tuple[str, str],
                                               texts: tuple[str, ...]) -> None:
    repo.owner_commit("A", ("clinics", *first))
    assert _clinics(repo.take_published(apply=True))["status"] == TAKEN
    repo.owner_commit("B", ("clinics", *second))
    page = _clinics(repo.take_published(apply=True))
    assert page["status"] == TAKEN and len(_saves(repo)) == 2
    body = repo.owner.body("clinics")
    assert all(body.count(text) == 1 for text in texts) and body.count("קצר") == len(texts) - 1 + (len(texts) == 1)
    assert _clinics(repo.take_published(apply=True))["status"] == IN_STORE


def test_a_release_cycle_takes_only_the_owners_new_edit(repo: Repository) -> None:
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    assert _clinics(repo.take_published(apply=True))["status"] == TAKEN
    repo.owner.save("clinics", repo.owner.replaced("clinics", ALL, SHORT_ALL))  # the pipeline moves on
    files = repo.owner.files_now()
    page = _clinics(repo.take_published(apply=True))  # before the publish: nothing new from the owner
    assert page["status"] == UP_TO_DATE and repo.owner.files_now() == files
    repo.publish()
    publish = repo.git("rev-parse", PIPELINE).strip()
    repo.owner_commit("B", ("clinics", QUEUE, SHORT_QUEUE))
    result = repo.take_published(apply=True)
    page = _clinics(result)
    assert result["base"] == publish and page["status"] == TAKEN
    assert page["edits"] == [{"old": "משפט על תורים", "new": "משפט קצר על תורים"}]
    body = repo.owner.body("clinics")
    assert SHORT_ALL in body and body.count("כל") == 1 and SHORT_QUEUE in body
    assert _saves(repo)[-1]["repository"]["base"] == publish


def test_a_release_cycle_with_no_owner_edit_takes_nothing(repo: Repository) -> None:
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    repo.take_published(apply=True)
    repo.publish()
    repo.owner.save("clinics", repo.owner.replaced("clinics", ALL, SHORT_ALL))  # the pipeline after the release
    files = repo.owner.files_now()
    result = repo.take_published(apply=True)
    assert result["pages"] == [] and result["problems"] == 0 and repo.owner.files_now() == files
    assert len(_saves(repo)) == 2


@pytest.mark.parametrize("squash", [True, False])
def test_the_default_base_is_the_last_publish_after_a_squash_or_a_merge_back(repo: Repository, squash: bool) -> None:
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    repo.take_published(apply=True)
    published = repo.publish(squash=squash)
    if not squash:
        repo.git("merge", "-q", "--no-edit", PUBLISHED)  # the published branch merged back into v2
    repo.owner_commit("B", ("clinics", QUEUE, SHORT_QUEUE))
    result = repo.take_published(apply=True)
    assert result["base"] == (published if squash else repo.git("rev-parse", f"{published}^2").strip())
    assert repo.git("diff", "--name-only", result["base"], published, "--", "docs") == ""
    page = _clinics(result)
    assert page["status"] == TAKEN and page["edits"] == [{"old": "משפט על תורים", "new": "משפט קצר על תורים"}]
    assert repo.owner.body("clinics").count("כל") == 1


def test_a_rewound_published_branch_with_a_again_and_b(repo: Repository) -> None:
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    repo.take_published(apply=True)
    repo.git("branch", "-f", PUBLISHED, repo.base)  # the published branch rewound
    repo.owner_commit("A again and B", ("clinics", OPENING, ALL), ("clinics", QUEUE, SHORT_QUEUE))
    page = _clinics(repo.take_published(apply=True))
    assert page["status"] == TAKEN and page["edits"] == [{"old": "משפט על תורים", "new": "משפט קצר על תורים"}]
    body = repo.owner.body("clinics")
    assert body.count("כל") == 1 and SHORT_QUEUE in body


def test_an_edit_undone_in_the_editor_is_left_out_and_a_newer_edit_comes_in_without_it(repo: Repository) -> None:
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    repo.take_published(apply=True)
    repo.owner.store.undo(read_fixes(repo.owner.ws.fixes_path)["accepts"][-1]["id"])
    files = repo.owner.files_now()
    page = _clinics(repo.take_published(apply=True))
    assert page["status"] == LEFT_OUT and "undone in the Editor" in page["reasons"][0]
    assert repo.owner.files_now() == files and OPENING in repo.owner.body("clinics")
    repo.owner_commit("B", ("clinics", QUEUE, SHORT_QUEUE))  # A still on the published branch
    result = repo.take_published(apply=True)
    page = _clinics(result)
    assert page["status"] == TAKEN and "stays out" in page["reasons"][0] and result["problems"] == 0
    assert page["edits"] == [{"old": "משפט על תורים", "new": "משפט קצר על תורים"}]
    body = repo.owner.body("clinics")
    assert OPENING in body and ALL not in body and SHORT_QUEUE in body


def test_a_conflict_between_the_owner_and_the_pipeline_is_not_placed(repo: Repository) -> None:
    repo.owner.save("clinics", repo.owner.replaced("clinics", OPENING, "פתיח אחר על מרפאות."))
    repo.owner_commit("A", ("clinics", OPENING, "פתיח שונה על מרפאות."))
    files = repo.owner.files_now()
    page = _clinics(repo.take_published(apply=True))
    assert page["status"] == NOT_PLACED and "«אחר»" in page["reasons"][0] and "«שונה»" in page["reasons"][0]
    assert repo.owner.files_now() == files


def test_the_log_names_base_and_theirs_and_how_base_was_found(repo: Repository,
                                                             caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO):
        result = repo.take_published()  # nothing published since: BASE is THEIRS
    assert result["base"] == result["commit"] == repo.base and result["stopped"] is False
    assert caplog.messages[0].startswith(f"BASE:   {repo.base[:7]}") and "step 12" in caplog.messages[0]
    assert "changed docs/wiki_index.json" in caplog.messages[0]
    assert caplog.messages[1].startswith(f"THEIRS: {repo.base[:7]}") and "nothing to compare" in caplog.messages[2]
    repo.edit("clinics", QUEUE, SHORT_QUEUE)
    repo.commit("an unpublished build of the pipeline")
    assert repo.take_published()["stopped"] is False  # a BASE found by itself: the last publish, no edit since
    assert repo.take(PUBLISHED, base=PUBLISHED)["stopped"] is True  # a BASE given that is THEIRS


def test_a_hand_edit_of_the_index_on_the_published_branch_stops_the_run(repo: Repository,
                                                                       caplog: pytest.LogCaptureFixture) -> None:
    with repo.on_main():
        index = repo.root / "docs" / "wiki_index.json"
        index.write_text(index.read_text(encoding="utf-8").replace("כותרת clinics", "כותרת אחרת", 1), encoding="utf-8")
        repo.commit("the index by hand")
    result = repo.take_published(apply=True)
    assert result["stopped"] is True and result["base"] is None
    assert any("--base" in message and "hand edit" in message for message in caplog.messages)


def test_the_exit_status_and_the_counting_line(repo: Repository, monkeypatch: pytest.MonkeyPatch,
                                               caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setattr(repo_edits, "RepoEdits", lambda files: repo.edits())
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    with caplog.at_level(logging.INFO):
        repo_edits.main(["--theirs", PUBLISHED, "--apply"])
    assert caplog.messages[-1].startswith("pages by status: {'taken': 1}")
    repo.owner_commit("a reference added", ("clinics", "פתיח על כל מרפאות.", f"פתיח על כל מרפאות.[^{IDS[3]}]"))
    with repo.on_main():
        (repo.root / "docs" / "clinics.md").write_text(repo.docs("clinics") + f"[^{IDS[3]}]: הגדרה\n",
                                                        encoding="utf-8")
        repo.commit("its definition")
    caplog.clear()
    with pytest.raises(SystemExit) as stopped:
        repo_edits.main(["--theirs", PUBLISHED, "--apply"])
    assert stopped.value.code == 1
    assert any(record.levelno == logging.WARNING and record.message == f"clinics: {REFUSED}"
               for record in caplog.records)
    assert "the next publish takes this edit off the site" in "\n".join(caplog.messages)
    assert caplog.messages[-1].startswith("pages by status: {'refused': 1}")


# ------------------------------------------------------------------ round four (2026-12-19)

TESTS, QUEUE_MARKED = f"משפט על בדיקות.[^{IDS[6]}]", f"משפט על תורים.[^{IDS[10]}]"


def test_a_merge_that_moves_the_pipelines_words_into_another_sentence_is_not_placed(repo: Repository) -> None:
    """The owner swaps two sentences; the pipeline had changed the first: a clean word merge would
    put the pipeline's words into the other sentence."""
    repo.owner.save("clinics", repo.owner.replaced("clinics", "משפט על בדיקות.", "משפט חשוב מאוד על בדיקות."))
    repo.owner_commit("swapped", ("clinics", TESTS, "@@"), ("clinics", QUEUE_MARKED, TESTS), ("clinics", "@@", QUEUE_MARKED))
    files = repo.owner.files_now()
    result = repo.take_published(apply=True)
    page = _clinics(result)
    assert page["status"] == NOT_PLACED and result["problems"] == 1
    assert "neither" in page["reasons"][0] and "משפט חשוב מאוד על בדיקות." in page["reasons"][0]
    assert repo.owner.files_now() == files


def test_a_fact_moved_into_the_wrong_sentence_is_not_placed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("step_12_site.index.utc_now_z", clock())
    owner = Owner(tmp_path)
    first = f"בבית החולים איכילוב התור לבדיקה לוקח שבועיים.[^{IDS[6]}]"
    second = f"בבית החולים שיבא התור לבדיקה לוקח חודש.[^{IDS[10]}]"
    owner.set_page("clinics", body_md=owner.body("clinics").replace("משפט על בדיקות.", first.split("[")[0])
                   .replace("משפט על תורים.", second.split("[")[0]))
    repo = Repository(owner, tmp_path)
    owner.save("clinics", owner.replaced("clinics", "איכילוב התור", "איכילוב בתל אביב התור"))
    repo.owner_commit("swapped", ("clinics", first, "@@"), ("clinics", second, first), ("clinics", "@@", second))
    files = owner.files_now()
    page = _clinics(repo.take_published(apply=True))
    assert page["status"] == NOT_PLACED and "שיבא בתל אביב" in page["reasons"][0]
    assert owner.files_now() == files


def test_identical_edits_on_both_sides_and_another_owners_edit_are_taken_in(repo: Repository) -> None:
    repo.owner.save("clinics", repo.owner.replaced("clinics", OPENING, ALL))
    repo.owner_commit("the same and more", ("clinics", OPENING, ALL), ("clinics", QUEUE, SHORT_QUEUE))
    page = _clinics(repo.take_published(apply=True))
    assert page["status"] == TAKEN and page["edits"] == [{"old": "משפט על תורים", "new": "משפט קצר על תורים"}]


def test_check_publish_says_whether_the_published_branch_moved_since_the_apply(repo: Repository) -> None:
    def check() -> bool:
        return repo_edits.check_publish(PUBLISHED, repo.edits(), repo.record)

    assert check() is False  # no --apply run yet
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    repo.take_published()  # a dry run records nothing
    assert check() is False
    repo.take_published(apply=True)
    assert check() is False  # taken in, and step 12 not run and committed since
    repo.build()
    repo.commit("step 12")
    assert check() is True
    repo.owner_commit("B, pushed before the publish", ("clinics", QUEUE, SHORT_QUEUE))
    assert check() is False
    assert repo.take_published(apply=True)["problems"] == 0
    repo.build()
    repo.commit("step 12")
    assert check() is True
    with repo.on_main():
        repo.edit("clinics", "title: כותרת clinics\n", "title: כותרת חדשה\n", front_matter=True)
        repo.commit("a new title")
    assert repo.take_published(apply=True)["problems"] == 1  # the run that read THEIRS ended with a problem
    assert check() is False


def test_check_publish_through_the_command(repo: Repository, monkeypatch: pytest.MonkeyPatch,
                                           caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setattr(repo_edits, "RECORD_PATH", repo.record)
    monkeypatch.setattr(repo_edits, "RepoEdits", lambda files: repo.edits())
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    repo_edits.main(["--theirs", PUBLISHED, "--apply"])
    with pytest.raises(SystemExit):  # taken in, not built yet
        repo_edits.main(["--theirs", PUBLISHED, "--check-publish"])
    assert "run step 12 and commit it" in caplog.text
    repo.build()
    repo.commit("step 12")
    repo_edits.main(["--theirs", PUBLISHED, "--check-publish"])
    repo.owner_commit("B", ("clinics", QUEUE, SHORT_QUEUE))
    with pytest.raises(SystemExit) as stopped:
        repo_edits.main(["--theirs", PUBLISHED, "--check-publish"])
    assert stopped.value.code == 1
    assert "the published branch moved since the edits were taken in: fetch and run the command again" in caplog.text


def test_an_undone_take_in_no_longer_holds_after_a_publish(repo: Repository) -> None:
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    repo.take_published(apply=True)
    repo.owner.store.undo(read_fixes(repo.owner.ws.fixes_path)["accepts"][-1]["id"])
    repo.publish()  # A leaves the site
    with repo.on_main():
        assert ALL not in repo.docs("clinics")
    repo.owner_commit("B", ("clinics", QUEUE, SHORT_QUEUE))
    page = _clinics(repo.take_published(apply=True))
    assert page["status"] == TAKEN and SHORT_QUEUE in repo.owner.body("clinics")


@pytest.mark.parametrize("off_the_site", ["a publish", "the owner's hand"])
@pytest.mark.parametrize("more", [(), (("clinics", QUEUE, SHORT_QUEUE),)])
def test_an_undone_edit_made_again_once_it_left_the_published_branch_is_taken_in(
        repo: Repository, off_the_site: str, more: tuple[tuple[str, str, str], ...]) -> None:
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    repo.take_published(apply=True)
    repo.owner.store.undo(read_fixes(repo.owner.ws.fixes_path)["accepts"][-1]["id"])
    if off_the_site == "a publish":
        repo.publish()  # the index does not change, so BASE does not move
    else:
        repo.owner_commit("A out", ("clinics", ALL, OPENING))
    repo.owner_commit("A again", ("clinics", OPENING, ALL), *more)
    result = repo.take_published(apply=True)
    page = _clinics(result)
    body = repo.owner.body("clinics")
    assert page["status"] == TAKEN and result["problems"] == 0 and ALL in body
    assert (SHORT_QUEUE in body) == bool(more)


@pytest.mark.parametrize("change", ["gone", "other", "front matter"])
def test_what_the_publish_would_undo_on_the_site_is_a_problem(repo: Repository, change: str) -> None:
    with repo.on_main():
        if change == "gone":
            repo.git("rm", "-q", "docs/costs.md")
        elif change == "other":
            (repo.root / "docs" / "about.md").write_text(
                (repo.root / "docs" / "about.md").read_text(encoding="utf-8") + "\nשורה של הבעלים.\n", encoding="utf-8")
        else:
            repo.edit("clinics", "title: כותרת clinics\n", "title: כותרת חדשה\n", front_matter=True)
        repo.commit(change)
    result = repo.take_published(apply=True)
    assert result["problems"] == 1, result


def test_an_owners_anchor_on_a_heading_with_a_link_is_said_to_be_lost(repo: Repository,
                                                                      caplog: pytest.LogCaptureFixture) -> None:
    repo.owner_commit("a heading with a link", (
        "clinics", OPENING, f"{OPENING}\n\n## ראו [כותרת costs](costs.md) {{#see-costs}}\n\nמשפט על העלויות."))
    with caplog.at_level(logging.INFO):
        result = repo.take_published(apply=True)
    assert _clinics(result)["status"] == TAKEN and result["problems"] == 1
    assert any("see-costs" in message and "not kept" in message for message in caplog.messages)


# ------------------------------------------------------------------ round five (2026-12-19)

def _undo_last(repo: Repository) -> None:
    repo.owner.store.undo(read_fixes(repo.owner.ws.fixes_path)["accepts"][-1]["id"])


def _left_out_for_good(repo: Repository) -> None:
    """Two more runs leave the page out, write nothing and count no problem."""
    files = repo.owner.files_now()
    for _ in range(2):
        result = repo.take_published(apply=True)
        assert _clinics(result)["status"] == LEFT_OUT and result["problems"] == 0
        assert repo.owner.files_now() == files


def test_an_edit_undone_in_the_editor_stays_out_after_a_newer_edit_was_taken_in(repo: Repository) -> None:
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    repo.take_published(apply=True)
    _undo_last(repo)
    repo.owner_commit("B", ("clinics", QUEUE, SHORT_QUEUE))
    assert _clinics(repo.take_published(apply=True))["status"] == TAKEN
    _left_out_for_good(repo)
    body = repo.owner.body("clinics")
    assert OPENING in body and ALL not in body and SHORT_QUEUE in body


def test_an_older_take_in_restored_in_the_editor_stays_out(repo: Repository) -> None:
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    repo.take_published(apply=True)
    repo.owner_commit("B", ("clinics", QUEUE, SHORT_QUEUE))
    repo.take_published(apply=True)
    repo.owner.save("clinics", restores="clinics:E1")  # the page as it was before A, B kept
    _left_out_for_good(repo)
    body = repo.owner.body("clinics")
    assert OPENING in body and ALL not in body and SHORT_QUEUE in body


def test_an_edit_typed_back_in_the_editor_stays_out(repo: Repository) -> None:
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    repo.take_published(apply=True)
    repo.owner.save("clinics", repo.owner.replaced("clinics", ALL, OPENING))
    _left_out_for_good(repo)
    assert OPENING in repo.owner.body("clinics")


def test_an_edit_the_owner_takes_back_in_the_repository_leaves_the_store(repo: Repository) -> None:
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    repo.take_published(apply=True)
    repo.owner_commit("A out again", ("clinics", ALL, OPENING))
    result = repo.take_published(apply=True)
    page = _clinics(result)
    assert page["status"] == TAKEN and result["problems"] == 0
    assert page["edits"] == [{"old": "כל מרפאות", "new": "מרפאות"}] and OPENING in repo.owner.body("clinics")


def test_an_undone_edit_made_again_after_a_publish_and_a_change_of_the_pipeline_is_taken_in(repo: Repository) -> None:
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    repo.take_published(apply=True)
    _undo_last(repo)
    repo.publish()  # A leaves the site; the index is as it was, so BASE does not move
    repo.owner.save("clinics", repo.owner.replaced("clinics", QUEUE, SHORT_QUEUE))  # the pipeline goes on
    repo.owner_commit("A again", ("clinics", OPENING, ALL))
    result = repo.take_published(apply=True)
    body = repo.owner.body("clinics")
    assert _clinics(result)["status"] == TAKEN and result["problems"] == 0 and ALL in body and SHORT_QUEUE in body


def test_a_taken_sentence_the_pipeline_reworded_is_left_out_and_its_removal_in_the_repository_is_not_placed(
        repo: Repository) -> None:
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    repo.take_published(apply=True)
    repo.owner.save("clinics", repo.owner.replaced("clinics", ALL, "פתיח על כלל המרפאות."))
    result = repo.take_published(apply=True)
    assert _clinics(result)["status"] == LEFT_OUT and result["problems"] == 0
    repo.owner_commit("A out again", ("clinics", ALL, OPENING))
    result = repo.take_published(apply=True)
    assert _clinics(result)["status"] == NOT_PLACED and result["problems"] == 1


@pytest.mark.parametrize("squash", [False, True])
def test_the_routine_goes_on_after_a_publish_when_the_owner_edited_nothing(repo: Repository, squash: bool) -> None:
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    repo.take_published(apply=True)
    repo.publish(squash=squash)
    repo.owner.save("clinics", repo.owner.replaced("clinics", QUEUE, SHORT_QUEUE))  # the pipeline goes on
    repo.build()
    repo.commit("step 12")
    result = repo.take_published(apply=True)
    assert result["stopped"] is False and result["problems"] == 0
    assert repo_edits.check_publish(PUBLISHED, repo.edits(), repo.record) is True


def test_an_owners_anchor_on_a_heading_the_pipeline_renamed_is_said_to_be_lost(repo: Repository) -> None:
    line = next(line for line in repo.docs("clinics").splitlines() if line.startswith("## בדיקות {#"))
    repo.owner_commit("an anchor", ("clinics", line, "## בדיקות {#blood-tests}"))
    repo.owner.save("clinics", repo.owner.replaced("clinics", "## בדיקות", "## בדיקות הדם"))
    result = repo.take_published(apply=True)
    assert _clinics(result)["lost_anchors"] == ["בדיקות {#blood-tests}"] and result["problems"] == 1


def test_an_owners_anchor_that_is_kept_is_not_said_to_be_lost(repo: Repository) -> None:
    line = next(line for line in repo.docs("clinics").splitlines() if line.startswith("## בדיקות {#"))
    repo.owner_commit("an anchor", ("clinics", line, "## בדיקות {#blood-tests}"))
    for _ in range(2):
        result = repo.take_published(apply=True)
        assert _clinics(result)["lost_anchors"] == [] and result["problems"] == 0


def _change_file(repo: Repository, name: str, more: str) -> None:
    path = repo.root / name
    path.write_text(path.read_text(encoding="utf-8") + more, encoding="utf-8")


def test_the_owners_edit_of_the_mkdocs_file_is_a_problem(repo: Repository) -> None:
    with repo.on_main():
        _change_file(repo, "mkdocs.yml", "\n# the owner's line\n")
        repo.commit("the owner edits mkdocs.yml")
    result = repo.take_published(apply=True)
    assert result["other_files"] == ["mkdocs.yml"] and result["problems"] == 1


def test_the_pipelines_own_files_published_without_an_index_change_are_no_problem(repo: Repository) -> None:
    _change_file(repo, "mkdocs.yml", "\n# the pipeline's line\n")
    _change_file(repo, "docs/about.md", "\nשורה של הצינור.\n")
    repo.commit("the pipeline's own change of two files")
    with repo.on_main():  # published as the routine does, the index as it was
        repo.git("merge", "-q", "--no-ff", "--no-commit", PIPELINE, check=False)
        repo.commit("publish")
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    result = repo.take_published(apply=True)
    assert result["base"] == repo.base and result["other_files"] == [] and result["problems"] == 0
    with repo.on_main():
        _change_file(repo, "docs/about.md", "\nשורה של הבעלים.\n")
        repo.commit("the owner edits the about page")
    result = repo.take_published(apply=True)
    assert result["other_files"] == ["docs/about.md"] and result["problems"] == 1


def test_check_publish_wants_the_build_also_when_the_last_run_took_nothing_in(repo: Repository) -> None:
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    repo.take_published(apply=True)
    assert _clinics(repo.take_published(apply=True))["status"] == IN_STORE  # the record is this run's
    assert repo_edits.check_publish(PUBLISHED, repo.edits(), repo.record) is False
    repo.build()
    repo.commit("step 12")
    assert repo_edits.check_publish(PUBLISHED, repo.edits(), repo.record) is True
