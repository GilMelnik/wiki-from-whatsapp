"""The owner's edits of the site's own pages made in the git repository
(``step_12_site.repo_own`` through ``step_12_site.repo_edits``): taken into the md sources, so
the next step 12 writes them again; what cannot be kept is a problem. Each scenario runs in the
repository of ``tests.repo_edits_support`` (a pipeline branch, a published branch), through a
publish where it matters. Made-up edits only; no model, no network."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest

from step_12_site import repo_edits
from step_12_site.info_pages import ABOUT_FILE, HOME_FILE, SOURCES, TERMS_FILE
from step_12_site.repo_own import IN_SOURCE, own_text
from step_12_site.repo_take import LEFT_OUT, NOT_PLACED, TAKEN, WOULD_TAKE
from tests.editor_support import Owner
from tests.repo_edits_support import PIPELINE, PUBLISHED, Repository, clock, page_of
from utils.config import section

AGENT = section("site")["agent_markdown"]
WHO, WHO_EDITED = "הדף הזה מיועד למי שרוצה", "הדף הזה מיועד לכל מי שרוצה"
LOOP, LOOP_EDITED = "בין השלבים יש כלי בדיקה", "בין השלבים יש כמה כלי בדיקה"
HOME_ASK, HOME_ASK_EDITED = "רוצים לדעת איך זה עובד?", "רוצים לדעת עוד?"
TITLE, TITLE_EDITED = "title: אודות - כך נוצר הוויקי הזה", "title: אודות הוויקי"


@pytest.fixture()
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Repository:
    monkeypatch.setattr("step_12_site.index.utc_now_z", clock())
    return Repository(Owner(tmp_path), tmp_path)


def _source(repo: Repository, docs_file: str) -> Path:
    return repo.root / SOURCES[docs_file]


def _change_source(repo: Repository, docs_file: str, old: str, new: str) -> None:
    path = _source(repo, docs_file)
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, old
    path.write_text(text.replace(old, new), encoding="utf-8")


def _text(repo: Repository, docs_file: str, ref: str | None = None) -> str:
    """The page's text compared, of its docs file in the working tree (or at ``ref``)."""
    file = (repo.git("show", f"{ref}:docs/{docs_file}") if ref
            else (repo.root / "docs" / docs_file).read_text(encoding="utf-8"))
    return own_text(docs_file, file)


def _own(result: dict[str, Any], docs_file: str) -> dict[str, Any]:
    return page_of(result, docs_file.removesuffix(".md"))


def _check(repo: Repository) -> bool:
    return repo_edits.check_publish(PUBLISHED, repo.edits(), repo.record)


def test_an_edit_of_the_about_text_is_taken_into_the_source_and_built(repo: Repository) -> None:
    repo.owner_commit("the owner rewords the about page", ("about", WHO, WHO_EDITED))
    before = _source(repo, ABOUT_FILE).read_text(encoding="utf-8")
    dry = repo.take_published()
    assert _own(dry, ABOUT_FILE)["status"] == WOULD_TAKE and dry["problems"] == 0
    assert _source(repo, ABOUT_FILE).read_text(encoding="utf-8") == before  # a dry run writes nothing
    result = repo.take_published(apply=True)
    about = _own(result, ABOUT_FILE)
    assert (about["status"], about["save"], result["problems"]) == (TAKEN, SOURCES[ABOUT_FILE], 0)
    assert about["edits"] and all(WHO_EDITED.split()[-2] in edit["new"] for edit in about["edits"])
    assert _source(repo, ABOUT_FILE).read_text(encoding="utf-8") == before.replace(WHO, WHO_EDITED)
    repo.build()
    assert _text(repo, ABOUT_FILE) == _text(repo, ABOUT_FILE, PUBLISHED)  # step 12 writes THEIRS' text
    assert WHO_EDITED in (repo.root / "docs" / AGENT["dir"] / "about" / AGENT["twin_file"]).read_text(encoding="utf-8")
    assert _own(repo.take_published(), ABOUT_FILE)["status"] == IN_SOURCE  # a second run: already in
    repo.commit("step 12")
    assert _check(repo) is True
    repo.publish()
    after = repo.take_published(apply=True)
    assert after["base"] != repo.base and after["problems"] == 0  # the index did not change, the stamp did
    assert "about" not in [page["page_id"] for page in after["pages"]]  # BASE is the publish: nothing changed
    assert _source(repo, ABOUT_FILE).read_text(encoding="utf-8").count(WHO_EDITED) == 1


def test_an_edit_of_a_number_is_not_kept_and_the_page_s_other_edits_are(repo: Repository,
                                                                       caplog: pytest.LogCaptureFixture) -> None:
    counted = next(line.strip() for line in repo.docs("about").splitlines() if line.strip().startswith("הצ'אט כלל "))
    number = counted.split()[2]
    repo.owner_commit("a number and a word", ("about", WHO, WHO_EDITED),
                      ("about", f"הצ'אט כלל {number} הודעות", f"הצ'אט כלל {number}0 הודעות"))
    with caplog.at_level(logging.WARNING):
        result = repo.take_published(apply=True)
    about = _own(result, ABOUT_FILE)
    assert about["status"] == TAKEN and result["problems"] == 1
    [undone] = about["undone"]
    assert f"{number}0" in undone and "not kept" in undone and "the next publish undoes it" in caplog.text
    source = _source(repo, ABOUT_FILE).read_text(encoding="utf-8")
    assert WHO_EDITED in source and "הצ'אט כלל {messages} הודעות" in source
    repo.build()
    assert WHO_EDITED in repo.docs("about") and counted in repo.docs("about")  # the count is the build's
    assert repo.take_published(apply=True)["problems"] == 1  # still undone on the site: still a problem


def test_the_home_page_s_opening_is_taken_in_and_its_tree_is_a_problem(repo: Repository) -> None:
    tree = repo.docs("index").split("\n## ", 1)[1].splitlines()
    words = next(line for line in tree[1:] if line.strip() and repo.docs("index").count(line) == 1)  # a description
    repo.owner_commit("the owner edits the home page", ("index", HOME_ASK, HOME_ASK_EDITED),
                      ("index", words, f"{words} ועוד"))
    result = repo.take_published(apply=True)
    home = _own(result, HOME_FILE)
    assert home["status"] == TAKEN and result["problems"] == 1
    [undone] = home["undone"]
    assert "the plan's tree" in undone and "the Plan tool" in undone
    assert HOME_ASK_EDITED in _source(repo, HOME_FILE).read_text(encoding="utf-8")
    repo.build()
    assert _text(repo, HOME_FILE) == _text(repo, HOME_FILE, PUBLISHED)  # the opening as the owner wrote it
    assert f"{words} ועוד" not in repo.docs("index")  # the tree is the plan's
    assert HOME_ASK_EDITED in (repo.root / "docs" / AGENT["dir"] / AGENT["twin_file"]).read_text(encoding="utf-8")


def test_an_anchor_the_owner_gives_a_heading_is_kept_and_a_stray_placeholder_is_not(repo: Repository) -> None:
    heading = next(line for line in repo.docs("about").splitlines() if line.startswith("## עקרונות {#"))
    repo.owner_commit("an anchor", ("about", heading, "## עקרונות {#principles}"))
    result = repo.take_published(apply=True)
    about = _own(result, ABOUT_FILE)
    assert (about["status"], about["anchors"], result["problems"]) == (TAKEN, ["עקרונות {#principles}"], 0)
    repo.build()
    assert "\n## עקרונות {#principles}\n" in repo.docs("about")
    repo.commit("step 12")
    repo.owner_commit("braces", ("about", WHO, f"{WHO} {{nothing}}"))
    result = repo.take_published(apply=True)
    about = _own(result, ABOUT_FILE)
    assert about["status"] == NOT_PLACED and result["problems"] == 1
    assert "{nothing}" in about["reasons"][0] and "would not build" in about["reasons"][0]
    assert "{nothing}" not in _source(repo, ABOUT_FILE).read_text(encoding="utf-8")


def test_a_title_edited_goes_into_the_source_s_front_matter(repo: Repository) -> None:
    with repo.on_main():
        repo.edit("about", TITLE, TITLE_EDITED, front_matter=True)
        repo.commit("a new title")
    result = repo.take_published(apply=True)
    assert result["problems"] == 0 and _own(result, ABOUT_FILE)["status"] == TAKEN
    assert _source(repo, ABOUT_FILE).read_text(encoding="utf-8").startswith(f"---\n{TITLE_EDITED}\n---\n\n")
    repo.build()
    assert f"\n{TITLE_EDITED}\n" in repo.docs("about")
    assert f"[{TITLE_EDITED.removeprefix('title: ')}]" in (repo.root / "docs" / AGENT["llms_file"]).read_text(encoding="utf-8")


def test_a_deleted_title_and_the_home_page_s_front_matter_are_said_where_to_change_them(
        repo: Repository, caplog: pytest.LogCaptureFixture) -> None:
    with repo.on_main():
        repo.edit("about", f"{TITLE}\n", "", front_matter=True)
        repo.edit("index", "description: ", "description: תיאור אחר ", front_matter=True)
        repo.commit("the owner deletes a title and changes the home page's description")
    with caplog.at_level(logging.WARNING):
        result = repo.take_published(apply=True)
    assert _own(result, ABOUT_FILE)["undone"] == [f"the title was deleted: the next publish puts «{TITLE[7:]}» back"]
    assert _own(result, HOME_FILE)["front_matter"] == ["description"] and result["problems"] == 2
    assert "site.mkdocs.site_name and site_description in config.json" in caplog.text
    assert _source(repo, ABOUT_FILE).read_text(encoding="utf-8").startswith(f"---\n{TITLE}\n---\n")


def test_both_sides_changing_different_sentences_both_stand(repo: Repository) -> None:
    _change_source(repo, ABOUT_FILE, LOOP, LOOP_EDITED)
    repo.commit("the pipeline's branch rewords a principle")
    repo.owner_commit("the owner rewords another sentence", ("about", WHO, WHO_EDITED))
    result = repo.take_published(apply=True)
    assert _own(result, ABOUT_FILE)["status"] == TAKEN and result["problems"] == 0
    source = _source(repo, ABOUT_FILE).read_text(encoding="utf-8")
    assert LOOP_EDITED in source and WHO_EDITED in source


def test_both_sides_changing_one_sentence_is_not_placed(repo: Repository) -> None:
    _change_source(repo, ABOUT_FILE, WHO, "הדף הזה נכתב למי שרוצה")
    repo.commit("the pipeline's branch rewords the sentence")
    before = _source(repo, ABOUT_FILE).read_text(encoding="utf-8")
    repo.owner_commit("the owner rewords the same sentence", ("about", WHO, WHO_EDITED))
    result = repo.take_published(apply=True)
    assert _own(result, ABOUT_FILE)["status"] == NOT_PLACED and result["problems"] == 1
    assert _source(repo, ABOUT_FILE).read_text(encoding="utf-8") == before


def test_an_edit_taken_out_of_the_source_stays_out(repo: Repository) -> None:
    repo.owner_commit("A", ("about", WHO, WHO_EDITED))
    repo.take_published(apply=True)
    _change_source(repo, ABOUT_FILE, WHO_EDITED, WHO)  # taken out again on the pipeline's branch
    repo.build()
    repo.commit("the source as before, built")
    result = repo.take_published(apply=True)
    assert _own(result, ABOUT_FILE)["status"] == LEFT_OUT and result["problems"] == 0
    assert WHO_EDITED not in _source(repo, ABOUT_FILE).read_text(encoding="utf-8")
    assert _check(repo) is True
    repo.publish()
    again = repo.take_published(apply=True)
    assert again["problems"] == 0 and WHO_EDITED not in _source(repo, ABOUT_FILE).read_text(encoding="utf-8")
    assert WHO_EDITED not in repo.git("show", f"{PUBLISHED}:docs/about.md")


def test_the_owner_taking_the_edit_back_takes_it_out_of_the_source(repo: Repository) -> None:
    repo.owner_commit("A", ("about", WHO, WHO_EDITED))
    repo.take_published(apply=True)
    repo.build()
    repo.commit("step 12")
    repo.owner_commit("A taken back", ("about", WHO_EDITED, WHO))
    result = repo.take_published(apply=True)
    assert _own(result, ABOUT_FILE)["status"] == TAKEN and result["problems"] == 0
    source = _source(repo, ABOUT_FILE).read_text(encoding="utf-8")
    assert WHO in source and WHO_EDITED not in source


def test_the_publish_check_wants_the_sources_committed_and_step_12_run(repo: Repository,
                                                                      caplog: pytest.LogCaptureFixture) -> None:
    repo.owner_commit("A", ("about", WHO, WHO_EDITED))
    repo.take_published(apply=True)
    assert _check(repo) is False and "is not what HEAD holds" in caplog.messages[-1]
    repo.git("add", SOURCES[ABOUT_FILE])
    repo.git("commit", "-q", "-m", "the source alone, step 12 not run")
    assert _check(repo) is False and "does not hold the store's text" in caplog.messages[-1]
    repo.build()
    assert _check(repo) is False  # built, not committed
    repo.commit("step 12")
    assert _check(repo) is True


def test_a_source_edited_on_the_published_branch_is_a_problem(repo: Repository,
                                                              caplog: pytest.LogCaptureFixture) -> None:
    with repo.on_main():
        _change_source(repo, TERMS_FILE, "## 1. מהו האתר", "## 1. מהו האתר הזה")
        repo.commit("the owner edits a source on the published branch")
    with caplog.at_level(logging.WARNING):
        result = repo.take_published(apply=True)
    assert result["other_files"] == [SOURCES[TERMS_FILE]] and result["problems"] == 1
    assert "make the change in the page under docs/, or on the pipeline's branch" in caplog.text
    assert "מהו האתר הזה" not in _source(repo, TERMS_FILE).read_text(encoding="utf-8")
    assert repo.git("branch", "--show-current").strip() == PIPELINE
