"""The copy-link icon of every section heading and the anchors it links to (``mkdocs build
--strict`` on step 11's output): readable Hebrew anchors, unique on a page and stable when a
section is added before them; a named link in every h2 to h4; the status line and the script's
settings from config.json; nothing new in the markdown twins, ``llms.txt`` or the MCP index; the
table of contents, the search and the references' footnote anchors follow."""

from __future__ import annotations

import json
import re
from html import unescape
from pathlib import Path

import pytest
import yaml

from step_6_plan import operations
from tests.site_fixtures import IDS, build_html, make_page, make_site_plan
from utils.config import PROJECT_ROOT, section

SITE = section("site")
LINKS = SITE["heading_links"]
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
# the same sections as on the first page, with a new one before them
CLINICS = "## חדש לפני\n\nטקסט.\n\n## רקע כללי\n\nטקסט.\n\n### שאלות נפוצות\n\nטקסט.\n"
HEADING = re.compile(r'<h([1-6]) id="([^"]+)">(.*?)</h\1>', re.S)


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tmp_path = tmp_path_factory.mktemp("site_heading_links")
    plan = operations.merge(make_site_plan(), "agencies", ["costs"]).plan
    pages = {"agencies": make_page(plan, "agencies", AGENCIES, labels=("usa",)), "clinics": make_page(plan, "clinics", CLINICS)}
    build_html(tmp_path, plan, pages)
    return tmp_path


def _html(built: Path, page: str) -> str:
    return unescape((built / "out" / page / "index.html").read_text(encoding="utf-8"))


def _headings(built: Path, page: str) -> list[tuple[int, str, str]]:
    """(level, id, inner html) of every heading of the page's text that has an id."""
    article = _html(built, page).split('<article class="md-content__inner md-typeset">', 1)[1].split("</article>", 1)[0]
    return [(int(level), anchor, inner) for level, anchor, inner in HEADING.findall(article)]


def test_hebrew_headings_get_their_own_words_as_anchors_unique_on_the_page(built: Path) -> None:
    assert [anchor for _, anchor, _ in _headings(built, "agencies")] == [
        "רקע-כללי",
        "עלויות-ותשלומים-ivf",
        "שאלות-נפוצות",
        "פרט-קטן",
        "קטן-מאוד",
        "שאלות-נפוצות_1",
        "שאלות-נפוצות_2",
    ]


def test_an_anchor_does_not_move_when_a_section_is_added_before_it(built: Path) -> None:
    assert [anchor for _, anchor, _ in _headings(built, "clinics")] == ["חדש-לפני", "רקע-כללי", "שאלות-נפוצות"]


def test_every_heading_ends_in_a_link_to_itself_named_in_hebrew(built: Path) -> None:
    label = LINKS["label"]
    for page in ("agencies", "clinics", "about", "labels/usa"):
        headings = _headings(built, page)
        assert headings, page
        for _, anchor, inner in headings:
            assert inner.endswith(f'<a class="headerlink" href="#{anchor}" title="{label}">{label}</a>'), (page, anchor)
            assert inner.count("headerlink") == 1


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
    css = (ASSETS / "wiki.css").read_text(encoding="utf-8")
    rule = css.split(".md-typeset .headerlink {", 1)[1].split("}", 1)[0]
    assert "opacity: 1;" in rule  # Material shows it on hover only
    assert "calc(1.2rem * var(--wiki-a11y-scale, 1))" in rule  # 24 px at least, grows with the text
    for level in (1, 5, 6):
        assert f".md-typeset h{level} > .headerlink" in css


def test_the_agent_files_get_no_link_icon(built: Path) -> None:
    docs = built / "docs"
    agent = [*(docs / SITE["agent_markdown"]["dir"]).rglob("*.md"), docs / SITE["agent_markdown"]["llms_file"],
             docs / section("mcp")["index_file"]]
    for path in agent:
        text = path.read_text(encoding="utf-8")
        assert "headerlink" not in text and LINKS["label"] not in text, path.name
        assert "<a " not in text, path.name


def test_toc_search_and_references_follow_the_anchors(built: Path) -> None:
    html = _html(built, "agencies")
    for anchor in ("רקע-כללי", "שאלות-נפוצות_2"):
        assert f'<a href="#{anchor}" class="md-nav__link">' in html
    # the references keep their footnote anchors, which no heading gives
    assert f'<sup id="fnref:{IDS[1]}"><a class="footnote-ref" href="#fn:{IDS[1]}">' in html
    assert f'<li id="fn:{IDS[1]}">' in html
    search = json.loads((built / "out" / "search" / "search_index.json").read_text(encoding="utf-8"))
    sections = {doc["location"]: doc["title"] for doc in search["docs"] if doc["location"].startswith("agencies/#")}
    assert sections["agencies/#רקע-כללי"] == "רקע כללי"
    assert sections["agencies/#שאלות-נפוצות_1"] == "שאלות נפוצות"
    assert not any(LINKS["label"] in title for title in sections.values())


def test_mkdocs_yml_stays_plain_yaml_with_the_toc_link_and_the_hook(built: Path) -> None:
    config = yaml.safe_load((built / "mkdocs.yml").read_text(encoding="utf-8"))
    assert {"toc": {"permalink": LINKS["label"], "permalink_title": LINKS["label"]}} in config["markdown_extensions"]
    assert any(hook.endswith("heading_hook.py") for hook in config["hooks"])
    assert config["extra"]["heading_links"]["slugify"] == LINKS["slugify"]
