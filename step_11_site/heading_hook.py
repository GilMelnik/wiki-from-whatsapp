"""mkdocs hook: no section heading is published without the anchor step 11 stored for it.

Step 11 writes every h2–h4 heading of ``docs/`` with its stored English anchor as an
``attr_list`` id (``## כותרת {#choosing-a-donor}``, ``step_11_site.heading_anchors``), which the
``toc`` extension keeps as the heading's id. This hook is the build's last guard against a
heading that has none (a docs file edited by hand, a heading the step did not see):

- ``toc`` makes no anchor from a heading's words: a heading without an id gets ``toc``'s own
  ``_1``, ``_2``...; h1, h5 and h6, which show no link, keep those;
- a page with an h2–h4 heading whose id is not an anchor (``extra.heading_links.anchors``:
  ``levels``, ``pattern``) stops the build, naming the page and the heading.

The footnote anchors of the references (``fn:…`` / ``fnref:…``) do not come from headings and
do not change. A slug is a Python function, which ``mkdocs.yml`` (plain YAML, written by step
11 with ``yaml.safe_dump``) cannot name, so it is set here. Loaded by mkdocs from its path
(``hooks:`` in mkdocs.yml), so it imports nothing from this project.
"""

from __future__ import annotations

import re
from html import unescape

from mkdocs.config.defaults import MkDocsConfig
from mkdocs.exceptions import PluginError
from mkdocs.structure.files import Files
from mkdocs.structure.pages import Page

_ID = re.compile(r'\bid="([^"]*)"')
_PERMALINK = re.compile(r'<a class="headerlink".*?</a>', re.S)
_TAG = re.compile(r"<[^>]+>")


def _no_slug(value: str, separator: str) -> str:
    return ""


def on_config(config: MkDocsConfig) -> MkDocsConfig:
    config.mdx_configs.setdefault("toc", {})["slugify"] = _no_slug
    return config


def on_page_content(html: str, page: Page, config: MkDocsConfig, files: Files) -> str:
    settings = config.extra["heading_links"]["anchors"]
    anchor = re.compile(settings["pattern"])
    levels = "|".join(str(level) for level in settings["levels"])
    for match in re.finditer(rf"<h({levels})\b([^>]*)>(.*?)</h\1>", html, re.S):
        found = _ID.search(match.group(2))
        if found is None or not anchor.fullmatch(found.group(1)):
            text = unescape(_TAG.sub("", _PERMALINK.sub("", match.group(3)))).strip()
            raise PluginError(f"{page.file.src_uri}: the h{match.group(1)} heading {text!r} has no stored anchor "
                              "(run step 11: python -m step_11_site.run)")
    return html
