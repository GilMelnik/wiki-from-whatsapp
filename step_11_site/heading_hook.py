"""mkdocs hook: readable, stable anchors for the Hebrew headings.

The ``toc`` extension's own slug keeps ASCII letters only, so a Hebrew heading gets the anchor
``_1``, ``_2``... by its place among such headings: meaningless in a link, and changed when a
section is added before it. This hook gives ``toc`` the Unicode slug of ``pymdownx.slugs``
(installed with Material) with the options in ``extra.heading_links.slugify``: an anchor is
the heading's own words joined by ``-`` (``#עלויות-ותשלומים``); punctuation is dropped. When
headings with the same words repeat on a page, the second gets ``_1``, the third ``_2``
(``toc``'s own rule). The footnote anchors of the references (``fn:…`` / ``fnref:…``) do not come from
headings and do not change.

A slug is a Python function, which ``mkdocs.yml`` can only name with a Python YAML tag; step
11 writes that file as plain YAML (``yaml.safe_dump``, read back with ``yaml.safe_load``), so
the function is set here. Loaded by mkdocs from its path (``hooks:`` in mkdocs.yml), so it
imports nothing from this project; its settings come from ``extra.heading_links`` (written by
step 11 from config.json).
"""

from __future__ import annotations

from mkdocs.config.defaults import MkDocsConfig
from pymdownx.slugs import slugify


def on_config(config: MkDocsConfig) -> MkDocsConfig:
    config.mdx_configs.setdefault("toc", {})["slugify"] = slugify(**config.extra["heading_links"]["slugify"])
    return config
