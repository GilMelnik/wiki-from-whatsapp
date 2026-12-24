"""The copy-link icon of every section heading and the anchors it links to (``mkdocs build
--strict`` on step 12's output): every h2 to h4 heading's id is the English anchor stored for it
in ``heading_anchors.json``; a named link in every h2 to h4; the status line and the script's
settings from config.json; nothing new in the markdown twins, ``llms.txt`` or the MCP index; the
table of contents, the search and the references' footnote anchors follow; the mkdocs hook
refuses a page whose heading has no stored anchor."""

from __future__ import annotations

import json
import re
import shutil
from html import unescape
from pathlib import Path

import pytest
import yaml

from step_6_plan import operations
from tests.site_fixtures import ANCHORS_FILE, IDS, build_html, make_page, make_site_plan, mkdocs_build
from utils.config import PROJECT_ROOT, section

SITE = section("site")
LINKS = SITE["heading_links"]
ANCHOR = re.compile(LINKS["anchors"]["pattern"])
ASSETS = PROJECT_ROOT / SITE["custom_dir"] / "assets" / "wiki"
AGENCIES = (
    f"## רקע כללי\n\nטענה.[^{IDS[1]}]\n\n"
    "## עלויות ותשלומים (IVF)\n\nטקסט.\n\n"
    "### שאלות נפוצות\n\nטקסט.\n\n"
    "#### פרט קטן\n\nטקסט.\n\n"
    "##### קטן מאוד\n\nטקסט.\n\n"
    "## שאלות נפוצות\n\nטקסט.\n\n"
    "### שאלות נפוצות\n\nטקסט.\n"
)
CLINICS = "## חדש לפני\n\nטקסט.\n\n## רקע כללי\n\nטקסט.\n\n### שאלות נפוצות\n\nטקסט.\n"
HEADING = re.compile(r'<h([1-6]) id="([^"]+)">(.*?)</h\1>', re.S)
PAGES = ("agencies", "clinics", "about", "terms", "accessibility", "labels/usa")  # the home page shows its stages from the template


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tmp_path = tmp_path_factory.mktemp("site_heading_links")
    plan = operations.merge(make_site_plan(), "agencies", ["costs"]).plan
    pages = {"agencies": make_page(plan, "agencies", AGENCIES, labels=("usa",)), "clinics": make_page(plan, "clinics", CLINICS, labels=("usa",))}
    build_html(tmp_path, plan, pages)
    return tmp_path


def _html(built: Path, page: str) -> str:
    folder = built / "out" if page == "index" else built / "out" / page
    return unescape((folder / "index.html").read_text(encoding="utf-8"))


def _headings(built: Path, page: str) -> list[tuple[int, str, str]]:
    """(level, id, inner html) of every heading of the page's text that has an id."""
    article = _html(built, page).split('<div class="body">', 1)[1].split('<section class="fix"', 1)[0].split("</article>", 1)[0]
    return [(int(level), anchor, inner) for level, anchor, inner in HEADING.findall(article)]


def _stored(built: Path, page: str) -> list[dict[str, object]]:
    return json.loads((built / ANCHORS_FILE).read_text(encoding="utf-8"))["pages"][page]["headings"]


def test_every_section_heading_has_its_stored_english_anchor(built: Path) -> None:
    for page in PAGES:
        sections = [(level, anchor) for level, anchor, _ in _headings(built, page) if level in LINKS["anchors"]["levels"]]
        stored = _stored(built, page)
        assert sections and sections == [(heading["level"], heading["anchor"]) for heading in stored], page
        assert all(ANCHOR.fullmatch(anchor) for _, anchor in sections), page
    texts = [heading["text"] for heading in _stored(built, "agencies")]
    assert texts == ["רקע כללי", "עלויות ותשלומים (IVF)", "שאלות נפוצות", "פרט קטן", "שאלות נפוצות", "שאלות נפוצות"]
    assert len({heading["anchor"] for heading in _stored(built, "agencies")}) == 6


def test_a_heading_without_a_visible_link_keeps_the_toc_id(built: Path) -> None:
    assert [anchor for level, anchor, _ in _headings(built, "agencies") if level == 5] == ["_1"]


def test_every_heading_ends_in_a_link_to_itself_named_in_hebrew(built: Path) -> None:
    label = LINKS["label"]
    for page in ("agencies", "clinics", "about", "labels/usa"):
        headings = _headings(built, page)
        assert headings, page
        for _, anchor, inner in headings:
            assert inner.endswith(f'<a class="headerlink" href="#{anchor}" title="{label}">{label}</a>'), (page, anchor)
            assert inner.count("headerlink") == 1
            assert "{#" not in inner


def test_the_status_line_and_the_script_come_with_every_page(built: Path) -> None:
    script = (ASSETS / "heading-links.js").read_text(encoding="utf-8")
    for key in ("label", "copied", "copy_failed"):
        assert LINKS[key] not in script  # the words come from config.json
    for page in ("agencies", "about", "labels/usa"):
        html = _html(built, page)
        assert '<div class="wiki-copy-status" role="status"></div>' in html, page
        assert (f'heading-links.js" data-copied="{LINKS["copied"]}" data-failed="{LINKS["copy_failed"]}" '
                f'data-seconds="{LINKS["message_seconds"]}"') in html, page
        assert ":root { --wiki-heading-link-icon: url(\"data:image/svg+xml,%3Csvg" in html, page


def test_the_icon_shows_without_hover_and_only_on_section_headings() -> None:
    css = (ASSETS / "style.css").read_text(encoding="utf-8")
    rule = css.split(".body .headerlink{", 1)[1].split("}", 1)[0]
    assert "opacity" not in rule and "width:28px;height:28px" in rule  # seen without hover in the text's own contrast, 24 px at least
    assert ".body :is(h1,h5,h6)>.headerlink{display:none}" in css


def test_the_agent_files_get_no_link_icon_and_no_anchor(built: Path) -> None:
    docs = built / "docs"
    agent = [*(docs / SITE["agent_markdown"]["dir"]).rglob("*.md"), docs / SITE["agent_markdown"]["llms_file"],
             docs / section("mcp")["index_file"]]
    anchors = [heading["anchor"] for heading in _stored(built, "agencies")]
    for path in agent:
        text = path.read_text(encoding="utf-8")
        assert "headerlink" not in text and LINKS["label"] not in text, path.name
        assert "<a " not in text, path.name
        assert "{#" not in text and not any(anchor in text for anchor in anchors), path.name


def test_toc_search_and_references_follow_the_anchors(built: Path) -> None:
    html = _html(built, "agencies")
    stored = _stored(built, "agencies")
    for heading in stored:
        assert (heading["level"] != 2) or f'<a href="#{heading["anchor"]}"><span>' in html
    # the references keep their footnote anchors, which no heading gives
    assert f'<sup id="fnref:{IDS[1]}"><a class="footnote-ref" href="#fn:{IDS[1]}">' in html
    assert f'<li id="fn:{IDS[1]}">' in html
    search = json.loads((built / "out" / "search" / "search_index.json").read_text(encoding="utf-8"))
    sections = {doc["location"]: doc["title"] for doc in search["docs"] if doc["location"].startswith("agencies/#")}
    assert sections == {f"agencies/#{heading['anchor']}": heading["text"] for heading in stored} | {"agencies/#_1": "קטן מאוד"}
    assert not any(LINKS["label"] in title for title in sections.values())


def test_mkdocs_yml_stays_plain_yaml_with_the_toc_link_and_the_hook(built: Path) -> None:
    config = yaml.safe_load((built / "mkdocs.yml").read_text(encoding="utf-8"))
    assert {"toc": {"permalink": LINKS["label"], "permalink_title": LINKS["label"]}} in config["markdown_extensions"]
    assert "attr_list" in config["markdown_extensions"]
    assert any(hook.endswith("heading_hook.py") for hook in config["hooks"])
    assert config["extra"]["heading_links"]["anchors"] == {"levels": LINKS["anchors"]["levels"],
                                                           "pattern": LINKS["anchors"]["pattern"]}
    assert "slugify" not in config["extra"]["heading_links"]


def test_the_hook_refuses_a_page_whose_heading_has_no_stored_anchor(built: Path, tmp_path: Path) -> None:
    for name in ("docs", "mkdocs.yml"):
        source = built / name
        (shutil.copytree if source.is_dir() else shutil.copyfile)(source, tmp_path / name)
    page = tmp_path / "docs" / "clinics.md"
    text = page.read_text(encoding="utf-8")
    page.write_text(re.sub(r"(## חדש לפני) \{#[a-z0-9-]+\}", r"\1", text), encoding="utf-8")
    built_again = mkdocs_build(tmp_path / "mkdocs.yml", tmp_path / "out")
    assert built_again.returncode != 0
    assert "clinics.md: the h2 heading 'חדש לפני' has no stored anchor" in built_again.stderr
