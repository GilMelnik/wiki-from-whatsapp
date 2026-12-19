"""mkdocs hook: the AI agents' copies of the pages, made from the docs files as they are.

Step 12 writes the markdown twins under ``docs/<extra.agent_markdown.dir>/`` mirroring the
built site (``<dir>/georgia/index.md``) and keeps that folder out of the build with
``exclude_docs``, since mkdocs would turn a ``.md`` file into an HTML page. This hook

- drops, on every page, a reference mark whose definition line is gone and a definition whose
  mark is gone (``without_orphans``), so the owner deletes a reference in the repository by
  deleting its mark and the page never shows a broken one; and puts an empty line between a
  definition and text right under it (``separated``), which Python-Markdown would draw inside
  the reference, so the page shows that text as the store takes it in: a paragraph;
- marks each page that has a twin (``page.meta["markdown_twin"]`` = the twin's file name), so the
  theme can add ``<link rel="alternate" type="text/markdown">`` to its head;
- after the build copies the twins into the site, byte for byte (the search, which only knows
  pages, never indexes them), then makes the twin and the ``wiki_index.json`` entry (``text``,
  ``out_links``) of every wiki page of the index AGAIN from the page's docs file as it is
  (``agent_copies``), so a docs file edited in the git repository and committed reaches the
  agents' copy in the same deploy. On a site step 12 wrote and nobody edited, this gives the
  files step 12 wrote, byte for byte: step 12 writes them through the same functions.

A wiki page's docs file turned back into its text (``read_docs_page``): the front matter split
off, the ``{#anchor}`` of each heading taken off, the footnote definitions (the references)
taken off and the orphan marks dropped, an address link (``[text](<target>){dir=ltr}``, step
12's ``web_links``) back to the address as written, an internal link (``[text](page.md)``,
``[text](<labels_dir>/label.md)``) back to a wiki link (``[[page|text]]``,
``[[label:label|text]]``), the marks kept. That is the index's ``text`` (a link always in the
form ``[[target|text]]`` with the published target; a link step 12 found to nothing published
is its plain text there); ``out_links`` are its page links' targets that are published, first
appearance first, not the page itself. The twin's body is the same text with the links to the
twins (absolute) and the marks taken out (``strip_marks``). Where definitions are taken out,
the text around them keeps one empty line between its paragraphs. Nothing inside fenced or
inline code is read as a link or a mark. A file is read as mkdocs reads it (a byte order mark is
no content), and a file without front matter, or whose front matter does not parse, stops the
build with an error naming it.

Loaded by mkdocs from its path (``hooks:`` in mkdocs.yml), so it imports nothing from this
project (standard library, ``yaml`` and mkdocs only); its settings come from
``extra.agent_markdown`` (written by step 12 from config.json, ``agent_pages.agent_settings``),
the site's disclaimer line from the index itself.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import yaml
from mkdocs.config.defaults import MkDocsConfig
from mkdocs.exceptions import PluginError
from mkdocs.structure.files import Files
from mkdocs.structure.pages import Page

_FENCE = re.compile(r"(`{3,}|~{3,})")
_FRONT_MATTER_END = re.compile(r"^---[ \t]*$", re.MULTILINE)
_HEADING_ANCHOR = re.compile(r"^(#{1,6}[ \t]+.*?)[ \t]+\{#[^{}\s]+\}[ \t]*$")
_DEFINITION = re.compile(r"^\[\^([^\]\s]+)\]:")
_MARK = re.compile(r"[ \t]*\[\^([^\]\s]+)\](?!:)")
_MARKS = re.compile(r"[ \t]*(?:\[\^[^\]\s]+\](?!:))+")
_ADDRESS_LINK = re.compile(r"\[((?:\\.|[^\]\\\n])*)\]\(<[^<>\n]*>\)\{dir=ltr\}")
_ESCAPED = re.compile(r"\\([\\`*_])")
_LINK = re.compile(r"(?<!!)\[((?:[^\[\]\n]|\[[^\[\]\n]*\])*)\]\(([\w\-./]+)\.md\)")
_INLINE_CODE = re.compile(r"(`+)(?!`).*?(?<!`)\1(?!`)")
_INDENTED = re.compile(r"[ \t]")
_BOM = "\ufeff"
_CLOSES = " \t\n.,;:!?)]"
PAGE, LABEL = "page", "label"


@dataclass(frozen=True)
class Twins:
    """``extra.agent_markdown``: where the twins are and what a wiki page's twin says around
    its text."""

    dir: str
    twin_file: str
    index_file: str
    site_url: str
    labels_dir: str
    page_line: str
    updated_line: str
    claims_line: str
    claims_dates_line: str

    @classmethod
    def of(cls, settings: Mapping[str, Any]) -> Twins:
        return cls(**{field.name: settings[field.name] for field in fields(cls)})

    def page_url(self, docs_file: str) -> str:
        """The address of the HTML page built from a docs file other than the home page."""
        return urljoin(self.site_url, docs_file.removesuffix(".md") + "/")

    def twin_path(self, docs_file: str) -> str:
        """Where the twin of a docs file other than the home page is, in the built site."""
        return f"{docs_file.removesuffix('.md')}/{self.twin_file}"

    def link_file(self, kind: str, target: str) -> str:
        return f"{self.labels_dir}/{target}.md" if kind == LABEL else f"{target}.md"

    def header(self, title: str, page_url: str, disclaimer: str) -> list[str]:
        """A twin's opening lines: its title, the disclaimer in one line, the HTML page."""
        return [f"# {title}", "", f"> {disclaimer}", "", self.page_line.format(url=page_url), ""]


def split_page(text: str, name: str) -> tuple[dict[str, Any], str]:
    """The front matter (YAML) and the body (blank lines before it left out) of the docs file
    ``name``, read as mkdocs reads it (a byte order mark is no content); ``ValueError`` naming
    the file when it opens with no front matter or its front matter is not a YAML mapping."""
    text = text.removeprefix(_BOM)
    closing = _FRONT_MATTER_END.search(text, 4) if text.startswith("---\n") else None
    if closing is None:
        raise ValueError(f"{name}: the file does not open with a '---' front-matter block")
    try:
        front_matter = yaml.safe_load(text[4:closing.start()]) or {}
    except yaml.YAMLError as exc:
        raise ValueError(f"{name}: the front matter is not valid YAML: {exc}") from exc
    if not isinstance(front_matter, dict):
        raise ValueError(f"{name}: the front matter is not a YAML mapping")
    return front_matter, text[closing.end():].lstrip("\n")


def _lines(body: str) -> Iterator[tuple[str, bool]]:
    """Each line of ``body`` and whether it is fenced code (a fence line counts as code)."""
    fenced = False
    for line in body.split("\n"):
        if _FENCE.match(line):
            fenced = not fenced
            yield line, True
        else:
            yield line, fenced


def _outside_code(line: str, change: Callable[[str], str]) -> str:
    """``line`` with ``change`` made to each of its parts outside inline code."""
    parts, last = [], 0
    for match in _INLINE_CODE.finditer(line):
        parts += [change(line[last:match.start()]), match.group(0)]
        last = match.end()
    return "".join([*parts, change(line[last:])])


def _outside_code_sub(pattern: re.Pattern[str], change: Callable[[re.Match[str]], str], line: str) -> str:
    """``line`` with each match of ``pattern`` that does not start inside inline code made
    ``change(match)`` (a match may hold inline code: a link whose text does)."""
    spans = [match.span() for match in _INLINE_CODE.finditer(line)]
    return pattern.sub(lambda match: match.group(0) if any(start <= match.start() < end for start, end in spans)
                       else change(match), line)


def _bare(line: str) -> str:
    """``line`` with its inline code blanked out (where marks and links are looked for)."""
    return _INLINE_CODE.sub(lambda match: " " * len(match.group(0)), line)


def _dropped(match: re.Match[str]) -> str:
    """What a mark (and the space before it) leaves: nothing before punctuation, a line end,
    another mark or the end, else one space."""
    following = match.string[match.end():match.end() + 2]
    return "" if not following or following[0] in _CLOSES or following == "[^" else " "


def strip_marks(body: str) -> str:
    """``body`` without its reference marks (and the space before them)."""
    return _MARKS.sub(_dropped, body)


def without_orphans(body: str) -> str:
    """``body`` without the marks whose definition line it does not hold and the definition
    lines whose mark it does not hold (outside fenced and inline code)."""
    lines = list(_lines(body))
    defined = {match.group(1) for line, code in lines if not code and (match := _DEFINITION.match(line))}
    marked = {mark for line, code in lines if not code for mark in _MARK.findall(_bare(line))}

    def mark(match: re.Match[str]) -> str:
        return match.group(0) if match.group(1) in defined else _dropped(match)

    out = []
    for line, code in lines:
        definition = None if code else _DEFINITION.match(line)
        if definition is None:
            out.append(line if code else _outside_code(line, lambda part: _MARK.sub(mark, part)))
        elif definition.group(1) in marked:
            out.append(line)
    return "\n".join(out)


def separated(body: str) -> str:
    """``body`` with an empty line between a footnote definition and the text right under it
    (outside fenced code), which Python-Markdown would draw inside the reference: a line of
    text after the references is a paragraph of the page, as the store holds it."""
    out: list[str] = []
    after_definition = False
    for line, code in _lines(body):
        if (after_definition and not code and line.strip() and not _DEFINITION.match(line)
                and not _INDENTED.match(line)):
            out.append("")
        out.append(line)
        after_definition = not code and bool(_DEFINITION.match(line))
    return "\n".join(out)


def _unlinked(line: str) -> str:
    """``line`` with each address link back to the address as written."""
    return _ADDRESS_LINK.sub(lambda match: _ESCAPED.sub(r"\1", match.group(1)), line)


@dataclass(frozen=True)
class DocsPage:
    """A wiki page's docs file turned back into its text (see the module docstring); ``body``:
    that text with its internal links as markdown links to the docs files."""

    front_matter: dict[str, Any]
    body: str
    labels_dir: str

    def _target(self, href: str) -> tuple[str, str]:
        """``(kind, id)`` of an internal link's docs file (without ``.md``)."""
        label = href.removeprefix(f"{self.labels_dir}/")
        return (LABEL, label) if label != href else (PAGE, href)

    def _links(self, write: Callable[[str, str, str], str]) -> str:
        """The body with each internal link as ``write(kind, id, text)`` (fenced code kept)."""

        def link(match: re.Match[str]) -> str:
            return write(*self._target(match.group(2)), match.group(1))

        return "\n".join(line if code else _outside_code_sub(_LINK, link, line) for line, code in _lines(self.body))

    @property
    def text(self) -> str:
        """The page's text: wiki links, the marks kept (the index's ``text``)."""
        return self._links(lambda kind, target, text: f"[[{'label:' if kind == LABEL else ''}{target}|{text}]]")

    def twin_body(self, twins: Twins) -> str:
        """The text of the page's twin: links to the twins, no marks."""
        return strip_marks(self._links(
            lambda kind, target, text: f"[{text}]({urljoin(twins.site_url, twins.twin_path(twins.link_file(kind, target)))})"
        )).strip()

    def out_links(self, page_id: str, published: Collection[str]) -> list[str]:
        """The published pages the text links to, first appearance first, not ``page_id``."""
        targets = [self._target(match.group(2)) for line, code in _lines(self.body) if not code
                   for match in _LINK.finditer(_bare(line))]
        return [target for kind, target in dict.fromkeys(targets)
                if kind == PAGE and target != page_id and target in published]


def read_docs_page(text: str, labels_dir: str, name: str) -> DocsPage:
    """The wiki page's docs file ``name`` (``text``) turned back into its text (see the module
    docstring)."""
    front_matter, body = split_page(text, name)
    return DocsPage(front_matter, _cleaned(body), labels_dir)


def body_text(body: str, labels_dir: str) -> str:
    """The text of a docs file's ``body`` (``read_docs_page`` without the front matter)."""
    return DocsPage({}, _cleaned(body), labels_dir).text


def _cleaned(body: str) -> str:
    """A docs file's body without orphans, anchors, references and address links; where
    definitions are taken out, the text around them keeps one empty line between its
    paragraphs."""
    lines: list[str] = []
    gap = False
    for line, code in _lines(separated(without_orphans(body))):
        if not code and _DEFINITION.match(line):
            gap = True
            continue
        if gap and not line.strip() and (not lines or not lines[-1].strip()):
            continue
        gap = gap and not line.strip()
        lines.append(line if code else _outside_code(_HEADING_ANCHOR.sub(r"\1", line), _unlinked))
    return "\n".join(lines).strip("\n").rstrip() + "\n"


def twin_text(page: DocsPage, docs_file: str, disclaimer: str, twins: Twins) -> str:
    """The twin of the wiki page of ``docs_file``: its header, its text, then when it was
    generated and how many claims it rests on (counts and dates, no text)."""
    front_matter = page.front_matter
    claims = front_matter["claims"]
    about = [twins.updated_line.format(updated=str(front_matter["generated"]["at"])[:10]),
             twins.claims_line.format(**claims)]
    if claims["first_claim_at"] and claims["last_claim_at"]:
        about.append(twins.claims_dates_line.format(first=claims["first_claim_at"], last=claims["last_claim_at"]))
    header = twins.header(front_matter["title"], twins.page_url(docs_file), disclaimer)
    return "\n".join([*header, page.twin_body(twins), "", "---", "", " ".join(about), ""])


def index_json(index: Mapping[str, Any]) -> str:
    """``wiki_index.json`` as written: 2-space JSON."""
    return json.dumps(index, ensure_ascii=False, indent=2) + "\n"


def agent_copies(index: Mapping[str, Any], docs_files: Mapping[str, str], twins: Twins
                 ) -> tuple[dict[str, Any], dict[str, str]]:
    """``index`` with the ``text`` and ``out_links`` of every page made from its docs file
    (``docs_files``: ``{page id: the text of <page id>.md}``), and the twin of every page
    (``{the twin's path in the built site: text}``)."""
    published = [entry["id"] for entry in index["pages"]]
    entries, made = [], {}
    for entry in index["pages"]:
        docs_file = f"{entry['id']}.md"
        page = read_docs_page(docs_files[entry["id"]], twins.labels_dir, docs_file)
        entries.append({**entry, "out_links": page.out_links(entry["id"], published), "text": page.text})
        made[twins.twin_path(docs_file)] = twin_text(page, docs_file, index["disclaimer"], twins)
    return {**index, "pages": entries}, made


def _twins_dir(config: MkDocsConfig) -> Path:
    return Path(config.docs_dir) / config.extra["agent_markdown"]["dir"]


def on_page_markdown(markdown: str, page: Page, config: MkDocsConfig, files: Files) -> str:
    twin_file = config.extra["agent_markdown"]["twin_file"]
    if (_twins_dir(config) / page.url / twin_file).is_file():
        page.meta["markdown_twin"] = twin_file
    return separated(without_orphans(markdown))


def on_post_build(config: MkDocsConfig) -> None:
    twins_dir, site = _twins_dir(config), Path(config.site_dir)
    if twins_dir.is_dir():
        for source in sorted(twins_dir.rglob("*")):
            if source.is_file():
                target = site / source.relative_to(twins_dir)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
    try:
        twins = Twins.of(config.extra["agent_markdown"])
    except KeyError as exc:
        raise PluginError(f"mkdocs.yml has no extra.agent_markdown.{exc.args[0]}: run step 12 "
                          "(python -m step_12_site.run) to write it") from exc
    index_path = Path(config.docs_dir) / twins.index_file
    if not index_path.is_file():
        return
    index = json.loads(index_path.read_text(encoding="utf-8"))
    docs_files = {entry["id"]: (Path(config.docs_dir) / f"{entry['id']}.md").read_text(encoding="utf-8")
                  for entry in index["pages"]}
    try:
        index, made = agent_copies(index, docs_files, twins)
    except ValueError as exc:
        raise PluginError(str(exc)) from exc
    for path, text in {twins.index_file: index_json(index), **made}.items():
        (site / path).parent.mkdir(parents=True, exist_ok=True)
        (site / path).write_text(text, encoding="utf-8")
