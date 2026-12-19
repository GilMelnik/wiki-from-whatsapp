"""Take in the edits the owner made to the wiki pages' docs files in the git repository:
``python -m step_12_site.repo_edits [--base REF] [--theirs REF] [--apply]`` (not run by step 12
by itself).

The owner may edit a page on GitHub, also from a phone and with the pipeline's computer off:
the commit on the published branch is built and deployed as it is (the mkdocs hook makes the
agents' copies from the edited docs file, ``step_12_site.agent_hook``). The next step 12 would
write the page over again from the store; this command takes the edits into the store first,
so they stay.

What it reads, from this repository's git, read only (no checkout, no fetch, no ref changed):
BASE, the commit the pipeline last published (default: the merge base of ``HEAD`` and THEIRS),
and THEIRS, the published branch as edited (default ``site.repo_edits.published_ref``,
``origin/main``: fetch it first). Every wiki page published at BASE (BASE's
``wiki_index.json``) whose docs file differs between them is compared, as its text
(``agent_hook.read_docs_page``: front matter, anchors and references off, links back to wiki
links, marks kept); any other changed file under ``docs/`` is named and not taken in (step 12
writes it). For each page:

- the differences of the two texts, the fewest replacements (``page_engine.model.body_diff``),
  are made on the page's stored body as it is NOW, each ``old`` found there exactly once; a
  page where one is not (the store moved on, or the text around a link is stored in another
  form) is reported with its differences and nothing of it is stored;
- the new body is the owner's edit, checked and saved by the Editor's engine
  (``page_engine.runs.editor_store``, its locks and backups, undoable like a save in the
  Editor): what it refuses is reported and not stored; what it warns about is stored and the
  warning reported (the owner's rule: "warn"); a claim whose last mark is deleted is left out
  as the Editor leaves it out. The save's note names the commit (``site.repo_edits.note``) and
  its record holds ``repository: {base, commit}``;
- a change of the front matter (title, description...) is reported and not taken in;
- a heading the owner wrote with an anchor of their own (``## כותרת {#my-anchor}``) keeps it:
  the anchor is stored in ``heading_anchors.json`` (``heading_anchors.with_owner_anchors``), so
  the link they published keeps working and no model is asked; a new heading without an anchor
  is reported (the next step 12 asks the model for one).

Without ``--apply`` nothing is written: it logs what it would take in, page by page. With it,
it saves, and then checks that a step 12 build on the same data writes, for every page taken
in, a docs file whose text equals THEIRS' text and whose headings carry THEIRS' anchors; a page
where that does not hold is named with the differences.
"""

from __future__ import annotations

import argparse
import json
import logging
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from page_engine.model.body_diff import applied, replacements
from page_engine.model.edits import find_once
from page_engine.runs.editor_store import EditorStore, edit_check
from page_engine.runs.fix_store import page_digest
from page_engine.runs.page_files import PageFiles, Refused
from step_12_site.agent_hook import DocsPage, read_docs_page
from step_12_site.agent_pages import TWINS
from step_12_site.content import page_file
from step_12_site.heading_anchors import (
    HEADING_ANCHORS_PATH,
    HeadingAnchors,
    PageAnchors,
    StoredHeading,
    load_records,
    read_page,
    store_records,
    with_owner_anchors,
)
from step_12_site.link_check import WEB_LINKS_PATH, LinkChecks
from step_12_site.run import build_site
from step_12_site.web_links import find_addresses
from utils.config import PROJECT_ROOT, section
from utils.logging_setup import setup_step_logging
from utils.paths import DOCS_DIR, ENTITY_TAG_DECISIONS_PATH, STEP_12, resolve

logger = logging.getLogger(__name__)
REPO_CONFIG = section("site")["repo_edits"]


class RepoError(RuntimeError):
    """A git command failed; ``args[0]`` names it with git's own words."""


class Git:
    """Read-only questions to the git repository at ``root``."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def _run(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        done = subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, check=False)
        if check and done.returncode:
            raise RepoError(f"git {' '.join(args)} failed in {self.root}: {done.stderr.strip()}")
        return done

    def commit(self, ref: str) -> str:
        return self._run("rev-parse", "--verify", f"{ref}^{{commit}}").stdout.strip()

    def merge_base(self, one: str, two: str) -> str:
        return self._run("merge-base", one, two).stdout.strip()

    def changed(self, base: str, theirs: str, folder: str) -> list[str]:
        """The files under ``folder`` that differ between the two commits."""
        return self._run("diff", "--name-only", base, theirs, "--", folder).stdout.splitlines()

    def show(self, commit: str, path: str) -> str | None:
        """The file ``path`` at ``commit`` (``None``: it has none)."""
        if self._run("cat-file", "-e", f"{commit}:{path}", check=False).returncode:
            return None
        return self._run("show", f"{commit}:{path}").stdout


def _headings(text: str) -> list[tuple[StoredHeading, bool]]:
    """The headings of a wiki page's docs file (``heading_anchors``' levels), in page order,
    each with its text and the anchor it carries (``""``: none), and whether it carries one."""
    found = []
    for heading in read_page(page_file("page"), text).headings:
        words, mark, anchor = heading.text.rpartition(" {#")
        given = bool(mark) and anchor.endswith("}")
        found.append((StoredHeading(heading.level, words.rstrip() if given else heading.text,
                                    anchor[:-1] if given else ""), given))
    return found


def _anchored(text: str) -> list[StoredHeading]:
    """The headings of a docs file that carry an anchor, as stored headings."""
    return [heading for heading, given in _headings(text) if given]


@dataclass(frozen=True)
class PageEdit:
    """One page's docs file at BASE and at THEIRS: ``front_matter``, the keys that differ;
    ``anchors``, THEIRS' headings with an anchor BASE did not give them; ``unanchored``, THEIRS'
    headings without one; ``edits``, the replacements from BASE's text to THEIRS'."""

    page_id: str
    base: str
    theirs: str
    front_matter: list[str]
    anchors: list[StoredHeading]
    unanchored: list[str]
    edits: list[dict[str, str]]

    @staticmethod
    def of(page_id: str, base: str, theirs: str) -> PageEdit:
        name = page_file(page_id)
        before, after = (read_docs_page(base, TWINS.labels_dir, f"{name} at BASE"),
                         read_docs_page(theirs, TWINS.labels_dir, f"{name} at THEIRS"))
        keys = sorted({*before.front_matter, *after.front_matter})
        old = set(_anchored(base))
        return PageEdit(page_id, base, theirs,
                        [key for key in keys if before.front_matter.get(key) != after.front_matter.get(key)],
                        [heading for heading in _anchored(theirs) if heading not in old],
                        [heading.text for heading, given in _headings(theirs) if not given],
                        replacements(before.text, after.text) if before.text != after.text else [])

    @property
    def theirs_page(self) -> DocsPage:
        return read_docs_page(self.theirs, TWINS.labels_dir, f"{page_file(self.page_id)} at THEIRS")


@dataclass
class Outcome:
    """What became of one page (see ``RepoEdits.take``)."""

    page_id: str
    status: str
    edits: list[dict[str, str]]
    front_matter: list[str]
    anchors: list[str]
    unanchored: list[str]
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    leaving: list[str] = field(default_factory=list)
    save: str | None = None

    def as_json(self) -> dict[str, Any]:
        return dict(self.__dict__)


# What became of a page: its text taken in (or that would be, without --apply), nothing to take
# in (only its front matter or nothing changed), refused by the engine, not placed on the stored
# body, or its anchors refused.
TAKEN, WOULD_TAKE, NOTHING, REFUSED, NOT_PLACED = "taken", "would take", "nothing", "refused", "not placed"


def _misfit(body: str, edits: Sequence[Mapping[str, str]]) -> str:
    """Why ``edits`` cannot be made on the stored ``body``."""
    missing = [f"«{edit['old']}»" for edit in edits if find_once(body, edit["old"]) is None]
    if missing:
        return "These are not found exactly once in the page's text as it is stored now: " + ", ".join(missing)
    return "Two of its replacements touch the same text in the page as it is stored now."


@dataclass(frozen=True)
class BuildFiles:
    """The other files a step 12 build reads (defaults: the pipeline's), for the check after
    ``--apply`` and the anchors."""

    threads_path: Path | None = None
    decisions_path: Path = ENTITY_TAG_DECISIONS_PATH
    links_path: Path = WEB_LINKS_PATH
    anchors_path: Path = HEADING_ANCHORS_PATH


class RepoEdits:
    """Takes the repository's edits into the store of ``files`` (see the module docstring)."""

    def __init__(self, files: PageFiles, build: BuildFiles = BuildFiles(), git: Git = Git(PROJECT_ROOT),
                 docs_folder: str = DOCS_DIR.relative_to(PROJECT_ROOT).as_posix()) -> None:
        self.files = files
        self.build = build
        self.git = git
        self.docs = docs_folder

    def page_edits(self, base: str, theirs: str) -> tuple[list[PageEdit], list[str]]:
        """The wiki pages published at ``base`` whose docs file differs at ``theirs``, and the
        other changed files under the docs folder (a page whose file ``theirs`` lacks among
        them)."""
        index = self.git.show(base, f"{self.docs}/{TWINS.index_file}")
        published = set() if index is None else {entry["id"] for entry in json.loads(index)["pages"]}
        edits, others = [], []
        for path in self.git.changed(base, theirs, self.docs):
            page_id = path.removeprefix(f"{self.docs}/").removesuffix(".md")
            before, after = self.git.show(base, path), self.git.show(theirs, path)
            if page_id in published and before is not None and after is not None:
                edits.append(PageEdit.of(page_id, before, after))
            else:
                others.append(path)
        return edits, others

    def _outcome(self, edit: PageEdit, status: str, **found: Any) -> Outcome:
        return Outcome(edit.page_id, status, edit.edits, edit.front_matter,
                       [f"{heading.text} {{#{heading.anchor}}}" for heading in edit.anchors], edit.unanchored, **found)

    def _anchors(self, edit: PageEdit, stored: Mapping[str, PageAnchors]) -> tuple[PageAnchors | None, str]:
        """The page's anchors record with the owner's anchors, or why they cannot be stored."""
        if not edit.anchors:
            return None, ""
        key = edit.page_id
        try:
            return with_owner_anchors(self.build.anchors_path, key, stored.get(key, PageAnchors()), edit.anchors,
                                      _anchored(edit.theirs), [heading.text for heading, _ in _headings(edit.theirs)]), ""
        except ValueError as exc:
            return None, f"Its anchors cannot be stored: {exc}"

    def take(self, edit: PageEdit, apply: bool, repository: Mapping[str, str],
             anchors: dict[str, PageAnchors]) -> Outcome:
        """Take one page's edit in (with ``apply``: save it, and put its anchors record in
        ``anchors``); its ``Outcome``."""
        stored = load_records(self.build.anchors_path)
        record, problem = self._anchors(edit, stored)
        if problem:
            return self._outcome(edit, REFUSED, reasons=[problem])
        done = TAKEN if apply else WOULD_TAKE
        if not edit.edits:
            if record is not None and apply:
                anchors[edit.page_id] = record
            return self._outcome(edit, done if record is not None else NOTHING)
        try:
            wiki = self.files.load()
            page = wiki.page(edit.page_id)
            if page is None:
                return self._outcome(edit, NOT_PLACED, reasons=["The page has no text in the store."])
            body = applied(page["body_md"], edit.edits)
            if body is None:
                return self._outcome(edit, NOT_PLACED, reasons=[_misfit(page["body_md"], edit.edits)])
            check = edit_check(wiki, self.files.runner(wiki, wiki.corpus)[1].get(edit.page_id), edit.page_id)
            found = check.edited(body)
            if found.refused:
                return self._outcome(edit, REFUSED, reasons=found.refused)
            seen = {"warnings": [warning["text"] for warning in found.warnings],
                    "leaving": [move["claim"] for move in found.leaving]}
            if not apply:
                return self._outcome(edit, done, **seen)
            answer = EditorStore(self.files).save(
                edit.page_id, page_digest(page, check.saves), body=body,
                note=REPO_CONFIG["note"].format(**repository), warnings_digest=found.warnings_digest,
                repository=repository)
        except Refused as exc:
            return self._outcome(edit, REFUSED, reasons=[exc.args[0]])
        if record is not None:
            anchors[edit.page_id] = record
        return self._outcome(edit, done, save=answer["save"], **seen)

    def checked(self, edits: Sequence[PageEdit]) -> dict[str, list[str]]:
        """``{page id: what differs}`` for each of ``edits`` whose docs file a step 12 build on
        the data as it is now would not write with THEIRS' text and THEIRS' anchors."""
        files, build = self.files, self.build
        site, _, _ = build_site(
            plan_path=files.plan_path, pages_path=resolve(files.pages), sources=files.sources,
            threads_path=build.threads_path, decisions_path=build.decisions_path, numbers_files=None,
            links=lambda pages: LinkChecks(build.links_path, {
                page_id: find_addresses(page["body_md"]) for page_id, page in pages.items()}))
        found = {}
        for edit in edits:
            docs_file = page_file(edit.page_id)
            if docs_file not in site.files:
                found[edit.page_id] = ["A build would not publish the page."]
                continue
            built, theirs = read_docs_page(site.files[docs_file], TWINS.labels_dir, docs_file).text, edit.theirs_page.text
            differs = [f"the build has «{one['old']}» where THEIRS has «{one['new']}»"
                       for one in replacements(built, theirs)] if built != theirs else []
            anchors = HeadingAnchors(build.anchors_path, {docs_file: site.files[docs_file]})
            given = {heading.text: heading.anchor for heading in _anchored(edit.theirs)}
            if edit.page_id in anchors.pages:
                differs += [f"the heading «{heading.text}» takes the anchor {anchor}, THEIRS gives "
                            f"{given[heading.text]}"
                            for heading, anchor in zip(anchors.pages[edit.page_id].headings,
                                                       anchors.placed[edit.page_id][0])
                            if heading.text in given and anchor != given[heading.text]]
            if differs:
                found[edit.page_id] = differs
        return found


def _log(outcome: Outcome) -> None:
    """What became of one page, line by line."""
    logger.info(f"{outcome.page_id}: {outcome.status}" + (f" (save {outcome.save})" if outcome.save else ""))
    lines = [f"  replace «{edit['old']}» with «{edit['new']}»" for edit in outcome.edits]
    lines += [f"  {why}" for why in outcome.reasons]
    lines += [f"  warning: {warning}" for warning in outcome.warnings]
    lines += [f"  the claim {claim} leaves the page (its last mark is deleted)" for claim in outcome.leaving]
    if outcome.front_matter:
        lines.append(f"  front matter changed, not taken in: {', '.join(outcome.front_matter)}")
    lines += [f"  the owner's anchor is kept: {anchor}" for anchor in outcome.anchors]
    lines += [f"  a heading without an anchor (the next step 12 asks the model for one): «{heading}»"
              for heading in outcome.unanchored]
    for line in lines:
        logger.info(line)


def run(*, base: str | None = None, theirs: str | None = None, apply: bool = False,
        edits: RepoEdits | None = None) -> dict[str, Any]:
    """Take in the edits between ``base`` and ``theirs`` (see the module docstring); with
    ``apply`` they are saved and checked. Returns ``base`` and ``commit`` (the two commits),
    ``applied``, ``pages`` (each page's ``Outcome``), ``other_files`` (the other changed files
    under the docs folder, not taken in) and ``check`` (``{page id: what differs}`` after
    ``apply``)."""
    edits = edits or RepoEdits(PageFiles())
    commit = edits.git.commit(theirs or REPO_CONFIG["published_ref"])
    since = edits.git.commit(base) if base else edits.git.merge_base("HEAD", commit)
    repository = {"base": since, "commit": commit}
    page_edits, others = edits.page_edits(since, commit)
    logger.info(f"edits in the repository between {since[:12]} and {commit[:12]}: {len(page_edits)} pages changed"
                + ("" if apply else " (nothing is written: --apply takes them in)"))
    anchors: dict[str, PageAnchors] = {}
    outcomes = []
    for edit in page_edits:
        outcomes.append(edits.take(edit, apply, repository, anchors))
        _log(outcomes[-1])
    for path in others:
        logger.warning(f"{path} changed and is not a wiki page's docs file: not taken in (step 12 writes it)")
    if anchors and store_records(edits.build.anchors_path, anchors):
        logger.info(f"the owner's anchors of {sorted(anchors)} stored in {edits.build.anchors_path}")
    taken = [edit for edit, outcome in zip(page_edits, outcomes) if outcome.status == TAKEN]
    check = edits.checked(taken) if taken else {}
    for page_id, differs in check.items():
        logger.warning(f"{page_id}: a step 12 build would not write THEIRS' text: {'; '.join(differs)}")
    return {"base": since, "commit": commit, "applied": apply, "pages": [outcome.as_json() for outcome in outcomes],
            "other_files": others, "check": check}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Take in the edits of the wiki pages made in the git repository.")
    parser.add_argument("--base", help="the commit the pipeline last published (default: the merge base of HEAD "
                                       "and --theirs)")
    parser.add_argument("--theirs", help=f"the published branch as edited (default {REPO_CONFIG['published_ref']}; "
                                         "fetch it first)")
    parser.add_argument("--apply", action="store_true", help="save the edits (without it nothing is written)")
    args = parser.parse_args(argv)
    setup_step_logging(STEP_12)
    run(base=args.base, theirs=args.theirs, apply=args.apply)


if __name__ == "__main__":
    main()
