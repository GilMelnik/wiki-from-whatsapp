"""``docs/wiki_index.json``: the search and graph index the MCP Worker reads (contract C11), and
the markdown twins of the wiki pages, both made from the docs files step 12 has just written.

The shape is the Worker's (``worker/wiki_index.schema.json``; field sources in
``tasks/41-wiki-mcp/report.md``): the site's disclaimer line (the one the markdown twins open
with, which ``get_page`` puts before every page body), every plan label and every entity tag (a
label of kind ``site.entity_tags.kind``, ``step_12_site.entity_tags``), then every published page
in navigation order with its front-matter metadata (``entities`` as ``content.Site`` publishes
them: only the names the page's text holds), its resolved labels and entity tags and related
pages (only published pages). A page's ``text`` and ``out_links`` are made from its docs file
by the functions the mkdocs hook makes them with again at every build
(``agent_hook.agent_copies``), so an edit of a docs file committed in the git repository
reaches them in the same deploy: ``text`` is the body as published, wiki links in the form
``[[target|text]]`` with the published target (a link to nothing published is its plain text)
and each run of ``[^g-…]`` marks one month-and-year tag (``[5/2024]``, ``[5/2024–2/2026]``,
read from the references), without references; ``out_links`` the published pages it links
to, first appearance first, not the page itself.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from step_12_site.agent_hook import agent_copies, index_json
from step_12_site.agent_pages import TWINS, disclaimer_line
from step_12_site.content import Site, page_file
from utils.config import section
from utils.json_io import read_json_file
from utils.timestamps import utc_now_z

MCP_CONFIG = section("mcp")
DEFAULT_STATUS = section("pages")["default_status"]
GENERATED_AT = "generated_at"


def _page_entry(site: Site, page_id: str) -> dict[str, Any]:
    """A page's entry; ``out_links`` and ``text`` are left empty for ``agent_copies``."""
    front_matter = site.pages[page_id]["front_matter"]
    entry: dict[str, Any] = {
        "id": page_id,
        "url": f"{page_id}/",
        "title": front_matter["title"],
        "description": front_matter["description"],
    }
    if "summary" in front_matter:
        entry["summary"] = front_matter["summary"]
    entry.update(
        questions=front_matter.get("questions", []),
        labels=site.page_labels[page_id],
        path=front_matter["path"],
        aliases=front_matter["aliases"],
        entities=front_matter["entities"],
        related=site.related[page_id],
        out_links=[],
        claims=front_matter["claims"],
        updated_at=front_matter["generated"]["at"],
    )
    if front_matter.get("status", DEFAULT_STATUS) != DEFAULT_STATUS:
        entry["status"] = front_matter["status"]
    entry["text"] = ""
    return entry


def build_index(site: Site, docs: Mapping[str, str], generated_at: str) -> tuple[dict[str, Any], dict[str, str]]:
    """Every tag of the site (``Site.catalog``: the plan's labels that enough pages carry, then
    every entity tag, a label of kind ``site.entity_tags.kind`` with no description), then the
    pages, their ``text`` and ``out_links`` made from their files of ``docs`` (``{docs-relative
    path: text}``); and the twins of the pages (``{docs-relative path: text}``)."""
    labels = {
        label_id: {"title": label["title_he"], "description": label["description"], "kind": label["kind"]}
        for label_id, label in site.catalog.items()
    }
    index = {
        "index_version": MCP_CONFIG["index_version"],
        GENERATED_AT: generated_at,
        "disclaimer": disclaimer_line(),
        "labels": labels,
        "pages": [_page_entry(site, page_id) for page_id in site.order],
    }
    index, twins = agent_copies(index, {page_id: docs[page_file(page_id)] for page_id in site.order}, TWINS)
    return index, {f"{TWINS.dir}/{path}": text for path, text in twins.items()}


def agent_files(site: Site, docs: Mapping[str, str], previous_path: Path) -> dict[str, str]:
    """The index (``WIKI_INDEX_FILE``, 2-space JSON; ``generated_at`` is kept when nothing else
    changed since ``previous_path``) and the twins of the wiki pages, by docs-relative path."""
    index, twins = build_index(site, docs, utc_now_z())
    if previous_path.is_file():
        try:
            previous = read_json_file(previous_path)
        except json.JSONDecodeError:
            previous = None
        if isinstance(previous, dict) and {**previous, GENERATED_AT: None} == {**index, GENERATED_AT: None}:
            index[GENERATED_AT] = previous[GENERATED_AT]
    return {TWINS.index_file: index_json(index), **twins}
