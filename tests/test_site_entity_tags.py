"""Step 12's entity tag pages: next to the label pages, in the labels' navigation, in the agents'
pages and in the MCP index; only the entity's name and the pages, never anything private."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from step_3_extract.short_ids import SHORT_ID_HASH_CHARS, SHORT_ID_PREFIX
from step_5_same_complaint.claim_records import Record
from step_12_site.entity_tags import TAG, TAG_KIND, TAGS_CONFIG
from tests.claim_fixtures import claim_record
from tests.schema_check import schema_errors
from tests.site_fixtures import build_html, make_page, make_site_plan, run_site, strip_anchors
from utils.config import PROJECT_ROOT, section
from utils.okf import parse_page

SITE = section("site")
SCHEMA = json.loads((PROJECT_ROOT / "worker" / "wiki_index.schema.json").read_text(encoding="utf-8"))
MIN_CLAIMS = TAGS_CONFIG["min_claims"]
SOL, GEO = "entity_e0001", "entity_e0002"
HEADING = f"## {SITE['label_pages_heading']}"
SHORT_ID = re.compile(rf"{re.escape(SHORT_ID_PREFIX)}[0-9a-f]{{{SHORT_ID_HASH_CHARS}}}")


def _named(entity_id: str, name: str, start: int) -> list[Record]:
    return [claim_record(n, entity_ids=[entity_id], entity_names=[name], stance="positive")
            for n in range(start, start + MIN_CLAIMS)]


def _inputs() -> tuple[dict[str, Any], dict[str, dict[str, Any]], list[Record]]:
    """Entity e0001 ("Clinica Sol") and e0002 (its name holds the plan's label "גאורגיה", so it
    waits for the owner), each named by enough claims cited on agencies and clinics, whose texts
    name both (the second with the prefix letter "ו"); each page lists the names it holds."""
    plan = make_site_plan()
    sol, geo = _named("e0001", "Clinica Sol", 0), _named("e0002", "מרפאה בגאורגיה", 10)
    half = MIN_CLAIMS // 2
    cited = {"agencies": sol[:half] + geo[:half], "clinics": sol[half:] + geo[half:], "costs": []}
    pages = {}
    for page_id, records in cited.items():
        marks = "".join(f"[^{record['short_id']}]" for record in records)
        names = list(dict.fromkeys(record["entity_names"][0] for record in records))
        about = f" על {' ו'.join(names)}" if names else ""
        page = make_page(plan, page_id, f"## רקע\n\nטענה{about}.{marks}\n", labels=("usa",))
        page["front_matter"]["entities"] = names
        page["points"] = [{"kind": "k", "statement": "s", "claims": [r["short_id"] for r in records]}]
        pages[page_id] = page
    return plan, pages, [*sol, *geo]


def _read(docs: Path, rel: str) -> tuple[dict[str, Any], str]:
    text = strip_anchors((docs / rel).read_text(encoding="utf-8"))
    _, block, body = text.split("---\n", 2)
    return yaml.safe_load(block), body.strip()


def test_a_tag_page_is_the_name_and_the_pages_in_the_labels_navigation(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    plan, pages, claims = _inputs()
    with caplog.at_level(logging.WARNING):
        result = run_site(tmp_path, plan, pages, claims)
    assert (result["labels"], result["entity_tags"], result["entity_tags_waiting"]) == (1, 1, 1)
    assert any("1 entities named often" in record.getMessage() for record in caplog.records)
    docs = tmp_path / "docs"
    meta, body = _read(docs, f"labels/{SOL}.md")
    assert meta == {"title": "Clinica Sol"}
    assert body.splitlines() == [
        HEADING,
        "",
        "- [כותרת agencies](../agencies.md): תיאור agencies",
        "- [כותרת clinics](../clinics.md): תיאור clinics",
    ]
    assert not (docs / "labels" / f"{GEO}.md").exists()
    nav = yaml.safe_load((tmp_path / "mkdocs.yml").read_text(encoding="utf-8"))["nav"]
    [labels] = [entry[SITE["labels_nav_title"]] for entry in nav if SITE["labels_nav_title"] in entry]
    assert labels == [
        {SITE["label_kind_titles"]["country"]: [{"ארצות הברית": "labels/usa.md"}]},
        {SITE["label_kind_titles"][TAG_KIND]: [{"Clinica Sol": f"labels/{SOL}.md"}]},
    ]


def test_the_owners_decision_makes_the_waiting_entity_a_tag(tmp_path: Path) -> None:
    plan, pages, claims = _inputs()
    result = run_site(tmp_path, plan, pages, claims, decisions={"e0002": TAG})
    assert (result["entity_tags"], result["entity_tags_waiting"]) == (2, 0)
    assert _read(tmp_path / "docs", f"labels/{GEO}.md")[0] == {"title": "מרפאה בגאורגיה"}


def test_the_index_and_the_agents_pages_carry_the_tags_like_labels(tmp_path: Path) -> None:
    plan, pages, claims = _inputs()
    run_site(tmp_path, plan, pages, claims)
    docs = tmp_path / "docs"
    index = json.loads((docs / section("mcp")["index_file"]).read_text(encoding="utf-8"))
    assert list(index["labels"]) == ["usa", SOL]  # the site's tags: the plan's label pages carry, then the entity tag
    assert index["labels"][SOL] == {"title": "Clinica Sol", "description": "", "kind": TAG_KIND}
    assert {page["id"]: page["labels"] for page in index["pages"]} == {
        "agencies": ["usa", SOL], "costs": ["usa"], "clinics": ["usa", SOL]}
    assert schema_errors(index, SCHEMA, SCHEMA) == []  # the MCP Worker reads it as it is
    agent = SITE["agent_markdown"]
    twin = (docs / agent["dir"] / "labels" / SOL / agent["twin_file"]).read_text(encoding="utf-8")
    assert twin.startswith("# Clinica Sol\n") and HEADING in twin and "כותרת clinics" in twin
    llms = (docs / agent["llms_file"]).read_text(encoding="utf-8")
    assert f"### {SITE['label_kind_titles'][TAG_KIND]}" in llms
    assert f"- [Clinica Sol]({SITE['url']}labels/{SOL}/{agent['twin_file']})\n" in llms


def test_a_page_that_cites_but_does_not_name_the_entity_does_not_count(tmp_path: Path) -> None:
    """clinics cites Clinica Sol's claims but its text (and the link's target id) does not name
    it: the entity is left on one page, under ``min_pages``, and gets no tag; the published
    ``entities`` of the page drop the name."""
    plan, pages, claims = _inputs()
    marks = "".join(f"[^{sid}]" for sid in pages["clinics"]["points"][0]["claims"])
    pages["clinics"]["body_md"] = f"## רקע\n\nטענה על [[agencies|מרפאה בגאורגיה]] ו[[clinica-sol]].{marks}\n"
    result = run_site(tmp_path, plan, pages, claims)
    assert result["entity_tags"] == 0
    assert not (tmp_path / "docs" / "labels" / f"{SOL}.md").exists()
    front_matter, _ = parse_page((tmp_path / "docs" / "clinics.md").read_text(encoding="utf-8"))
    assert front_matter["entities"] == ["מרפאה בגאורגיה"]


def test_the_page_front_matter_is_untouched(tmp_path: Path) -> None:
    plan, pages, claims = _inputs()
    run_site(tmp_path, plan, pages, claims)
    front_matter, _ = parse_page((tmp_path / "docs" / "agencies.md").read_text(encoding="utf-8"))
    assert front_matter == pages["agencies"]["front_matter"]


def test_nothing_private_or_from_the_claims_reaches_a_tag(tmp_path: Path) -> None:
    """The claim, thread and person ids of the records carry ``SECRET``; the strict mkdocs
    build must hold none of them, no claim text, and the tag pages no short id or count."""
    plan, pages, claims = _inputs()
    build_html(tmp_path, plan, pages, claims)
    written = [tmp_path / "mkdocs.yml", *(tmp_path / "docs").rglob("*"), *(tmp_path / "out").rglob("*")]
    texts = {path: path.read_bytes().decode("utf-8", errors="replace") for path in written if path.is_file()}
    assert (tmp_path / "out" / "labels" / SOL / "index.html").is_file()
    assert [path for path, text in texts.items() if "SECRET" in text or "Synthetic claim" in text] == []
    tag_files = {path: text for path, text in texts.items() if SOL in path.as_posix()}
    assert {path.name for path in tag_files} == {f"{SOL}.md", "index.md", "index.html"}  # page, twin, HTML
    for text in tag_files.values():
        assert not SHORT_ID.search(text)
    for path, text in tag_files.items():
        if path.suffix == ".md":
            assert str(MIN_CLAIMS) not in text
