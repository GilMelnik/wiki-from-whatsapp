"""What step 12 publishes, computed in memory from the plan (C7), the written pages (C9), the
claim records (C6) and the period of the chat messages (``utils.threads_io.messages_period``).

``Site(plan, pages, claims, period)`` decides which planned pages are published (those that have a written
page), builds the navigation from the plan's tree, renders every generated markdown file
(pages with their OKF front matter, label pages, the home page, the info pages, redirect stubs
for merged ids; the home page's opening and the about, terms and accessibility pages from their
md sources, ``step_12_site.info_pages``) and collects the problems found on the way in ``issues``. Nothing here writes to
the disk. The about page's numbers (``numbers``, ``step_12_site.process_numbers``) are counted
from the pipeline's files, plus the entity tag pages counted here.

A page's ``entities`` (front matter, and so the MCP index) are published as true for the body
that is published: a listed name stays only when the page's text holds it or one of its
entity's aliases (``page_engine.model.names_in_text``, the rule step 8 and step 11 list them
by). Steps 8 and 11 store the list by that rule already; filtering here again covers a body
that reached the site without passing through either (a hand edit of the pages file, a page
stored before the rule). Filtering never adds a name: step 8's next run does.

Entity tags (``step_12_site.entity_tags``, the owner's rule over the claims each page cites and
names in its text) are labels of kind ``site.entity_tags.kind`` that only the site has: ``catalog`` holds the plan's
labels and the tags alike, so a tag gets a page next to the label pages (its title, then the
pages, nothing else), a place in the labels' navigation and its id in ``page_labels``.
Entities the owner still has to decide on (``waiting``) get no tag.

A label of the plan that fewer than ``site.labels_min_pages`` published pages carry is no tag
of the site (the owner, 2026-12-21: no tag with only one page in it): it gets no page and no
place in the navigation, it is not in ``catalog`` or in its pages' ``page_labels`` (so not in
the MCP index either), and a link to it in a page's text is plain text, with no issue
(``few_labels``). An entity tag has its own floor (``site.entity_tags``).

Wiki links in page bodies are resolved here: ``[[page_id|text]]`` becomes a relative markdown
link to that page, ``[[label:label_id|text]]`` a link to the label's page; a link to a merged
id goes to the survivor; a link to anything not published becomes its plain text. The
e-mail addresses a page names in plain text, and the web addresses the link check has
opened (``web_opens``, from ``step_12_site.link_check``), become links in its ``docs/``
file (``step_12_site.web_links``). The references under a page are rendered from the
claim records (``step_12_site.references``).

A page that cites a withheld claim (``withheld``: a negative statement about a named entity
that fewer than two members reported, ``step_5_same_complaint.withhold``) is an issue of kind
``withheld_reference``: a page written before the rule, or edited by hand, that step 8 must
write again before the site is published.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Any

import yaml

from page_engine.model.checks import cited_ids
from page_engine.model.names_in_text import TextNames
from step_6_plan.model import check_plan, iter_nodes
from step_12_site.entity_tags import TAG_KIND, Candidate, cited_claims, entity_tags, page_texts
from step_12_site.info_pages import HOME_FILE, INFO_FILES, OwnPages, OwnSources
from step_12_site.process_numbers import ProcessNumbers
from step_12_site.references import References
from step_12_site.web_links import with_web_links
from utils.config import section
from utils.okf import render_page, validate_front_matter
from utils.wiki_links import WikiLink, replace_wiki_links

SITE_CONFIG = section("site")
PAGES_CONFIG = section("pages")
NavEntry = dict[str, Any]
Issue = dict[str, str]
WITHHELD_REFERENCE = "withheld_reference"
SELF_LINK = "self_page_link"
SELF_RELATED = "related_to_itself"


def page_file(page_id: str) -> str:
    """The docs-relative markdown file of a page (or of a page redirect stub)."""
    return f"{page_id}.md"


def label_file(label_id: str) -> str:
    """The docs-relative markdown file of a label page (or of a label redirect stub)."""
    return f"{SITE_CONFIG['labels_dir']}/{label_id}.md"


def _href(source: str, target: str) -> str:
    """Markdown link from docs file ``source`` to docs file ``target`` (both docs-relative)."""
    return "../" * source.count("/") + target


def _url(source: str, target: str) -> str:
    """Browser URL of ``target``'s built page, relative to ``source``'s (directory URLs)."""
    return "../" * (source.count("/") + 1) + target.removesuffix(".md") + "/"


def front_matter_block(meta: Mapping[str, Any]) -> str:
    """A plain YAML front-matter block and the empty line after it."""
    return f"---\n{yaml.safe_dump(dict(meta), allow_unicode=True, sort_keys=False, width=10**9)}---\n\n"


def with_front_matter(meta: dict[str, Any], body: str) -> str:
    """A generated (non-wiki) page: a plain YAML front-matter block, then the body."""
    return f"{front_matter_block(meta)}{body.strip()}\n"


def _with_held_entities(pages: Mapping[str, dict[str, Any]], texts: Mapping[str, TextNames],
                        entity_names: Mapping[str, Sequence[str]]) -> dict[str, dict[str, Any]]:
    """``pages`` with each front matter's ``entities`` kept to the names the page's text
    holds: a listed (canonical) name by any name of the entities that carry it."""
    names_of: dict[str, list[str]] = {}
    for names in entity_names.values():
        names_of.setdefault(names[0], []).extend(names)
    published = {}
    for page_id, page in pages.items():
        front_matter = page["front_matter"]
        held = [name for name in front_matter["entities"]
                if texts[page_id].holds(names_of.get(name, [name]))]
        published[page_id] = {**page, "front_matter": {**front_matter, "entities": held}}
    return published


def _redirects(items: dict[str, dict[str, Any]]) -> dict[str, str]:
    """``{merged-away id: survivor id}`` from the ``merged_from`` lists of plan items."""
    return {old: item_id for item_id, item in items.items() for old in item.get("merged_from") or []}


class Site:
    """The published site for one plan + pages pair (see the module docstring)."""

    def __init__(
        self,
        plan: dict[str, Any],
        pages: dict[str, dict[str, Any]],
        claims: list[dict[str, Any]],
        period: tuple[str, str],
        withheld: Collection[str] = (),
        entity_names: Mapping[str, Sequence[str]] | None = None,
        tag_decisions: Mapping[str, str] | None = None,
        numbers: ProcessNumbers | None = None,
        web_opens: Mapping[str, str] | None = None,
        own: OwnSources = OwnSources(),
    ) -> None:
        self.plan = check_plan(plan)
        self.web_opens = web_opens or {}
        self.period = period
        unplanned = sorted(set(pages) - set(plan["pages"]))
        if unplanned:
            raise ValueError(
                f"written pages that are not in the plan: {unplanned}; re-run step 8 so its "
                "output follows the current plan"
            )
        self._check_pages(pages)
        texts = page_texts(pages, plan)
        self.pages = _with_held_entities(pages, texts, entity_names or {})
        self.issues: list[Issue] = []
        tree_ids = [node["id"] for node, _ in iter_nodes(plan["tree"])]
        self.order = [node_id for node_id in tree_ids if node_id in pages]
        for page_id in tree_ids:
            if page_id in plan["pages"] and page_id not in pages:
                self._issue("page_not_written", page_id)
        self._page_redirects = _redirects(plan["pages"])
        self._label_redirects = _redirects(plan["labels"])
        self.page_labels = {page_id: self._resolve_labels(page_id) for page_id in self.order}
        carried = Counter(label for labels in self.page_labels.values() for label in labels)
        # A label too few pages carry is no tag of the site: no page of its own, none on its pages.
        self.few_labels = {label for label, pages_count in carried.items()
                           if pages_count < SITE_CONFIG["labels_min_pages"]}
        self.page_labels = {page_id: [label for label in labels if label not in self.few_labels]
                            for page_id, labels in self.page_labels.items()}
        self.labels = [label_id for label_id in plan["labels"]
                       if label_id in carried and label_id not in self.few_labels]
        for label_id in plan["labels"]:
            if label_id not in carried:
                self._issue("label_not_carried", "", label_id)
        self.withheld = frozenset(withheld)
        tags = entity_tags(claims, entity_names or {}, plan, cited_claims(pages), tag_decisions or {},
                           self.withheld, texts)
        self.entity_tags: dict[str, Candidate] = {tag.tag_id: tag for tag in tags.tags}
        self.waiting = tags.waiting
        self._add_entity_tags()
        self.own = OwnPages(own, numbers.with_counts(entity_tags=len(self.entity_tags)) if numbers else None, period)
        self.related = {page_id: self._resolve_related(page_id) for page_id in self.order}
        self.references = References(claims)
        self.bodies = {page_id: self._resolve_marks(page_id) for page_id in self.order}
        self.nav = self._nav()
        self.files = self._files()
        self.redirect_files = sorted(set(self.files) - self._content_files())

    @staticmethod
    def _check_pages(pages: dict[str, dict[str, Any]]) -> None:
        for reserved in (HOME_FILE, *INFO_FILES):
            if reserved.removesuffix(".md") in pages:
                raise ValueError(f"a page may not use the id of the generated page {reserved!r}")
        for page_id, page in pages.items():
            missing = {"front_matter", "body_md"} - page.keys()
            if missing:
                raise ValueError(f"written page {page_id!r} has no {sorted(missing)}")
            try:
                validate_front_matter(page["front_matter"])
            except ValueError as error:
                raise ValueError(f"written page {page_id!r}: {error}") from error

    def _issue(self, kind: str, page: str, target: str = "") -> None:
        self.issues.append({"issue": kind, "page": page, "target": target})

    def _add_entity_tags(self) -> None:
        """The tags join the labels: in ``catalog``, ``labels`` (after the plan's) and the
        ``page_labels`` of every page they list."""
        self.catalog = {label_id: self.plan["labels"][label_id] for label_id in self.labels}
        for tag in self.entity_tags.values():
            self.catalog[tag.tag_id] = {"title_he": tag.title, "description": "", "kind": TAG_KIND}
            self.labels.append(tag.tag_id)
            for page_id in tag.pages:
                self.page_labels[page_id].append(tag.tag_id)

    # ------------------------------------------------------------------ resolution

    def title(self, page_id: str) -> str:
        return self.pages[page_id]["front_matter"]["title"]

    def page_target(self, page_id: str) -> str | None:
        """The published page an id stands for (following merges), or ``None``."""
        target = self._page_redirects.get(page_id, page_id)
        return target if target in self.pages else None

    def _label_target(self, label_id: str) -> str | None:
        """The label page an id stands for (following merges), or ``None``."""
        target = self._label_redirects.get(label_id, label_id)
        return target if target in self.labels else None

    def _resolve_labels(self, page_id: str) -> list[str]:
        resolved: list[str] = []
        for entry in self.pages[page_id]["front_matter"].get("labels", []):
            label_id = self._label_redirects.get(entry["id"], entry["id"])
            if label_id not in self.plan["labels"]:
                self._issue("unknown_label", page_id, entry["id"])
            elif label_id not in resolved:
                resolved.append(label_id)
        return resolved

    def _resolve_related(self, page_id: str) -> list[dict[str, str]]:
        related = []
        for entry in self.pages[page_id]["front_matter"]["related"]:
            target = self.page_target(entry["slug"])
            if target is None:
                self._issue("related_not_published", page_id, entry["slug"])
                continue
            if target == page_id:
                self._issue(SELF_RELATED, page_id, entry["slug"])
            related.append({"id": target, "relation": entry["relation"]})
        return related

    def _resolve_marks(self, page_id: str) -> str:
        """The page's body without stored definitions and without marks of unknown claims."""
        resolved = self.references.resolve(self.pages[page_id]["body_md"])
        for kind, short_id in resolved.problems:
            self._issue(kind, page_id, short_id)
        for short_id in cited_ids(resolved.body):
            if short_id in self.withheld:
                self._issue(WITHHELD_REFERENCE, page_id, short_id)
        return resolved.body

    def resolve_links(self, page_id: str, href: Callable[[str], str], *, report: bool = True,
                      body: str | None = None) -> str:
        """The page's body (or ``body``, its marks resolved) with every wiki link turned into a
        markdown link to ``href(docs file)``.

        A link to anything not published becomes its plain text. With ``report`` the problems
        found go to ``issues`` (turn it off to render the same body a second time).
        """

        def resolve(link: WikiLink) -> str:
            if link.kind == "page":
                target = self.page_target(link.target)
                found = target and (self.title(target), page_file(target))
            else:
                target = self._label_target(link.target)
                found = target and (self.catalog[target]["title_he"], label_file(target))
            if not found:
                few = link.kind != "page" and self._label_redirects.get(link.target, link.target) in self.few_labels
                if report and not few:
                    self._issue(f"broken_{link.kind}_link", page_id, link.target)
                planned = self.plan["pages" if link.kind == "page" else "labels"].get(link.target)
                return link.text or (planned["title_he"] if planned else link.target)
            if target != link.target and report:
                self._issue(f"merged_{link.kind}_link", page_id, link.target)
            if link.kind == "page" and target == page_id and report:
                self._issue(SELF_LINK, page_id, link.target)
            title, file = found
            return f"[{link.text or title}]({href(file)})"

        return replace_wiki_links(self.bodies[page_id] if body is None else body, resolve)

    def docs_body(self, page_id: str, body: str | None = None) -> str:
        """The body of the page's docs file: its links resolved, its addresses made links, its
        references under it; ``body``: what it would be if the page's stored body were
        ``body`` (its problems then go to no ``issues``)."""
        source = page_file(page_id)
        resolved = self.bodies[page_id] if body is None else self.references.resolve(body).body
        linked = self.resolve_links(page_id, lambda file: _href(source, file), report=body is None, body=resolved)
        return self.references.with_references(with_web_links(linked, self.web_opens))

    # ------------------------------------------------------------------------ nav

    def _nav(self) -> list[NavEntry]:
        nav = [{SITE_CONFIG["home_nav_title"]: HOME_FILE}, *self._nav_nodes(self.plan["tree"])]
        kinds: dict[str, list[NavEntry]] = {}
        for label_id in self.labels:
            label = self.catalog[label_id]
            kinds.setdefault(label["kind"], []).append({label["title_he"]: label_file(label_id)})
        if kinds:
            sections = [{self._kind_title(kind): entries} for kind, entries in kinds.items()]
            nav.append({SITE_CONFIG["labels_nav_title"]: sections})
        return nav

    def _nav_nodes(self, nodes: list[dict[str, Any]]) -> list[NavEntry]:
        entries: list[NavEntry] = []
        for node in nodes:
            if node["id"] in self.pages:
                entries.append({self.title(node["id"]): page_file(node["id"])})
            elif node["id"] not in self.plan["pages"]:
                children = self._nav_nodes(node["children"])
                if children:  # a category without published pages is left out
                    entries.append({node["title_he"]: children})
        return entries

    def _kind_title(self, kind: str) -> str:
        titles = SITE_CONFIG["label_kind_titles"]
        if kind not in titles:
            self._issue("untitled_label_kind", "", kind)
        return titles.get(kind, kind)

    # ---------------------------------------------------------------------- files

    def _content_files(self) -> set[str]:
        return {HOME_FILE, *INFO_FILES, *map(page_file, self.order), *map(label_file, self.labels)}

    def _files(self) -> dict[str, str]:
        files = {docs_file: self.own_file(docs_file) for docs_file in (HOME_FILE, *INFO_FILES)}
        for page_id in self.order:
            files[page_file(page_id)] = render_page(self.pages[page_id]["front_matter"], self.docs_body(page_id))
        for label_id in self.labels:
            files[label_file(label_id)] = self._label_page(label_id)
        for old, page_id in self._page_redirects.items():
            if page_id in self.pages:
                files[page_file(old)] = self._stub(page_file(old), page_file(page_id), self.title(page_id))
        for old, label_id in self._label_redirects.items():
            if label_id in self.labels:
                title = self.plan["labels"][label_id]["title_he"]
                files[label_file(old)] = self._stub(label_file(old), label_file(label_id), title)
        return files

    def own_file(self, docs_file: str, source: str | None = None) -> str:
        """The docs file of one of the site's own pages (``info_pages.HOME_FILE`` or
        ``INFO_FILES``) from its source (``source``: from this source text instead of the
        file's). The home page: its opening, then the plan's tree with each page's one-line
        description; the about, terms and accessibility pages are not wiki content, so they stay
        out of the search."""
        body = self.own.body(docs_file, source)
        if docs_file != HOME_FILE:
            return with_front_matter({"title": self.own.title(docs_file, source), "search": {"exclude": True}}, body)
        mkdocs = SITE_CONFIG["mkdocs"]
        meta = {
            "okf_version": PAGES_CONFIG["okf_version"],
            "title": mkdocs["site_name"],
            "description": mkdocs["site_description"],
        }
        tree = self.tree_lines(self.plan["tree"], 2, lambda page_id: self._page_item(HOME_FILE, page_id))
        return with_front_matter(meta, "\n".join([body, *tree]))

    def description(self, page_id: str) -> str:
        return self.pages[page_id]["front_matter"]["description"]

    def _page_item(self, source: str, page_id: str) -> str:
        return f"- [{self.title(page_id)}]({_href(source, page_file(page_id))}): {self.description(page_id)}"

    def tree_lines(self, nodes: list[dict[str, Any]], level: int, item: Callable[[str], str]) -> list[str]:
        """The plan's tree as markdown: a heading and description per category, ``item(page_id)``
        per published page; categories without published pages are left out."""
        lines: list[str] = []
        for node in nodes:
            if node["id"] in self.pages:
                lines.append(item(node["id"]))
            elif node["id"] not in self.plan["pages"]:
                inner = self.tree_lines(node["children"], level + 1, item)
                if inner:
                    heading = f"{'#' * min(level, 6)} {node['title_he']}"
                    lines += ["", heading, "", node["description"], "", *inner]
        return lines

    def _label_page(self, label_id: str) -> str:
        """A label's page: its description, then the pages that carry it. An entity tag has no
        description: its page is its title and the pages."""
        label = self.catalog[label_id]
        source = label_file(label_id)
        items = [self._page_item(source, p) for p in self.order if label_id in self.page_labels[p]]
        intro = [label["description"], ""] if label["description"] else []
        body = "\n".join([*intro, f"## {SITE_CONFIG['label_pages_heading']}", "", *items])
        meta = {"title": label["title_he"]}
        if label["description"]:
            meta["description"] = label["description"]
        return with_front_matter(meta, body)

    @staticmethod
    def _stub(source: str, target: str, title: str) -> str:
        """A page for a merged-away id that sends the reader on to the survivor."""
        body = (
            f'<meta http-equiv="refresh" content="0; url={_url(source, target)}">\n\n'
            f"{SITE_CONFIG['redirect_text']} [{title}]({_href(source, target)})."
        )
        return with_front_matter({"title": title, "search": {"exclude": True}}, body)
