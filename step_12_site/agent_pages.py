"""The site as plain markdown for AI agents that fetch it over HTTP: a twin of every page and ``llms.txt``.

An agent that reads the Material HTML pays for navigation, scripts and markup around the text.
Step 12 therefore also publishes, for every content page (home, wiki pages, label pages, the about,
terms and accessibility pages), a markdown twin at ``<page url>index.md`` (``/georgia/`` -> ``/georgia/index.md``)
and an ``/llms.txt`` that lists them (https://llmstxt.org). The twin of a wiki page is made from
the page's docs file as step 12 has just written it, by the functions the mkdocs hook makes it
with again at every build (``agent_hook.read_docs_page``, ``agent_hook.twin_text``, called by
``step_12_site.index.agent_files``): its text, the very text that ``wiki_index.json`` (and so the
MCP ``get_page``) holds as ``text``, its runs of reference marks (``[^g-…]``, meaningless
without the list) each a month-and-year tag (``agent_dates``), with wiki links as absolute
links to the twins and one header line on the tags. The twins of the about, terms and accessibility pages and the opening of the home
page's twin are made the same way from their docs files, by the hook's functions
(``agent_hook.own_twin``, ``home_opening``, ``with_home_opening``), so the hook makes them again
from an edited docs file at the deploy. This module writes the twins other than the wiki pages'
and ``llms.txt``. Every twin starts with the site's
disclaimer, so an agent passes the warning on; the MCP ``get_page`` opens every page with the
same line (``wiki_index.json``).

mkdocs would turn a ``.md`` file in ``docs/`` into an HTML page, so the twins are written under
``docs/<site.agent_markdown.dir>/`` (left out of the build with ``exclude_docs``) and the mkdocs
hook ``step_12_site/agent_hook.py`` copies that folder into the built site. ``llms.txt`` is not
markdown for mkdocs: it sits in ``docs/`` and is copied as it is.

The host (Cloudflare's static assets) serves ``text/markdown`` and ``text/plain`` without a
character set, and a client may then read the Hebrew of a twin or of ``llms.txt`` as another
encoding. So this module also writes the host's headers file (``host_headers``:
``site.agent_markdown.host_headers``, Cloudflare's ``_headers``), which mkdocs copies into the
built site as it is: per pattern, the host's own ``Content-Type`` is taken off and the full one
set. The deploy's last step checks the live site for it (``worker/scripts/check-deploy.ts``).

And it writes the site's own ``robots.txt`` (``robots_file``: ``site.agent_markdown.robots``):
every crawler may read everything, and the sitemap mkdocs builds is named, so a search engine
finds all the pages (the host adds its own comment above the file's lines).
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urljoin

from step_12_site.agent_hook import Twins, own_twin, with_home_opening
from step_12_site.content import Site, label_file, page_file
from step_12_site.info_pages import HOME_FILE, INFO_FILES, TERMS_FILE
from utils.config import section

SITE_CONFIG = section("site")
AGENT_CONFIG = SITE_CONFIG["agent_markdown"]
LLMS_CONFIG = AGENT_CONFIG["llms"]
TWIN_FILE = AGENT_CONFIG["twin_file"]
LLMS_FILE = AGENT_CONFIG["llms_file"]
HOST_HEADERS = AGENT_CONFIG["host_headers"]
ROBOTS = AGENT_CONFIG["robots"]
MCP_ROUTE = section("mcp")["route"]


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


def agent_settings() -> dict[str, Any]:
    """What the mkdocs hook needs to make the agents' copies of the wiki pages
    (``extra.agent_markdown`` of mkdocs.yml, ``agent_hook.Twins``), from config.json; ``dates``:
    how the references write a date and the agents' copies a tag (``agent_dates.DateTags``)."""
    keys = ("dir", "twin_file", "page_line", "dates_line", "updated_line", "claims_line", "claims_dates_line")
    references = SITE_CONFIG["references"]
    dates = {"months": list(section("pages")["hebrew_months"]),
             **{key: references[key] for key in ("start_mark", "separator", "date_range")},
             "tag": AGENT_CONFIG["date_tag"], "span_tag": AGENT_CONFIG["date_span_tag"]}
    return {**{key: AGENT_CONFIG[key] for key in keys}, "index_file": section("mcp")["index_file"],
            "site_url": SITE_CONFIG["url"], "labels_dir": SITE_CONFIG["labels_dir"], "home_file": HOME_FILE,
            "own_files": [*INFO_FILES, SITE_CONFIG["reader"]["contribute"]["file"]], "dates": dates}


TWINS = Twins.of(agent_settings())


def host_headers() -> str:
    """The host's headers file (see the module docstring): one rule per pattern of
    ``host_headers.content_types``."""
    lines = [line for pattern, content_type in HOST_HEADERS["content_types"].items()
             for line in (pattern, "  ! Content-Type", f"  Content-Type: {content_type}")]
    return "\n".join(lines) + "\n"


def robots_file() -> str:
    """The site's own ``robots.txt`` (see the module docstring)."""
    return ROBOTS["text"].format(site_url=SITE_CONFIG["url"])


class AgentPages:
    """The markdown twins of one :class:`Site` other than the wiki pages', and ``llms.txt``."""

    def __init__(self, site: Site) -> None:
        self.site = site

    def files(self) -> dict[str, str]:
        """``{docs-relative path: text}``: the twins of the home, about, terms, accessibility and
        label pages under the agent folder, plus ``llms.txt``, ``robots.txt`` and the host's
        headers file."""
        site = self.site
        twins = {
            HOME_FILE: self._home(),
            **{docs_file: own_twin(site.files[docs_file], docs_file, disclaimer_line(), TWINS) for docs_file in INFO_FILES},
            **{label_file(label_id): self._label_page(label_id) for label_id in site.labels},
        }
        files = {twin_docs_path(docs_file): text for docs_file, text in twins.items()}
        files[LLMS_FILE] = self._llms()
        files[HOST_HEADERS["file"]] = host_headers()
        files[ROBOTS["file"]] = robots_file()
        return files

    # --------------------------------------------------------------------- pieces

    def _header(self, title: str, docs_file: str) -> list[str]:
        """Title, the disclaimer in one line, the address of the HTML page."""
        return TWINS.header(title, page_url(docs_file), disclaimer_line())

    def _item(self, page_id: str) -> str:
        site = self.site
        return f"- [{site.title(page_id)}]({twin_url(page_file(page_id))}): {site.description(page_id)}"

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
        info = [f"- [{site.own.title(docs_file)}]({twin_url(docs_file)})" for docs_file in INFO_FILES]
        return [*lines, "", f"## {LLMS_CONFIG['about_heading']}", "", *info]

    def _home(self) -> str:
        """The home page's twin: the header, the opening of its docs file as the hook makes it
        (``agent_hook.home_opening``), then every page by the plan's sections, the labels and
        the info pages."""
        header = self._header(SITE_CONFIG["mkdocs"]["site_name"], HOME_FILE)
        return with_home_opening("\n".join([*header, *self._contents(), ""]), self.site.files[HOME_FILE], TWINS)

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
