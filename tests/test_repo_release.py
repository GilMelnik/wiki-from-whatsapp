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


def test_an_edit_undone_in_the_editor_is_left_out_until_a_newer_edit_says_why_not(repo: Repository) -> None:
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    repo.take_published(apply=True)
    repo.owner.store.undo(read_fixes(repo.owner.ws.fixes_path)["accepts"][-1]["id"])
    files = repo.owner.files_now()
    page = _clinics(repo.take_published(apply=True))
    assert page["status"] == LEFT_OUT and "undone in the Editor" in page["reasons"][0]
    assert repo.owner.files_now() == files and OPENING in repo.owner.body("clinics")
    repo.owner_commit("B", ("clinics", QUEUE, SHORT_QUEUE))
    result = repo.take_published(apply=True)
    page = _clinics(result)
    assert page["status"] == NOT_PLACED and "newer edit" in page["reasons"][0] and "Editor" in page["reasons"][0]
    assert repo.owner.files_now() == files and result["problems"] == 1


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
    assert repo.take_published()["stopped"] is True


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
