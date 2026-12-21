"""The agents' copies made from the docs files (``step_12_site.agent_hook``): a docs file turned
back into its text for every kind of content step 12 writes, the orphan marks and definitions
dropped, and the mkdocs hook making the twins and the index again at the build, the same as step
12 on an unedited site and following an edit of a docs file (``mkdocs build --strict``).
Synthetic pages (``tests.site_fixtures``)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from step_6_plan import operations
from step_12_site.agent_hook import Twins, read_docs_page, split_page, without_orphans
from step_12_site.agent_pages import TWINS, agent_settings, twin_url
from step_12_site.content import Site
from step_12_site.link_check import LinkChecks
from step_12_site.run import build_site
from tests import test_site_web_links
from tests.claim_fixtures import claim_records, write_claim_inputs
from tests.site_fixtures import IDS, build_html, make_page, make_site_plan, mkdocs_build, run_site
from utils.config import section

SITE = section("site")
AGENT = SITE["agent_markdown"]
INDEX_FILE = section("mcp")["index_file"]
BASE = SITE["url"]
# Every kind of content step 12 writes: wiki links with and without text, to a merged id
# (costs, merged into agencies), to nothing published (hospital, nowhere) and to a label; an
# address with an underscore and an e-mail address; headings (they get anchors); lists; marks
# at the end of sentences and inside them; a stored definition (taken out by the build).
BODY = (
    f"פתיח על [[clinics]] ועל [[clinics|המרפאות]], [[costs|העלויות]] ו[[label:usa|ארה\"ב]].[^{IDS[1]}]\n\n"
    f"## רקע\n\nבאתר https://www.example.gov.il/he/some_form_2024 ובכתובת unit_b@example.org.[^{IDS[1]}][^{IDS[2]}]\n"
    f"לא פורסם: [[hospital|בית החולים]] ו[[nowhere]].\n\n"
    f"### פרטים\n\n- פריט ראשון [^{IDS[3]}]\n- פריט שני\n\n1. צעד.[^{IDS[2]}]\n2. צעד שני\n\n"
    f"סוף המשפט[^{IDS[3]}] והמשך.\n\n[^{IDS[1]}]: ישן.\n"
)
TEXT = (
    f"פתיח על [[clinics|כותרת clinics]] ועל [[clinics|המרפאות]], [[agencies|העלויות]] ו[[label:usa|ארה\"ב]].[^{IDS[1]}]\n\n"
    f"## רקע\n\nבאתר https://www.example.gov.il/he/some_form_2024 ובכתובת unit_b@example.org.[^{IDS[1]}][^{IDS[2]}]\n"
    f"לא פורסם: בית החולים וnowhere.\n\n"
    f"### פרטים\n\n- פריט ראשון [^{IDS[3]}]\n- פריט שני\n\n1. צעד.[^{IDS[2]}]\n2. צעד שני\n\n"
    f"סוף המשפט[^{IDS[3]}] והמשך.\n"
)


@pytest.fixture()
def built(tmp_path: Path) -> Path:
    """A strict build of a merged plan with ``BODY`` on agencies and a short page clinics."""
    plan = operations.merge(make_site_plan(), "agencies", ["costs"]).plan
    pages = {"agencies": make_page(plan, "agencies", BODY, labels=("usa",)),
             "clinics": make_page(plan, "clinics", "טקסט על המרפאות.[^%s]\n" % IDS[2], labels=("usa",))}
    build_html(tmp_path, plan, pages)
    return tmp_path


def _docs(built: Path, name: str) -> str:
    return (built / "docs" / name).read_text(encoding="utf-8")


def _out(built: Path, name: str) -> str:
    return (built / "out" / name).read_text(encoding="utf-8")


def _edit(built: Path, name: str, old: str, new: str) -> None:
    path = built / "docs" / name
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, old
    path.write_text(text.replace(old, new), encoding="utf-8")


def test_a_docs_file_turns_back_into_its_text(built: Path) -> None:
    docs = _docs(built, "agencies.md")
    assert "{#" in docs and "](<https://" in docs and f"[^{IDS[1]}]: " in docs  # what the text has not
    page = read_docs_page(docs, TWINS.labels_dir, "agencies.md")
    assert page.text == TEXT
    assert page.front_matter == split_page(docs, "agencies.md")[0] and page.front_matter["title"] == "כותרת agencies"
    assert page.out_links("agencies", ["agencies", "clinics"]) == ["clinics"]  # no self, no label
    index = json.loads(_docs(built, INDEX_FILE))
    assert index["pages"][0]["text"] == page.text and index["pages"][0]["out_links"] == ["clinics"]


def test_the_twin_of_a_wiki_page_is_its_text_with_links_to_the_twins_and_no_marks(built: Path) -> None:
    twin = _docs(built, f"{AGENT['dir']}/agencies/{AGENT['twin_file']}")
    assert f"פתיח על [כותרת clinics]({BASE}clinics/index.md) ועל [המרפאות]({BASE}clinics/index.md), " \
           f"[העלויות]({BASE}agencies/index.md) ו[ארה\"ב]({BASE}labels/usa/index.md).\n" in twin
    assert "באתר https://www.example.gov.il/he/some_form_2024 ובכתובת unit_b@example.org.\n" in twin
    assert "- פריט ראשון\n- פריט שני" in twin and "סוף המשפט והמשך." in twin
    assert "[^" not in twin and "{#" not in twin


@pytest.mark.parametrize(("body", "kept"), [
    ("א.[^a] ב.[^b]\n\n[^a]: הגדרה\n", "א.[^a] ב.\n\n[^a]: הגדרה\n"),  # a mark without its definition
    ("א.[^a] ב.\n\n[^a]: הגדרה\n[^b]: יתומה\n", "א.[^a] ב.\n\n[^a]: הגדרה\n"),  # a definition without its mark
    ("א [^b] ב[^b][^a] ג[^b]\n\n[^a]: ה\n", "א ב[^a] ג\n\n[^a]: ה\n"),
    ("```\n[^b]\n```\n[^b]: ה\n", "```\n[^b]\n```\n"),  # code is no mark
])
def test_orphans_are_dropped(body: str, kept: str) -> None:
    assert without_orphans(body) == kept


def test_the_settings_reach_the_hook_through_extra() -> None:
    assert Twins.of(agent_settings()) == TWINS
    assert TWINS.site_url == BASE and TWINS.index_file == INDEX_FILE and TWINS.labels_dir == SITE["labels_dir"]


def test_the_hook_ships_what_step_12_wrote_on_an_unedited_site(built: Path) -> None:
    assert _out(built, INDEX_FILE) == _docs(built, INDEX_FILE)
    for page_id in ("agencies", "clinics"):
        assert _out(built, f"{page_id}/{AGENT['twin_file']}") == _docs(built, f"{AGENT['dir']}/{page_id}/{AGENT['twin_file']}")


def test_an_edit_of_a_docs_file_reaches_the_agents_copies_at_the_build(built: Path) -> None:
    twin_path = f"{AGENT['dir']}/agencies/{AGENT['twin_file']}"
    twin_before, index_before = _docs(built, twin_path), _docs(built, INDEX_FILE)
    _edit(built, "agencies.md", "פתיח על [כותרת clinics]", "פתיח קצר על [כותרת clinics]")
    _edit(built, "agencies.md", f"פריט ראשון [^{IDS[3]}]", "פריט ראשון")  # a mark, its definition kept
    _edit(built, "agencies.md", f"[^{IDS[1]}][^{IDS[2]}]\nלא", f"[^{IDS[2]}]\nלא")  # a mark ...
    _edit(built, "agencies.md", f"[^{IDS[1]}]: ", "[^unused]: ")  # ... and its definition, by hand
    docs = _docs(built, "agencies.md")
    _edit(built, "agencies.md", next(line for line in docs.splitlines() if line.startswith(f"[^{IDS[2]}]: ")) + "\n", "")
    result = mkdocs_build(built / "mkdocs.yml", built / "out")
    assert result.returncode == 0, result.stderr
    # the docs folder is as step 12 wrote it: the build made the copies in the site only
    assert _docs(built, twin_path) == twin_before and _docs(built, INDEX_FILE) == index_before
    twin, index = _out(built, f"agencies/{AGENT['twin_file']}"), json.loads(_out(built, INDEX_FILE))
    assert "פתיח קצר על [כותרת clinics]" in twin and "- פריט ראשון\n" in twin
    text = index["pages"][0]["text"]
    assert text.startswith("פתיח קצר על [[clinics|כותרת clinics]]")
    # IDS[1]'s first mark lost its definition, IDS[2]'s marks too: both dropped; IDS[3] stays
    assert f"[^{IDS[1]}]" not in text and f"[^{IDS[2]}]" not in text and text.count(f"[^{IDS[3]}]") == 1
    assert "unit_b@example.org.\n" in text and "1. צעד.\n" in text
    assert index["pages"][1] == json.loads(index_before)["pages"][1]  # clinics as it was
    html = _out(built, "agencies/index.html")
    assert "[^" not in html and "unused" not in html
    assert html.count('class="footnote-ref"') == 1  # IDS[3]'s mark, the only one left


def test_a_new_heading_with_its_own_anchor_builds(built: Path) -> None:
    _edit(built, "agencies.md", "סוף המשפט", "## חדש {#my-new-section}\n\nסוף המשפט")
    result = mkdocs_build(built / "mkdocs.yml", built / "out")
    assert result.returncode == 0, result.stderr
    assert 'id="my-new-section"' in _out(built, "agencies/index.html")
    assert "\n## חדש\n" in json.loads(_out(built, INDEX_FILE))["pages"][0]["text"]


# The twin's body as step 12 made it before the twins were made from the docs files: the
# stored body with its links resolved to the twins and the claims' marks taken out.
_OLD_MARKS = re.compile(r"[ \t]*(?:\[\^g-[0-9a-f]+\](?!:))+")


def _old_twin_body(site: Site, page_id: str) -> str:
    def drop(match: re.Match[str]) -> str:
        following = match.string[match.end():match.end() + 1]
        return "" if not following or following in " \t\n.,;:!?)]" else " "

    return _OLD_MARKS.sub(drop, site.resolve_links(page_id, twin_url, report=False)).strip()


@pytest.mark.parametrize("body", [
    BODY,
    test_site_web_links.BODY,
    (f"פתיח [[clinics]] [[label:georgia]] [[hospital|ב]] **ע**_ב_.[^{IDS[1]}]\n\n### כותרת [[clinics|מ]]\n\n"
     f"1. פריט ראשון.[^{IDS[2]}]\n2. שני\n\n> ציטוט [^{IDS[3]}]\n\n```\n[[later-page]] [^{IDS[3]}]\n```\n\nסוף  \n"),
])
def test_the_twins_are_the_ones_step_12_made_before(tmp_path: Path, body: str) -> None:
    plan = operations.merge(make_site_plan(), "agencies", ["costs"]).plan
    pages = {"agencies": make_page(plan, "agencies", body, labels=("usa",)),
             "clinics": make_page(plan, "clinics", "טקסט.\n", labels=("usa",))}
    sources = write_claim_inputs(claim_records(4), tmp_path)
    run_site(tmp_path, plan, pages, sources=sources)
    site = build_site(plan_path=tmp_path / "plan.json", pages_path=tmp_path / "wiki_pages.json",
                      sources=sources, threads_path=tmp_path / "threads.json",
                      decisions_path=tmp_path / "none.json", numbers_files=None,
                      links=lambda found: LinkChecks(tmp_path / "web_links.json", {}))[0]
    for page_id in ("agencies", "clinics"):
        twin = _docs(tmp_path, f"{AGENT['dir']}/{page_id}/{AGENT['twin_file']}")
        assert twin.split("\n\n", 3)[3].rsplit("\n\n---\n", 1)[0] == _old_twin_body(site, page_id), page_id


# ------------------------------------------------------------------ review round (2026-12-19)

def _text(body: str) -> str:
    """The text of a docs file with ``body`` under a short front matter."""
    return read_docs_page(f"---\ntitle: א\n---\n\n{body}", TWINS.labels_dir, "page.md").text


@pytest.mark.parametrize(("body", "text"), [
    ("א.[^a]\n\n[^a]: הגדרה\n\nב.\n", "א.[^a]\n\nב.\n"),  # a definition in the middle
    ("א.[^a]\n\n[^a]: הגדרה\n[^b]: עוד\n\nנוסף.[^b]\n", "א.[^a]\n\nנוסף.[^b]\n"),  # a paragraph after the list
    ("א.[^a]\n\n[^a]: הגדרה\nנוסף.\n", "א.[^a]\n\nנוסף.\n"),  # right under the last definition
    ("א.[^a]\n[^a]: הגדרה\nנוסף.\n", "א.[^a]\n\nנוסף.\n"),
])
def test_text_around_definitions_gets_its_normal_spacing(body: str, text: str) -> None:
    assert _text(body) == text


def test_inline_code_is_neither_a_link_nor_a_mark() -> None:
    body = "קוד `[x](clinics.md)` ו`[^q]` וגם [x](clinics.md).\n"
    assert _text(body) == "קוד `[x](clinics.md)` ו`[^q]` וגם [[clinics|x]].\n"
    assert without_orphans(body) == body
    assert read_docs_page(f"---\ntitle: א\n---\n\n{body}", TWINS.labels_dir, "page.md").out_links("p", ["clinics"]) \
        == ["clinics"]


def test_a_byte_order_mark_is_no_content_and_a_broken_front_matter_names_its_file(built: Path) -> None:
    docs = _docs(built, "agencies.md")
    assert read_docs_page("\ufeff" + docs, TWINS.labels_dir, "agencies.md") == read_docs_page(
        docs, TWINS.labels_dir, "agencies.md")
    for broken in ("title: [\n", "- a list\n"):
        with pytest.raises(ValueError, match="agencies.md"):
            read_docs_page(f"---\n{broken}---\n\nטקסט\n", TWINS.labels_dir, "agencies.md")
    with pytest.raises(ValueError, match="agencies.md"):
        read_docs_page("טקסט\n", TWINS.labels_dir, "agencies.md")


def test_the_hook_reads_a_page_with_a_byte_order_mark_and_names_a_broken_one(built: Path) -> None:
    index = _docs(built, INDEX_FILE)
    (built / "docs" / "agencies.md").write_text("\ufeff" + _docs(built, "agencies.md"), encoding="utf-8")
    result = mkdocs_build(built / "mkdocs.yml", built / "out")
    assert result.returncode == 0, result.stderr
    assert _out(built, INDEX_FILE) == index
    _edit(built, "agencies.md", "title: כותרת agencies\n", "title: [כותרת\n")
    result = mkdocs_build(built / "mkdocs.yml", built / "out")
    assert result.returncode != 0 and "agencies.md" in result.stderr, result.stderr


def test_a_paragraph_right_under_the_last_definition_is_drawn_in_the_body(built: Path) -> None:
    docs = _docs(built, "agencies.md")
    (built / "docs" / "agencies.md").write_text(docs.rstrip("\n") + "\nפסקה שנוספה בסוף.\n", encoding="utf-8")
    result = mkdocs_build(built / "mkdocs.yml", built / "out")
    assert result.returncode == 0, result.stderr
    html = _out(built, "agencies/index.html")
    assert html.index("פסקה שנוספה בסוף.") < html.index('<div class="footnote">')
    assert json.loads(_out(built, INDEX_FILE))["pages"][0]["text"].endswith("\n\nפסקה שנוספה בסוף.\n")


def test_a_link_whose_text_holds_inline_code_is_a_link(tmp_path: Path) -> None:
    """Its twin and its index text are what step 12 made before the twins were made from the
    docs files (f28d956)."""
    plan = make_site_plan()
    body = f"ראו [[clinics|עם `קוד` בטקסט]] וגם `[x](clinics.md)`.[^{IDS[1]}]\n"
    sources = write_claim_inputs(claim_records(4), tmp_path)
    run_site(tmp_path, plan, {"agencies": make_page(plan, "agencies", body), "clinics": make_page(plan, "clinics", "ט.\n")},
             sources=sources)
    site = build_site(plan_path=tmp_path / "plan.json", pages_path=tmp_path / "wiki_pages.json",
                      sources=sources, threads_path=tmp_path / "threads.json",
                      decisions_path=tmp_path / "none.json", numbers_files=None,
                      links=lambda found: LinkChecks(tmp_path / "web_links.json", {}))[0]
    twin = _docs(tmp_path, f"{AGENT['dir']}/agencies/{AGENT['twin_file']}")
    assert twin.split("\n\n", 3)[3].rsplit("\n\n---\n", 1)[0] == _old_twin_body(site, "agencies")
    assert f"[עם `קוד` בטקסט]({BASE}clinics/index.md)" in twin
    entry = json.loads(_docs(tmp_path, INDEX_FILE))["pages"][0]
    assert entry["text"] == f"ראו [[clinics|עם `קוד` בטקסט]] וגם `[x](clinics.md)`.[^{IDS[1]}]\n"
    assert entry["out_links"] == ["clinics"]
