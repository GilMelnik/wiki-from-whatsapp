"""The site's own pages: the home page's opening, the about page, the terms and the
accessibility statement, made from their md sources in the repository.

Each page's text lives in a markdown file (``site.home_source``, ``site.about.source``,
``site.terms.source``, ``site.accessibility.source``, under the repository's working tree,
``OwnSources``), so the owner edits it as markdown, also on GitHub (``step_12_site.repo_own``
takes such an edit of the published docs file into the source). The about, terms and
accessibility sources open with front matter that holds the page's ``title``; the home source
holds only what stands before the plan's tree on the home page (its title is
``site.mkdocs.site_name``). Everything a reader reads is literal markdown in the source; what is
counted or looked up is a placeholder, filled when the page is built (``OwnPages.body``).

A placeholder is ``{name}`` or ``{name:argument}``: a name of lower-case Latin letters, digits
and ``_`` that starts with a letter, and an argument without spaces or braces:

- the numbers of ``step_12_site.process_numbers`` (``{messages}``, ``{kept_percent}``...,
  ``NUMBER_NAMES``). A paragraph (a block between empty lines) holding one whose number is not
  shown is left out: it has nothing to show, it cannot be counted in the preview (logged), or
  the build has no numbers. A strict build stops on a number that cannot be counted
  (``MissingNumber``);
- ``{models:PATH,PATH}``: the line of a step's models, ``site.about.model_label`` (or
  ``models_label`` for more than one) and each model at those dotted paths of ``config.json``
  in code style, a model named once when two stages use it, so the page stays true when a
  model changes;
- ``{first}`` and ``{last}``: the months of the earliest and the latest chat message;
- ``{contact_email}``: ``site.contact_email``; ``{updated}``: ``site.accessibility.updated``.

Other braces are text (``{#anchor}``, ``{dir=ltr}``, ``{.class}``) and are left as they are. A
name of the placeholder form that nothing fills, or a brace group that opens like the models'
placeholder and is none (``{models:}``), stops the build with a ``ValueError`` naming the
source file and the placeholder: a mistyped placeholder never reaches the site.

The about page from what exists so far, for a look before the pipeline has run to the end (a
paragraph whose numbers cannot be counted yet is left out and logged; ``{first}`` and ``{last}``
are not filled there)::

    python -m step_12_site.info_pages --out FILE
"""

from __future__ import annotations

import argparse
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from page_engine.model.inputs import hebrew_month
from step_12_site.agent_hook import split_page
from step_12_site.process_numbers import NUMBER_NAMES, PipelineFiles, ProcessNumbers
from utils.config import PROJECT_ROOT, ROOT_CONFIG, section
from utils.logging_setup import setup_step_logging
from utils.paths import STEP_12

logger = logging.getLogger(__name__)
SITE_CONFIG = section("site")
ABOUT_CONFIG = SITE_CONFIG["about"]
TERMS_CONFIG = SITE_CONFIG["terms"]
STATEMENT_CONFIG = SITE_CONFIG["accessibility"]
HOME_FILE = "index.md"
ABOUT_FILE = ABOUT_CONFIG["file"]
TERMS_FILE = TERMS_CONFIG["file"]
STATEMENT_FILE = STATEMENT_CONFIG["file"]
INFO_FILES = (ABOUT_FILE, TERMS_FILE, STATEMENT_FILE)
# Each own page's docs file and its source, relative to the repository's root.
SOURCES = {HOME_FILE: SITE_CONFIG["home_source"], ABOUT_FILE: ABOUT_CONFIG["source"],
           TERMS_FILE: TERMS_CONFIG["source"], STATEMENT_FILE: STATEMENT_CONFIG["source"]}
PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]*)(?::([^{}\s]+))?\}")
MODELS = "models"
# A brace group that opens like the models' placeholder ({models:}, {models: x}): it must be one.
MODELS_GROUP = re.compile(r"\{models\b[^{}]*\}")


def config_value(path: str) -> Any:
    """The value at a dotted path of ``config.json``, e.g. ``llm_client.stages.plan.model``."""
    value: Any = ROOT_CONFIG
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            raise KeyError(f"config.json has nothing at {path!r} (stopped at {part!r})")
        value = value[part]
    return value


@dataclass(frozen=True)
class OwnSources:
    """The sources of the own pages in the working tree of the repository at ``root``."""

    root: Path = PROJECT_ROOT

    def path(self, docs_file: str) -> Path:
        return self.root / SOURCES[docs_file]

    def read(self, docs_file: str) -> str:
        source = self.path(docs_file)
        if not source.is_file():
            raise FileNotFoundError(f"the source of the page {docs_file} is missing: {source}")
        return source.read_text(encoding="utf-8")


def split_source(docs_file: str, text: str, name: str) -> tuple[dict[str, Any], str]:
    """The front matter and the body of the source ``text`` (named ``name``) of ``docs_file``'s
    page; the home page's source has no front matter. ``ValueError`` naming the file when a
    source that needs a title has none."""
    if docs_file == HOME_FILE:
        return {}, text
    front_matter, body = split_page(text, name)
    if not isinstance(front_matter.get("title"), str):
        raise ValueError(f"{name}: the front matter holds no title")
    return front_matter, body


class OwnPages:
    """The own pages of one build from ``sources``: ``numbers`` fill the number placeholders
    (``None``: the paragraphs that hold one are left out), ``period`` (the months of the
    earliest and the latest chat message) fills ``{first}`` and ``{last}`` (``None``: nothing
    fills them)."""

    def __init__(self, sources: OwnSources, numbers: ProcessNumbers | None,
                 period: tuple[str, str] | None) -> None:
        self.sources = sources
        self.numbers = numbers
        self.fills = {"contact_email": SITE_CONFIG["contact_email"], "updated": STATEMENT_CONFIG["updated"]}
        if period is not None:
            self.fills.update(first=hebrew_month(period[0]), last=hebrew_month(period[1]))

    def _split(self, docs_file: str, source: str | None) -> tuple[dict[str, Any], str]:
        text = self.sources.read(docs_file) if source is None else source
        return split_source(docs_file, text, str(self.sources.path(docs_file)))

    def title(self, docs_file: str, source: str | None = None) -> str:
        """The page's title (``source``: from this source text instead of the file's)."""
        if docs_file == HOME_FILE:
            return SITE_CONFIG["mkdocs"]["site_name"]
        return self._split(docs_file, source)[0]["title"]

    def body(self, docs_file: str, source: str | None = None) -> str:
        """The page's text with its placeholders filled (see the module docstring); ``source``:
        from this source text instead of the file's."""
        where = str(self.sources.path(docs_file))
        blocks = [self._filled(where, block) for block in self._split(docs_file, source)[1].split("\n\n")]
        return "\n\n".join(block for block in blocks if block is not None).strip()

    def _filled(self, where: str, block: str) -> str | None:
        """``block`` with its placeholders filled; ``None`` when one of its numbers is not shown."""
        for group in MODELS_GROUP.finditer(block):
            if not PLACEHOLDER.fullmatch(group.group(0)):
                raise ValueError(f"{where}: {group.group(0)} is no placeholder: write {{{MODELS}:PATH,PATH}}")
        values = [self._value(where, match) for match in PLACEHOLDER.finditer(block)]
        if None in values:
            return None
        filled = iter(values)
        return PLACEHOLDER.sub(lambda _: next(filled) or "", block)

    def _value(self, where: str, match: re.Match[str]) -> str | None:
        name, argument = match.groups()
        if name in NUMBER_NAMES and argument is None:
            return None if self.numbers is None else self.numbers.sentence(f"{{{name}}}")
        if name == MODELS and argument is not None:
            return self._models(where, argument)
        if name in self.fills and argument is None:
            return self.fills[name]
        known = sorted({*self.fills, *NUMBER_NAMES, f"{MODELS}:PATH,PATH"})
        raise ValueError(f"{where}: nothing fills the placeholder {match.group(0)}; the known ones are {known}")

    @staticmethod
    def _models(where: str, paths: str) -> str:
        """The line of a step's models (see the module docstring)."""
        try:
            values = [config_value(path) for path in paths.split(",")]
        except KeyError as exc:
            raise ValueError(f"{where}: {{{MODELS}:{paths}}}: {exc.args[0]}") from exc
        if not all(isinstance(value, str) for value in values):
            raise ValueError(f"{where}: {{{MODELS}:{paths}}}: a path names no model (its value is no text)")
        models = list(dict.fromkeys(f"`{value}`" for value in values))
        label = ABOUT_CONFIG["models_label" if len(models) > 1 else "model_label"]
        return f"{label} {', '.join(models)}"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Write the about page (markdown) from its source and the pipeline's files as they are now; "
        "a paragraph whose numbers cannot be counted yet is left out and logged."
    )
    parser.add_argument("--out", type=Path, required=True, help="the markdown file to write")
    args = parser.parse_args(argv)
    setup_step_logging(STEP_12)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    own = OwnPages(OwnSources(), ProcessNumbers(PipelineFiles(), strict=False), None)
    args.out.write_text(own.body(ABOUT_FILE) + "\n", encoding="utf-8")
    logger.info(f"about page preview written to {args.out}")


if __name__ == "__main__":
    main()
