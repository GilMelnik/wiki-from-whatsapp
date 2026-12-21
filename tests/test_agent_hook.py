"""The agents' copies made from the docs files (``step_12_site.agent_hook``): a docs file turned
back into its text for every kind of content step 12 writes, the orphan marks and definitions
dropped, and the mkdocs hook making the twins and the index again at the build, the same as step
12 on an unedited site and following an edit of a docs file (``mkdocs build --strict``).
Synthetic pages (``tests.site_fixtures``)."""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from step_6_plan import operations
from step_12_site.agent_hook import Twins, body_text, read_docs_page, split_page, without_orphans
from step_12_site.agent_pages import TWINS, agent_settings, twin_url
from step_12_site.content import Site
from step_12_site.link_check import LinkChecks
from step_12_site.run import build_site
from tests import test_site_web_links
from tests.claim_fixtures import claim_records, write_claim_inputs
from tests.site_fixtures import IDS, build_html, make_page, make_site_plan, mkdocs_build, run_site
from utils.config import PROJECT_ROOT, section

SITE = section("site")
AGENT = SITE["agent_markdown"]
REFERENCES = SITE["references"]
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
# What agents read of it: each run of marks one tag, from the references step 12 wrote for the
# claims of ``claim_records(4)`` (IDS[1]: 2/2023 to 6/2024, IDS[2]: 3/2023 to 6/2024, IDS[3]: 4/2023).
DATED = (
    "פתיח על [[clinics|כותרת clinics]] ועל [[clinics|המרפאות]], [[agencies|העלויות]] ו[[label:usa|ארה\"ב]].[2/2023–6/2024]\n\n"
    "## רקע\n\nבאתר https://www.example.gov.il/he/some_form_2024 ובכתובת unit_b@example.org.[2/2023–6/2024]\n"
    "לא פורסם: בית החולים וnowhere.\n\n"
    "### פרטים\n\n- פריט ראשון [4/2023]\n- פריט שני\n\n1. צעד.[3/2023–6/2024]\n2. צעד שני\n\n"
    "סוף המשפט[4/2023] והמשך.\n"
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
    assert index["pages"][0]["text"] == page.agent_text(TWINS.dates) == DATED
    assert index["pages"][0]["out_links"] == ["clinics"]


def test_the_take_in_reads_the_marks_as_before(built: Path) -> None:
    """The take-in of edits made in the repository reads a docs file with its marks; the date
    tags are another reading of the same file, for the agents only."""
    docs = _docs(built, "agencies.md")
    assert read_docs_page(docs, TWINS.labels_dir, "agencies.md").text == TEXT
    assert body_text(split_page(docs, "agencies.md")[1], TWINS.labels_dir) == TEXT


def test_the_twin_of_a_wiki_page_is_its_text_with_links_to_the_twins_and_date_tags(built: Path) -> None:
    twin = _docs(built, f"{AGENT['dir']}/agencies/{AGENT['twin_file']}")
    assert f"Web page: {BASE}agencies/\n\n{AGENT['dates_line']}\n\nפתיח על " in twin
    assert f"פתיח על [כותרת clinics]({BASE}clinics/index.md) ועל [המרפאות]({BASE}clinics/index.md), " \
           f"[העלויות]({BASE}agencies/index.md) ו[ארה\"ב]({BASE}labels/usa/index.md).[2/2023–6/2024]\n" in twin
    assert "באתר https://www.example.gov.il/he/some_form_2024 ובכתובת unit_b@example.org.[2/2023–6/2024]\n" in twin
    assert "- פריט ראשון [4/2023]\n- פריט שני" in twin and "סוף המשפט[4/2023] והמשך." in twin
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
    _edit(built, "agencies.md", " · אפריל 2023 · ", " · מאי 2025 · ")  # IDS[3]'s month, by hand
    result = mkdocs_build(built / "mkdocs.yml", built / "out")
    assert result.returncode == 0, result.stderr
    # the docs folder is as step 12 wrote it: the build made the copies in the site only
    assert _docs(built, twin_path) == twin_before and _docs(built, INDEX_FILE) == index_before
    twin, index = _out(built, f"agencies/{AGENT['twin_file']}"), json.loads(_out(built, INDEX_FILE))
    assert "פתיח קצר על [כותרת clinics]" in twin and "- פריט ראשון\n" in twin
    text = index["pages"][0]["text"]
    assert text.startswith("פתיח קצר על [[clinics|כותרת clinics]]")
    # IDS[1]'s first mark lost its definition, IDS[2]'s marks too: both dropped; IDS[3]'s stays,
    # its tag the month its definition now says
    assert "[^" not in text and text.count("[5/2025]") == 1 and "[4/2023]" not in text
    assert "סוף המשפט[5/2025] והמשך." in text and "סוף המשפט[5/2025] והמשך." in twin
    assert "ארה\"ב]].\n" in text and "unit_b@example.org.\n" in text and "1. צעד.\n" in text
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
_TAGS = re.compile(r"[ \t]*\[\d{1,2}/\d{4}(?:–\d{1,2}/\d{4})?\]")


def _drop(match: re.Match[str]) -> str:
    following = match.string[match.end():match.end() + 1]
    return "" if not following or following in " \t\n.,;:!?)]" else " "


def _old_twin_body(site: Site, page_id: str) -> str:
    return _OLD_MARKS.sub(_drop, site.resolve_links(page_id, twin_url, report=False)).strip()


def _untagged_body(twin: str) -> str:
    """The body of a wiki page's twin without its date tags (and the header's line on them)."""
    body = twin.split("\n\n", 3)[3].removeprefix(f"{AGENT['dates_line']}\n\n").rsplit("\n\n---\n", 1)[0]
    return _TAGS.sub(_drop, body)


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
        assert _untagged_body(twin) == _old_twin_body(site, page_id), page_id
        assert (AGENT["dates_line"] in twin) == (page_id == "agencies") == bool(_TAGS.search(twin)), page_id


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
    assert _untagged_body(twin) == _old_twin_body(site, "agencies")
    assert f"[עם `קוד` בטקסט]({BASE}clinics/index.md)" in twin
    entry = json.loads(_docs(tmp_path, INDEX_FILE))["pages"][0]
    assert entry["text"] == "ראו [[clinics|עם `קוד` בטקסט]] וגם `[x](clinics.md)`.[2/2023–6/2024]\n"
    assert entry["out_links"] == ["clinics"]


# ------------------------------------------------------------------ date tags (task 130)

def _reference(mark: str, when: str | None) -> str:
    """A definition line as step 12 writes it (``references.reference_text``), ``when`` its date."""
    parts = [mark, *([when] if when else []), "3 משתתפים בשיחה"]
    return f"[^{mark}]: {REFERENCES['start_mark']}{REFERENCES['separator'].join(parts)}"


def _span(first: str, last: str) -> str:
    return REFERENCES["date_range"].format(first=first, last=last)


def _agent_text(body: str, references: dict[str, str | None]) -> str:
    """What agents read of a docs file with ``body`` and a definition line per ``references``."""
    definitions = "\n".join(_reference(mark, when) for mark, when in references.items())
    page = read_docs_page(f"---\ntitle: א\n---\n\n{body}\n{definitions}\n", TWINS.labels_dir, "page.md")
    return page.agent_text(TWINS.dates)


MAY = {"a": "מאי 2024"}


@pytest.mark.parametrize(("body", "references", "text"), [
    ("א.[^a]\n", MAY, "א.[5/2024]\n"),  # a run of one mark
    ("א.[^a][^b] ב.\n", {**MAY, "b": "מאי 2024"}, "א.[5/2024] ב.\n"),  # several marks, one month
    ("א.[^a][^b]\n", {**MAY, "b": "פברואר 2026"}, "א.[5/2024–2/2026]\n"),  # several months
    ("א.[^a]\n", {"a": _span("מאי 2024", "פברואר 2026")}, "א.[5/2024–2/2026]\n"),  # a reference that is a range
    ("א.[^b][^a]\n", {"a": _span("מאי 2024", "יוני 2024"), "b": "ינואר 2023"}, "א.[1/2023–6/2024]\n"),
    ("א.[^a] ב.[^z]\n", MAY, "א.[5/2024] ב.\n"),  # a mark without a definition goes, as before
    ("א.[^a] ב.[^b] ג [^b] ד.\n", {**MAY, "b": None}, "א.[5/2024] ב. ג ד.\n"),  # a definition without a date
    ("א.[^b][^a]\n", {**MAY, "b": None}, "א.[5/2024]\n"),
    ("א.[^a] ב.[^b]\n", {"a": "מאי–יוני 2024", "b": "May 2024"}, "א. ב.\n"),  # dates the hook cannot read
    ("א [^a] ב\n", MAY, "א [5/2024] ב\n"),  # the space before the run stays
    ("- פריט [^a]\n- שני\n", MAY, "- פריט [5/2024]\n- שני\n"),  # a list item
    ("א.[^a] ב.[^b]\n", {**MAY, "b": "פברואר 2026"}, "א.[5/2024] ב.[2/2026]\n"),  # two runs in one paragraph
    ("קוד `[^a]` וגם.[^a]\n\n```\n[^a]\n```\n", MAY, "קוד `[^a]` וגם.[5/2024]\n\n```\n[^a]\n```\n"),  # code
])
def test_each_run_of_marks_becomes_one_date_tag(body: str, references: dict[str, str | None], text: str) -> None:
    assert _agent_text(body, references) == text


def test_the_date_part_is_read_from_any_place_of_the_definition() -> None:
    dates = TWINS.dates
    assert dates.months_of(f"{REFERENCES['start_mark']}g-1 · מאי 2024 · 3 משתתפים בשיחה") == ((2024, 5),)
    assert dates.months_of("g-1 · 3 משתתפים בשיחה · הערה · דצמבר 2025") == ((2025, 12),)
    assert dates.months_of(f"g-1 · {_span('מרץ 2023', 'יוני 2024')}") == ((2023, 3), (2024, 6))
    assert dates.months_of("g-1 · מאי 2024–יוני 2024") == ((2024, 5), (2024, 6))  # the range's spaces left out
    assert dates.months_of("g-1 · נכתב במאי 2024") == () and dates.months_of("") == ()
    assert dates.months_of("g-1 · מאי 0999") == ()  # a year the references never write is no date


def test_the_twin_names_the_tags_only_when_it_has_some(built: Path) -> None:
    for page_id in ("agencies", "clinics"):  # both cite claims
        twin = _docs(built, f"{AGENT['dir']}/{page_id}/{AGENT['twin_file']}")
        assert twin.split("\n\n")[3] == AGENT["dates_line"], page_id
    _edit(built, "clinics.md", f"המרפאות.[^{IDS[2]}]", "המרפאות.")
    result = mkdocs_build(built / "mkdocs.yml", built / "out")
    assert result.returncode == 0, result.stderr
    twin = _out(built, f"clinics/{AGENT['twin_file']}")
    assert AGENT["dates_line"] not in twin and twin.split("\n\n")[3] == "טקסט על המרפאות."
    assert json.loads(_out(built, INDEX_FILE))["pages"][1]["text"] == "טקסט על המרפאות.\n"


def test_the_deploy_builds_where_the_project_is_no_package(built: Path) -> None:
    """As ``.github/workflows/deploy.yml`` builds: the ``mkdocs`` command (not ``python -m``),
    no PYTHONPATH, from a folder where ``step_12_site`` cannot be imported: the hook takes its
    sibling ``agent_dates`` from its own folder and makes the files step 12 wrote."""
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    probe = subprocess.run([sys.executable, "-c", "import step_12_site.agent_dates"], cwd=built, env=env,
                           capture_output=True, text=True, check=False)
    assert probe.returncode != 0 and "No module named 'step_12_site'" in probe.stderr, probe.stderr
    out = built / "deployed"
    result = subprocess.run([str(Path(sys.executable).parent / "mkdocs"), "build", "--strict", "-d", str(out)],
                            cwd=built, env=env, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert (out / INDEX_FILE).read_text(encoding="utf-8") == _docs(built, INDEX_FILE)
    assert json.loads(_docs(built, INDEX_FILE))["pages"][0]["text"] == DATED
    for page_id in ("agencies", "clinics"):
        assert (out / page_id / AGENT["twin_file"]).read_text(encoding="utf-8") \
            == _docs(built, f"{AGENT['dir']}/{page_id}/{AGENT['twin_file']}")


def test_the_hook_takes_the_file_beside_it_whatever_else_is_on_the_path(built: Path, tmp_path: Path) -> None:
    """Another checkout of the project on PYTHONPATH, one without ``agent_dates`` (an older one,
    say), does not come between the hook and the file beside it: mkdocs loads the hook from its
    path, so it imports its sibling by the plain name."""
    other = tmp_path / "another_checkout" / "step_12_site"
    other.mkdir(parents=True)
    (other / "__init__.py").write_text("", encoding="utf-8")
    out = built / "with_another_checkout"
    result = subprocess.run([str(Path(sys.executable).parent / "mkdocs"), "build", "--strict", "-d", str(out)],
                            cwd=built, env={**os.environ, "PYTHONPATH": str(other.parent)},
                            capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert (out / INDEX_FILE).read_text(encoding="utf-8") == _docs(built, INDEX_FILE)


def _imported(path: Path) -> list[str]:
    nodes = list(ast.walk(ast.parse(path.read_text(encoding="utf-8"))))
    return ([alias.name for node in nodes if isinstance(node, ast.Import) for alias in node.names]
            + [node.module for node in nodes if isinstance(node, ast.ImportFrom) and node.module])


def test_the_hook_imports_only_what_the_deploy_has() -> None:
    """The deploy installs mkdocs-material only (yaml comes with mkdocs) and rebuilds when a file
    the build reads changes: the hook's own sibling is one of the workflow's ``paths``."""
    installed = {*sys.stdlib_module_names, "yaml", "mkdocs"}
    folder = PROJECT_ROOT / "step_12_site"
    own = {name: [module for module in _imported(folder / name) if module.split(".")[0] not in installed]
           for name in ("agent_hook.py", "agent_dates.py")}
    assert own == {"agent_hook.py": ["step_12_site.agent_dates", "agent_dates"], "agent_dates.py": []}
    workflow = yaml.safe_load((PROJECT_ROOT / ".github" / "workflows" / "deploy.yml").read_text(encoding="utf-8"))
    paths = workflow[True]["push"]["paths"]  # YAML 1.1 reads the key ``on`` as true
    assert {"step_12_site/agent_hook.py", "step_12_site/agent_dates.py"} <= set(paths)
