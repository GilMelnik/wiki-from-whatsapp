"""What the publish would undo, and the check right before it (``step_12_site.repo_edits``):
the problems a run counts (a page gone, front matter, the owner's anchors, the other files),
``--check-publish`` and its record, in the repository of ``tests.repo_edits_support`` with a
pipeline branch and a published branch. No model, no network."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from step_12_site import repo_edits
from step_12_site.repo_take import GONE, IN_STORE, TAKEN, UP_TO_DATE
from tests.editor_support import Owner
from tests.repo_edits_support import OPENING, PIPELINE, PUBLISHED, PUBLISHED_PATHS, Repository, clock, page_of
from utils.json_io import read_json_file, write_json_file
from utils.paths import resolve

ALL = "פתיח על כל מרפאות."
QUEUE, SHORT_QUEUE = "משפט על תורים.", "משפט קצר על תורים."


@pytest.fixture()
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Repository:
    monkeypatch.setattr("step_12_site.index.utc_now_z", clock())
    return Repository(Owner(tmp_path), tmp_path)


def _clinics(result: dict) -> dict:
    return page_of(result, "clinics")


def _change_file(repo: Repository, name: str, more: str) -> None:
    path = repo.root / name
    path.write_text(path.read_text(encoding="utf-8") + more, encoding="utf-8")


def _raw_publish(repo: Repository) -> None:
    """``v2`` as it is committed, published as the routine does (no build)."""
    with repo.on_main():
        repo.git("merge", "-q", "--no-ff", "--no-commit", PIPELINE, check=False)
        repo.git("rm", "-r", "-q", "-f", "--ignore-unmatch", "docs", "mkdocs.yml")
        repo.git("checkout", PIPELINE, "--", *PUBLISHED_PATHS)
        repo.commit("publish")


def _built(repo: Repository) -> None:
    repo.build()
    repo.commit("step 12")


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


@pytest.mark.parametrize("change", ["gone", "other", "front matter"])
def test_what_the_publish_would_undo_on_the_site_is_a_problem(repo: Repository, change: str) -> None:
    with repo.on_main():
        if change == "gone":
            repo.git("rm", "-q", "docs/costs.md")
        elif change == "other":
            (repo.root / "docs" / "labels" / "usa.md").write_text(
                (repo.root / "docs" / "labels" / "usa.md").read_text(encoding="utf-8") + "\nשורה של הבעלים.\n", encoding="utf-8")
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


def test_the_owners_edit_of_the_mkdocs_file_is_a_problem(repo: Repository) -> None:
    with repo.on_main():
        _change_file(repo, "mkdocs.yml", "\n# the owner's line\n")
        repo.commit("the owner edits mkdocs.yml")
    result = repo.take_published(apply=True)
    assert result["other_files"] == ["mkdocs.yml"] and result["problems"] == 1


def test_the_pipelines_own_files_published_without_an_index_change_are_no_problem(repo: Repository) -> None:
    _change_file(repo, "mkdocs.yml", "\n# the pipeline's line\n")
    _change_file(repo, "docs/labels/usa.md", "\nשורה של הצינור.\n")
    repo.restamp()
    repo.commit("the pipeline's own change of two files")
    with repo.on_main():  # published, the index as it was; the stamp moved: BASE is this publish
        repo.git("merge", "-q", "--no-ff", "--no-commit", PIPELINE, check=False)
        repo.commit("publish")
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    result = repo.take_published(apply=True)
    assert result["base"] != repo.base and result["other_files"] == [] and result["problems"] == 0
    with repo.on_main():
        _change_file(repo, "docs/labels/usa.md", "\nשורה של הבעלים.\n")
        repo.commit("the owner edits a label page")
    result = repo.take_published(apply=True)
    assert result["other_files"] == ["docs/labels/usa.md"] and result["problems"] == 1


def test_the_owner_putting_a_file_back_after_a_publish_that_left_the_index_alone_is_seen(repo: Repository) -> None:
    """127c's "known and accepted" limit (sixth review) is gone: BASE is this publish."""
    _change_file(repo, "docs/labels/usa.md", "\nשורה של הצינור.\n")
    repo.restamp()
    repo.commit("the pipeline's own change of a label page")
    _raw_publish(repo)
    with repo.on_main():
        repo.git("checkout", f"{PUBLISHED}~1", "--", "docs/labels/usa.md")  # the page as before
        repo.commit("the owner puts the label page back")
    result = repo.take_published(apply=True)
    assert result["other_files"] == ["docs/labels/usa.md"] and result["problems"] == 1


def test_check_publish_wants_the_build_also_when_the_last_run_took_nothing_in(repo: Repository) -> None:
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    repo.take_published(apply=True)
    assert _clinics(repo.take_published(apply=True))["status"] == IN_STORE  # the record is this run's
    assert repo_edits.check_publish(PUBLISHED, repo.edits(), repo.record) is False
    repo.build()
    repo.commit("step 12")
    assert repo_edits.check_publish(PUBLISHED, repo.edits(), repo.record) is True


def test_a_front_matter_change_made_in_the_plan_too_is_no_problem_any_more(repo: Repository) -> None:
    title = repo.owner.page("clinics")["front_matter"]["title"]
    with repo.on_main():
        repo.edit("clinics", f"title: {title}\n", "title: כותרת חדשה\n", front_matter=True)
        repo.commit("a new title")
    assert repo.take_published(apply=True)["problems"] == 1
    front_matter = {**repo.owner.page("clinics")["front_matter"], "title": "כותרת חדשה"}
    repo.owner.set_page("clinics", front_matter=front_matter)  # made where the pipeline takes it from
    _built(repo)
    result = repo.take_published(apply=True)
    assert _clinics(result)["front_matter"] == [] and result["problems"] == 0
    assert repo_edits.check_publish(PUBLISHED, repo.edits(), repo.record) is True


def test_check_publish_passes_with_the_code_of_the_accepted_problems(repo: Repository,
                                                                    caplog: pytest.LogCaptureFixture) -> None:
    with repo.on_main():
        _change_file(repo, "mkdocs.yml", "\n# the owner's line\n")
        repo.commit("the owner edits mkdocs.yml")
    with caplog.at_level(logging.INFO):
        first = repo.take_published(apply=True)
    assert first["problems"] == 1 and f"--accepted {first['accept']}" in caplog.messages[-1]

    def check(accepted: str) -> bool:
        return repo_edits.check_publish(PUBLISHED, repo.edits(), repo.record, accepted)

    assert check("") is False and first["accept"] not in caplog.messages[-1]  # the code is in the run's log only
    assert check("12345678") is False and "not the code of that run" in caplog.messages[-1]
    assert check(first["accept"]) is True
    with repo.on_main():  # that problem is settled and another one comes up: one problem again
        repo.git("revert", "--no-edit", "HEAD")
        _change_file(repo, "docs/labels/usa.md", "\nשורה של הבעלים.\n")
        repo.commit("the owner edits a label page")
    second = repo.take_published(apply=True)
    assert second["problems"] == 1 and second["accept"] != first["accept"]
    assert check(first["accept"]) is False and check(second["accept"]) is True


def test_a_publish_the_owner_reverted_stops_the_run(repo: Repository, caplog: pytest.LogCaptureFixture) -> None:
    repo.owner.save("clinics", repo.owner.replaced("clinics", QUEUE, SHORT_QUEUE))  # the pipeline's change
    published = repo.publish()
    with repo.on_main():
        repo.git("revert", "--no-edit", "-m", "1", published)
        reverted = repo.git("rev-parse", "HEAD").strip()
    result = repo.take_published(apply=True)
    assert result["stopped"] is True and result["base"] is None
    assert any("revert" in message and "--base" in message for message in caplog.messages)
    assert repo_edits.check_publish(PUBLISHED, repo.edits(), repo.record) is False
    repo.owner_commit("the owner's edit in between", ("clinics", OPENING, ALL))
    with repo.on_main():
        repo.git("revert", "--no-edit", reverted)  # the publish's own index, and its stamp, are back
    result = repo.take_published(apply=True)
    assert result["stopped"] is True and result["base"] is None
    assert repo_edits.check_publish(PUBLISHED, repo.edits(), repo.record) is False


def test_the_pipelines_own_file_published_without_an_index_change_and_changed_again_is_no_problem(
        repo: Repository) -> None:
    _change_file(repo, "docs/labels/usa.md", "\nשורה חדשה של הצינור.\n")
    _change_file(repo, "mkdocs.yml", "\n# the pipeline's line\n")
    repo.restamp()
    repo.commit("the pipeline's own change of two files")
    _raw_publish(repo)  # the index as it was; the stamp moved: BASE is this publish
    _change_file(repo, "docs/labels/usa.md", "\nעוד שורה של הצינור.\n")
    _change_file(repo, "mkdocs.yml", "\n# another line of the pipeline\n")
    repo.restamp()
    repo.commit("the pipeline changes them again")
    result = repo.take_published(apply=True)
    assert result["base"] != repo.base and result["other_files"] == [] and result["problems"] == 0
    assert repo_edits.check_publish(PUBLISHED, repo.edits(), repo.record) is True
    with repo.on_main():
        _change_file(repo, "docs/labels/usa.md", "\nשורה של הבעלים.\n")
        repo.commit("the owner edits a label page")
    assert repo.take_published(apply=True)["other_files"] == ["docs/labels/usa.md"]


def test_a_page_gone_from_the_published_branch_and_from_the_plan_is_no_problem(repo: Repository) -> None:
    with repo.on_main():
        repo.git("rm", "-q", "docs/costs.md")
        repo.commit("the owner deletes a page's file")
    result = repo.take_published(apply=True)
    assert page_of(result, "costs")["status"] == GONE and result["problems"] == 1
    workspace = repo.owner.ws  # the page is removed where the pipeline takes it from
    plan = workspace.plan()
    del plan["pages"]["costs"]
    for stage in plan["tree"]:
        for group in stage["children"]:
            group["children"] = [child for child in group["children"] if child["id"] != "costs"]
    workspace.write_plan(plan)
    payload = read_json_file(resolve(workspace.artifact))
    del payload["pages"]["costs"]
    write_json_file(payload, workspace.artifact.edited)
    result = repo.take_published(apply=True)
    assert page_of(result, "costs")["status"] == UP_TO_DATE and result["problems"] == 0
    _built(repo)
    assert repo_edits.check_publish(PUBLISHED, repo.edits(), repo.record) is True


def test_a_published_branch_the_pipeline_never_published_to_has_nothing_to_take_in(
        repo: Repository, caplog: pytest.LogCaptureFixture) -> None:
    repo.git("checkout", "-q", "--orphan", "old")  # a published branch that never held the index
    repo.git("rm", "-r", "-q", "-f", ".")
    (repo.root / "docs").mkdir(exist_ok=True)
    (repo.root / "docs" / "old.md").write_text("# an older site\n", encoding="utf-8")
    repo.commit("the old site")
    repo.git("branch", "-f", PUBLISHED, "old")
    repo.git("checkout", "-q", PIPELINE)
    with caplog.at_level(logging.INFO):
        result = repo.take_published(apply=True)
    assert result["base"] is None and result["stopped"] is False
    assert result["pages"] == [] and result["problems"] == 0
    assert any("has not published there yet" in message for message in caplog.messages)
    assert repo_edits.check_publish(PUBLISHED, repo.edits(), repo.record) is True
    with repo.on_main():  # the owner pushes before the first publish
        (repo.root / "docs" / "old.md").write_text("# an older site, edited\n", encoding="utf-8")
        repo.commit("the owner's edit")
    assert repo_edits.check_publish(PUBLISHED, repo.edits(), repo.record) is False


def test_check_publish_wants_a_build_stamp_at_head(repo: Repository, caplog: pytest.LogCaptureFixture) -> None:
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    repo.take_published(apply=True)
    _built(repo)
    repo.git("rm", "-q", "docs/build_stamp.json")
    repo.commit("the stamp is gone from the pipeline's branch")
    assert repo_edits.check_publish(PUBLISHED, repo.edits(), repo.record) is False
    assert "holds no docs/build_stamp.json" in caplog.messages[-1]
