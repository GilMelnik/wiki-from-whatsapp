"""The site as plain markdown for AI agents that fetch it over HTTP: a twin of every page and ``llms.txt``.

An agent that reads the Material HTML pays for navigation, scripts and markup around the text.
Step 12 therefore also publishes, for every content page (home, wiki pages, label pages, the about,
terms and accessibility pages), a markdown twin at ``<page url>index.md`` (``/georgia/`` -> ``/georgia/index.md``)
and an ``/llms.txt`` that lists them (https://llmstxt.org). The twin of a wiki page is made from
the page's docs file as step 12 has just written it, by the functions the mkdocs hook makes it
with again at every build (``agent_hook.read_docs_page``, ``agent_hook.twin_text``, called by
``step_12_site.index.agent_files``): its text, the very text that ``wiki_index.json`` (and so the
MCP ``get_page``) holds as ``text``, with two things done to it: wiki links become absolute
links to the twins, and the reference marks (``[^g-…]``, meaningless without the list) are
removed. This module writes the other twins and ``llms.txt``. Every twin starts with the site's
disclaimer, so an agent passes the warning on; the MCP ``get_page`` opens every page with the
same line (``wiki_index.json``).

mkdocs would turn a ``.md`` file in ``docs/`` into an HTML page, so the twins are written under
``docs/<site.agent_markdown.dir>/`` (left out of the build with ``exclude_docs``) and the mkdocs
hook ``step_12_site/agent_hook.py`` copies that folder into the built site. ``llms.txt`` is not
markdown for mkdocs: it sits in ``docs/`` and is copied as it is.
"""

from __future__ import annotations

import re
from urllib.parse import urljoin

from step_12_site.agent_hook import Twins
from step_12_site.content import (
    ABOUT_CONFIG,
    ABOUT_FILE,
    HOME_FILE,
    STATEMENT_FILE,
    TERMS_CONFIG,
    TERMS_FILE,
    Site,
    label_file,
    page_file,
)
from step_12_site.info_pages import STATEMENT_CONFIG, statement_body, terms_body
from utils.config import section

SITE_CONFIG = section("site")
AGENT_CONFIG = SITE_CONFIG["agent_markdown"]
LLMS_CONFIG = AGENT_CONFIG["llms"]
TWIN_FILE = AGENT_CONFIG["twin_file"]
LLMS_FILE = AGENT_CONFIG["llms_file"]
MCP_ROUTE = section("mcp")["route"]

_ADMONITION = re.compile(r'^(?:!!!|\?\?\?\+?)\s+[\w-]+(?:\s+"([^"]*)")?\s*$')
_INDENT = "    "


def _page_path(docs_file: str) -> str:
    """Site-relative path of the HTML page built from a docs file: ``georgia/``, ``""`` for home."""
    return "" if docs_file == HOME_FILE else docs_file.removesuffix(".md") + "/"


def page_url(docs_file: str) -> str:
    """Absolute URL of the HTML page built from a docs file (``georgia.md``, ``index.md``)."""
    return urljoin(SITE_CONFIG["url"], _page_path(docs_file))


def twin_url(docs_file: str) -> str:
    """Absolute URL of the markdown twin of a docs file's page."""
    return page_url(docs_file) + TWIN_FILE


def twin_docs_path(docs_file: str) -> str:
    """Where the twin of a docs file is written, relative to ``docs/``."""
    return f"{AGENT_CONFIG['dir']}/{_page_path(docs_file)}{TWIN_FILE}"


def disclaimer_line() -> str:
    """The site's disclaimer as one markdown line, the same sentences as the HTML box (its two
    paragraphs, the note on the words for a child last): the terms words link the terms twin,
    the contact address is a mail link. Every twin opens with it,
    ``llms.txt`` carries it and ``wiki_index.json`` hands it to the MCP ``get_page``."""
    disclaimer, email = SITE_CONFIG["disclaimer"], SITE_CONFIG["contact_email"]
    return AGENT_CONFIG["disclaimer"].format(
        label=disclaimer["label"],
        text=disclaimer["text"],
        agreement=disclaimer["agreement"].format(terms=f"[{disclaimer['terms_link_text']}]({twin_url(TERMS_FILE)})"),
        contact=disclaimer["contact"].format(email=f"[{email}](mailto:{email})"),
        gender_note=disclaimer["gender_note"],
    )


def agent_settings() -> dict[str, str]:
    """What the mkdocs hook needs to make the agents' copies of the wiki pages
    (``extra.agent_markdown`` of mkdocs.yml, ``agent_hook.Twins``), from config.json."""
    keys = ("dir", "twin_file", "page_line", "updated_line", "claims_line", "claims_dates_line")
    return {**{key: AGENT_CONFIG[key] for key in keys}, "index_file": section("mcp")["index_file"],
            "site_url": SITE_CONFIG["url"], "labels_dir": SITE_CONFIG["labels_dir"]}


TWINS = Twins.of(agent_settings())


def plain_admonitions(text: str) -> str:
    """``text`` with Material admonitions (``!!! note "Title"`` + indented block) as block quotes."""
    lines, out, in_block = text.splitlines(), [], False
    for number, line in enumerate(lines):
        match = _ADMONITION.match(line)
        if match:
            in_block = True
            if match.group(1):
                out.append(f"> **{match.group(1)}**")
        elif in_block and line.startswith(_INDENT):
            out.append(f"> {line[len(_INDENT):]}")
        elif in_block and not line.strip() and lines[number + 1 : number + 2] and lines[number + 1].startswith(_INDENT):
            out.append(">")
        else:
            in_block = False
            out.append(line)
    return "\n".join(out) + "\n"


class AgentPages:
    """The markdown twins of one :class:`Site` other than the wiki pages', and ``llms.txt``."""

    def __init__(self, site: Site) -> None:
        self.site = site

    def files(self) -> dict[str, str]:
        """``{docs-relative path: text}``: the twins of the home, about, terms, accessibility and
        label pages under the agent folder, plus ``llms.txt``."""
        site = self.site
        twins = {
            HOME_FILE: self._home(),
            ABOUT_FILE: self._plain(ABOUT_CONFIG["title"], ABOUT_FILE, site.about),
            TERMS_FILE: self._plain(TERMS_CONFIG["title"], TERMS_FILE, terms_body()),
            STATEMENT_FILE: self._plain(STATEMENT_CONFIG["title"], STATEMENT_FILE, statement_body()),
            **{label_file(label_id): self._label_page(label_id) for label_id in site.labels},
        }
        files = {twin_docs_path(docs_file): text for docs_file, text in twins.items()}
        files[LLMS_FILE] = self._llms()
        return files

    # --------------------------------------------------------------------- pieces

    def _header(self, title: str, docs_file: str) -> list[str]:
        """Title, the disclaimer in one line, the address of the HTML page."""
        return TWINS.header(title, page_url(docs_file), disclaimer_line())

    def _item(self, page_id: str) -> str:
        site = self.site
        return f"- [{site.title(page_id)}]({twin_url(page_file(page_id))}): {site.description(page_id)}"

    def _plain(self, title: str, docs_file: str, body: str) -> str:
        return "\n".join([*self._header(title, docs_file), plain_admonitions(body).strip(), ""])

    # ---------------------------------------------------------------------- pages

    def _label_page(self, label_id: str) -> str:
        """A label's twin; an entity tag's has no description (``Site._label_page``)."""
        site = self.site
        label = site.catalog[label_id]
        items = [self._item(page_id) for page_id in site.order if label_id in site.page_labels[page_id]]
        intro = [label["description"], ""] if label["description"] else []
        body = [*intro, f"## {SITE_CONFIG['label_pages_heading']}", "", *items]
        return "\n".join([*self._header(label["title_he"], label_file(label_id)), *body, ""])

    def _contents(self) -> list[str]:
        """The pages by the plan's sections, then the labels (optional), then the info pages."""
        site = self.site
        lines = site.tree_lines(site.plan["tree"], 2, self._item)
        kind_titles = SITE_CONFIG["label_kind_titles"]
        by_kind: dict[str, list[str]] = {}
        for label_id in site.labels:
            label = site.catalog[label_id]
            item = f"- [{label['title_he']}]({twin_url(label_file(label_id))})"
            if label["description"]:
                item += f": {label['description']}"
            by_kind.setdefault(label["kind"], []).append(item)
        if by_kind:
            lines += ["", f"## {LLMS_CONFIG['optional_heading']}"]
            for kind, items in by_kind.items():
                lines += ["", f"### {kind_titles.get(kind, kind)}", "", *items]
        about = [
            (ABOUT_CONFIG["title"], ABOUT_FILE),
            (TERMS_CONFIG["title"], TERMS_FILE),
            (STATEMENT_CONFIG["title"], STATEMENT_FILE),
        ]
        info = [f"- [{title}]({twin_url(docs_file)})" for title, docs_file in about]
        return [*lines, "", f"## {LLMS_CONFIG['about_heading']}", "", *info]

    def _home(self) -> str:
        header = self._header(SITE_CONFIG["mkdocs"]["site_name"], HOME_FILE)
        return "\n".join([*header, self.site.home_intro(twin_url(ABOUT_FILE)), *self._contents(), ""])

    def _llms(self) -> str:
        """``llms.txt``: title, summary block quote, the MCP endpoint, the pages by section."""
        mcp_url = urljoin(SITE_CONFIG["url"], MCP_ROUTE.lstrip("/"))
        lines = [
            f"# {SITE_CONFIG['mkdocs']['site_name']}",
            "",
            f"> {LLMS_CONFIG['summary']}",
            ">",
            f"> {disclaimer_line()}",
            "",
            LLMS_CONFIG["mcp_line"].format(mcp_url=mcp_url),
            *self._contents(),
        ]
        return "\n".join(lines) + "\n"
