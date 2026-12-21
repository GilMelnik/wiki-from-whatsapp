"""The site's own pages from their md sources (``step_12_site.info_pages``): each docs file is its
source with the placeholders filled and nothing else changed; an unknown placeholder stops the
build, braces that are no placeholder pass; the preview leaves out a paragraph whose number is
missing; the mkdocs hook makes the agents' copies of these pages from their docs files, as step
12 does on an unedited site and following an edit (``mkdocs build --strict``). Made-up texts
only (``tests.site_fixtures``)."""

from __future__ import annotations

import logging
import re
import shutil
from pathlib import Path

import pytest

from step_12_site.agent_hook import own_copies, split_page, without_anchors
from step_12_site.agent_pages import TWINS
from step_12_site.process_numbers import MissingNumber
from step_12_site.info_pages import (
    ABOUT_FILE,
    HOME_FILE,
    INFO_FILES,
    PLACEHOLDER,
    SOURCES,
    TERMS_FILE,
    OwnSources,
    main,
)
from tests.site_fixtures import build_html, make_page, make_site_plan, mkdocs_build, run_site
from utils.config import PROJECT_ROOT, section

SITE = section("site")
AGENT = SITE["agent_markdown"]
OWN_FILES = (HOME_FILE, *INFO_FILES)


def _sources(root: Path) -> OwnSources:
    """A copy of this repository's sources under ``root``."""
    own = OwnSources(root)
    for source in SOURCES.values():
        (root / source).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PROJECT_ROOT / source, root / source)
    return own


def _site(tmp_path: Path, own: OwnSources = OwnSources()) -> Path:
    plan = make_site_plan()
    pages = {"agencies": make_page(plan, "agencies", "## רקע\n\nטענה.\n", labels=("usa",))}
    tmp_path.mkdir()
    run_site(tmp_path, plan, pages, own=own)
    return tmp_path / "docs"


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A strict build (with every number of the about page) into ``docs`` and ``out``."""
    root = tmp_path_factory.mktemp("own_pages")
    plan = make_site_plan()
    build_html(root, plan, {"agencies": make_page(plan, "agencies", "## רקע\n\nטענה.\n", labels=("usa",))})
    return root


def _body(docs: Path, docs_file: str) -> str:
    """A docs file's body without its front matter and its headings' anchors."""
    return without_anchors(split_page((docs / docs_file).read_text(encoding="utf-8"), docs_file)[1])


@pytest.mark.parametrize("docs_file", OWN_FILES)
def test_the_docs_file_is_its_source_with_the_placeholders_filled(built: Path, docs_file: str) -> None:
    """Everything between two placeholders stands in the docs file exactly as in the source; on
    this build every number is shown, so no paragraph is left out."""
    source = OwnSources().read(docs_file)
    front_matter, body = (({}, source) if docs_file == HOME_FILE else split_page(source, docs_file))
    pattern = "".join(re.escape(part) if index % 3 == 0 else "" if index % 3 == 2 else "[^\n{}]+?"
                      for index, part in enumerate(PLACEHOLDER.split(body.strip())))
    docs_body = _body(built / "docs", docs_file)
    assert re.match(pattern, docs_body), docs_file
    if docs_file == HOME_FILE:
        assert docs_body[re.match(pattern, docs_body).end():].startswith("\n\n## ")  # then the plan's tree
    else:
        assert re.fullmatch(pattern + "\n", docs_body)
        assert split_page((built / "docs" / docs_file).read_text(encoding="utf-8"), docs_file)[0] == {
            "title": front_matter["title"], "search": {"exclude": True}}


def test_the_sources_carry_their_placeholders_and_no_filled_value() -> None:
    about, home, terms = (OwnSources().read(name) for name in (ABOUT_FILE, HOME_FILE, TERMS_FILE))
    assert about.count("{models:") == 12 and "{messages}" in about and f"{SITE['about']['model_label']} `" not in about
    assert "{first}" in home and "{last}" in home and "](about.md)." in home
    assert "<{contact_email}>" in terms and SITE["contact_email"] not in terms


@pytest.mark.parametrize("placeholder", ["{mesages}", "{models}", "{first:x}", "{models:no.such.model}",
                                         "{models:llm_client.stages}", "{models:site.about.small_percent_below}",
                                         "{models:}", "{models: x}"])
def test_an_unknown_placeholder_stops_the_build_naming_the_file(tmp_path: Path, placeholder: str) -> None:
    own = _sources(tmp_path / "repo")
    path = own.path(ABOUT_FILE)
    path.write_text(path.read_text(encoding="utf-8") + f"\nשורה עם {placeholder} באמצע.\n", encoding="utf-8")
    with pytest.raises(ValueError, match=re.escape(str(path)) + ".*" + re.escape(placeholder.split(":")[0])):
        _site(tmp_path / "site", own)
    assert not (tmp_path / "site" / "docs").exists()


def test_braces_that_are_no_placeholder_pass_as_they_are(tmp_path: Path) -> None:
    own = _sources(tmp_path / "repo")
    kept = "קישור [כאן](<https://example.org/a_b>){dir=ltr}, פסקה {.note}, { רווח }, {:,} ו-{Big} ו-{#עוגן}."
    own.path(TERMS_FILE).write_text(own.read(TERMS_FILE) + f"\n## כותרת {{#my-section}}\n\n{kept}\n", encoding="utf-8")
    docs = _site(tmp_path / "site", own)
    text = (docs / TERMS_FILE).read_text(encoding="utf-8")
    assert f"\n{kept}\n" in text and "## כותרת {#my-section}" in text


def test_the_strict_build_stops_when_a_ratio_of_the_about_page_divides_by_zero(tmp_path: Path) -> None:
    plan = make_site_plan()
    plan["metadata"]["claim_count"] = 0
    with pytest.raises(MissingNumber, match=r"\{plan_prompt_percent\}.*divides by \{plan_claims\}, which is 0"):
        run_site(tmp_path, plan, {"agencies": make_page(plan, "agencies", "טקסט.\n")})
    assert not (tmp_path / "docs").exists()


def test_the_preview_leaves_out_a_paragraph_whose_number_is_missing(
        tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """The tests' data folder holds none of the pipeline's files: no number can be counted."""
    out = tmp_path / "about.md"
    with caplog.at_level(logging.WARNING, logger="step_12_site.process_numbers"):
        main(["--out", str(out)])
    text = out.read_text(encoding="utf-8")
    source = OwnSources().read(ABOUT_FILE)
    numbered = [block for block in split_page(source, ABOUT_FILE)[1].split("\n\n")
                if PLACEHOLDER.search(block) and "{models:" not in block]
    assert numbered and not any(block.strip()[:12] in text for block in numbered)
    assert "{" not in text.replace("{#", "") and text.count(SITE["about"]["model_label"]) >= 1
    assert "{messages} cannot be counted" in caplog.text


# ------------------------------------------------------------------------------- the hook


def _twin(root: Path, path: str) -> str:
    return (root / path).read_text(encoding="utf-8")


def test_the_hook_makes_the_own_twins_step_12_wrote_on_an_unedited_site(built: Path) -> None:
    docs = built / "docs"
    files = {name: (docs / name).read_text(encoding="utf-8") for name in OWN_FILES}
    made = own_copies(files, _twin(docs, f"{AGENT['dir']}/{AGENT['twin_file']}"), _disclaimer(built), TWINS)
    assert sorted(made) == sorted([AGENT["twin_file"], *(TWINS.twin_path(name) for name in INFO_FILES)])
    for path, text in made.items():
        assert text == _twin(docs / AGENT["dir"], path), path
        assert text == _twin(built / "out", path), path  # and the deploy ships them unchanged


def _disclaimer(built: Path) -> str:
    return _twin(built / "out", AGENT["twin_file"]).split("\n\n")[1].removeprefix("> ")


def test_an_edit_of_an_own_page_reaches_its_twin_at_the_build(tmp_path: Path) -> None:
    plan = make_site_plan()
    build_html(tmp_path, plan, {"agencies": make_page(plan, "agencies", "## רקע\n\nטענה.\n", labels=("usa",))})
    docs = tmp_path / "docs"
    home_twin = _twin(docs / AGENT["dir"], AGENT["twin_file"])
    for name, old, new in ((ABOUT_FILE, "title: ", "title: כותרת חדשה "), (ABOUT_FILE, "## עקרונות", "## עקרונות היסוד"),
                           (TERMS_FILE, "## 1. מהו האתר", "## 1. מהו האתר הזה"),
                           (HOME_FILE, "רוב השיחות", "משפט חדש בפתיח. רוב השיחות")):
        text = (docs / name).read_text(encoding="utf-8")
        assert text.count(old) == 1, old
        (docs / name).write_text(text.replace(old, new), encoding="utf-8")
    result = mkdocs_build(tmp_path / "mkdocs.yml", tmp_path / "out")
    assert result.returncode == 0, result.stderr
    about = _twin(tmp_path / "out", TWINS.twin_path(ABOUT_FILE))
    assert about.startswith("# כותרת חדשה ") and "\n## עקרונות היסוד\n" in about and "{#" not in about
    assert "## 1. מהו האתר הזה\n" in _twin(tmp_path / "out", TWINS.twin_path(TERMS_FILE))
    home = _twin(tmp_path / "out", AGENT["twin_file"])
    assert home == home_twin.replace("רוב השיחות", "משפט חדש בפתיח. רוב השיחות")  # the rest as step 12 wrote it
    assert _twin(docs / AGENT["dir"], AGENT["twin_file"]) == home_twin  # docs/ as step 12 wrote it
    assert _twin(tmp_path / "out", AGENT["llms_file"]) == _twin(docs, AGENT["llms_file"])


def test_a_heading_put_into_the_home_page_s_opening_keeps_the_opening_in_the_twin(built: Path) -> None:
    docs = built / "docs"
    files = {name: (docs / name).read_text(encoding="utf-8") for name in OWN_FILES}
    twin = _twin(docs / AGENT["dir"], AGENT["twin_file"])
    files[HOME_FILE] = files[HOME_FILE].replace("רוב השיחות", "## הערה\n\nטקסט חדש.\n\nרוב השיחות", 1)
    made = own_copies(files, twin, _disclaimer(built), TWINS)[AGENT["twin_file"]]
    assert made == twin.replace("רוב השיחות", "## הערה\n\nטקסט חדש.\n\nרוב השיחות", 1)
