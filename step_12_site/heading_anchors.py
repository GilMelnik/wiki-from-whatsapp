"""The English anchors of the section headings: stored once, never changed by themselves.

A link to a section (``…/egg-donor-and-genetics/#choosing-a-donor``) must say in plain Latin
letters where it points, and must keep opening the same section after any later build: someone
may already have sent it. So every h2–h4 heading (``site.heading_links.anchors.levels``) of
every page step 12 writes (wiki pages, the home page, the about, terms and accessibility pages,
the label and tag pages) gets an anchor that a model writes once (``step_12_site.anchor_writer``)
and that this module keeps in ``heading_anchors.json`` (``HEADING_ANCHORS_PATH``, step 12's data
folder, written with ``utils.reconcile.guarded_write`` and a backup)::

    {"pages": {"<docs file without .md>": {
        "headings": [{"level": 2, "text": "<heading as written>", "anchor": "choosing-a-donor"}],
        "retired": ["<anchor of a heading that is gone>"]}},
     "metadata": {"stage", "model", "config", "git_commit", "updated_at"}}

The page key is the page's address in the site (``usa``, ``labels/usa``, ``index``, ``about``).
How a build places the stored anchors on a page's headings (``place``):

- a heading whose text is unchanged keeps its anchor (also when sections were added, removed
  or moved around it); two headings with the same text take the stored ones in order;
- when the page has as many headings as the file knows and only some texts differ, a changed
  heading keeps the anchor of its position, if the heading stored there has the same level and
  kept no place by its text (it was reworded, e.g. by the proofreading);
- any other heading is new and gets an anchor from the model; a stored heading left without a
  place is gone: its anchor is retired. The model is told every kept and retired anchor of the
  page, and its answer is refused when it reuses one, so an old link never opens another
  section: at worst the top of its page.

A page the build does not write keeps its record as it is. The file is rewritten only when a
record changed, so a build in which no heading is new or gone writes nothing and makes no call.
The owner may edit the file by hand (e.g. to give a heading an anchor the model could not):
it is checked when read (each anchor matches ``site.heading_links.anchors.pattern`` and is used
once on its page), and a broken file stops the build.

A heading the owner wrote in a docs file in the git repository with an anchor of their own
(``## כותרת {#my-anchor}``) is stored here by ``step_12_site.repo_edits`` (``with_owner_anchors``,
``store_records``), so the link they published keeps working and no model is asked for it: a
stored heading with that anchor that the page no longer has takes the heading's text and level
(the owner reworded it), else a stored heading with the same text takes the anchor (its old
anchor is retired), else the heading is added after the headings before it. An anchor the page
holds twice, the anchor of another heading the page still has, and a retired anchor are refused:
an old link would open another section.

``HeadingAnchors.files`` writes each anchor into the heading's markdown line as an ``attr_list``
id (``## כותרת {#choosing-a-donor}``), which ``toc`` keeps as the heading's id: the permalink,
the table of contents and the search index follow it. Only ``docs/`` pages get it: the markdown
twins, ``llms.txt`` and ``wiki_index.json`` are built from the text before it. A heading
without an anchor never gets this far: ``MissingAnchor`` names the page and the heading.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from utils.config import LLM_CONFIG, section
from utils.json_io import read_json_if_present
from utils.logging_setup import git_commit
from utils.markdown import FENCE_OPEN_UNINDENTED, heading_scan
from utils.okf import parse_page
from utils.paths import STEP_12, step_path
from utils.reconcile import guarded_write
from utils.timestamps import utc_now_z

ANCHORS_CONFIG = section("site")["heading_links"]["anchors"]
HEADING_ANCHORS_PATH = step_path(STEP_12, ANCHORS_CONFIG["file"])
LEVELS = frozenset(ANCHORS_CONFIG["levels"])
ANCHOR = re.compile(ANCHORS_CONFIG["pattern"])


class MissingAnchor(RuntimeError):
    """A heading the build would publish without a stored anchor."""


@dataclass(frozen=True)
class Heading:
    """A section heading: its level, its text as written and the text of the heading above
    it (the nearest earlier heading of a higher rank; ``None`` when there is none)."""

    level: int
    text: str
    parent: str | None = None


@dataclass(frozen=True)
class StoredHeading:
    level: int
    text: str
    anchor: str


@dataclass(frozen=True)
class PageAnchors:
    """One page's record: its headings with their anchors, in page order, and its retired anchors."""

    headings: tuple[StoredHeading, ...] = ()
    retired: tuple[str, ...] = ()

    def as_json(self) -> dict[str, Any]:
        return {"headings": [{"level": h.level, "text": h.text, "anchor": h.anchor} for h in self.headings],
                "retired": list(self.retired)}


@dataclass(frozen=True)
class AnchorAsk:
    """What the model is asked for one page: anchors for ``headings`` (in page order) that
    differ from each other and from ``taken`` (the page's kept and retired anchors)."""

    page: str
    title: str
    taken: tuple[str, ...]
    headings: tuple[Heading, ...]


@dataclass(frozen=True)
class DocPage:
    """A docs file split for the anchors: the front matter as written, the body's lines, and
    the line of each anchored heading."""

    key: str
    title: str
    head: str
    lines: tuple[str, ...]
    spots: tuple[int, ...]
    headings: tuple[Heading, ...]

    def text(self, anchors: Sequence[str]) -> str:
        """The file with ``{#anchor}`` at the end of each anchored heading."""
        lines = list(self.lines)
        for spot, heading, anchor in zip(self.spots, self.headings, anchors, strict=True):
            lines[spot] = f"{'#' * heading.level} {heading.text} {{#{anchor}}}"
        return self.head + "\n".join(lines)


def _scan(lines: Sequence[str]) -> Iterator[tuple[int, Heading]]:
    """``(line, heading)`` for every anchored heading: an ATX heading at the start of a line,
    outside fenced code, of a level in ``LEVELS``."""
    above: dict[int, str] = {}
    for number, level, text in heading_scan(lines, FENCE_OPEN_UNINDENTED):
        parent = next((above[rank] for rank in range(level - 1, 0, -1) if rank in above), None)
        above = {rank: title for rank, title in above.items() if rank < level} | {level: text}
        if level in LEVELS:
            yield number, Heading(level, text, parent)


def read_page(docs_file: str, text: str) -> DocPage:
    """A docs file (front matter, then the body) as a ``DocPage``."""
    front_matter, body = parse_page(text)
    lines = tuple(body.split("\n"))
    found = list(_scan(lines))
    return DocPage(docs_file.removesuffix(".md"), str(front_matter.get("title", "")), text[: len(text) - len(body)],
                   lines, tuple(spot for spot, _ in found), tuple(heading for _, heading in found))


def place(headings: Sequence[Heading], stored: PageAnchors) -> tuple[list[str | None], list[str]]:
    """``(anchor or None per heading, the page's retired anchors)`` by the rules of the module
    docstring; ``None``: a new heading."""
    anchors: list[str | None] = [None] * len(headings)
    free = list(range(len(stored.headings)))
    for index, heading in enumerate(headings):
        same = next((spot for spot in free if stored.headings[spot].text == heading.text), None)
        if same is not None:
            anchors[index] = stored.headings[same].anchor
            free.remove(same)
    reworded = len(headings) == len(stored.headings) and 0 < anchors.count(None) < len(headings)
    for index, heading in enumerate(headings):
        if reworded and anchors[index] is None and index in free and stored.headings[index].level == heading.level:
            anchors[index] = stored.headings[index].anchor
            free.remove(index)
    return anchors, [*stored.retired, *(stored.headings[spot].anchor for spot in free)]


def _record(path: Path, key: str, entry: Any) -> PageAnchors:
    """A page's stored record, checked (see the module docstring)."""
    where = f"{path}: page {key!r}"
    if not isinstance(entry, dict) or not isinstance(entry.get("headings"), list) or not isinstance(entry.get("retired"), list):
        raise ValueError(f"{where} needs a 'headings' list and a 'retired' list")
    headings = []
    for item in entry["headings"]:
        if not (isinstance(item, dict) and isinstance(item.get("level"), int) and isinstance(item.get("text"), str)
                and isinstance(item.get("anchor"), str)):
            raise ValueError(f"{where}: {item!r} is not a heading with a level, a text and an anchor")
        headings.append(StoredHeading(item["level"], item["text"], item["anchor"]))
    record = PageAnchors(tuple(headings), tuple(entry["retired"]))
    used = [heading.anchor for heading in record.headings] + list(record.retired)
    for anchor in used:
        if not isinstance(anchor, str) or not ANCHOR.fullmatch(anchor):
            raise ValueError(f"{where}: {anchor!r} is not an anchor ({ANCHORS_CONFIG['pattern']})")
        if used.count(anchor) > 1:
            raise ValueError(f"{where}: the anchor {anchor!r} is used more than once")
    return record


def with_owner_anchors(path: Path, key: str, record: PageAnchors, given: Sequence[StoredHeading],
                       page: Sequence[StoredHeading], texts: Collection[str]) -> PageAnchors:
    """``record`` (of the page ``key`` in ``path``) with the headings ``given`` their own
    anchors by the owner (see the module docstring); ``page``: every heading of the page that
    carries an anchor, in page order (``given`` among them); ``texts``: the texts of all the
    page's headings. ``ValueError``, naming the headings, when the page holds one anchor twice,
    when a given anchor is the stored anchor of another heading the page still has or a retired
    one, or when an anchor is not one."""
    where = f"{path}: page {key!r}"
    for heading in page:
        other = next((other for other in page if other.anchor == heading.anchor and other is not heading), None)
        if other is not None:
            raise ValueError(f"{where}: the headings «{heading.text}» and «{other.text}» both carry the "
                             f"anchor {heading.anchor}")
    for heading in given:
        other = next((old for old in record.headings if old.anchor == heading.anchor
                      and old.text != heading.text and old.text in texts), None)
        if other is not None:
            raise ValueError(f"{where}: the heading «{heading.text}» is given the anchor {heading.anchor} of "
                             f"the heading «{other.text}», which the page still has")
        if heading.anchor in record.retired:
            raise ValueError(f"{where}: the heading «{heading.text}» is given the anchor {heading.anchor}, "
                             "retired from a heading the page no longer has (an old link to it would open "
                             "this section)")
    headings, retired = list(record.headings), list(record.retired)
    for heading in given:
        same_anchor = next((spot for spot, old in enumerate(headings) if old.anchor == heading.anchor), None)
        same_text = next((spot for spot, old in enumerate(headings) if old.text == heading.text), None)
        if same_anchor is not None:
            headings[same_anchor] = heading
        elif same_text is not None:
            retired.append(headings[same_text].anchor)
            headings[same_text] = heading
        else:
            before = {old.anchor for old in page[:page.index(heading)]}
            spot = max((spot + 1 for spot, old in enumerate(headings) if old.anchor in before), default=0)
            headings.insert(spot, heading)
    return _record(path, key, PageAnchors(tuple(headings), tuple(retired)).as_json())


def store_records(path: Path, records: Mapping[str, PageAnchors], model: str | None = None) -> bool:
    """Store ``records`` over the stored ones (every other page kept), with a backup of the old
    file, only when a record changed; ``model``: who wrote the anchors (default: the model the
    file names, else the stage's)."""
    stored = load_records(path)
    merged = {**stored, **records}
    if merged == stored:
        return False
    named = ((read_json_if_present(path) or {}).get("metadata") or {}).get("model")
    guarded_write(path, {
        "pages": {key: merged[key].as_json() for key in sorted(merged)},
        "metadata": {"stage": ANCHORS_CONFIG["stage"],
                     "model": model or named or LLM_CONFIG["stages"][ANCHORS_CONFIG["stage"]]["model"],
                     "config": ANCHORS_CONFIG, "git_commit": git_commit(), "updated_at": utc_now_z()},
    }, backup=True)
    return True


def load_records(path: Path) -> dict[str, PageAnchors]:
    """The stored records of ``path`` (none when there is no file); ``ValueError`` names a broken one."""
    payload = read_json_if_present(path)
    if payload is None:
        return {}
    if not isinstance(payload, dict) or not isinstance(payload.get("pages"), dict):
        raise ValueError(f"{path} has no 'pages' object")
    return {key: _record(path, key, entry) for key, entry in payload["pages"].items()}


class HeadingAnchors:
    """The anchors of one build: the stored records of ``path`` placed on the headings of the
    docs ``files`` (``{docs-relative path: text}``); ``asks``: what the model must write."""

    def __init__(self, path: Path, files: Mapping[str, str]) -> None:
        self.path = path
        self.stored = load_records(path)
        self.pages = {page.key: page for page in (read_page(name, text) for name, text in files.items())
                      if page.headings or page.key in self.stored}
        self.placed = {key: place(page.headings, self.stored.get(key, PageAnchors()))
                       for key, page in self.pages.items()}
        self.asks = [self._ask(key) for key, (anchors, _) in self.placed.items() if None in anchors]

    def _ask(self, key: str) -> AnchorAsk:
        page = self.pages[key]
        anchors, retired = self.placed[key]
        kept = [anchor for anchor in anchors if anchor is not None]
        new = [heading for heading, anchor in zip(page.headings, anchors) if anchor is None]
        return AnchorAsk(key, page.title, tuple(kept + retired), tuple(new))

    def records(self, written: Mapping[str, Sequence[str]]) -> dict[str, PageAnchors]:
        """Every page's record after this build, the new headings taking the anchors of
        ``written`` (``{page: anchors of its ask's headings, in order}``); ``MissingAnchor``
        when a heading is left without one."""
        records = {}
        for key, (anchors, retired) in self.placed.items():
            page, new = self.pages[key], iter(written.get(key, ()))
            filled = [anchor if anchor is not None else next(new, None) for anchor in anchors]
            for heading, anchor in zip(page.headings, filled):
                if anchor is None:
                    raise MissingAnchor(
                        f"page {key!r}: the h{heading.level} heading {heading.text!r} has no stored anchor; "
                        f"nothing was written (give it one in {self.path} to publish the page)")
            records[key] = PageAnchors(tuple(StoredHeading(h.level, h.text, a) for h, a in zip(page.headings, filled)),
                                       tuple(retired))
        return records

    def files(self, records: Mapping[str, PageAnchors]) -> dict[str, str]:
        """The docs files that have headings, with each heading's anchor in its line."""
        return {f"{key}.md": page.text([h.anchor for h in records[key].headings])
                for key, page in self.pages.items() if page.headings}

    def save(self, records: Mapping[str, PageAnchors], model: str) -> bool:
        """Store ``records`` (with every record of a page this build does not write); written,
        with a backup of the old file, only when a record changed."""
        return store_records(self.path, {key: record for key, record in records.items() if record != PageAnchors()},
                             model)
