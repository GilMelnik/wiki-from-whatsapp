"""BASE is the pipeline's last publish, found by the build stamp (``step_12_site.build_stamp``,
``step_12_site.repo_edits``): also a publish that changed no wiki page moves it, so whatever
differs between BASE and THEIRS is the owner's. An own page's edit taken back after two
releases, the pipeline's change taken back by the owner after a publish that left the index
alone, and a wiki page's edit undone in the Editor after such a publish. The repository of
``tests.repo_edits_support``; made-up edits only, no model, no network."""

from __future__ import annotations

from pathlib import Path

import pytest

from page_engine.fixes.fixes_file import read_fixes
from step_12_site.info_pages import ABOUT_FILE, SOURCES
from step_12_site.repo_take import TAKEN
from tests.editor_support import Owner
from tests.repo_edits_support import OPENING, Repository, clock, page_of

WHO, WHO_EDITED = "הדף הזה מיועד למי שרוצה", "הדף הזה מיועד לכל מי שרוצה"
PRIVACY, PRIVACY_EDITED = "מספרי טלפון וכתובות", "מספרי טלפון, וכתובות"
ALL = "פתיח על כל מרפאות."
QUEUE, SHORT_QUEUE = "משפט על תורים.", "משפט קצר על תורים."


@pytest.fixture()
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Repository:
    monkeypatch.setattr("step_12_site.index.utc_now_z", clock())
    return Repository(Owner(tmp_path), tmp_path)


def _source(repo: Repository) -> str:
    return (repo.root / SOURCES[ABOUT_FILE]).read_text(encoding="utf-8")


def _change_source(repo: Repository, old: str, new: str) -> None:
    path = repo.root / SOURCES[ABOUT_FILE]
    path.write_text(_source(repo).replace(old, new), encoding="utf-8")


def _routine(repo: Repository) -> dict:
    """Step 1 and 2 of the routine: take in, build, commit."""
    result = repo.take_published(apply=True)
    repo.build()
    repo.commit("step 12")
    return result


@pytest.mark.parametrize("squash", [True, False])
def test_an_edit_taken_back_after_two_releases_that_changed_the_index_leaves_the_source(
        repo: Repository, squash: bool) -> None:
    _change_source(repo, PRIVACY, PRIVACY_EDITED)
    repo.owner.save("clinics", repo.owner.replaced("clinics", OPENING, "פתיח ראשון על מרפאות."))
    repo.publish(squash=squash)
    _routine(repo)
    repo.owner_commit("A", ("about", WHO, WHO_EDITED))
    _routine(repo)
    repo.owner.save("clinics", repo.owner.replaced("clinics", "פתיח ראשון על מרפאות.", "פתיח שני על מרפאות."))
    repo.publish(squash=squash)
    _routine(repo)
    repo.owner_commit("A taken back", ("about", WHO_EDITED, WHO))
    result = _routine(repo)
    assert page_of(result, "about")["status"] == TAKEN and result["problems"] == 0
    assert WHO_EDITED not in _source(repo) and PRIVACY_EDITED in _source(repo)


@pytest.mark.parametrize("squash", [True, False])
@pytest.mark.parametrize("taken_before", [True, False])
def test_the_owner_taking_back_the_pipelines_change_after_an_index_less_publish_leaves_the_source(
        repo: Repository, squash: bool, taken_before: bool) -> None:
    if taken_before:
        repo.owner_commit("A", ("about", WHO, WHO_EDITED))
        _routine(repo)
    _change_source(repo, PRIVACY, PRIVACY_EDITED)
    repo.publish(squash=squash)  # only the about page changed: the index as it was, the stamp moved
    _routine(repo)
    repo.owner_commit("the pipeline's change taken back", ("about", PRIVACY_EDITED, PRIVACY))
    result = _routine(repo)
    assert page_of(result, "about")["status"] == TAKEN and result["problems"] == 0
    assert PRIVACY_EDITED not in _source(repo) and (WHO_EDITED in _source(repo)) == taken_before


def test_a_wiki_edit_undone_in_the_editor_after_an_index_less_publish_stays_out(repo: Repository) -> None:
    repo.owner_commit("A", ("clinics", OPENING, ALL))
    _routine(repo)
    repo.publish()
    _change_source(repo, PRIVACY, PRIVACY_EDITED)
    repo.publish()  # only the about page changed: BASE moves to this publish
    repo.owner.store.undo(read_fixes(repo.owner.ws.fixes_path)["accepts"][-1]["id"])
    repo.owner_commit("B", ("clinics", QUEUE, SHORT_QUEUE))
    result = _routine(repo)
    assert page_of(result, "clinics")["status"] == TAKEN and result["problems"] == 0
    body = repo.owner.body("clinics")
    assert ALL not in body and OPENING in body and SHORT_QUEUE in body
    assert repo.take_published(apply=True)["problems"] == 0 and repo.owner.body("clinics") == body
