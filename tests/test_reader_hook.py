"""What ``reader_hook`` adds to the pages: the dates, the hard words, the months of the table of
contents, the invitation of the home page, the "found a mistake?" box and the search files."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

from step_12_site import reader_hook
from step_12_site.agent_dates import DateTags
from step_6_plan import operations
from tests.site_fixtures import IDS, build_html, make_page, make_site_plan
from utils.config import PROJECT_ROOT, section

SITE = section("site")
READER = SITE["reader"]
CONFIG = yaml.safe_load((PROJECT_ROOT / "mkdocs.yml").read_text(encoding="utf-8"))
TERM = {"words": ["צו הורות"], "tip": "הסבר."}
MARK = '<sup id="fnref:g-1"><a class="footnote-ref" href="#fn:g-1">1</a></sup>'


def _terms(url: str = "../p/#a") -> list[tuple[re.Pattern[str], str, str, str]]:
    return [(reader_hook._word(TERM), "צו הורות", 'הסבר "קצר".', url)]


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tmp_path = tmp_path_factory.mktemp("reader_hook")
    plan = operations.merge(make_site_plan(), "agencies", ["costs"]).plan
    body = f"טענה.[^{IDS[1]}]\n\n## רקע\n\nטענה אחרת.[^{IDS[1]}][^{IDS[2]}]\n\n## בלי תאריך\n\nטקסט.\n"
    build_html(tmp_path, plan, {"agencies": make_page(plan, "agencies", body, labels=("usa",)),
                                "clinics": make_page(plan, "clinics", "טקסט.\n", labels=("usa",))})
    return tmp_path / "out"


def test_short_date_is_one_month_or_a_range_with_the_latest_month_for_the_browser() -> None:
    assert reader_hook.short_date([]) is None
    assert reader_hook.short_date([(2024, 5)]) == ("5/2024", "2024-05")
    assert reader_hook.short_date([(2026, 2), (2024, 5)]) == ("5/2024–2/2026", "2026-02")


def test_marks_without_a_date_stay_as_they_are() -> None:
    dates = DateTags.of(CONFIG["extra"]["agent_markdown"]["dates"])
    assert reader_hook.with_dates(f"<p>א.{MARK}</p>", "", dates) == f"<p>א.{MARK}</p>"


def test_a_hard_word_is_linked_once_with_its_prefix_letter() -> None:
    html = reader_hook.with_glossary("<p>קיבלנו את הצו. בצו הורות וגם צו הורות.</p>", _terms())
    assert html.count('class="term"') == 1
    assert ">בצו הורות</a> וגם צו הורות." in html
    assert 'data-tip="הסבר &quot;קצר&quot;."' in html


@pytest.mark.parametrize("html", [
    "<h2>צו הורות</h2>", '<p><a href="#x">צו הורות</a></p>', "<p><code>צו הורות</code></p>",
    "<p>צו הורותי</p>", '<div class="footnote"><p>צו הורות</p></div>',
])
def test_a_hard_word_is_left_alone_in_headings_links_code_references_and_inside_a_word(html: str) -> None:
    assert reader_hook.with_glossary(html, _terms()) == html


def test_a_section_s_latest_month_covers_its_sub_sections() -> None:
    date = '<span class="d" data-m="{}">x</span>'
    html = (f'<h2 id="a">א</h2><p>1{date.format("2023-01")}</p><h3 id="b">ב</h3><p>2{date.format("2025-04")}</p>'
            '<h2 id="c">ג</h2><p>3</p>')
    found = reader_hook.sections(html)
    assert [(s["id"], s["latest"], s["text"]) for s in found] == [("a", "2025-04", "1"), ("b", "2025-04", "2"), ("c", None, "3")]


def test_every_explained_word_leads_to_a_section_the_wiki_has() -> None:
    for entry in [*READER["glossary"], *READER["home"]["answers"]]:
        text = (PROJECT_ROOT / "docs" / f"{entry['page']}.md").read_text(encoding="utf-8")
        assert f"{{#{entry['anchor']}}}" in text, entry


def test_the_page_shows_dates_and_the_month_of_each_section(built: Path) -> None:
    html = (built / "agencies" / "index.html").read_text(encoding="utf-8")
    assert re.search(r'<span class="d" data-m="\d{4}-\d\d">[\d/–]+</span><sup', html)
    toc = html.split('<details class="toc"', 1)[1].split("</details>", 1)[0]
    entries = re.findall(r'<a href="#[^"]+"><span>([^<]+)</span>(<time)?', toc)
    assert entries == [("רקע", "<time"), ("בלי תאריך", "")]


def test_only_wiki_pages_name_the_address_to_write_a_correction_to(built: Path) -> None:
    html = (built / "agencies" / "index.html").read_text(encoding="utf-8")
    box = html.split('<section class="fix"', 1)[1].split("</section>", 1)[0]
    assert f'<h2 id="fix">{READER["fix_title"]}</h2>' in box
    assert f'<a href="mailto:{SITE["contact_email"]}">{SITE["contact_email"]}</a>' in box
    assert "<button" not in box and "<textarea" not in box  # nothing for an AI agent to copy
    for name in ("index.html", "about/index.html", "labels/usa/index.html", "404.html"):
        assert '<section class="fix"' not in (built / name).read_text(encoding="utf-8"), name


def test_the_invitation_is_the_question_and_the_link_that_close_the_home_page_s_opening() -> None:
    home = "---\ntitle: בית\n---\n\nפתיח. רוצים לדעת? [כך נוצר](about.md).\n\nהערה.\n\n## שלב\n\nשאלה? [דף](page.md)\n"
    assert reader_hook.invitation(home) == {"question": "רוצים לדעת?", "link": "כך נוצר", "page": "about"}
    assert reader_hook.invitation("---\ntitle: בית\n---\n\nפתיח.\n\n## שלב\n\nשאלה? [דף](page.md)\n") is None
    real = reader_hook.invitation((PROJECT_ROOT / "docs" / "index.md").read_text(encoding="utf-8"))
    assert real is not None and (PROJECT_ROOT / "docs" / f"{real['page']}.md").is_file()


def test_the_search_files_name_the_same_sections(built: Path) -> None:
    def load(name: str, variable: str) -> list:
        text = (built / "search" / name).read_text(encoding="utf-8")
        return json.loads(text.removeprefix(f"window.{variable}="))

    titles, texts = load("titles.js", "WIKI"), load("text.js", "WIKITEXT")
    articles = [entry for entry in titles if entry["i"] >= 0]
    assert [entry["u"] for entry in articles] == ["agencies/", "clinics/"]
    assert [len(entry["s"]) for entry in articles] == [len(text) for text in texts]
    assert [entry["u"] for entry in titles if entry["i"] < 0] == ["labels/usa/"]
    assert IDS[1] not in json.dumps(texts)
