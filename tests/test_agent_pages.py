"""Markdown for AI agents: the twin of every page, ``llms.txt``, the head link, the search left alone
(built with ``mkdocs build --strict``)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

from step_6_plan import operations
from step_12_site.agent_hook import plain_admonitions, strip_marks
from step_12_site.build_stamp import STAMP_FILE
from step_12_site.agent_pages import agent_settings, disclaimer_line, twin_docs_path, twin_url
from step_12_site.info_pages import OwnPages, OwnSources
from step_12_site.run import build_config
from tests.site_fixtures import FIRST_MESSAGE, IDS, LAST_MESSAGE, build_html, home_opening, home_sentence, make_page, make_site_plan
from utils.config import PROJECT_ROOT, section

SITE = section("site")
OWN = OwnPages(OwnSources(), None, None)
AGENT = SITE["agent_markdown"]
BASE = SITE["url"]
BODY = (
    f"## רקע\n\nטענה ראשונה.[^{IDS[1]}] ראו [[clinics|המרפאות]] ו־[[costs|העלויות]] ו־[[label:usa|ארה\"ב]] "
    f"ו־[[nowhere|עמוד חסר]] [^{IDS[2]}][^{IDS[3]}].\n\n- פריט [^{IDS[1]}]\n\n[^{IDS[1]}]: ישן.\n"
)
MARK = re.compile(r"\[\^")
# A tag name, then attributes or the end: a markdown autolink (<name@host>, <https://…>) is not one.
HTML_TAG = re.compile(r"</?[a-zA-Z][a-zA-Z0-9-]*(?:\s[^>\n]*)?/?>")
MD_LINK = re.compile(r"\]\(([^)\s]+)\)")


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A strict build with a merged page (a redirect stub), a label page and a body with every kind of link."""
    tmp_path = tmp_path_factory.mktemp("agent_pages")
    plan = operations.merge(make_site_plan(), "agencies", ["costs"]).plan
    pages = {
        "agencies": make_page(plan, "agencies", BODY, labels=("usa",)),
        "clinics": make_page(plan, "clinics", "טקסט.\n", labels=("usa",)),
    }
    build_html(tmp_path, plan, pages)
    return tmp_path


def _site_file(built: Path, url: str) -> Path:
    """The built file a twin link points to."""
    assert url.startswith(BASE), url
    return built / "out" / url.removeprefix(BASE)


def test_strip_marks_removes_marks_and_the_space_before_them() -> None:
    assert strip_marks("א [^g-0000000a]. ב.[^g-0000000a][^g-0000000b]\nג [^g-0000000a] ד\n") == "א. ב.\nג ד\n"
    assert strip_marks("א[^g-0000000a]ב") == "א ב"
    assert strip_marks("[^g-0000000a]: a definition stays") == "[^g-0000000a]: a definition stays"


def test_plain_admonitions_become_block_quotes() -> None:
    text = '!!! warning "כותרת"\n    שורה ראשונה\n\n    שורה שנייה\n\nאחרי\n'
    assert plain_admonitions(text) == "> **כותרת**\n> שורה ראשונה\n>\n> שורה שנייה\n\nאחרי\n"
    assert "!!!" not in plain_admonitions('!!! info\n    טקסט\n')


def test_twin_paths_mirror_the_built_site() -> None:
    assert twin_docs_path("index.md") == f"{AGENT['dir']}/index.md"
    assert twin_docs_path("agencies.md") == f"{AGENT['dir']}/agencies/index.md"
    assert twin_docs_path("labels/usa.md") == f"{AGENT['dir']}/labels/usa/index.md"
    assert twin_url("labels/usa.md") == f"{BASE}labels/usa/index.md"
    assert twin_url("index.md") == f"{BASE}index.md"


def test_generated_config_keeps_twins_out_of_the_build_and_loads_the_hook() -> None:
    config = build_config([], docs_dir=PROJECT_ROOT / "docs", mkdocs_path=PROJECT_ROOT / "mkdocs.yml",
                          accessibility_title="הצהרה")
    assert config["exclude_docs"] == f"/{AGENT['dir']}/\n/{STAMP_FILE}"
    assert any(hook.endswith("agent_hook.py") for hook in config["hooks"])
    assert any(hook.endswith("hebrew_search.py") for hook in config["hooks"])
    assert config["extra"]["agent_markdown"] == agent_settings()
    assert {key: agent_settings()[key] for key in ("dir", "twin_file")} == {"dir": AGENT["dir"], "twin_file": AGENT["twin_file"]}


def test_twins_exist_for_every_page_and_only_for_pages(built: Path) -> None:
    out = built / "out"
    twins = {path.relative_to(out).as_posix() for path in out.rglob(AGENT["twin_file"])}
    assert twins == {
        "index.md",
        "about/index.md",
        "terms/index.md",
        "accessibility/index.md",
        "agencies/index.md",
        "clinics/index.md",
        "labels/usa/index.md",
    }
    # the stub of the merged page and the 404 page have no twin
    assert not (out / "costs" / "index.md").exists()
    assert not (built / "docs" / AGENT["dir"] / "costs").exists()
    assert (out / "agencies" / "index.md").read_bytes() == (built / "docs" / AGENT["dir"] / "agencies" / "index.md").read_bytes()


def test_every_twin_starts_with_the_disclaimer_and_has_no_marks_or_html(built: Path) -> None:
    disclaimer = SITE["disclaimer"]
    for path in (built / "out").rglob(AGENT["twin_file"]):
        text = path.read_text(encoding="utf-8")
        assert text.startswith("# "), path
        assert disclaimer["text"] in text.split("\n\n")[1], path
        header = text.split("\n\n")[1]
        assert f"({BASE}terms/index.md)" in header and f"(mailto:{SITE['contact_email']})" in header, path
        assert not MARK.search(text), path
        assert not HTML_TAG.search(text), path
        assert "[[" not in text and "!!!" not in text, path
        assert not text.startswith("---"), path  # no front matter


def test_get_page_and_the_twins_carry_the_same_disclaimer_line(built: Path) -> None:
    """The MCP ``get_page`` opens every body with ``wiki_index.json``'s ``disclaimer``: the twins' first line."""
    index = json.loads((built / "docs" / "wiki_index.json").read_text(encoding="utf-8"))
    disclaimer = SITE["disclaimer"]
    assert index["disclaimer"] == disclaimer_line()
    email = SITE["contact_email"]
    assert index["disclaimer"] == (
        f"{disclaimer['label']}: {disclaimer['text']} השימוש באתר מהווה הסכמה ל[תנאי השימוש]({BASE}terms/index.md). "
        f"לבקשות תיקון או הסרה: [{email}](mailto:{email}) {disclaimer['gender_note']}"
    )
    for path in (built / "out").rglob(AGENT["twin_file"]):
        assert path.read_text(encoding="utf-8").split("\n\n")[1] == f"> {index['disclaimer']}", path
    assert f"> {index['disclaimer']}" in (built / "out" / AGENT["llms_file"]).read_text(encoding="utf-8")


def test_home_twin_opens_with_the_home_paragraphs_linking_the_about_twin(built: Path) -> None:
    text = (built / "out" / AGENT["twin_file"]).read_text(encoding="utf-8")
    assert text.split("\n\n")[3] == home_sentence(FIRST_MESSAGE, LAST_MESSAGE, twin_url("about.md"))
    assert text.split("\n\n")[4] == home_opening(FIRST_MESSAGE, LAST_MESSAGE)[1]


def test_links_in_the_twins_are_absolute_and_resolve_to_twins(built: Path) -> None:
    for path in (built / "out").rglob(AGENT["twin_file"]):
        for url in MD_LINK.findall(path.read_text(encoding="utf-8")):
            if url.startswith(BASE):
                target = _site_file(built, url)
                assert target.is_file() and target.name == AGENT["twin_file"], (path, url)
            else:
                assert url.startswith("https://") or url == f"mailto:{SITE['contact_email']}", (path, url)
    page = (built / "out" / "agencies" / "index.md").read_text(encoding="utf-8")
    assert f"[המרפאות]({BASE}clinics/index.md)" in page
    assert f"[ארה\"ב]({BASE}labels/usa/index.md)" in page
    assert f"[העלויות]({BASE}agencies/index.md)" in page  # the link to the merged page follows its survivor
    assert "עמוד חסר" in page and "nowhere" not in page


def test_wiki_page_twin_shape(built: Path) -> None:
    text = (built / "out" / "agencies" / "index.md").read_text(encoding="utf-8")
    assert text.startswith("# " + json.loads((built / "plan.json").read_text("utf-8"))["pages"]["agencies"]["title_he"])
    assert f"Web page: {BASE}agencies/\n\n{AGENT['dates_line']}\n\n## רקע" in text
    # IDS[1]: 2/2023 to 6/2024, IDS[2]: 3/2023 to 6/2024, IDS[3]: 4/2023 (claim_records(4))
    assert "טענה ראשונה.[2/2023–6/2024] ראו" in text and "[[nowhere" not in text and "- פריט [2/2023–6/2024]\n" in text
    assert "עמוד חסר [3/2023–6/2024]." in text  # a run of IDS[2] and IDS[3]: the span of both
    clinics = (built / "out" / "clinics" / "index.md").read_text(encoding="utf-8")
    assert AGENT["dates_line"] not in clinics  # a page without a tag: no line on the tags
    assert "ישן" not in text  # a stored definition is not shown
    assert "Page generated 2026-11-01." in text and "dated 2024-01-01 to 2025-01-01" in text
    assert "claims" in text.rsplit("---", 1)[1]


def test_twin_and_the_index_text_hold_the_same_words(built: Path) -> None:
    """``get_page`` returns the index ``text``; the twin is that text with its links and marks changed."""
    index = json.loads((built / "docs" / "wiki_index.json").read_text(encoding="utf-8"))

    def words(text: str) -> list[str]:
        text = re.sub(r"\[\[(?:label:)?([^|\]]+)(?:\|([^\]]*))?\]\]", lambda m: m.group(2) or m.group(1), text)
        text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
        return re.findall(r"\w+", re.sub(r"\[\^[^\]]+\]", " ", text))

    for page in index["pages"]:
        twin = (built / "out" / page["id"] / AGENT["twin_file"]).read_text(encoding="utf-8")
        body = twin.split("Web page: ", 1)[1].split("\n\n", 1)[1].removeprefix(f"{AGENT['dates_line']}\n\n")
        assert words(body.rsplit("\n---\n", 1)[0]) == words(page["text"]), page["id"]  # the same tags too
        assert "[^" not in page["text"], page["id"]  # no reference id in what agents read


def test_the_hosts_headers_file_gives_the_text_files_their_character_set(built: Path) -> None:
    """Step 12 writes it, mkdocs copies it into the built site as it is: the host then serves the
    twins and ``llms.txt`` as UTF-8."""
    name = AGENT["host_headers"]["file"]
    text = (built / "out" / name).read_text(encoding="utf-8")
    assert text == (built / "docs" / name).read_text(encoding="utf-8")
    assert text == ("/*.md\n  ! Content-Type\n  Content-Type: text/markdown; charset=utf-8\n"
                    "/*.txt\n  ! Content-Type\n  Content-Type: text/plain; charset=utf-8\n")


def test_robots_txt_lets_every_crawler_in_and_names_the_sitemap_the_build_made(built: Path) -> None:
    text = (built / "out" / AGENT["robots"]["file"]).read_text(encoding="utf-8")
    assert text == f"User-agent: *\nAllow: /\n\nSitemap: {BASE}sitemap.xml\n"
    assert (built / "out" / "sitemap.xml").is_file()


def test_llms_txt_lists_every_page_once_with_a_working_link(built: Path) -> None:
    text = (built / "out" / AGENT["llms_file"]).read_text(encoding="utf-8")
    lines = text.splitlines()
    assert lines[0] == f"# {SITE['mkdocs']['site_name']}"
    assert lines[2].startswith("> ") and lines[2] == f"> {AGENT['llms']['summary']}"
    assert SITE["disclaimer"]["text"] in text
    assert f"{BASE}mcp" in text
    urls = [url for line in lines if line.startswith("- [") for url in MD_LINK.findall(line)]
    assert len(urls) == len(set(urls))
    expected = {twin_url(f"{name}.md") for name in ("agencies", "clinics", "labels/usa", "about", "terms", "accessibility")}
    assert expected <= set(urls)
    assert twin_url("costs.md") not in urls  # a redirect stub is not a page
    for url in urls:
        assert _site_file(built, url).is_file(), url
    index = json.loads((built / "docs" / "wiki_index.json").read_text(encoding="utf-8"))
    for page in index["pages"]:
        assert f"]({BASE}{page['id']}/index.md): {page['description']}" in text
    assert text.rstrip().splitlines()[-2:] == [
        f"- [{OWN.title('terms.md')}]({twin_url('terms.md')})",
        f"- [{OWN.title('accessibility.md')}]({twin_url('accessibility.md')})",
    ]
    assert text.index(f"## {AGENT['llms']['about_heading']}") > text.index(f"({BASE}clinics/index.md)")


def test_pages_point_to_their_twin_in_the_head(built: Path) -> None:
    link = '<link rel="alternate" type="text/markdown" href="{}">'
    for name, twin in {
        "index.html": f"{BASE}index.md",
        "agencies/index.html": f"{BASE}agencies/index.md",
        "labels/usa/index.html": f"{BASE}labels/usa/index.md",
        "about/index.html": f"{BASE}about/index.md",
        "terms/index.html": f"{BASE}terms/index.md",
    }.items():
        html = (built / "out" / name).read_text(encoding="utf-8")
        assert link.format(twin) in html and html.index(link.format(twin)) < html.index("</head>"), name
    for name in ("costs/index.html", "404.html"):  # a redirect stub and the 404 page have no twin
        assert 'rel="alternate"' not in (built / "out" / name).read_text(encoding="utf-8"), name


def test_the_search_does_not_index_the_new_files(built: Path) -> None:
    index = json.loads((built / "out" / "search" / "search_index.json").read_text(encoding="utf-8"))
    locations = {doc["location"] for doc in index["docs"]}
    assert not any(AGENT["twin_file"] in location or "llms" in location or "_agent" in location for location in locations)
    assert {location.split("#")[0] for location in locations} <= {
        "", "agencies/", "clinics/", "labels/usa/", "labels/georgia/",
    }
    assert not (built / "out" / AGENT["dir"]).exists()  # the folder itself is not shipped


def test_step_9_owns_the_agent_files(built: Path) -> None:
    mkdocs = yaml.safe_load((built / "mkdocs.yml").read_text(encoding="utf-8"))
    assert mkdocs["exclude_docs"] == f"/{AGENT['dir']}/\n/{STAMP_FILE}"
    assert (built / "docs" / AGENT["llms_file"]).is_file()
    assert (built / "docs" / STAMP_FILE).is_file() and not (built / "out" / STAMP_FILE).exists()
    assert (built / "docs" / AGENT["dir"] / "index.md").is_file()
