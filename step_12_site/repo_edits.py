"""Take in the edits the owner made to the wiki pages' docs files in the git repository:
``python -m step_12_site.repo_edits [--base REF] [--theirs REF] [--apply]`` (not run by step 12
by itself).

The owner may edit a page on GitHub, also from a phone and with the pipeline's computer off:
the commit on the published branch is built and deployed as it is (the mkdocs hook makes the
agents' copies from the edited docs file, ``step_12_site.agent_hook``). The next step 12 would
write the page over again from the store; this command takes the edits into the store first,
so they stay.

What it reads, from this repository's git, read only (``step_12_site.repo_git``): BASE, the
commit the pipeline last published (default: the merge base of ``HEAD`` and THEIRS; after a
squash or cherry-pick release give the published branch's commit that holds the release), and
THEIRS, the published branch as edited (default ``site.repo_edits.published_ref``,
``origin/main``: fetch it first). The log opens with both (short hash, date, subject). When
they are the same commit there is nothing to compare: it says so, and why that may be wrong,
and the run fails (``stopped``) when ``docs/`` at ``HEAD`` differs from THEIRS' ``docs/``.

Each wiki page published at BASE (BASE's ``wiki_index.json``) is compared from its START to
THEIRS: START is BASE, or the commit of the page's latest save made by this command
(``repository.commit``) when that commit is newer than BASE and THEIRS holds it, so an edit is
never taken in twice (a save undone or restored since in the Editor still counts as taken in:
the owner's later decision stands). A page's docs file is compared as its text
(``agent_hook.read_docs_page``: front matter, anchors and references off, links back to wiki
links, marks kept); a page whose file THEIRS no longer has (deleted or renamed) is named as
such; any other changed file under ``docs/`` is named and not taken in (step 12 writes it).
For each page:

- ``already taken in``: nothing changed since its START; ``already in the store``: the text a
  build of the stored body writes (``content.Site.docs_body``) reads as THEIRS' text already;
  nothing is written for either;
- else the differences of the two texts, the fewest replacements (``page_engine.model.
  body_diff``), are made on the page's stored body as it is NOW, each ``old`` found there
  exactly once, and the new body must read, built, as the stored page's text with the same
  replacements made (so as THEIRS' text wherever the store did not move on since START); a
  page where either fails is ``not placed``, reported with its differences, and nothing of it
  is stored;
- the new body is the owner's edit, checked and saved by the Editor's engine
  (``page_engine.runs.editor_store``, its locks and backups, undoable like a save in the
  Editor): what it refuses is reported and not stored; what it warns about is stored and the
  warning reported (the owner's rule: "warn"); a claim whose last mark is deleted is left out
  as the Editor leaves it out. The save's note names the commit (``site.repo_edits.note``) and
  its record holds ``repository: {base: START, commit: THEIRS}``;
- a heading the owner wrote with an anchor of their own (``## כותרת {#my-anchor}``) keeps it:
  the anchor is stored in ``heading_anchors.json`` with the save
  (``heading_anchors.with_owner_anchors``; when it cannot be stored the save is undone), so
  the link they published keeps working and no model is asked; an anchor the page holds twice,
  another heading's or a retired one refuses the page; a new heading without an anchor is
  reported (the next step 12 asks the model for one);
- a change of the front matter (title, description...) is reported and not taken in: the
  published branch keeps the owner's line until it is put back there or the change is made
  in the plan.

What one page raises is reported under it (``failed``) and the others go on. Without
``--apply`` nothing is written: it logs what it would take in, page by page, as an apply would.
With it, it saves, and then checks that a step 12 build on the same data writes, for every page
taken in, a docs file whose text equals THEIRS' text and whose headings carry THEIRS' anchors;
a page where that does not hold is named with the differences.
"""

from __future__ import annotations

import argparse
import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from page_engine.fixes.fixes_file import EDITOR, UNDONE, page_proposals
from page_engine.fixes.owner_edit import normalized
from page_engine.model.body_diff import applied, replacements
from page_engine.model.edits import find_once
from page_engine.runs.editor_store import EditorStore, edit_check
from page_engine.runs.fix_store import page_digest
from page_engine.runs.page_files import PageFiles, Refused
from step_12_site.agent_hook import body_text, read_docs_page
from step_12_site.agent_pages import TWINS
from step_12_site.content import Site, page_file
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
from step_12_site.repo_git import Change, Git, RepoError
from step_12_site.run import build_site
from step_12_site.web_links import find_addresses
from utils.config import PROJECT_ROOT, section
from utils.logging_setup import setup_step_logging
from utils.paths import DOCS_DIR, ENTITY_TAG_DECISIONS_PATH, STEP_12, resolve

logger = logging.getLogger(__name__)
REPO_CONFIG = section("site")["repo_edits"]
# What became of a page (see the module docstring).
TAKEN, WOULD_TAKE, NOTHING, REFUSED, NOT_PLACED = "taken", "would take", "nothing", "refused", "not placed"
ALREADY_TAKEN, IN_STORE, GONE, FAILED = "already taken in", "already in the store", "gone", "failed"
# What one page may raise; it is reported under the page and the others go on.
PAGE_ERRORS = (Refused, RepoError, ValueError, KeyError, OSError)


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
    """One page's docs file at its START and at THEIRS: ``front_matter``, the keys that differ;
    ``anchors``, THEIRS' headings with an anchor START did not give them; ``unanchored``,
    THEIRS' headings without one; ``edits``, the replacements from START's text to THEIRS'."""

    page_id: str
    start: str
    commit: str
    theirs: str
    text: str
    front_matter: list[str]
    anchors: list[StoredHeading]
    unanchored: list[str]
    edits: list[dict[str, str]]

    @staticmethod
    def of(page_id: str, start: str, commit: str, before: str, theirs: str) -> PageEdit:
        name = page_file(page_id)
        old = read_docs_page(before, TWINS.labels_dir, f"{name} at {start[:12]}")
        new = read_docs_page(theirs, TWINS.labels_dir, f"{name} at THEIRS")
        keys = sorted({*old.front_matter, *new.front_matter})
        given = set(_anchored(before))
        return PageEdit(page_id, start, commit, theirs, new.text,
                        [key for key in keys if old.front_matter.get(key) != new.front_matter.get(key)],
                        [heading for heading in _anchored(theirs) if heading not in given],
                        [heading.text for heading, carries in _headings(theirs) if not carries],
                        replacements(old.text, new.text) if old.text != new.text else [])


@dataclass
class Outcome:
    """What became of one page (see ``RepoEdits.take``)."""

    page_id: str
    status: str
    start: str = ""
    edits: list[dict[str, str]] = field(default_factory=list)
    front_matter: list[str] = field(default_factory=list)
    anchors: list[str] = field(default_factory=list)
    unanchored: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    leaving: list[str] = field(default_factory=list)
    save: str | None = None

    def as_json(self) -> dict[str, Any]:
        return dict(self.__dict__)


def _misfit(body: str, edits: Sequence[Mapping[str, str]]) -> str:
    """Why ``edits`` cannot be made on the stored ``body``."""
    missing = [f"«{edit['old']}»" for edit in edits if find_once(body, edit["old"]) is None]
    if missing:
        return "These are not found exactly once in the page's text as it is stored now: " + ", ".join(missing)
    return "Two of its replacements touch the same text in the page as it is stored now."


def _differences(built: str, wanted: str, what: str) -> list[str]:
    return [f"the build has «{one['old']}» where {what} has «{one['new']}»" for one in replacements(built, wanted)]


@dataclass(frozen=True)
class BuildFiles:
    """The other files a step 12 build reads (defaults: the pipeline's), for the texts as a
    build writes them and the anchors."""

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

    def site(self) -> Site:
        """A step 12 build of the data as it is now, in memory (no model, no link check)."""
        files, build = self.files, self.build
        return build_site(
            plan_path=files.plan_path, pages_path=resolve(files.pages), sources=files.sources,
            threads_path=build.threads_path, decisions_path=build.decisions_path, numbers_files=None,
            links=lambda pages: LinkChecks(build.links_path, {
                page_id: find_addresses(page["body_md"]) for page_id, page in pages.items()}))[0]

    def _path(self, page_id: str) -> str:
        return f"{self.docs}/{page_file(page_id)}"

    def _start(self, saves: Sequence[Mapping[str, Any]], base: str, theirs: str) -> tuple[str, str]:
        """The page's START (see the module docstring) and, when a save of this command set
        it, what the owner did with that save since in the Editor."""
        for save in reversed(saves):
            commit = (save.get("repository") or {}).get("commit")
            if commit and commit != base and self.git.is_ancestor(commit, theirs) \
                    and not self.git.is_ancestor(commit, base):
                later = next((other["id"] for other in saves if other.get("restores") == save["id"]), None)
                since = (f"its save {save['id']} was undone since in the Editor" if save["status"] == UNDONE
                         else f"its save {save['id']} was restored since by {later}" if later else "")
                return commit, (f"{since}: the owner's decision stands, it is not taken in again" if since else "")
        return base, ""

    def outcomes(self, base: str, theirs: str, apply: bool) -> tuple[list[Outcome], list[str]]:
        """Each page's outcome (taken in with ``apply``), and the other changed files."""
        index = self.git.show(base, f"{self.docs}/{TWINS.index_file}")
        published = [] if index is None else [entry["id"] for entry in json.loads(index)["pages"]]
        changes = {change.path: change for change in self.git.changes(base, theirs, self.docs)}
        payload = self.files.load().fixes
        starts = {page_id: self._start(page_proposals(payload, page_id, EDITOR), base, theirs)
                  for page_id in published}
        considered = [page_id for page_id in published if self._path(page_id) in changes or starts[page_id][0] != base]
        named = {self._path(page_id) for page_id in published}
        others = [path for path in changes if path not in named]
        if not considered:
            return [], others
        site = self.site()
        outcomes = []
        for page_id in considered:
            try:
                outcome = self._page(page_id, starts[page_id], changes.get(self._path(page_id)), (base, theirs),
                                     site, apply)
            except PAGE_ERRORS as exc:
                outcome = Outcome(page_id, FAILED, reasons=[f"{type(exc).__name__}: {exc}"])
            outcomes.append(outcome)
            _log(outcome)
        return outcomes, others

    def _page(self, page_id: str, start: tuple[str, str], change: Change | None, commits: tuple[str, str],
              site: Site, apply: bool) -> Outcome:
        """One page's outcome (see ``outcomes``); ``commits``: BASE and THEIRS."""
        (commit, since), (base, theirs) = start, commits
        path = self._path(page_id)
        after = self.git.show(theirs, path)
        if after is None:
            gone = f"renamed to {change.to}" if change and change.to else "deleted"
            return Outcome(page_id, GONE, commit, reasons=[
                f"THEIRS has no {path} ({gone}): not taken in; the next step 12 writes the page again"])
        before = self.git.show(commit, path)
        if before is None:
            raise RepoError(f"{path} is not in the commit {commit[:12]}")
        edit = PageEdit.of(page_id, commit, theirs, before, after)
        reasons = [since] if since else []
        if not edit.edits and not edit.anchors:
            return self._outcome(edit, ALREADY_TAKEN if commit != base else NOTHING, reasons)
        return self.take(edit, site, apply, reasons)

    def _outcome(self, edit: PageEdit, status: str, reasons: list[str] | None = None, **found: Any) -> Outcome:
        return Outcome(edit.page_id, status, edit.start, edit.edits, edit.front_matter,
                       [f"{heading.text} {{#{heading.anchor}}}" for heading in edit.anchors], edit.unanchored,
                       reasons or [], **found)

    def _anchors(self, edit: PageEdit) -> PageAnchors | None:
        """The page's anchors record with the owner's anchors (``None``: nothing to store);
        ``ValueError`` when they cannot be stored."""
        if not edit.anchors:
            return None
        stored = load_records(self.build.anchors_path).get(edit.page_id, PageAnchors())
        record = with_owner_anchors(self.build.anchors_path, edit.page_id, stored, edit.anchors,
                                    _anchored(edit.theirs), [heading.text for heading, _ in _headings(edit.theirs)])
        return None if record == stored else record

    def take(self, edit: PageEdit, site: Site, apply: bool, reasons: list[str]) -> Outcome:
        """Take one page's edit in (see the module docstring); its ``Outcome``."""
        try:
            record = self._anchors(edit)
        except ValueError as exc:
            return self._outcome(edit, REFUSED, [*reasons, f"Its anchors cannot be stored: {exc}"])
        done = TAKEN if apply else WOULD_TAKE
        docs_file = page_file(edit.page_id)
        stored_text = body_text(site.docs_body(edit.page_id), TWINS.labels_dir) if docs_file in site.files else None
        if not edit.edits or stored_text == edit.text:
            if record is None:
                return self._outcome(edit, IN_STORE if edit.edits else ALREADY_TAKEN, reasons)
            if apply:
                store_records(self.build.anchors_path, {edit.page_id: record})
            return self._outcome(edit, done, reasons)
        wiki = self.files.load()
        page = wiki.page(edit.page_id)
        if page is None or stored_text is None:
            return self._outcome(edit, NOT_PLACED, [*reasons, "The page has no text in the store, or a build "
                                                               "would not publish it."])
        body = applied(page["body_md"], edit.edits)
        if body is None:
            return self._outcome(edit, NOT_PLACED, [*reasons, _misfit(page["body_md"], edit.edits)])
        wanted = applied(stored_text, edit.edits)
        built = body_text(site.docs_body(edit.page_id, normalized(body)), TWINS.labels_dir)
        if wanted is None or built != wanted:
            differs = _differences(built, wanted, "THEIRS' edits on the stored text") if wanted else []
            return self._outcome(edit, NOT_PLACED, [*reasons, "The body it would store does not read as THEIRS' "
                                                               "text where the store did not move on: "
                                                               + ("; ".join(differs) or "its edits do not fit "
                                                                  "the stored page's text")])
        try:
            check = edit_check(wiki, self.files.runner(wiki, wiki.corpus)[1].get(edit.page_id), edit.page_id)
            found = check.edited(body)
            if found.refused:
                return self._outcome(edit, REFUSED, [*reasons, *found.refused])
            seen = {"warnings": [warning["text"] for warning in found.warnings],
                    "leaving": [move["claim"] for move in found.leaving]}
            if not apply:
                return self._outcome(edit, done, reasons, **seen)
            repository = {"base": edit.start, "commit": edit.commit}
            store = EditorStore(self.files)
            answer = store.save(edit.page_id, page_digest(page, check.saves), body=body,
                                note=REPO_CONFIG["note"].format(**repository),
                                warnings_digest=found.warnings_digest, repository=repository)
        except Refused as exc:
            return self._outcome(edit, REFUSED, [*reasons, exc.args[0]])
        if record is not None:
            try:
                store_records(self.build.anchors_path, {edit.page_id: record})
            except (OSError, ValueError) as exc:
                store.undo(answer["accept"])
                return self._outcome(edit, FAILED, [*reasons, f"Its anchors could not be stored ({exc}): its "
                                                               f"save {answer['save']} is undone."], **seen)
        return self._outcome(edit, done, reasons, save=answer["save"], **seen)

    def checked(self, outcomes: Sequence[Outcome], theirs: str) -> dict[str, list[str]]:
        """``{page id: what differs}`` for each page taken in whose docs file a step 12 build on
        the data as it is now would not write with THEIRS' text and THEIRS' anchors."""
        site = self.site()
        found = {}
        for outcome in outcomes:
            docs_file = page_file(outcome.page_id)
            if docs_file not in site.files:
                found[outcome.page_id] = ["A build would not publish the page."]
                continue
            text = self.git.show(theirs, self._path(outcome.page_id)) or ""
            built = read_docs_page(site.files[docs_file], TWINS.labels_dir, docs_file).text
            wanted = read_docs_page(text, TWINS.labels_dir, f"{docs_file} at THEIRS").text
            differs = _differences(built, wanted, "THEIRS") if built != wanted else []
            anchors = HeadingAnchors(self.build.anchors_path, {docs_file: site.files[docs_file]})
            given = {heading.text: heading.anchor for heading in _anchored(text)}
            if outcome.page_id in anchors.pages:
                differs += [f"the heading «{heading.text}» takes the anchor {anchor}, THEIRS gives "
                            f"{given[heading.text]}"
                            for heading, anchor in zip(anchors.pages[outcome.page_id].headings,
                                                       anchors.placed[outcome.page_id][0])
                            if heading.text in given and anchor != given[heading.text]]
            if differs:
                found[outcome.page_id] = differs
        return found


def _log(outcome: Outcome) -> None:
    """What became of one page, line by line."""
    since = f" since {outcome.start[:12]}" if outcome.start else ""
    logger.info(f"{outcome.page_id}: {outcome.status}{since}" + (f" (save {outcome.save})" if outcome.save else ""))
    lines = [f"  replace «{edit['old']}» with «{edit['new']}»" for edit in outcome.edits]
    lines += [f"  {why}" for why in outcome.reasons]
    lines += [f"  warning: {warning}" for warning in outcome.warnings]
    lines += [f"  the claim {claim} leaves the page (its last mark is deleted)" for claim in outcome.leaving]
    if outcome.front_matter:
        lines.append(f"  the front matter changed ({', '.join(outcome.front_matter)}) and is not taken in: the "
                     "published branch keeps the owner's line for good, so make the change in the plan (the Plan "
                     "tool) or put the line back on the published branch")
    lines += [f"  the owner's anchor is kept: {anchor}" for anchor in outcome.anchors]
    lines += [f"  a heading without an anchor (the next step 12 asks the model for one): «{heading}»"
              for heading in outcome.unanchored]
    for line in lines:
        logger.info(line)


def _same(edits: RepoEdits, commit: str) -> bool:
    """Say that BASE and THEIRS are the same commit and why that may be wrong; whether the run
    must stop (``docs/`` at ``HEAD`` differs from THEIRS')."""
    logger.warning("BASE and THEIRS are the same commit: there is nothing to compare. That is wrong when this "
                   "branch already holds THEIRS (the published branch merged into it, or checked out): the merge "
                   "base is then THEIRS itself and the owner's edits are not seen. Give --base, the commit step 12 "
                   "last published.")
    if edits.git.differ("HEAD", commit, edits.docs):
        logger.error(f"{edits.docs}/ at HEAD differs from THEIRS' {edits.docs}/: the next step 12 may write over "
                     "the owner's edits. Stopped: give --base.")
        return True
    return False


def run(*, base: str | None = None, theirs: str | None = None, apply: bool = False,
        edits: RepoEdits | None = None) -> dict[str, Any]:
    """Take in the edits between ``base`` and ``theirs`` (see the module docstring); with
    ``apply`` they are saved and checked. Returns ``base`` and ``commit`` (the two commits),
    ``applied``, ``stopped`` (BASE is THEIRS and ``docs/`` at ``HEAD`` differs from THEIRS'),
    ``pages`` (each page's ``Outcome``), ``other_files`` (the other changed files under the docs
    folder, not taken in) and ``check`` (``{page id: what differs}`` after ``apply``)."""
    edits = edits or RepoEdits(PageFiles())
    commit = edits.git.commit(theirs or REPO_CONFIG["published_ref"])
    since = edits.git.commit(base) if base else edits.git.merge_base("HEAD", commit)
    logger.info(f"BASE:   {edits.git.describe(since)}" + ("" if base else " (the merge base of HEAD and THEIRS)"))
    logger.info(f"THEIRS: {edits.git.describe(commit)}"
                + ("" if apply else " (nothing is written: --apply takes the edits in)"))
    result: dict[str, Any] = {"base": since, "commit": commit, "applied": apply, "stopped": False, "pages": [],
                              "other_files": [], "check": {}}
    if since == commit:
        return {**result, "stopped": _same(edits, commit)}
    outcomes, others = edits.outcomes(since, commit, apply)
    for path in others:
        logger.warning(f"{path} changed and is not a wiki page's docs file: not taken in (step 12 writes it)")
    taken = [outcome for outcome in outcomes if outcome.status == TAKEN]
    check = edits.checked(taken, commit) if taken else {}
    for page_id, differs in check.items():
        logger.warning(f"{page_id}: a step 12 build would not write THEIRS' text: {'; '.join(differs)}")
    return {**result, "pages": [outcome.as_json() for outcome in outcomes], "other_files": others, "check": check}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Take in the edits of the wiki pages made in the git repository.")
    parser.add_argument("--base", help="the commit the pipeline last published (default: the merge base of HEAD "
                                       "and --theirs; after a squash or cherry-pick release, the published "
                                       "branch's commit that holds the release)")
    parser.add_argument("--theirs", help=f"the published branch as edited (default {REPO_CONFIG['published_ref']}; "
                                         "fetch it first)")
    parser.add_argument("--apply", action="store_true", help="save the edits (without it nothing is written)")
    args = parser.parse_args(argv)
    setup_step_logging(STEP_12)
    if run(base=args.base, theirs=args.theirs, apply=args.apply)["stopped"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
