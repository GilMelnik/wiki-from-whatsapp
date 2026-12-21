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
  files step 12 wrote, byte for byte: step 12 writes them through the same functions;
- makes the same way, from their docs files as they are, the twins of the site's own pages
  (``own_copies``): of the about, terms and accessibility pages whole (``own_twin``: the
  header, then the text with its links to the twins and its admonitions as block quotes,
  ``plain_admonitions``), and of the home page the opening (``home_opening``: what stands
  before the first heading of its docs file, its links to the twins), put in place of the
  opening of the twin step 12 wrote (``with_home_opening``; the opening ends at the twin's own first
  heading, so a heading the owner put into the opening stays in it; the rest of the home twin, which
  lists more than the HTML page, stays as step 12 wrote it). ``llms.txt`` stays as step 12
  wrote it.

A wiki page's docs file turned back into its text (``read_docs_page``): the front matter split
off, the ``{#anchor}`` of each heading taken off, the footnote definitions (the references)
taken off and the orphan marks dropped, an address link (``[text](<target>){dir=ltr}``, step
12's ``web_links``) back to the address as written, an internal link (``[text](page.md)``,
``[text](<labels_dir>/label.md)``) back to a wiki link (``[[page|text]]``,
``[[label:label|text]]``), the marks kept (``DocsPage.text``, what the take-in reads). Agents
read it with each run of marks one month-and-year tag read from the file's definitions
(``DocsPage.agent_text``, ``agent_dates``; a run without a readable date goes as in
``strip_marks``): the index's ``text`` (a link always ``[[target|text]]`` with the published
target; a link step 12 found to nothing published is its plain text); ``out_links`` are its
page links' targets that are published, first appearance first, not the page itself. The
twin's body is that text with the links to the twins (absolute), its header naming the tags
when it has any. Where definitions are taken out, the text around them keeps one empty line
between its paragraphs. Nothing inside fenced or inline code is read as a link or a mark. A
file is read as mkdocs reads it (a byte order mark is no content), and a file without front
matter, or whose front matter does not parse, stops the build with an error naming it.

Loaded by mkdocs from its path (``hooks:`` in mkdocs.yml), so it imports nothing from this
project (standard library, ``yaml`` and mkdocs only) but its sibling ``agent_dates``, by the
plain name mkdocs makes importable (it puts this file's folder on ``sys.path`` while loading
it; the deploy builds from the repository's root, where the project is no package). Settings:
``extra.agent_markdown`` (step 12's, ``agent_pages.agent_settings``); the disclaimer: the index.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import yaml
from mkdocs.config.defaults import MkDocsConfig
from mkdocs.exceptions import PluginError
from mkdocs.structure.files import Files
from mkdocs.structure.pages import Page

if __package__ == "step_12_site":  # imported as part of the project (step 12, the tests)
    from step_12_site.agent_dates import DateTags
else:  # loaded by mkdocs from its path (which is then its name): the file beside this one
    from agent_dates import DateTags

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
_HEADING = re.compile(r"^#{1,6}(?:[ \t]|$)")
_ADMONITION = re.compile(r'^(?:!!!|\?\?\?\+?)\s+[\w-]+(?:\s+"([^"]*)")?\s*$')
_ADMONITION_INDENT = "    "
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
    dates_line: str
    updated_line: str
    claims_line: str
    claims_dates_line: str
    home_file: str
    own_files: Sequence[str]
    dates: DateTags

    @classmethod
    def of(cls, settings: Mapping[str, Any]) -> Twins:
        values = {each.name: settings[each.name] for each in fields(cls)}
        return cls(**{**values, "dates": DateTags.of(values["dates"])})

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

    @property
    def header_size(self) -> int:
        """How many lines a twin's header has."""
        return len(self.header("", "", ""))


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
    that text with its internal links as markdown links to the docs files; ``references``: the
    text of each definition line the file holds, by its mark."""

    front_matter: dict[str, Any]
    body: str
    labels_dir: str
    references: Mapping[str, str] = field(default_factory=dict)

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
        """The page's text: wiki links, the marks kept (what the take-in reads)."""
        return self._links(lambda kind, target, text: f"[[{'label:' if kind == LABEL else ''}{target}|{text}]]")

    def _dated(self, text: str, dates: DateTags) -> tuple[str, bool]:
        """``text`` (this page's, its links in any form) with each run of marks outside code
        its date tag, or taken out when none of its marks has a readable date; and whether it
        got a tag."""
        months = {mark: dates.months_of(reference) for mark, reference in self.references.items()}
        tagged = []

        def run(match: re.Match[str]) -> str:
            marks = match.group(0).lstrip(" \t")
            tag = dates.run_tag(month for mark in _MARK.findall(marks) for month in months.get(mark, ()))
            tagged.append(tag is not None)
            return _dropped(match) if tag is None else match.group(0).removesuffix(marks) + tag

        return "\n".join(line if code else _outside_code_sub(_MARKS, run, line) for line, code in _lines(text)), any(tagged)

    def agent_text(self, dates: DateTags) -> str:
        """The page's text as agents read it (the index's ``text``): wiki links, date tags."""
        return self._dated(self.text, dates)[0]

    def _twin_links(self, twins: Twins) -> str:
        return self._links(lambda kind, target, text: f"[{text}]({urljoin(twins.site_url, twins.twin_path(twins.link_file(kind, target)))})")

    def twin_body(self, twins: Twins) -> str:
        """The text of the twin of an own page: links to the twins, no marks."""
        return strip_marks(self._twin_links(twins)).strip()

    def dated_twin_body(self, twins: Twins) -> tuple[str, bool]:
        """The text of a wiki page's twin: links to the twins, date tags, no marks (one in code
        taken out, as before the tags); and whether it has a tag."""
        body, tagged = self._dated(self._twin_links(twins), twins.dates)
        return strip_marks(body).strip(), tagged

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
    references = {match.group(1): line[match.end():].strip()
                  for line, code in _lines(body) if not code and (match := _DEFINITION.match(line))}
    return DocsPage(front_matter, _cleaned(body), labels_dir, references)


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


def without_anchors(body: str) -> str:
    """``body`` with the ``{#anchor}`` of each heading taken off (fenced code kept)."""
    return "\n".join(line if code else _HEADING_ANCHOR.sub(r"\1", line) for line, code in _lines(body))


def opening(body: str, until: str | None = None) -> tuple[str, str]:
    """``body`` cut at its first heading (outside fenced code), or at the line ``until`` when it
    holds that line: what stands before it, without the empty lines around it, and the rest, from
    there on (``""``: it has no such line)."""
    lines = body.split("\n")
    found = [(number, line) for number, (line, code) in enumerate(_lines(body)) if not code and _HEADING.match(line)]
    start = next((number for number, line in found if line == until),
                 next((number for number, _ in found), len(lines)))
    return "\n".join(lines[:start]).strip("\n"), "\n".join(lines[start:])


def plain_admonitions(text: str) -> str:
    """``text`` with Material admonitions (``!!! note "Title"`` + indented block) as block quotes."""
    lines, out, in_block = text.splitlines(), [], False
    for number, line in enumerate(lines):
        match = _ADMONITION.match(line)
        if match:
            in_block = True
            if match.group(1):
                out.append(f"> **{match.group(1)}**")
        elif in_block and line.startswith(_ADMONITION_INDENT):
            out.append(f"> {line[len(_ADMONITION_INDENT):]}")
        elif (in_block and not line.strip() and lines[number + 1 : number + 2]
              and lines[number + 1].startswith(_ADMONITION_INDENT)):
            out.append(">")
        else:
            in_block = False
            out.append(line)
    return "\n".join(out) + "\n"


def own_twin(text: str, docs_file: str, disclaimer: str, twins: Twins) -> str:
    """The twin of the about, terms or accessibility page from its docs file ``text``: the
    header with the title its front matter gives, then its text (as a wiki page's twin has it:
    links to the twins, no marks) with the admonitions as block quotes."""
    page = read_docs_page(text, twins.labels_dir, docs_file)
    header = twins.header(str(page.front_matter.get("title", "")), twins.page_url(docs_file), disclaimer)
    return "\n".join([*header, plain_admonitions(page.twin_body(twins)).strip(), ""])


def home_opening(text: str, twins: Twins, tree: str | None = None) -> str:
    """What stands before the plan's tree in the home page's docs file ``text`` (before its
    heading ``tree``, else before its first heading), as its twin has it: links to the twins, no
    marks."""
    page = read_docs_page(text, twins.labels_dir, twins.home_file)
    return replace(page, body=opening(page.body, tree)[0]).twin_body(twins)


def with_home_opening(twin: str, text: str, twins: Twins) -> str:
    """The home page's ``twin`` with the opening of its docs file ``text`` (``home_opening``,
    cut at the twin's own first heading, where its list of the pages starts: a heading the owner
    put into the opening stays in it) in place of what stands between its header and that heading."""
    lines = twin.split("\n")
    rest = opening("\n".join(lines[twins.header_size:]))[1]
    return "\n".join([*lines[:twins.header_size], home_opening(text, twins, rest.split("\n", 1)[0] or None), "", rest])


def own_copies(docs_files: Mapping[str, str], home_twin: str | None, disclaimer: str, twins: Twins) -> dict[str, str]:
    """The twins of the site's own pages (``{the twin's path in the built site: text}``) from
    their docs files (``docs_files``: ``{docs file: text}``, a file not given is left out) and
    the home twin step 12 wrote (``home_twin``; ``None``: there is none)."""
    made = {twins.twin_path(name): own_twin(docs_files[name], name, disclaimer, twins)
            for name in twins.own_files if name in docs_files}
    if home_twin is not None and twins.home_file in docs_files:
        made[twins.twin_file] = with_home_opening(home_twin, docs_files[twins.home_file], twins)
    return made


def twin_text(page: DocsPage, docs_file: str, disclaimer: str, twins: Twins) -> str:
    """The twin of the wiki page of ``docs_file``: its header (with the line on the date tags
    when its text has any), its text, then when it was generated and how many claims it rests
    on (counts and dates, no text)."""
    front_matter = page.front_matter
    claims = front_matter["claims"]
    about = [twins.updated_line.format(updated=str(front_matter["generated"]["at"])[:10]),
             twins.claims_line.format(**claims)]
    if claims["first_claim_at"] and claims["last_claim_at"]:
        about.append(twins.claims_dates_line.format(first=claims["first_claim_at"], last=claims["last_claim_at"]))
    header = twins.header(front_matter["title"], twins.page_url(docs_file), disclaimer)
    body, tagged = page.dated_twin_body(twins)
    dates = [twins.dates_line, ""] if tagged else []
    return "\n".join([*header, *dates, body, "", "---", "", " ".join(about), ""])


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
        entries.append({**entry, "out_links": page.out_links(entry["id"], published), "text": page.agent_text(twins.dates)})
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
    own_files = {name: (Path(config.docs_dir) / name).read_text(encoding="utf-8")
                 for name in (twins.home_file, *twins.own_files) if (Path(config.docs_dir) / name).is_file()}
    home_twin = site / twins.twin_file
    try:
        index, made = agent_copies(index, docs_files, twins)
        made.update(own_copies(own_files, home_twin.read_text(encoding="utf-8") if home_twin.is_file() else None,
                               index["disclaimer"], twins))
    except ValueError as exc:
        raise PluginError(str(exc)) from exc
    for path, text in {twins.index_file: index_json(index), **made}.items():
        (site / path).parent.mkdir(parents=True, exist_ok=True)
        (site / path).write_text(text, encoding="utf-8")
