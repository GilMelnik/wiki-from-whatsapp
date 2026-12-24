"""Step 12: publish the wiki: ``docs/`` and ``mkdocs.yml`` from the plan (C7) and the pages (C9).

Reads the effective plan, the effective written pages, the claim records (C6, joined on read
by ``step_5_same_complaint.claim_records``, for the references and for the check that no page cites a
claim withheld now, ``step_5_same_complaint.release.withheld_ids``) and the
effective conversations of step 1
(C1: the home page says the wiki rests on messages from the month of the earliest to the month
of the latest one), then writes:

- ``docs/<page_id>.md``: each planned page that has a written page, OKF front matter (hidden by
  mkdocs) + body with its wiki links resolved, the e-mail addresses and the web addresses it
  names made links (``web_links``; a web address only once the link check has opened it, or
  on the owner's approval of it: ``link_check``) and
  its references (short id, when, how many people took part) rendered as footnotes from the
  claim records;
- ``docs/<labels_dir>/<label_id>.md``: one page per label that a published page carries, and
  one per entity tag (``entity_tags``: an entity named often that the plan does not cover; the
  owner's decisions in ``ENTITY_TAG_DECISIONS_PATH``; entities still waiting for one are
  counted in a warning);
- ``docs/index.md``: the home page, its opening from its md source (``site.home_source``: an
  intro with the months of the first and the last message, a note on which country's surrogacy
  most pages describe; ``info_pages``), then the plan's tree with each page's one-line
  description;
- ``docs/about.md`` ("how this wiki was made", linked from the header; its numbers are
  counted from the pipeline's files, ``process_numbers``: a number whose file is missing stops
  the build with ``MissingNumber`` naming it and the file; step 10's sentence is left out when
  no refined section was accepted),
  ``docs/terms.md`` (the terms, linked from the banner and the footer) and
  ``docs/accessibility.md`` (the accessibility statement, linked from the header, its menu and
  the footer); none is in the nav; their text and title come from their md sources
  (``step_12_site/pages/``, ``info_pages``), a placeholder in one that nothing fills stops the
  build;
- ``docs/<agent_markdown.dir>/…/index.md`` (a markdown twin of every content page, shipped by the
  hook ``agent_hook.py``) and ``docs/llms.txt``: the site for AI agents (``agent_pages.py``);
- a redirect stub at the old id of every merged page / label;
- ``docs/<site.repo_edits.stamp_file>``: the build stamp (``build_stamp``), written again
  exactly when the run changed any other file of ``docs/`` or ``mkdocs.yml``; the edits taken in
  from the git repository find the pipeline's last publish by it;
- ``docs/wiki_index.json``: the MCP index (contract C11). Its pages' ``text`` and
  ``out_links`` and the twins of the wiki pages are made from the docs files just written, by
  the functions the mkdocs hook ``agent_hook.py`` makes them with again at every build
  (``index.agent_files``), so a docs file edited in the git repository reaches the agents' copy
  in the deploy that publishes it;
- ``docs/contribute.md`` is not written here: it is a hand-written page (how to suggest a change,
  for a reader and for the AI agent that makes it), kept by ``site.keep``;
- ``mkdocs.yml``: the navigation in the plan's order plus the site settings of ``config.json``;
  the pages' look is ``overrides/``, and ``reader_hook.py`` gives it the dates, the hard words,
  the menu and the search files;
  every section heading carries a copy-link icon (the ``toc`` permalink, named by
  ``site.heading_links.label``; ``overrides/assets/wiki/heading-links.js`` copies the link);
- ``heading_anchors.json`` (step 12's data folder): every h2–h4 heading of the pages above has
  a short English anchor, written once by a model and stored there for good
  (``step_12_site.heading_anchors``; the call: ``step_12_site.anchor_writer``). Only the
  headings that are new ask the model, all in ONE resumable batch (``--sync``: one plain call
  per page); a build with none makes no call. The anchor goes into the heading's line in
  ``docs/`` (``## כותרת {#choosing-a-donor}``), so the section's link is
  ``…/<page>/#choosing-a-donor``; a heading left without one stops the build
  (``MissingAnchor``, naming the page and the heading) before anything is written, and the
  mkdocs hook ``heading_hook.py`` refuses to build a page that has one;
- ``web_links.json`` (step 12's data folder): the link check (``step_12_site.link_check``).
  Every web address the pages name is opened, by a plain request and, when a site refuses
  that, in a real browser (``step_12_site.browser``); a record is opened again after
  ``site.web_links.check.recheck_days`` (``--recheck-links``: all of them now;
  ``--skip-link-check``: none, and the file is left as it is). An address that does not open,
  that leads to another site or page than the one written, or that was never opened is named
  in a warning and in ``web_link_problems`` / ``web_links_unchecked``: the text is the owner's
  to correct, the build goes on. So is each dotted name that looks like a site's but ends in
  no known ending (``unlinked_names``).

The step owns ``docs/``: files it did not write are removed, except the top-level entries in
``site.keep``. A wiki page edited in its docs file in the git repository (on GitHub, say) would
be written over from the store, and an own page (about, terms, accessibility, the home page's
opening) from its md source: ``python -m step_12_site.repo_edits`` (``--apply``) takes such
edits into the store, as the owner's edits, or into the source first (``step_12_site.repo_edits``). A file whose content is unchanged is not rewritten, so a re-run on unchanged
inputs changes nothing. Problems (a planned page nobody wrote, a link to a page that is not
published, a label nobody carries, a page that links to itself or names itself among its
related pages: ``self_page_link``, ``related_to_itself``...) are logged and returned under
``issues``; a page citing a withheld claim (``withheld_reference``) is logged as an error:
re-run step 8 before publishing.
A published page holding text that was never proofread (``step_11_proofread.run``) is named
in a warning and in ``unproofread``; the site is built anyway (the owner may publish it). So
is each text of the site's own pages (home, about, terms, accessibility, label and tag pages:
the wiki pages are guarded by steps 8 and 11) that holds Hebrew and opens with a word in Latin
letters (``latin_first``): a warning only, the build goes on and no text is changed.
"""

from __future__ import annotations

import argparse
import copy
import dataclasses
import functools
import logging
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

from page_engine.fixes.language import PROOFREAD_CONFIG
from page_engine.model.inputs import load_entity_names
from step_5_same_complaint.claim_records import ClaimSources, load_claim_records
from step_5_same_complaint.release import withheld_ids
from step_6_plan.hebrew_first import fails, latin_first
from step_11_proofread.proofreader import sentence_split
from step_12_site import agent_hook, heading_hook, hebrew_search, reader_hook
from step_12_site.agent_pages import AgentPages, agent_settings
from step_12_site.anchor_writer import AnchorWriter
from step_12_site.browser import Browser, find_browser
from step_12_site.build_stamp import STAMP_FILE, restamped, with_stamp
from step_12_site.content import HOME_FILE, INFO_FILES, WITHHELD_REFERENCE, NavEntry, Site, label_file
from step_12_site.entity_tags import load_decisions
from step_12_site.heading_anchors import ANCHORS_CONFIG, HEADING_ANCHORS_PATH, HeadingAnchors
from step_12_site.info_pages import STATEMENT_CONFIG, STATEMENT_FILE, OwnSources
from step_12_site.index import agent_files
from step_12_site.link_check import (
    ELSEWHERE,
    MOVED,
    WEB_LINKS_PATH,
    BrowserFactory,
    LinkChecks,
    Opener,
    open_plain,
)
from step_12_site.process_numbers import PipelineFiles, ProcessNumbers
from step_12_site.rtl import HEBREW_CSS
from step_12_site.web_links import find_addresses, unlinked_names
from utils.config import LLM_CONFIG, PROJECT_ROOT, section
from utils.json_io import read_input
from utils.llm_client import LLMClient
from utils.logging_setup import setup_step_logging
from utils.okf import parse_page
from utils.paths import (
    DOCS_DIR,
    ENTITY_TAG_DECISIONS_PATH,
    MKDOCS_PATH,
    STEP_12,
    WIKI_INDEX_FILE,
    resolve_plan_path,
    resolve_threads_path,
    resolve_wiki_pages_path,
)
from utils.threads_io import messages_period

logger = logging.getLogger(__name__)
SITE_CONFIG = section("site")
AGENT_CONFIG = SITE_CONFIG["agent_markdown"]
HEADING_LINKS = SITE_CONFIG["heading_links"]
SEARCH_CONFIG = section("mcp")["search"]


def _config_path(target: Path, mkdocs_path: Path) -> str:
    """``target`` as mkdocs.yml should name it: relative to its folder when inside it."""
    try:
        return target.resolve().relative_to(mkdocs_path.resolve().parent).as_posix()
    except ValueError:
        return str(target.resolve())


def _with_permalinks(extension: str | dict[str, Any]) -> str | dict[str, Any]:
    """The ``toc`` extension with a link at the end of every heading, named (and titled) by
    ``site.heading_links.label``; any other extension as it is."""
    if extension != "toc":
        return extension
    return {"toc": {"permalink": HEADING_LINKS["label"], "permalink_title": HEADING_LINKS["label"]}}


def build_config(
    nav: list[NavEntry], *, docs_dir: Path, mkdocs_path: Path, accessibility_title: str, not_in_nav: Sequence[str] = ()
) -> dict[str, Any]:
    """The mkdocs.yml content: ``site.mkdocs`` of config.json plus the computed keys;
    ``accessibility_title``: the statement's title (its source's), the footer's link text."""
    base = copy.deepcopy(SITE_CONFIG["mkdocs"])
    config: dict[str, Any] = {
        "site_name": base["site_name"],
        "site_url": SITE_CONFIG["url"],
        "site_description": base["site_description"],
        "docs_dir": _config_path(docs_dir, mkdocs_path),
        "theme": {
            **base["theme"],
            "custom_dir": _config_path(PROJECT_ROOT / SITE_CONFIG["custom_dir"], mkdocs_path),
        },
        "plugins": base["plugins"],
        "markdown_extensions": [_with_permalinks(extension) for extension in base["markdown_extensions"]],
        "extra": {
            **base.get("extra", {}),
            "coffee_text": SITE_CONFIG["coffee_text"],
            "coffee_link_text": SITE_CONFIG["coffee_link_text"],
            "coffee_url": SITE_CONFIG["coffee_url"],
            "disclaimer": SITE_CONFIG["disclaimer"],
            "contact_email": SITE_CONFIG["contact_email"],
            "refs_toggle": SITE_CONFIG["refs_toggle"],
            "reader": SITE_CONFIG["reader"],
            "terms_path": SITE_CONFIG["terms"]["file"].removesuffix(".md") + "/",
            "terms_footer_text": SITE_CONFIG["terms"]["footer_link_text"],
            "accessibility": {**STATEMENT_CONFIG, "title": accessibility_title,
                              "path": STATEMENT_CONFIG["file"].removesuffix(".md") + "/"},
            "agent_markdown": agent_settings(),
            "heading_links": {
                **{key: HEADING_LINKS[key] for key in ("copied", "copy_failed", "message_seconds", "icon")},
                "anchors": {key: ANCHORS_CONFIG[key] for key in ("levels", "pattern")},
            },
            "share_banner": {
                key: SITE_CONFIG["share_banner"][key]
                for key in ("file", "width", "height", "type", "alt", "locale", "twitter_card")
            },
        },
        "extra_css": [HEBREW_CSS],
        "exclude_docs": f"/{AGENT_CONFIG['dir']}/\n/{STAMP_FILE}",
        "hooks": [_config_path(Path(hook.__file__), mkdocs_path) for hook in (agent_hook, heading_hook, reader_hook)],
    }
    search = SITE_CONFIG["hebrew_search"]
    if search["enabled"]:
        config["hooks"].append(_config_path(Path(hebrew_search.__file__), mkdocs_path))
        for plugin in config["plugins"]:
            if isinstance(plugin, dict) and "search" in plugin:
                plugin["search"]["fields"] = {search["field"]: {"boost": search["boost"]}}
        config["extra"]["hebrew_search"] = {
            "field": search["field"],
            "prefixes": SEARCH_CONFIG["hebrew_prefixes"],
            "min_stem_length": SEARCH_CONFIG["min_stem_length"],
        }
    if not_in_nav:
        config["not_in_nav"] = "\n".join(f"/{path}" for path in not_in_nav)
    config["nav"] = nav
    return config


def _write_if_changed(path: Path, text: str) -> bool:
    if path.is_file() and path.read_text(encoding="utf-8") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return True


def _check_docs_dir(docs_dir: Path) -> None:
    """Refuse a folder whose cleanup would delete the project (the step owns ``docs_dir``)."""
    resolved = docs_dir.resolve()
    if resolved == PROJECT_ROOT or resolved in PROJECT_ROOT.parents or (resolved / ".git").exists():
        raise ValueError(f"{docs_dir} is not a docs folder step 12 may own (it holds the project)")


def sync_docs(docs_dir: Path, files: dict[str, str]) -> tuple[list[str], list[str]]:
    """Make ``docs_dir`` hold exactly ``files`` (+ ``site.keep``); return (written, removed)."""
    _check_docs_dir(docs_dir)
    keep = set(SITE_CONFIG["keep"])
    written = [rel for rel, text in files.items() if _write_if_changed(docs_dir / rel, text)]
    removed = []
    for path in sorted(docs_dir.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        rel = path.relative_to(docs_dir)
        if rel.parts[0] in keep or rel.as_posix() in files:
            continue
        if path.is_dir():
            if not any(path.iterdir()):
                path.rmdir()
        else:
            path.unlink()
            removed.append(rel.as_posix())
    return sorted(written), sorted(removed)


def _anchored(files: dict[str, str], anchors_path: Path, llm: LLMClient | None, use_batch: bool) -> dict[str, str]:
    """``files`` with the stored English anchor in every section heading; the anchors of new
    headings are asked from the model first and stored (``heading_anchors.json``)."""
    anchors = HeadingAnchors(anchors_path, files)
    written: dict[str, list[str]] = {}
    model = LLM_CONFIG["stages"][ANCHORS_CONFIG["stage"]]["model"]
    if anchors.asks:
        llm = llm or LLMClient.for_stage(ANCHORS_CONFIG["stage"], logger=logger,
                                         max_tokens=ANCHORS_CONFIG["max_output_tokens"])
        batch = use_batch and ANCHORS_CONFIG["batch"] and llm.supports_batch()
        written = AnchorWriter(llm, logger, batch=batch).write(anchors.asks)
        model = llm.model
    records = anchors.records(written)
    if anchors.save(records, model):
        logger.info(f"heading anchors stored in {anchors_path}: {len(anchors.asks)} pages had new headings")
    return {**files, **anchors.files(records)}


def _link_checks(pages: Mapping[str, Mapping[str, Any]], links_path: Path, check: bool, everything: bool,
                 openers: tuple[Opener, BrowserFactory | None] | None) -> LinkChecks:
    """The link check of this build: the stored records for the web addresses of ``pages``;
    with ``check`` those due (all of them with ``everything``) are opened through ``openers``
    (default: a plain request, and the installed browser if there is one) and stored."""
    links = LinkChecks(links_path, {page_id: find_addresses(page["body_md"]) for page_id, page in pages.items()})
    if check:
        if openers is None:
            executable = find_browser()
            openers = (open_plain, functools.partial(Browser, executable) if executable else None)
        links.check(*openers, logger, everything=everything)
        if links.save():
            logger.info(f"link check stored in {links_path}")
    return links


def _link_note(record: Mapping[str, Any]) -> str:
    """What the link check found wrong with a record's address, in a few words."""
    if record["verdict"] in (MOVED, ELSEWHERE):
        return f"leads to {record['final']} ({record['title']})"
    return record["error"] or f"HTTP {record['http']} ({record['title']})"


def latin_first_texts(files: Mapping[str, str], names: Sequence[str]) -> list[str]:
    """Each title, description, heading, list item and sentence start of the pages ``names`` of
    ``files`` that holds Hebrew and opens with a word in Latin letters
    (``step_6_plan.hebrew_first``), named with its file and kind."""
    found = []
    for name in names:
        front_matter, body = parse_page(files[name])
        found += [f"{name}: {key} «{front_matter[key]}»" for key in ("title", "description")
                  if isinstance(front_matter.get(key), str) and fails(front_matter[key])]
        found += [f"{name}: {unit.kind} «{unit.text}»" for unit in latin_first(body)]
    return found


def build_site(
    *,
    plan_path: Path | None,
    pages_path: Path | None,
    sources: ClaimSources,
    threads_path: Path | None,
    decisions_path: Path,
    numbers_files: PipelineFiles | None,
    links: Callable[[Mapping[str, Mapping[str, Any]]], LinkChecks],
    own: OwnSources = OwnSources(),
) -> tuple[Site, dict[str, dict[str, Any]], LinkChecks]:
    """The site of the files given (default: the pipeline's plan, effective pages and
    conversations), in memory, with the written pages and the link check ``links`` makes for
    them. The about page's numbers are counted from ``numbers_files`` (``None``: the page shows
    none, for a build that is not written), whose plan, pages, conversations and claim sources
    are always the ones this build reads. The site's own pages come from the sources ``own``."""
    plan_path, pages_path = plan_path or resolve_plan_path(), pages_path or resolve_wiki_pages_path()
    threads_path = threads_path or resolve_threads_path()
    plan = read_input(plan_path, "step 12", "plan (step 6)")
    pages = read_input(pages_path, "step 12", "written pages (step 8)")["pages"]
    claims = load_claim_records(sources)
    period = messages_period(read_input(threads_path, "step 12", "conversations (step 1)"))
    numbers = None if numbers_files is None else ProcessNumbers(dataclasses.replace(
        numbers_files, plan=plan_path, pages=pages_path, threads=threads_path, sources=sources), strict=True)
    checks = links(pages)
    site = Site(plan, pages, claims, period, withheld_ids(claims, sources), load_entity_names(sources),
                load_decisions(decisions_path), numbers, checks.opens, own)
    return site, pages, checks


def run(
    *,
    plan_path: Path | None = None,
    pages_path: Path | None = None,
    sources: ClaimSources = ClaimSources(),
    threads_path: Path | None = None,
    docs_dir: Path = DOCS_DIR,
    mkdocs_path: Path = MKDOCS_PATH,
    decisions_path: Path = ENTITY_TAG_DECISIONS_PATH,
    numbers_files: PipelineFiles = PipelineFiles(),
    anchors_path: Path = HEADING_ANCHORS_PATH,
    use_batch: bool = True,
    llm: LLMClient | None = None,
    links_path: Path = WEB_LINKS_PATH,
    check_links: bool = True,
    recheck_links: bool = False,
    openers: tuple[Opener, BrowserFactory | None] | None = None,
    own: OwnSources = OwnSources(),
) -> dict[str, Any]:
    """Build the site into ``docs_dir`` + ``mkdocs_path``; nothing is written if an input fails.
    The site's own pages come from the sources ``own`` (default: this repository's).

    The section headings take their anchors from ``anchors_path``; the new ones are asked from
    ``llm`` (default: the client of ``site.heading_links.anchors.stage``, built only when a
    heading is new) in one batch, or with ``use_batch=False`` (``--sync``) one call per page.

    The about page's numbers are counted from ``numbers_files`` (strict: ``MissingNumber`` when
    a file is missing), whose plan, pages, conversations and claim sources are always the ones
    this build reads (``build_site``).

    The web addresses of the pages are opened first (``_link_checks``: ``links_path``,
    ``check_links``, ``recheck_links``, ``openers``), since only an address that opens becomes
    a link.

    Returns ``published`` (page count), ``labels`` (label pages of the plan), ``entity_tags``
    (tag pages), ``entity_tags_waiting`` (entities waiting for the owner's decision),
    ``redirects``, ``written`` / ``removed`` (docs-relative paths; ``mkdocs.yml`` by its file
    name), ``issues``, ``issue_counts``, ``unproofread`` (published pages holding text never
    proofread), ``web_link_problems`` (the link check's records that are not ``ok``, each with
    its ``target``), ``web_links_unchecked`` (targets never opened), ``unlinked_names``
    (``page id: name`` for each dotted name left plain) and ``latin_first``
    (``latin_first_texts`` of the site's own pages: the home, about, terms and accessibility
    pages and the label and tag pages).
    """
    site, pages, links = build_site(
        plan_path=plan_path, pages_path=pages_path, sources=sources, threads_path=threads_path,
        decisions_path=decisions_path, numbers_files=numbers_files,
        links=lambda pages: _link_checks(pages, links_path, check_links, recheck_links, openers), own=own)
    docs = _anchored(site.files, anchors_path, llm, use_batch)
    files = {**docs, **AgentPages(site).files(), **agent_files(site, docs, docs_dir / WIKI_INDEX_FILE)}
    config = build_config(
        site.nav,
        docs_dir=docs_dir,
        mkdocs_path=mkdocs_path,
        accessibility_title=site.own.title(STATEMENT_FILE),
        not_in_nav=[*site.redirect_files, *INFO_FILES, SITE_CONFIG["reader"]["contribute"]["file"]],
    )
    config_text = yaml.safe_dump(config, allow_unicode=True, sort_keys=False)
    written, removed = sync_docs(docs_dir, with_stamp(docs_dir, files))
    if _write_if_changed(mkdocs_path, config_text):
        written.append(mkdocs_path.name)
    written = restamped(docs_dir, written, removed)
    for issue in site.issues:
        level = logging.ERROR if issue["issue"] == WITHHELD_REFERENCE else logging.WARNING
        logger.log(level, f"{issue['issue']}: page {issue['page']!r} target {issue['target']!r}")
    if site.waiting:
        logger.warning(f"{len(site.waiting)} entities named often only partly match a page or label of "
                       "the plan: they get no tag until the owner decides on the Plan page (Entity tags)")
    unproofread = ([pid for pid in site.order if sentence_split(pages[pid])[1]]
                   if PROOFREAD_CONFIG["enabled"] else [])
    if unproofread:
        logger.warning(f"{len(unproofread)} published pages hold text that was never proofread "
                       f"(python -m step_11_proofread.run): {unproofread}")
    latin = latin_first_texts(files, [HOME_FILE, *INFO_FILES, *map(label_file, site.labels)])
    for text in latin:
        logger.warning(f"opens with a word in Latin letters though it holds Hebrew: {text}")
    link_problems, unchecked = links.problems(), links.unchecked()
    for problem in link_problems:
        logger.warning(f"web address {problem['verdict']}: {problem['target']} on {problem['pages']}: "
                       f"{_link_note(problem)}")
    if unchecked:
        logger.warning(f"{len(unchecked)} web addresses were never opened by the link check and stay "
                       f"plain text: {unchecked}")
    unlinked = [f"{page_id}: {name}" for page_id in site.order for name in unlinked_names(pages[page_id]["body_md"])]
    for name in unlinked:
        logger.warning(f"looks like a site's name but ends in no ending of site.web_links.domain_endings, "
                       f"left as plain text: {name}")
    result = {
        "published": len(site.order),
        "labels": len(site.labels) - len(site.entity_tags),
        "entity_tags": len(site.entity_tags),
        "entity_tags_waiting": len(site.waiting),
        "redirects": len(site.redirect_files),
        "written": written,
        "removed": removed,
        "issues": site.issues,
        "issue_counts": dict(Counter(issue["issue"] for issue in site.issues)),
        "unproofread": unproofread,
        "web_link_problems": link_problems,
        "web_links_unchecked": unchecked,
        "unlinked_names": unlinked,
        "latin_first": latin,
        "docs_dir": str(docs_dir),
        "mkdocs_path": str(mkdocs_path),
    }
    logger.info(
        f"{result['published']} pages, {result['labels']} label pages, {result['entity_tags']} "
        f"entity tag pages, {result['redirects']} redirects -> {docs_dir}: {len(written)} files written, {len(removed)} removed; "
        f"issues: {result['issue_counts'] or 'none'}; {len(links.opens)} web addresses are links, "
        f"{len(link_problems)} need a look, {len(unchecked)} were never opened; {len(latin)} texts of the "
        "site's own pages open with a word in Latin letters though they hold Hebrew"
    )
    return result


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Step 12: build docs/ and mkdocs.yml.")
    parser.add_argument("--docs-dir", type=Path, default=DOCS_DIR, help="the folder step 12 owns")
    parser.add_argument("--mkdocs-file", type=Path, default=MKDOCS_PATH, help="mkdocs.yml to write")
    parser.add_argument("--sync", action="store_true",
                        help="ask the anchors of new headings one page at a time instead of through the batch API")
    parser.add_argument("--skip-link-check", action="store_true",
                        help="open no web address: only those a stored record says open become links")
    parser.add_argument("--recheck-links", action="store_true",
                        help="open every web address again, also those opened in the last days")
    args = parser.parse_args(argv)
    setup_step_logging(STEP_12)
    run(docs_dir=args.docs_dir, mkdocs_path=args.mkdocs_file, use_batch=not args.sync,
        check_links=not args.skip_link_check, recheck_links=args.recheck_links)


if __name__ == "__main__":
    main()
