"""The owner's edits of the site's own pages taken back, and the parts a take-in could not keep
(``step_12_site.repo_own``): an edit the owner takes back on the published branch leaves the
source, after one take-in or two, after a partial take-in, through a merge or a squash release,
with or without a publish in between; a part not kept is said again on every run until the
published branch no longer holds it; a heading put into the home page's opening is refused.
The repository of ``tests.repo_edits_support``; made-up edits only, no model, no network."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from step_12_site import repo_edits
from step_12_site.info_pages import ABOUT_FILE, HOME_FILE, SOURCES
from step_12_site.repo_own import IN_SOURCE
from step_12_site.repo_take import NOT_PLACED, TAKEN, UP_TO_DATE
from tests.editor_support import Owner
from tests.repo_edits_support import OPENING, PUBLISHED, Repository, clock, page_of

WHO, WHO_EDITED = "הדף הזה מיועד למי שרוצה", "הדף הזה מיועד לכל מי שרוצה"
LOOP, LOOP_EDITED = "בין השלבים יש כלי בדיקה", "בין השלבים יש כמה כלי בדיקה"
PRIVACY, PRIVACY_EDITED = "מספרי טלפון וכתובות", "מספרי טלפון, וכתובות"
HOME_ASK = "רוצים לדעת איך זה עובד?"


@pytest.fixture()
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Repository:
    monkeypatch.setattr("step_12_site.index.utc_now_z", clock())
    return Repository(Owner(tmp_path), tmp_path)


def _source(repo: Repository, docs_file: str = ABOUT_FILE) -> str:
    return (repo.root / SOURCES[docs_file]).read_text(encoding="utf-8")


def _change_source(repo: Repository, old: str, new: str) -> None:
    path = repo.root / SOURCES[ABOUT_FILE]
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, old
    path.write_text(text.replace(old, new), encoding="utf-8")


def _about(result: dict[str, Any]) -> dict[str, Any]:
    return page_of(result, "about")


def _built(repo: Repository, message: str = "step 12") -> None:
    repo.build()
    repo.commit(message)


def _check(repo: Repository, code: str = "") -> bool:
    return repo_edits.check_publish(PUBLISHED, repo.edits(), repo.record, code)


def _number(repo: Repository) -> tuple[str, str]:
    """A counted sentence of the about page as built, and the same with its number changed."""
    counted = next(line.strip() for line in repo.docs("about").splitlines() if line.strip().startswith("הצ'אט כלל "))
    number = counted.split()[2]
    return f"הצ'אט כלל {number} הודעות", f"הצ'אט כלל {number}0 הודעות"


@pytest.mark.parametrize("between", ["nothing", "step 12", "a publish"])
def test_the_owner_taking_back_the_second_of_two_edits_takes_it_out_of_the_source(
        repo: Repository, between: str) -> None:
    repo.owner_commit("A", ("about", WHO, WHO_EDITED))
    repo.take_published(apply=True)
    _built(repo)
    repo.owner_commit("B", ("about", LOOP, LOOP_EDITED))
    repo.take_published(apply=True)
    if between == "nothing":
        repo.commit("the take-in, not built")
    else:
        _built(repo)
    if between == "a publish":
        repo.publish()
        assert repo.take_published(apply=True)["problems"] == 0
    repo.owner_commit("B taken back", ("about", LOOP_EDITED, LOOP))
    result = repo.take_published(apply=True)
    assert _about(result)["status"] == TAKEN and result["problems"] == 0
    assert WHO_EDITED in _source(repo) and LOOP_EDITED not in _source(repo)
    _built(repo)
    assert _check(repo) is True and LOOP_EDITED not in repo.docs("about")


@pytest.mark.parametrize("squash", [True, False])
@pytest.mark.parametrize("publish", [True, False])
def test_an_edit_taken_back_leaves_the_source_after_a_squash_or_a_merge_release(
        repo: Repository, squash: bool, publish: bool) -> None:
    _change_source(repo, PRIVACY, PRIVACY_EDITED)
    repo.owner.save("clinics", repo.owner.replaced("clinics", OPENING, "פתיח חדש על מרפאות."))
    _built(repo, "the pipeline rewords")
    repo.publish(squash=squash)  # the index changed: BASE is this release
    repo.owner_commit("A", ("about", WHO, WHO_EDITED))
    assert _about(repo.take_published(apply=True))["status"] == TAKEN
    _built(repo)
    if publish:
        repo.publish(squash=squash)
    repo.owner_commit("A taken back", ("about", WHO_EDITED, WHO))
    result = repo.take_published(apply=True)
    assert result["problems"] == 0 and WHO_EDITED not in _source(repo) and PRIVACY_EDITED in _source(repo)


@pytest.mark.parametrize("back", ["everything", "the word only"])
def test_after_a_partial_take_in_what_the_owner_takes_back_leaves_the_source(repo: Repository, back: str) -> None:
    counted, changed = _number(repo)
    repo.owner_commit("a word and a number", ("about", WHO, WHO_EDITED), ("about", counted, changed))
    assert repo.take_published(apply=True)["problems"] == 1
    _built(repo)
    taken_back = [("about", WHO_EDITED, WHO), *([("about", changed, counted)] if back == "everything" else [])]
    repo.owner_commit("taken back", *taken_back)
    result = repo.take_published(apply=True)
    assert WHO_EDITED not in _source(repo) and _about(result)["status"] == TAKEN
    assert result["problems"] == (0 if back == "everything" else 1)
    assert [changed.split()[2] in undone for undone in _about(result)["undone"]] == ([] if back == "everything" else [True])


def test_a_part_not_kept_is_said_again_on_every_run_until_a_publish_removes_it(repo: Repository) -> None:
    counted, changed = _number(repo)
    repo.owner_commit("a word and a number", ("about", WHO, WHO_EDITED), ("about", counted, changed))
    first = repo.take_published(apply=True)
    for _ in range(2):
        again = repo.take_published(apply=True)
        assert _about(again)["status"] == IN_SOURCE and again["problems"] == first["problems"] == 1
        assert _about(again)["undone"] == _about(first)["undone"]
    _built(repo)
    assert _check(repo) is False and _check(repo, again["accept"]) is True
    repo.publish()  # the publisher lost the number on the site: nothing of it is left to say
    after = repo.take_published(apply=True)
    assert after["problems"] == 0 and _source(repo).count(WHO_EDITED) == 1
    repo.owner_commit("B", ("about", LOOP, LOOP_EDITED))
    later = repo.take_published(apply=True)
    assert later["problems"] == 0 and _source(repo).count(WHO_EDITED) == 1 and LOOP_EDITED in _source(repo)


def test_the_source_changed_again_after_an_index_less_publish_is_no_conflict(repo: Repository) -> None:
    repo.owner_commit("A", ("about", WHO, WHO_EDITED))
    repo.take_published(apply=True)
    _change_source(repo, LOOP, LOOP_EDITED)
    _built(repo)
    repo.publish()  # A and the pipeline's change published, the index as it was
    _change_source(repo, LOOP_EDITED, "בין השלבים יש כלים לבדיקה")
    repo.commit("the pipeline's branch rewords it again")
    result = repo.take_published(apply=True)
    assert _about(result)["status"] == UP_TO_DATE and result["problems"] == 0
    assert "בין השלבים יש כלים לבדיקה" in _source(repo) and WHO_EDITED in _source(repo)


def test_a_heading_put_into_the_home_page_s_opening_is_refused_whole(repo: Repository,
                                                                     caplog: pytest.LogCaptureFixture) -> None:
    before = _source(repo, HOME_FILE)
    repo.owner_commit("a heading in the opening", ("index", HOME_ASK, f"{HOME_ASK}\n\n## הערה\n\nטקסט חדש של הבעלים."))
    result = repo.take_published(apply=True)
    home = page_of(result, "index")
    assert home["status"] == NOT_PLACED and "heading" in home["reasons"][0] and result["problems"] >= 1
    assert _source(repo, HOME_FILE) == before
    assert "the plan's tree" in caplog.text and "unless it is made in" not in caplog.text


def _a_then_b(repo: Repository) -> None:
    """A, then B, each taken in, built and committed."""
    for old, new in ((WHO, WHO_EDITED), (LOOP, LOOP_EDITED)):
        repo.owner_commit("an edit", ("about", old, new))
        repo.take_published(apply=True)
        _built(repo)


@pytest.mark.parametrize("words", ["the same", "others"])
def test_taking_back_an_edit_whose_words_the_pipeline_changed_too_is_not_placed(repo: Repository, words: str) -> None:
    """THEIRS is then byte for byte what the pipeline's branch built before B's take-in: the
    owner went back, it is no publish of the pipeline's."""
    _a_then_b(repo)
    if words == "the same":
        _change_source(repo, "יש כמה כלי בדיקה", "יש כמה כלים לבדיקה")
    else:
        _change_source(repo, PRIVACY, PRIVACY_EDITED)
    repo.commit("the pipeline's branch rewords")
    repo.owner_commit("B taken back", ("about", LOOP_EDITED, LOOP))
    result = repo.take_published(apply=True)
    if words == "the same":
        assert _about(result)["status"] == NOT_PLACED and result["problems"] == 1
    else:
        assert result["problems"] == 0 and LOOP_EDITED not in _source(repo) and PRIVACY_EDITED in _source(repo)


@pytest.mark.parametrize("squash", [True, False])
def test_an_index_less_publish_of_a_build_made_after_the_take_in_is_the_pipelines(repo: Repository,
                                                                                  squash: bool) -> None:
    repo.owner_commit("A", ("about", WHO, WHO_EDITED))
    repo.take_published(apply=True)
    _change_source(repo, LOOP, LOOP_EDITED)
    _built(repo)
    repo.publish(squash=squash)
    _change_source(repo, LOOP_EDITED, "בין השלבים יש כלים לבדיקה")
    repo.commit("the pipeline's branch rewords it again")
    result = repo.take_published(apply=True)
    assert _about(result)["status"] == UP_TO_DATE and result["problems"] == 0
    assert "בין השלבים יש כלים לבדיקה" in _source(repo) and WHO_EDITED in _source(repo)


def test_a_run_with_a_base_given_by_hand_keeps_the_record_of_the_default_base(repo: Repository) -> None:
    _a_then_b(repo)
    repo.take(PUBLISHED, apply=True, base=repo.git("rev-parse", f"{PUBLISHED}~1").strip())  # THEIRS' commit of A
    repo.owner_commit("B taken back", ("about", LOOP_EDITED, LOOP))
    result = repo.take_published(apply=True)
    assert _about(result)["status"] == TAKEN and LOOP_EDITED not in _source(repo) and WHO_EDITED in _source(repo)


def test_a_run_with_a_base_given_by_hand_finds_its_own_record_again(repo: Repository) -> None:
    repo.owner_commit("A", ("about", WHO, WHO_EDITED))
    repo.take_published(apply=True)
    _built(repo)
    by_hand = repo.owner_commit("B", ("about", LOOP, LOOP_EDITED))
    repo.owner_commit("C", ("about", PRIVACY, PRIVACY_EDITED))
    assert _about(repo.take(PUBLISHED, apply=True, base=by_hand))["status"] == TAKEN  # C, from B's commit
    _built(repo)
    assert repo.take_published(apply=True)["problems"] == 0  # the default BASE: B and C are in
    _built(repo)
    repo.owner_commit("C taken back", ("about", PRIVACY_EDITED, PRIVACY))
    result = repo.take(PUBLISHED, apply=True, base=by_hand)
    assert _about(result)["status"] == TAKEN and PRIVACY_EDITED not in _source(repo) and LOOP_EDITED in _source(repo)
