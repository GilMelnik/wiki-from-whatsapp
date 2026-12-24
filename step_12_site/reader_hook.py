"""mkdocs hook: what the pages show the reader on top of their text (``overrides/``).

- **Dates beside the claims.** Each run of reference marks of a wiki page gets the month of its
  claims in front of it (``5/2024``, or ``5/2024–2/2026``), read from the page's own definitions
  with the same code that makes the agents' tags (``agent_dates``). ``data-m`` holds the latest
  month (``2026-02``): the browser marks the old ones by today's date, so nothing goes stale
  between builds.
- **When a section was last reported.** The latest of those months in every h2 section, for the
  page's table of contents (``reader.toc``).
- **Hard words.** The first time a wiki page uses a word of ``extra.reader.glossary`` it links to
  the section that explains it and carries a one-sentence explanation (``data-tip``). Never in a
  heading, a link, code or the references, and not on the page that explains the word.
- **The home page and the menu.** The stages, their topics and pages, and the tags, from the
  navigation step 12 writes; a stage's line is the first paragraph under its heading in
  ``index.md``, and the invitation to the About page is the question and the link that close
  that file's opening.
- **Search.** ``search/titles.js`` (page and section titles, small, loaded first) and
  ``search/text.js`` (the text of the sections), for ``assets/wiki/wiki.js``.

A page or a section that the settings name and the site no longer has never stops the build: a
missing section leads to the top of its page, a missing page drops the word or the card.

Loaded by mkdocs from its path (``hooks:`` in mkdocs.yml), so it imports nothing from this
project but its sibling ``agent_dates``. Settings: ``extra.reader`` (``site.reader`` of
config.json) and ``extra.agent_markdown.dates``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from html import escape, unescape
from pathlib import Path
from typing import Any

from mkdocs.config.defaults import MkDocsConfig
from mkdocs.structure.files import Files
from mkdocs.structure.nav import Navigation
from mkdocs.structure.pages import Page

if __package__ == "step_12_site":  # imported as part of the project (step 12, the tests)
    from step_12_site.agent_dates import DateTags, Month
else:  # loaded by mkdocs from its path: the file beside this one
    from agent_dates import DateTags, Month

_DEFINITION = re.compile(r"^\[\^([^\]\s]+)\]:(.*)$", re.MULTILINE)
_MARKS = re.compile(r'(?:<sup id="fnref\d*:[^"]*">.*?</sup>)+', re.DOTALL)
_MARK = re.compile(r'href="#fn:([^"]+)"')
_REFERENCES = '<div class="footnote">'
_DATE = re.compile(r'<span class="d" data-m="([\d-]+)">[^<]*</span>')
_SECTION = re.compile(r'<h([2-6])\b[^>]*\bid="([^"]+)"[^>]*>(.*?)</h\1>', re.DOTALL)
_PERMALINK = re.compile(r'<a class="headerlink".*?</a>', re.DOTALL)
_TOKEN = re.compile(r"(<[^>]+>)")
_TAG = re.compile(r"<(/?)([a-zA-Z][\w-]*)")
_CLOSED = frozenset({"a", "h1", "h2", "h3", "h4", "h5", "h6", "sup", "code", "pre"})
_LETTER = "א-תa-zA-Z0-9"
_PREFIX = "[והבלמשכ]{0,2}"
_STAGE = re.compile(r"^## (.+?)(?:[ \t]*\{#([^}\s]+)\})?[ \t]*\n+(?!#)(\S.*)$", re.MULTILINE)
_INVITATION = re.compile(r"([^.?!\n]+\?)\s*\[([^\]]+)\]\(([\w-]+)\.md\)")


def short_date(months: Sequence[Month]) -> tuple[str, str] | None:
    """What a run of claims of ``months`` shows and its latest month as ``YYYY-MM``."""
    if not months:
        return None
    first, last = min(months), max(months)
    text = f"{first[1]}/{first[0]}" + ("" if first == last else f"–{last[1]}/{last[0]}")
    return text, f"{last[0]}-{last[1]:02d}"


def with_dates(html: str, markdown: str, dates: DateTags) -> str:
    """``html`` with the date of each run of reference marks in front of it."""
    months = {mark: dates.months_of(text.strip()) for mark, text in _DEFINITION.findall(markdown)}

    def dated(match: re.Match[str]) -> str:
        found = short_date([month for mark in _MARK.findall(match.group(0)) for month in months.get(unescape(mark), ())])
        return match.group(0) if found is None else f'<span class="d" data-m="{found[1]}">{found[0]}</span>{match.group(0)}'

    body, references, rest = html.partition(_REFERENCES)
    return _MARKS.sub(dated, body) + references + rest


def plain(html: str) -> str:
    """The words of ``html`` in one line, without the dates and the reference marks."""
    text = re.sub(r"</?(?:p|li|ul|ol|h\d|br|td|th|tr|div)\b[^>]*>", " ", _MARKS.sub("", _DATE.sub("", _PERMALINK.sub("", html))))
    return " ".join(unescape(re.sub(r"<[^>]+>", "", text)).split())


def sections(html: str) -> list[dict[str, Any]]:
    """Every h2 to h6 section of a page: its level, anchor, title and own text (without its
    sub-sections'), and the latest month its claims (its sub-sections' too) were reported in."""
    body = html.partition(_REFERENCES)[0]
    heads = list(_SECTION.finditer(body))
    found = []
    for number, head in enumerate(heads):
        level = int(head.group(1))
        end = heads[number + 1].start() if number + 1 < len(heads) else len(body)
        whole = next((other.start() for other in heads[number + 1:] if int(other.group(1)) <= level), len(body))
        found.append({"level": level, "id": unescape(head.group(2)), "title": plain(head.group(3)),
                      "text": plain(body[head.end():end]),
                      "latest": max(_DATE.findall(body[head.end():whole]), default=None)})
    return found


def _word(term: Mapping[str, Any]) -> re.Pattern[str]:
    """A word of the glossary where it stands as a word, alone or after Hebrew prefix letters."""
    written = "|".join(re.escape(escape(word, quote=False)) for word in sorted(term["words"], key=len, reverse=True))
    return re.compile(rf"(?<![{_LETTER}\"״׳'-])({_PREFIX}-?(?:{written}))(?![{_LETTER}׳'-])")


def with_glossary(html: str, terms: Sequence[tuple[re.Pattern[str], str, str, str]]) -> str:
    """``html`` with the first use of each of ``terms`` (pattern, name, explanation, address) a
    link to its explanation, outside headings, links, code and the references."""
    body, references, rest = html.partition(_REFERENCES)
    waiting = list(terms)
    out: list[str] = []
    closed = 0
    for token in _TOKEN.split(body):
        tag = _TAG.match(token)
        if tag:
            if tag.group(2).lower() in _CLOSED:
                closed += -1 if tag.group(1) else 1
        elif waiting and not closed and token.strip():
            hits = sorted(((match, term) for term in waiting if (match := term[0].search(token))),
                          key=lambda hit: hit[0].start())
            end, parts = 0, []
            for match, term in hits:
                if match.start() < end:
                    continue
                _, name, tip, url = term
                parts += [token[end:match.start()],
                          f'<a class="term" href="{escape(url)}" data-term="{escape(name)}" data-tip="{escape(tip)}">{match.group(1)}</a>']
                end = match.end()
                waiting.remove(term)
            token = "".join([*parts, token[end:]])
        out.append(token)
    return "".join(out) + references + rest


def stage_lines(home: str) -> dict[str, str]:
    """The line under each h2 of the home page's docs file, by the heading's text."""
    return {title.strip(): line.strip() for title, _, line in _STAGE.findall(home)}


def invitation(home: str) -> dict[str, str] | None:
    """The question and the link that close the opening of the home page's docs file, and the
    page the link leads to; ``None``: the opening holds none."""
    match = _INVITATION.search(home.partition("\n## ")[0])
    return {"question": match.group(1).strip(), "link": match.group(2), "page": match.group(3)} if match else None


class Reader:
    """One build's stages, tags and sections (what the templates get as ``reader``)."""

    def __init__(self) -> None:
        self.stages: list[dict[str, Any]] = []
        self.tags: list[dict[str, Any]] = []
        self.sections: dict[str, list[dict[str, Any]]] = {}
        self.cards: list[dict[str, Any]] = []
        self.invite: dict[str, str] | None = None

    @property
    def articles(self) -> list[Page]:
        return [page for stage in self.stages for topic in stage["topics"] for page in topic["pages"]]

    def stage_of(self, page: Page | None) -> int | None:
        """The number of the stage ``page`` belongs to, from 0; ``None``: no stage."""
        return next((number for number, stage in enumerate(self.stages) for topic in stage["topics"]
                     if page in topic["pages"]), None)

    def neighbours(self, page: Page | None) -> tuple[Page | None, Page | None]:
        """The articles before and after ``page`` in the order of the stages."""
        pages = self.articles
        if page not in pages:
            return None, None
        place = pages.index(page)
        return (pages[place - 1] if place else None), (pages[place + 1] if place + 1 < len(pages) else None)


_reader = Reader()


def _topics(items: Sequence[Any]) -> list[dict[str, Any]]:
    """A stage's topics; pages that stand right under the stage are a topic without a title."""
    loose = [item for item in items if item.is_page]
    topics = [{"title": item.title, "pages": _pages(item.children)} for item in items if item.is_section]
    return ([{"title": None, "pages": loose}] if loose else []) + topics


def _pages(items: Sequence[Any]) -> list[Page]:
    return [page for item in items for page in ([item] if item.is_page else _pages(item.children or []))]


def on_nav(nav: Navigation, config: MkDocsConfig, files: Files) -> Navigation:
    """The stages and the tags from the navigation: a top section whose pages are label pages is
    the tags', any other a stage."""
    global _reader
    _reader = Reader()
    labels = config.extra["agent_markdown"]["labels_dir"] + "/"
    home = Path(config.docs_dir) / "index.md"
    text = home.read_text(encoding="utf-8") if home.is_file() else ""
    lines = stage_lines(text)
    _reader.invite = invitation(text)
    for item in nav.items:
        if not item.is_section:
            continue
        topics = _topics(item.children)
        pages = [page for topic in topics for page in topic["pages"]]
        if pages and all(page.file.src_uri.startswith(labels) for page in pages):
            _reader.tags = topics
        else:
            _reader.stages.append({"title": item.title, "line": lines.get(item.title, ""), "topics": topics, "count": len(pages)})
    return nav


def on_page_content(html: str, page: Page, config: MkDocsConfig, files: Files) -> str:
    if not page.meta.get("claims"):
        _reader.sections[page.file.src_uri] = sections(html)
        return html
    html = with_dates(html, page.markdown or "", DateTags.of(config.extra["agent_markdown"]["dates"]))
    _reader.sections[page.file.src_uri] = sections(html)
    return html


def _address(files: Files, name: str, anchor: str | None) -> tuple[Page, str] | None:
    """The page ``name`` and its address from the site's root, at ``anchor`` when the page still
    has it; ``None``: no such page."""
    file = files.get_file_from_path(f"{name}.md")
    if file is None or file.page is None or not file.page.meta.get("claims"):
        return None
    held = {section["id"] for section in _reader.sections.get(file.src_uri, [])}
    return file.page, file.url + (f"#{anchor}" if anchor in held else "")


def on_env(env: Any, config: MkDocsConfig, files: Files) -> Any:
    """Every page's text is made by now: the links to sections can be checked."""
    settings = config.extra["reader"]
    terms = []
    for term in settings["glossary"]:
        target = _address(files, term["page"], term["anchor"])
        if target:
            terms.append((_word(term), term["words"][0], term["tip"], *target))
    for page in _reader.articles:
        root = "../" * page.url.count("/")
        page.content = with_glossary(page.content or "", [
            (word, name, tip, root + url) for word, name, tip, explains, url in terms if explains is not page])
    for card in settings["home"]["answers"]:
        target = _address(files, card["page"], card["anchor"])
        if target:
            _reader.cards.append({**card, "url": target[1], "stage": _reader.stage_of(target[0])})
    return env


def on_page_context(context: dict[str, Any], page: Page, config: MkDocsConfig, nav: Navigation) -> dict[str, Any]:
    before, after = _reader.neighbours(page)
    context["reader"] = {
        "stages": _reader.stages, "tags": _reader.tags, "cards": _reader.cards, "count": len(_reader.articles),
        "stage": _reader.stage_of(page), "before": before, "after": after, "invite": _reader.invite,
        "toc": [section for section in _reader.sections.get(page.file.src_uri, []) if section["level"] == 2],
    }
    return context


def on_template_context(context: dict[str, Any], template_name: str, config: MkDocsConfig) -> dict[str, Any]:
    """The pages mkdocs makes without a docs file (404.html) have the menu too."""
    context["reader"] = {"stages": _reader.stages, "tags": _reader.tags, "cards": [], "count": len(_reader.articles),
                         "stage": None, "before": None, "after": None, "invite": None, "toc": []}
    return context


def search_files(reader: Reader) -> tuple[list[dict[str, Any]], list[list[str]]]:
    """The titles file (an entry per article: title, address, description, stage, its sections'
    titles and anchors; then one per tag page) and the text of each article's sections."""
    titles, texts = [], []
    for page in reader.articles:
        held = [section for section in reader.sections.get(page.file.src_uri, [])]
        titles.append({"t": page.title, "u": page.url, "d": page.meta.get("description", ""), "i": reader.stage_of(page),
                       "s": [[section["title"], section["id"]] for section in held]})
        texts.append([section["text"] for section in held])
    tags = {page.url: page for topic in reader.tags for page in topic["pages"]}
    titles += [{"t": page.title, "u": url, "d": "", "i": -1, "s": []} for url, page in tags.items()]
    return titles, texts


def on_post_build(config: MkDocsConfig) -> None:
    folder = Path(config.site_dir) / "search"
    folder.mkdir(parents=True, exist_ok=True)
    for name, variable, value in zip(("titles.js", "text.js"), ("WIKI", "WIKITEXT"), search_files(_reader), strict=True):
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        (folder / name).write_text(f"window.{variable}={text}\n", encoding="utf-8")
