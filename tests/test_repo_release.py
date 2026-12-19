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
    assert "changed docs/build_stamp.json" in caplog.messages[0]
    assert caplog.messages[1].startswith(f"THEIRS: {repo.base[:7]}") and "nothing to compare" in caplog.messages[2]
    repo.edit("clinics", QUEUE, SHORT_QUEUE)
    repo.commit("an unpublished build of the pipeline")
    assert repo.take_published()["stopped"] is False  # a BASE found by itself: the last publish, no edit since
    assert repo.take(PUBLISHED, base=PUBLISHED)["stopped"] is True  # a BASE given that is THEIRS


def test_a_hand_edit_of_the_stamp_on_the_published_branch_stops_the_run(repo: Repository,
                                                                       caplog: pytest.LogCaptureFixture) -> None:
    with repo.on_main():
        stamp = repo.root / "docs" / "build_stamp.json"
        stamp.write_text(stamp.read_text(encoding="utf-8").replace('"built_at"', '"built_at" ', 1), encoding="utf-8")
        repo.commit("the stamp by hand")
    result = repo.take_published(apply=True)
    assert result["stopped"] is True and result["base"] is None
    assert any("--base" in message and "hand edit" in message for message in caplog.messages)


def test_a_hand_edit_of_the_index_on_the_published_branch_is_another_file(repo: Repository) -> None:
    with repo.on_main():
        index = repo.root / "docs" / "wiki_index.json"
        index.write_text(index.read_text(encoding="utf-8").replace("כותרת clinics", "כותרת אחרת", 1), encoding="utf-8")
        repo.commit("the index by hand")
    result = repo.take_published(apply=True)
    assert result["stopped"] is False and result["other_files"] == ["docs/wiki_index.json"] and result["problems"] == 1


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


def test_a_left_out_page_says_that_the_stores_text_is_published(repo: Repository,
                                                               caplog: pytest.LogCaptureFixture) -> None:
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    repo.take_published(apply=True)
    repo.owner.save("clinics", repo.owner.replaced("clinics", ALL, "פתיח על כלל המרפאות."))
    caplog.clear()
    assert _clinics(repo.take_published(apply=True))["status"] == LEFT_OUT
    assert any("puts the store's text on the site" in message for message in caplog.messages)
    assert not any("takes this edit off the site" in message for message in caplog.messages)


def test_a_given_base_between_default_runs_does_not_bring_an_undone_edit_back(repo: Repository) -> None:
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    repo.take_published(apply=True)
    _undo_last(repo)
    first = repo.git("rev-parse", PUBLISHED).strip()
    repo.owner_commit("B", ("clinics", QUEUE, SHORT_QUEUE))
    assert _clinics(repo.take(PUBLISHED, apply=True, base=first))["status"] == TAKEN  # a BASE given by hand
    _left_out_for_good(repo)
    body = repo.owner.body("clinics")
    assert OPENING in body and ALL not in body and SHORT_QUEUE in body
