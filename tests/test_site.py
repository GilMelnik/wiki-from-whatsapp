"""Step 12 on synthetic inputs: nav, links, label pages, home page, redirects, cleanup, re-runs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from step_6_plan import operations
from step_12_site.agent_pages import twin_docs_path, twin_url
from step_12_site.build_stamp import STAMP_FILE, stamp_time
from step_12_site.hebrew_search import prefix_variants
from step_12_site.run import run, sync_docs
from tests.claim_fixtures import claim_records, write_claim_inputs
from tests.site_fixtures import (
    ANCHORS_FILE,
    FIRST_MESSAGE,
    IDS,
    LAST_MESSAGE,
    FakeAnchors,
    home_opening,
    home_sentence,
    issues_of,
    make_page,
    make_site_plan,
    make_threads,
    run_site,
    strip_anchors,
    write_count_inputs,
)
from utils.paths import Artifact
from utils.threads_io import messages_period
from utils.config import PROJECT_ROOT, section
from utils.okf import parse_page

AGENCIES_BODY = (
    "## רקע\n\nראו [[costs|עלויות]], [[clinics]] ו-[[hospital|בית חולים]] וגם [[nowhere]].\n\n"
    'תגיות: [[label:usa|ארה"ב]] ו-[[label:georgia]]. קישור עצמי: [[agencies|כאן]].\n\n'
    f"קוד: `[[costs]]`\n\n```\n[[clinics]]\n```\n\nמקור.[^{IDS[1]}]\n\n[^{IDS[1]}]: טענה.\n"
)


def _pages(plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        "agencies": make_page(plan, "agencies", AGENCIES_BODY, labels=("usa",), related=("costs", "hospital")),
        "costs": make_page(plan, "costs", "## עלויות\n\nחזרה ל[[agencies]].\n", status="draft"),
        "clinics": make_page(plan, "clinics", "## מרפאות\n\nטקסט.\n", labels=("usa",), summary="סיכום"),
    }


@pytest.fixture
def built(tmp_path: Path) -> tuple[Path, dict[str, Any]]:
    plan = make_site_plan()
    return tmp_path / "docs", run_site(tmp_path, plan, _pages(plan))


def _read(docs: Path, name: str) -> tuple[dict[str, Any], str]:
    return parse_page(strip_anchors((docs / name).read_text(encoding="utf-8")))


def test_nav_follows_the_tree_and_skips_categories_without_published_pages(
    built: tuple[Path, dict[str, Any]],
) -> None:
    docs, _ = built
    nav = yaml.safe_load((docs.parent / "mkdocs.yml").read_text(encoding="utf-8"))["nav"]
    assert nav == [
        {"בית": "index.md"},
        {"לפני": [{"בחירה": [{"כותרת agencies": "agencies.md"}, {"כותרת costs": "costs.md"}]}]},
        {"במהלך": [{"רפואי": [{"כותרת clinics": "clinics.md"}]}]},
        {"תגיות": [{"מדינות": [{"ארצות הברית": "labels/usa.md"}]}]},
    ]


def test_mkdocs_config_keeps_the_site_basics(built: tuple[Path, dict[str, Any]]) -> None:
    docs, _ = built
    config = yaml.safe_load((docs.parent / "mkdocs.yml").read_text(encoding="utf-8"))
    site = section("site")
    assert config["site_url"] == site["url"]
    assert config["docs_dir"] == "docs"
    assert config["theme"]["custom_dir"] == str(PROJECT_ROOT / site["custom_dir"])
    assert config["extra"]["coffee_url"] == site["coffee_url"]
    assert "footnotes" in config["markdown_extensions"]
    assert config["not_in_nav"] == "/about.md\n/terms.md\n/accessibility.md\n/contribute.md"  # the info pages and the hand-written one


def test_missing_things_are_reported(built: tuple[Path, dict[str, Any]]) -> None:
    _, result = built
    assert issues_of(result, "page_not_written") == [("hospital", ""), ("later-page", "")]
    assert issues_of(result, "broken_page_link") == [("agencies", "hospital"), ("agencies", "nowhere")]
    assert issues_of(result, "broken_label_link") == [("agencies", "georgia")]
    assert issues_of(result, "label_not_carried") == [("", "georgia")]
    assert issues_of(result, "related_not_published") == [("agencies", "hospital")]
    assert result["issue_counts"]["broken_page_link"] == 2
    assert (result["published"], result["labels"], result["redirects"]) == (3, 1, 0)


def test_wiki_links_are_resolved_outside_code(built: tuple[Path, dict[str, Any]]) -> None:
    docs, _ = built
    front_matter, body = _read(docs, "agencies.md")
    assert "[עלויות](costs.md)" in body
    assert "[כותרת clinics](clinics.md)" in body  # no display text: the target's title
    assert "ו-בית חולים וגם nowhere." in body  # not published: plain text, no link
    assert '[ארה"ב](labels/usa.md)' in body
    assert "ו-גאורגיה." in body  # a label nobody carries has no page: its title, unlinked
    assert "[כאן](agencies.md)" in body
    assert "`[[costs]]`" in body and "```\n[[clinics]]\n```" in body
    # a body stored with its definition (older step 8): the stored text gives way to the reference
    reference = f"[^{IDS[1]}]: {section('site')['references']['start_mark']}{IDS[1]} · "
    assert reference in body and "טענה." not in body


def test_front_matter_round_trips_unchanged(built: tuple[Path, dict[str, Any]]) -> None:
    docs, _ = built
    plan = make_site_plan()
    for page_id, page in _pages(plan).items():
        front_matter, _ = _read(docs, f"{page_id}.md")
        # unchanged but for the listed name Entity1, which no body names
        assert front_matter == {**page["front_matter"], "entities": []}


def test_label_page_lists_the_pages_that_carry_it(built: tuple[Path, dict[str, Any]]) -> None:
    docs, _ = built
    meta, body = _read(docs, "labels/usa.md")
    assert meta == {"title": "ארצות הברית", "description": "ארה״ב"}
    assert body.splitlines()[-2:] == [
        "- [כותרת agencies](../agencies.md): תיאור agencies",
        "- [כותרת clinics](../clinics.md): תיאור clinics",
    ]
    assert not (docs / "labels" / "georgia.md").exists()


def test_home_page_presents_the_tree(built: tuple[Path, dict[str, Any]]) -> None:
    docs, _ = built
    meta, body = _read(docs, "index.md")
    assert meta["okf_version"] == section("pages")["okf_version"]
    assert meta["title"] == section("site")["mkdocs"]["site_name"]
    # two plain paragraphs (no box): the months of the first and the last message with the about
    # link, then the note on which country's surrogacy most pages describe
    assert body.split("\n\n")[:2] == home_opening(FIRST_MESSAGE, LAST_MESSAGE)
    assert "ינואר 2023" in body.split("\n\n")[0] and "יוני 2024" in body.split("\n\n")[0]
    assert body.split("\n\n")[0].endswith("](about.md).")
    assert "!!!" not in body
    lines = [line for line in body.splitlines() if line.startswith(("#", "-"))]
    assert lines == [
        "## לפני",
        "### בחירה",
        "- [כותרת agencies](agencies.md): תיאור agencies",
        "- [כותרת costs](costs.md): תיאור costs",
        "## במהלך",
        "### רפואי",
        "- [כותרת clinics](clinics.md): תיאור clinics",
    ]


def test_messages_period_is_the_earliest_and_the_latest_message_of_any_conversation() -> None:
    threads = make_threads("2025-05-05T10:00:00", "2022-10-08T20:49:00", "2026-08-31T23:59:00", "2024-01-01T00:00:00")
    assert messages_period(threads) == ("2022-10-08T20:49:00", "2026-08-31T23:59:00")
    with pytest.raises(ValueError, match="no message"):
        messages_period(make_threads())


def test_home_dates_are_those_of_the_first_and_the_last_message_not_of_the_claims(tmp_path: Path) -> None:
    """The claims all end in 2024; the chat runs on to 2026: the sentence follows the chat, in the
    markdown of the page and in its twin alike."""
    plan = make_site_plan()
    threads = make_threads("2026-08-31T23:59:00", "2022-10-08T20:49:00", "2025-01-02T10:00:00")
    run_site(tmp_path, plan, _pages(plan), threads=threads)
    docs = tmp_path / "docs"
    expected = home_sentence("2022-10-08T20:49:00", "2026-08-31T23:59:00")
    assert "אוקטובר 2022" in expected and "אוגוסט 2026" in expected
    assert _read(docs, "index.md")[1].split("\n\n")[0] == expected
    twin = (docs / twin_docs_path("index.md")).read_text(encoding="utf-8")
    assert home_sentence("2022-10-08T20:49:00", "2026-08-31T23:59:00", twin_url("about.md")) in twin.split("\n\n")


def test_home_dates_follow_the_edited_threads_file_when_there_is_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = make_site_plan()
    run_site(tmp_path, plan, _pages(plan))
    original, edited = tmp_path / "step_1" / "threads.json", tmp_path / "step_1" / "threads_edited.json"
    original.parent.mkdir()
    original.write_text(json.dumps(make_threads("2020-01-01T10:00:00", "2020-02-01T10:00:00")), encoding="utf-8")
    monkeypatch.setattr("utils.paths.THREADS", Artifact(original, edited))
    inputs = {"plan_path": tmp_path / "plan.json", "pages_path": tmp_path / "wiki_pages.json",
              "sources": write_claim_inputs(claim_records(4), tmp_path),
              "numbers_files": write_count_inputs(tmp_path / "counted"),
              "anchors_path": tmp_path / ANCHORS_FILE, "llm": FakeAnchors()}
    run(**inputs, docs_dir=tmp_path / "docs", mkdocs_path=tmp_path / "mkdocs.yml")
    assert _read(tmp_path / "docs", "index.md")[1].split("\n\n")[0] == home_sentence("2020-01-01T10:00:00", "2020-02-01T10:00:00")
    edited.write_text(json.dumps(make_threads("2021-03-01T10:00:00", "2021-04-01T10:00:00")), encoding="utf-8")
    run(**inputs, docs_dir=tmp_path / "docs", mkdocs_path=tmp_path / "mkdocs.yml")
    assert _read(tmp_path / "docs", "index.md")[1].split("\n\n")[0] == home_sentence("2021-03-01T10:00:00", "2021-04-01T10:00:00")


def test_a_missing_conversations_file_stops_step_9_and_names_step_1(tmp_path: Path) -> None:
    plan = make_site_plan()
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    run_site(inputs, plan, _pages(plan))
    with pytest.raises(FileNotFoundError, match=r"conversations \(step 1\)"):
        run(plan_path=inputs / "plan.json", pages_path=inputs / "wiki_pages.json",
            sources=write_claim_inputs(claim_records(4), inputs), threads_path=inputs / "absent.json",
            docs_dir=tmp_path / "docs", mkdocs_path=tmp_path / "mkdocs.yml")
    assert not (tmp_path / "docs").exists() and not (tmp_path / "mkdocs.yml").exists()


def test_a_moved_end_date_alone_rebuilds_the_home_page_and_its_twin(tmp_path: Path) -> None:
    """New messages and no new claim: nothing but the home page and its twin changes."""
    plan = make_site_plan()
    run_site(tmp_path, plan, _pages(plan))
    later = make_threads(FIRST_MESSAGE, "2026-08-31T10:00:00")
    written = run_site(tmp_path, plan, _pages(plan), threads=later)["written"]
    assert written == [*sorted(["index.md", twin_docs_path("index.md")]), STAMP_FILE]


def test_the_build_stamp_moves_exactly_when_the_run_changed_another_file(tmp_path: Path) -> None:
    plan = make_site_plan()
    run_site(tmp_path, plan, _pages(plan))
    stamp = tmp_path / "docs" / STAMP_FILE
    first = stamp.read_text(encoding="utf-8")
    assert stamp_time(first) and run_site(tmp_path, plan, _pages(plan))["written"] == []
    assert stamp.read_text(encoding="utf-8") == first  # nothing else changed: the stamp neither
    (tmp_path / "docs" / "labels" / "usa.md").unlink()  # only a file removed by hand comes back
    assert run_site(tmp_path, plan, _pages(plan))["written"] == ["labels/usa.md", STAMP_FILE]
    assert stamp_time(stamp.read_text(encoding="utf-8")) > stamp_time(first)


def test_a_page_that_references_itself_is_reported(tmp_path: Path) -> None:
    plan = make_site_plan()
    pages = {
        "agencies": make_page(plan, "agencies", "ראו [[agencies|כאן]] וגם [[clinics]].", related=("agencies", "clinics")),
        "clinics": make_page(plan, "clinics", "ראו [[agencies]].", related=("agencies",)),
    }
    result = run_site(tmp_path, plan, pages)
    assert issues_of(result, "self_page_link") == [("agencies", "agencies")]
    assert issues_of(result, "related_to_itself") == [("agencies", "agencies")]
    assert result["issue_counts"]["self_page_link"] == 1
    _, body = _read(tmp_path / "docs", "agencies.md")
    assert body.startswith("ראו [כאן](agencies.md) וגם [כותרת clinics](clinics.md).")  # reported, the text is not changed


def test_merged_ids_get_redirect_stubs_and_links_follow_them(tmp_path: Path) -> None:
    plan = operations.merge(make_site_plan(), "agencies", ["costs"]).plan
    plan = operations.merge(plan, "usa", ["georgia"]).plan
    pages = {
        "agencies": make_page(plan, "agencies", "ראו [[costs]] ו-[[label:georgia]].", labels=("georgia",)),
        "clinics": make_page(plan, "clinics", "טקסט.", labels=("usa",), related=("costs",)),
    }
    result = run_site(tmp_path, plan, pages)
    docs = tmp_path / "docs"
    _, body = _read(docs, "agencies.md")
    assert body == "ראו [כותרת agencies](agencies.md) ו-[ארצות הברית](labels/usa.md).\n"
    assert issues_of(result, "merged_page_link") == [("agencies", "costs")]
    assert issues_of(result, "self_page_link") == [("agencies", "costs")]  # "costs" is this page now
    assert issues_of(result, "merged_label_link") == [("agencies", "georgia")]
    meta, stub = _read(docs, "costs.md")
    assert meta == {"title": "כותרת agencies", "search": {"exclude": True}}
    assert '<meta http-equiv="refresh" content="0; url=../agencies/">' in stub
    assert "[כותרת agencies](agencies.md)" in stub
    _, label_stub = _read(docs, "labels/georgia.md")
    assert "url=../../labels/usa/" in label_stub and "[ארצות הברית](../labels/usa.md)" in label_stub
    config = yaml.safe_load((tmp_path / "mkdocs.yml").read_text(encoding="utf-8"))
    assert config["not_in_nav"] == "/costs.md\n/labels/georgia.md\n/about.md\n/terms.md\n/accessibility.md\n/contribute.md"
    assert result["redirects"] == 2


def test_rerun_on_unchanged_inputs_writes_nothing(tmp_path: Path) -> None:
    plan = make_site_plan()
    first = run_site(tmp_path, plan, _pages(plan))
    assert "mkdocs.yml" in first["written"] and "wiki_index.json" in first["written"]
    files = [path for path in tmp_path.rglob("*") if path.is_file() and path.suffix in (".md", ".yml", ".json")]
    stamps = {path: path.stat().st_mtime_ns for path in files}
    second = run_site(tmp_path, plan, _pages(plan))
    assert (second["written"], second["removed"]) == ([], [])
    inputs = ("plan.json", "wiki_pages.json", "claims.json", "entities.json", "audit.json", "threads.json",
              "chat_export.json", "classified.json", "assignments.json", "placement.json", "section_moves.json",
              "page_fixes.json", "proofread.json")
    changed = [path for path in files if path.name not in inputs]
    assert all(path.stat().st_mtime_ns == stamps[path] for path in changed)


def test_changed_page_rewrites_only_what_depends_on_it(tmp_path: Path) -> None:
    plan = make_site_plan()
    run_site(tmp_path, plan, _pages(plan))
    pages = _pages(plan)
    pages["clinics"]["body_md"] = "## מרפאות\n\nטקסט חדש.\n"
    written = run_site(tmp_path, plan, pages)["written"]
    # the about page too: step 10's percent counts the words of every page
    assert written == [*sorted([twin_docs_path("clinics.md"), "clinics.md", "wiki_index.json",
                                twin_docs_path("about.md"), "about.md"]), STAMP_FILE]


def test_files_the_step_did_not_write_are_removed_except_the_keep_list(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    for name in ("old-page.md", "sub/deep/x.md", "stylesheets/hebrew.css", "labels/gone.md"):
        (docs / name).parent.mkdir(parents=True, exist_ok=True)
        (docs / name).write_text("x", encoding="utf-8")
    plan = make_site_plan()
    result = run_site(tmp_path, plan, _pages(plan))
    assert result["removed"] == ["labels/gone.md", "old-page.md", "sub/deep/x.md"]
    assert not (docs / "sub").exists()
    assert (docs / "stylesheets" / "hebrew.css").read_text(encoding="utf-8") == "x"
    assert (docs / "labels" / "usa.md").is_file()


def test_written_page_outside_the_plan_is_an_error_and_nothing_is_written(tmp_path: Path) -> None:
    plan = make_site_plan()
    pages = {**_pages(plan), "ghost": _pages(plan)["costs"]}
    with pytest.raises(ValueError, match="not in the plan.*ghost"):
        run_site(tmp_path, plan, pages)
    assert not (tmp_path / "docs").exists() and not (tmp_path / "mkdocs.yml").exists()


def test_invalid_front_matter_names_the_page(tmp_path: Path) -> None:
    plan = make_site_plan()
    pages = _pages(plan)
    del pages["costs"]["front_matter"]["claims"]
    with pytest.raises(ValueError, match="'costs'.*claims"):
        run_site(tmp_path, plan, pages)


def test_refuses_to_own_the_project_folder() -> None:
    with pytest.raises(ValueError, match="may own"):
        sync_docs(PROJECT_ROOT, {})


def test_a_label_only_one_page_carries_is_no_tag_of_the_site(tmp_path: Path) -> None:
    plan = make_site_plan()
    pages = {
        "agencies": make_page(plan, "agencies", 'ראו [[label:georgia|גאורגיה]] ו-[[label:usa|ארה"ב]].',
                              labels=("usa", "georgia")),
        "clinics": make_page(plan, "clinics", "טקסט.", labels=("usa",)),
    }
    result = run_site(tmp_path, plan, pages)
    docs = tmp_path / "docs"
    assert (docs / "labels" / "usa.md").is_file() and not (docs / "labels" / "georgia.md").exists()
    _, body = _read(docs, "agencies.md")
    assert body == 'ראו גאורגיה ו-[ארה"ב](labels/usa.md).\n'  # the link to the label with one page is plain text
    nav = yaml.safe_load((tmp_path / "mkdocs.yml").read_text(encoding="utf-8"))["nav"]
    assert nav[-1] == {"תגיות": [{"מדינות": [{"ארצות הברית": "labels/usa.md"}]}]}
    index = json.loads((docs / "wiki_index.json").read_text(encoding="utf-8"))
    assert list(index["labels"]) == ["usa"] and index["pages"][0]["labels"] == ["usa"]
    # by the rule, not a fault: neither a broken link nor a label nobody carries
    assert issues_of(result, "broken_label_link") == [] and issues_of(result, "label_not_carried") == []
    assert result["labels"] == 1


def test_label_kind_without_a_title_is_reported(tmp_path: Path) -> None:
    plan = operations.add_label(make_site_plan(), "x-label", title_he="תגית", description="ת", kind="odd").plan
    pages = _pages(plan)
    for page_id in ("costs", "clinics"):
        pages[page_id] = make_page(plan, page_id, "טקסט.", labels=("x-label",))
    result = run_site(tmp_path, plan, pages)
    assert issues_of(result, "untitled_label_kind") == [("", "odd")]
    nav = yaml.safe_load((tmp_path / "mkdocs.yml").read_text(encoding="utf-8"))["nav"]
    assert {"odd": [{"תגית": "labels/x-label.md"}]} in nav[-1]["תגיות"]


def test_prefix_variants_strip_hebrew_prefixes() -> None:
    search = section("mcp")["search"]
    variants = prefix_variants("בקולומביה ומקסיקו, בית <p>והפונדקאית</p> קולומביה", search["hebrew_prefixes"], 3)
    assert {"מקסיקו", "פונדקאית", "הפונדקאית"} <= set(variants)
    assert "קולומביה" not in variants  # already a word of the text
    assert "ית" not in variants  # too short a stem
