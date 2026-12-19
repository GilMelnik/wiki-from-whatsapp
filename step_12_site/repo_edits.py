"""Take in the edits the owner made to the docs files of the wiki pages and of the site's own
pages (about, terms, accessibility, the home page's opening) in the git repository:
``python -m step_12_site.repo_edits [--base REF] [--theirs REF] [--apply | --check-publish [--accepted CODE]]``
(not run by step 12 by itself).

The owner may edit a page on GitHub, also from a phone and with the pipeline's computer off:
the commit on the published branch is built and deployed as it is (the mkdocs hook makes the
agents' copies from the edited docs file, ``step_12_site.agent_hook``). The next step 12 would
write the page over again from the store, or from the own page's md source; this command takes
the edits into the store, or the source (``step_12_site.repo_own``), first, so they stay.

It reads this repository's git, read only (``step_12_site.repo_git``): THEIRS, the published
branch as edited (default ``site.repo_edits.published_ref``, ``origin/main``: fetch it first),
and BASE, the pipeline's last publish: by default the newest commit in THEIRS' history that
changed the index file (``docs/wiki_index.json``), which only step 12 writes, so that commit is
the last publish whether it came by a merge, a squash or a cherry-pick; ``--base`` overrides it.
A newest index change that kept the index's ``generated_at`` is a hand edit, not a publish: the
command stops and says to give ``--base``. The log opens with BASE and THEIRS (short hash, date,
subject) and how BASE was found. When they are the same commit there is nothing to compare; the
run stops when ``docs/`` at ``HEAD`` differs from THEIRS' ``docs/``.

Each wiki page published at BASE (BASE's ``wiki_index.json``) whose docs file differs between
BASE and THEIRS, or that was taken in since BASE (the owner may have taken the edit back), is
taken in by a three-way merge of its texts (``step_12_site.repo_take``); a
page whose file THEIRS no longer has (deleted or renamed) is named as such. Each own page whose
docs file differs between BASE and THEIRS, or that the last ``--apply`` run's record says was
taken in since BASE, is taken into its md source (``step_12_site.repo_own``). Any other file the
owner changed, under ``docs/`` (a label page, a redirect page) or the mkdocs file, is named and not
taken in (step 12 writes it, or the pipeline's branch holds it); so is an own page's source the
published branch changed itself (``sources_changed``). What one page raises is
reported under it (``failed``) and the others go on. A PROBLEM is what of the owner's the next
publish (which makes the published branch's ``docs/`` exactly step 12's) would undo on the site:
a page ``failed``, ``refused``, ``not placed`` or ``gone``, a front matter change, an owner's
anchor not kept, a part of an own page's edit not taken in, another file the owner changed, a
page taken in that a build would not write as taken in (``repo_report.problems_of``). Each is
logged as a warning or an error with what to do, the log ends with the pages counted by status
and the problems, and the exit status is 1 when there is a problem (or the run stopped): 0 means
the next publish loses nothing the owner did.

Without ``--apply`` nothing is written: it logs, page by page, what an apply would do. With it,
it saves (an own page: writes its source in the working tree), checks that a step 12 build on the
data now writes each page taken in with the text it took in and THEIRS' anchors (naming any page
where that does not hold), and records what it read and how it ended in
``site.repo_edits.record_file`` (step 12's data folder; ``own``: per own page, the BASE and the
commit of THEIRS of its latest whole take-in, carried over while BASE is the same). ``--check-publish``,
read only, right before the publish: whether the published ref is NOW still the commit that run
took in, the run ended with no problem, the own pages' sources in the working tree are what
``HEAD`` holds (the take-in committed), and ``docs/`` at ``HEAD`` holds each page the run
looked at with the store's (or the source's) text after the run (exit status 1 and a plain
sentence when not: an edit pushed since, or one taken in and not committed or not built, would
be lost by the publish). ``--accepted CODE``
lets it pass with that run's problems, each of which the publisher decided to lose on the site:
the code is in the run's closing line and names exactly those problems on that commit.
"""

from __future__ import annotations

import argparse
import json
import logging
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from page_engine.fixes.fixes_file import EDITOR, page_proposals
from page_engine.runs.page_files import PageFiles, Refused
from step_12_site.agent_pages import TWINS
from step_12_site.content import Site, page_file
from step_12_site.heading_anchors import HEADING_ANCHORS_PATH, HeadingAnchors
from step_12_site.info_pages import SOURCES, OwnSources
from step_12_site.link_check import WEB_LINKS_PATH, LinkChecks
from step_12_site.process_numbers import MissingNumber, PipelineFiles
from step_12_site.repo_git import Git, RepoError
from step_12_site.repo_own import OWN_FILES, OwnTake, compared_text
from step_12_site.repo_report import accept_code, digest, log_outcome, problems_of
from step_12_site.repo_take import (
    FAILED,
    GONE,
    IN_STORE,
    LEFT_OUT,
    TAKEN,
    UP_TO_DATE,
    Outcome,
    PageEdit,
    PageTake,
    anchored,
    differences,
    taken_since,
)
from step_12_site.run import build_site
from step_12_site.web_links import find_addresses
from utils.config import PROJECT_ROOT, section
from utils.logging_setup import setup_step_logging
from utils.json_io import read_json_if_present, write_json_file
from utils.paths import DOCS_DIR, ENTITY_TAG_DECISIONS_PATH, MKDOCS_PATH, STEP_12, resolve, step_path
from utils.timestamps import utc_now_z

logger = logging.getLogger(__name__)
REPO_CONFIG = section("site")["repo_edits"]
# What the last --apply run read and how it ended (``check_publish``).
RECORD_PATH = step_path(STEP_12, REPO_CONFIG["record_file"])
# What one page may raise; it is reported under the page and the others go on.
PAGE_ERRORS = (Refused, RepoError, ValueError, KeyError, OSError, MissingNumber)


class NoBase(RuntimeError):
    """The default BASE cannot be found or is not a publish; ``args[0]`` says why."""


@dataclass(frozen=True)
class BuildFiles:
    """The other files a step 12 build reads (defaults: the pipeline's), for the texts as a
    build writes them, the anchors and the about page's numbers."""

    threads_path: Path | None = None
    decisions_path: Path = ENTITY_TAG_DECISIONS_PATH
    links_path: Path = WEB_LINKS_PATH
    anchors_path: Path = HEADING_ANCHORS_PATH
    numbers_files: PipelineFiles = PipelineFiles()


class RepoEdits:
    """Takes the repository's edits into the store of ``files`` (see the module docstring)."""

    def __init__(self, files: PageFiles, build: BuildFiles = BuildFiles(), git: Git = Git(PROJECT_ROOT),
                 docs_folder: str = DOCS_DIR.relative_to(PROJECT_ROOT).as_posix(),
                 mkdocs_file: str = MKDOCS_PATH.relative_to(PROJECT_ROOT).as_posix()) -> None:
        self.files = files
        self.build = build
        self.git = git
        self.docs = docs_folder
        self.mkdocs = mkdocs_file
        self.own = OwnSources(git.root)  # the own pages' sources, in the working tree

    @property
    def index_path(self) -> str:
        return f"{self.docs}/{TWINS.index_file}"

    def default_base(self, theirs: str) -> str | None:
        """The newest commit of ``theirs``' history that changed the index file (see the module
        docstring); ``None`` when no commit of it ever did (the pipeline has not published there
        yet); ``NoBase`` when that commit's index's ``generated_at`` is not later than that of
        every earlier index of the history (step 12 moves it forward at every index change): a
        hand edit, or a revert, also a revert of a revert, of a publish."""
        commits = self.git.changes_of(theirs, self.index_path)
        if not commits:
            return None
        now, *earlier = (json.loads(self.git.show(commit, self.index_path) or "{}").get("generated_at") or ""
                         for commit in commits)
        if earlier and now <= max(earlier):
            raise NoBase(f"the newest commit that changed {self.index_path}, {self.git.describe(commits[0])}, kept "
                         "its generated_at or put an earlier one back: a hand edit or a revert, not step 12's "
                         "publish. Give --base, the pipeline's last publish.")
        return commits[0]

    def site(self, counted: bool = False) -> Site:
        """A step 12 build of the data as it is now, in memory (no model, no link check);
        ``counted``: with the about page's numbers (``MissingNumber`` when one is missing)."""
        files, build = self.files, self.build
        return build_site(
            plan_path=files.plan_path, pages_path=resolve(files.pages), sources=files.sources,
            threads_path=build.threads_path, decisions_path=build.decisions_path,
            numbers_files=build.numbers_files if counted else None, own=self.own,
            links=lambda pages: LinkChecks(build.links_path, {
                page_id: find_addresses(page["body_md"]) for page_id, page in pages.items()}))[0]

    def outcomes(self, base: str, theirs: str, apply: bool, taken: Mapping[str, Any] | None = None
                 ) -> tuple[list[Outcome], list[str]]:
        """Each changed page's outcome (taken in with ``apply``; the own pages' after the wiki
        pages', ``taken``: their latest take-ins, ``run``), and the other changed files."""
        index = self.git.show(base, self.index_path)
        published = [] if index is None else [entry["id"] for entry in json.loads(index)["pages"]]
        changes = {change.path: change for change in self.git.changes(base, theirs, self.docs)}
        paths = {f"{self.docs}/{page_file(page_id)}": page_id for page_id in published}
        own = {f"{self.docs}/{name}": name for name in OWN_FILES}
        others = self._others([path for path in changes if path not in paths and path not in own], base, theirs)
        outcomes = self._wiki(base, theirs, apply, changes, paths)
        considered = [name for path, name in own.items()
                      if path in changes or (taken or {}).get(name.removesuffix(".md"), {}).get("base") == base]
        return outcomes + self._own(considered, (base, theirs), apply, taken or {}), others

    def _own(self, considered: Sequence[str], commits: tuple[str, str], apply: bool, taken: Mapping[str, Any]
             ) -> list[Outcome]:
        """The outcomes of the own pages ``considered`` (``repo_own``); a build that cannot be
        made (a number missing, a placeholder nothing fills) fails each of them."""
        if not considered:
            return []
        base, theirs = commits
        try:
            take: OwnTake | None = OwnTake(self.git, self.docs, self.site(counted=True), self.build.anchors_path,
                                           lambda path: self._pipelines(path, base, theirs))
        except PAGE_ERRORS as exc:
            take, failed = None, f"{type(exc).__name__}: {exc}"
        outcomes = []
        for name in considered:
            page_id, path = name.removesuffix(".md"), f"{self.docs}/{name}"
            try:
                if take is None:
                    raise RepoError(f"no build of the site's own pages: {failed}")
                files = (self.git.show(base, path), self.git.show(theirs, path))
                if files[0] is None:
                    raise RepoError(f"{path} is not in BASE {base[:12]}")
                outcome = (Outcome(page_id, GONE, reasons=[f"THEIRS has no {path}: not taken in."]) if files[1] is None
                           else take.take(name, commits, (files[0], files[1]), taken.get(page_id), apply))
            except PAGE_ERRORS as exc:
                outcome = Outcome(page_id, FAILED, reasons=[f"{type(exc).__name__}: {exc}"])
            outcome.source = SOURCES[name]
            outcomes.append(outcome)
            log_outcome(outcome)
        return outcomes

    def sources_changed(self, base: str, theirs: str) -> list[str]:
        """The own pages' sources that the published branch changed itself (by the rule of
        ``_others``): the next publish writes them over."""
        return [path for path in SOURCES.values()
                if self.git.differ(base, theirs, path) and not self._pipelines(path, base, theirs)]

    def _wiki(self, base: str, theirs: str, apply: bool, changes: Mapping[str, Any], paths: Mapping[str, str]
              ) -> list[Outcome]:
        """The outcomes of the wiki pages published at BASE (``paths``: their docs files)."""
        payload = self.files.load().fixes
        # also a page taken in since BASE whose file is BASE's again: the owner took the edit back
        considered = [page_id for path, page_id in paths.items()
                      if path in changes or taken_since(page_proposals(payload, page_id, EDITOR), base)]
        if not considered:
            return []
        take = PageTake(self.files, self.site(), self.build.anchors_path, self.git, self.docs)
        outcomes = []
        for page_id in considered:
            path = f"{self.docs}/{page_file(page_id)}"
            try:
                after = self.git.show(theirs, path)
                if after is None and page_file(page_id) not in take.site.files:
                    outcome = Outcome(page_id, UP_TO_DATE, reasons=[f"THEIRS has no {path}, and a build would "
                                                                    "not publish the page either."])
                elif after is None:
                    moved = changes[path].to if path in changes else None
                    outcome = Outcome(page_id, GONE, reasons=[f"THEIRS has no {path} ("
                                                              + (f"renamed to {moved}" if moved else "deleted")
                                                              + "): not taken in; step 12 writes the page again."])
                else:
                    before = self.git.show(base, path)
                    if before is None:
                        raise RepoError(f"{path} is not in BASE {base[:12]}")
                    edit = PageEdit.of(page_id, (base, theirs), before, after,
                                       take.site.files.get(page_file(page_id)))
                    outcome = take.take(edit, page_proposals(payload, page_id, EDITOR), apply)
            except PAGE_ERRORS as exc:
                outcome = Outcome(page_id, FAILED, reasons=[f"{type(exc).__name__}: {exc}"])
            outcomes.append(outcome)
            log_outcome(outcome)
        return outcomes

    def _pipelines(self, path: str, base: str, theirs: str) -> bool:
        """Whether THEIRS holds ``path`` as the pipeline's branch (``HEAD``) holds it now, or as
        a commit of that branch since BASE gave it (never when ``HEAD`` holds THEIRS itself),
        see ``_others``."""
        if self.git.is_ancestor(theirs, "HEAD"):
            return False
        return (not self.git.differ("HEAD", theirs, path)
                or self.git.blob(theirs, path) in self.git.blobs_since(base, "HEAD", path))

    def _others(self, changed: Sequence[str], base: str, theirs: str) -> list[str]:
        """The files that are no wiki page's and that the owner changed since BASE: ``changed``
        (under the docs folder) and the mkdocs file when it differs between BASE and THEIRS,
        without the pipeline's own: a file THEIRS holds as the pipeline's branch (``HEAD``) holds
        it now, or as a commit of that branch since BASE gave it. Such a file was published
        since BASE by a publish that left the index alone, and the next publish writes it as
        ``HEAD`` has it. (When ``HEAD`` holds THEIRS itself, the published branch merged back
        or checked out, nothing is left out.)"""
        found = [*changed, *([self.mkdocs] if self.git.differ(base, theirs, self.mkdocs) else [])]
        return [path for path in found if not self._pipelines(path, base, theirs)]

    def unbuilt(self, built: dict[str, str]) -> list[str]:
        """The pages of ``built`` (``{page id: digest of the store's text}``) whose docs file at
        ``HEAD`` does not hold that text: step 12 was not run and committed since."""
        found = []
        for page_id, wanted in built.items():
            name = page_file(page_id)
            file = self.git.show("HEAD", f"{self.docs}/{name}")
            if file is None or digest(compared_text(name, file)) != wanted:
                found.append(page_id)
        return found

    def checked(self, outcomes: Sequence[Outcome], theirs: str) -> dict[str, list[str]]:
        """``{page id: what differs}`` for each page taken in whose docs file a step 12 build on
        the data as it is now would not write with the text taken in and THEIRS' anchors."""
        site = self.site(counted=any(outcome.source for outcome in outcomes))
        found = {}
        for outcome in outcomes:
            docs_file = page_file(outcome.page_id)
            if docs_file not in site.files:
                found[outcome.page_id] = ["A build would not publish the page."]
                continue
            built = compared_text(docs_file, site.files[docs_file])
            differs = differences(built, outcome.expected, "the text taken in") if built != outcome.expected else []
            given = {heading.text: heading.anchor
                     for heading in anchored(self.git.show(theirs, f"{self.docs}/{docs_file}") or "---\n---\n")}
            anchors = HeadingAnchors(self.build.anchors_path, {docs_file: site.files[docs_file]})
            if outcome.page_id in anchors.pages:
                differs += [f"the heading «{heading.text}» takes the anchor {anchor}, THEIRS gives "
                            f"{given[heading.text]}"
                            for heading, anchor in zip(anchors.pages[outcome.page_id].headings,
                                                       anchors.placed[outcome.page_id][0])
                            if heading.text in given and anchor != given[heading.text]]
            if differs:
                found[outcome.page_id] = differs
        return found


def _same(edits: RepoEdits, commit: str, given: bool) -> bool:
    """Say that BASE and THEIRS are the same commit; whether the run must stop: BASE was
    ``given`` with ``--base`` and ``docs/`` at ``HEAD`` differs from THEIRS' (a BASE found by
    itself that is THEIRS is the pipeline's last publish with no edit since: nothing to take in)."""
    if not given:
        logger.info("BASE and THEIRS are the same commit: there is nothing to compare, the published branch's "
                    "newest commit is the pipeline's last publish and nothing was edited there since.")
        return False
    logger.warning("BASE and THEIRS are the same commit: there is nothing to compare.")
    if edits.git.differ("HEAD", commit, edits.docs):
        logger.error(f"{edits.docs}/ at HEAD differs from THEIRS' {edits.docs}/ and there is nothing to compare: "
                     "check BASE, or give --base. Stopped.")
        return True
    return False


def _taken_in(edits: RepoEdits, since: str, commit: str, apply: bool, taken: Mapping[str, Any]) -> dict[str, Any]:
    """The pages, the other files, the check after ``apply`` and the problems (see ``run``)."""
    outcomes, others = edits.outcomes(since, commit, apply, taken)
    for path in others:
        logger.warning(f"{path} changed and is not a page's docs file whose text is taken in: not taken in; the next "
                       "publish writes it over as the pipeline's branch has it (step 12 makes it from config.json and "
                       "the plan): make the change there")
    sources = edits.sources_changed(since, commit)
    for path in sources:
        logger.warning(f"{path} changed on the published branch itself: not taken in, the next publish writes it over: "
                       f"make the change in the page under {edits.docs}/, or on the pipeline's branch")
    others = [*others, *sources]
    taken = [outcome for outcome in outcomes if outcome.status == TAKEN]
    check = edits.checked(taken, commit) if taken else {}
    for page_id, differs in check.items():
        logger.warning(f"{page_id}: a step 12 build would not write the text taken in: {'; '.join(differs)}")
    counted = Counter(outcome.status for outcome in outcomes)
    problems = problems_of(outcomes, others, check)
    accept = accept_code(commit, problems)
    logger.log(logging.WARNING if problems else logging.INFO,
               f"pages by status: {dict(counted) or 'none changed'}; other files changed: {len(others)}; "
               f"front matter changes: {sum(bool(outcome.front_matter) for outcome in outcomes)}; "
               f"problems (what the next publish would undo on the site): {len(problems)}"
               + (f"; when each of them is one you decide to lose on the site, the publish check takes "
                  f"--accepted {accept}" if apply and problems else ""))
    return {"pages": [outcome.as_json() for outcome in outcomes], "other_files": others, "check": check,
            "problems": len(problems), "accept": accept, "counted": dict(counted)}


def _built(pages: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """``{page id: digest of its text}`` of the pages the run looked at and found no problem
    with: the store's text after the run, which the docs file must hold at ``HEAD`` before the
    publish."""
    return {page["page_id"]: digest(page["expected"]) for page in pages
            if page["status"] in (TAKEN, IN_STORE, UP_TO_DATE, LEFT_OUT) and page["expected"]}


def _own_record(taken: Mapping[str, Any], since: str | None, commit: str, pages: Sequence[Mapping[str, Any]]
                ) -> dict[str, Any]:
    """Per own page, the BASE and the commit of THEIRS of its latest take-in: those of the earlier
    record while BASE is the same (all of them when the run found no BASE), and this run's whole
    take-ins. A take-in that left part of the edit undone is not recorded: the next run starts
    where this one did, so that part is said again."""
    kept = {page_id: entry for page_id, entry in taken.items() if since is None or entry["base"] == since}
    return {**kept, **{page["page_id"]: {"base": since, "commit": commit} for page in pages
                       if page["source"] and page["save"] and not page["undone"]}}


def run(*, base: str | None = None, theirs: str | None = None, apply: bool = False,
        edits: RepoEdits | None = None, record_path: Path = RECORD_PATH) -> dict[str, Any]:
    """Take in the edits between BASE and THEIRS (see the module docstring); with ``apply``
    they are saved and checked, and what the run read and how it ended is recorded in
    ``record_path`` (``check_publish``). Returns ``base`` (``None`` also when the pipeline has
    not published on THEIRS yet: nothing to take in, not stopped) and ``commit`` (the two
    commits), ``applied``, ``stopped`` (no BASE, or nothing to compare while ``docs/`` at ``HEAD``
    differs from THEIRS'), ``pages`` (each page's ``Outcome``, the own pages' last), ``other_files``
    (the other changed files, not taken in, the own pages' sources changed on THEIRS last), ``check`` (``{page id: what differs}`` after
    ``apply``), ``counted`` (the pages by status), ``problems`` (how many: ``problems_of``) and
    ``accept`` (``accept_code``)."""
    edits = edits or RepoEdits(PageFiles())
    ref = theirs or REPO_CONFIG["published_ref"]
    commit = edits.git.commit(ref)
    taken = (read_json_if_present(record_path) or {}).get("own") or {}
    result: dict[str, Any] = {"base": None, "commit": commit, "applied": apply, "stopped": False, "pages": [],
                              "other_files": [], "check": {}, "counted": {}, "problems": 0, "accept": ""}
    try:
        since = edits.git.commit(base) if base else edits.default_base(commit)
    except NoBase as exc:
        logger.error(f"THEIRS: {edits.git.describe(commit)}; {exc.args[0]}")
        since = None
        result["stopped"] = True
    else:
        if since is None:
            logger.info(f"THEIRS: {edits.git.describe(commit)}; no commit of it ever changed {edits.index_path}: "
                        f"the pipeline has not published there yet, so there is nothing to take in (the first "
                        f"publish replaces {edits.docs}/ whole).")
    if since is not None:
        how = "given with --base" if base else f"the newest commit of THEIRS that changed {edits.index_path}"
        logger.info(f"BASE:   {edits.git.describe(since)} ({how})")
        logger.info(f"THEIRS: {edits.git.describe(commit)}"
                    + ("" if apply else " (nothing is written: --apply takes the edits in)"))
        result["base"] = since
        if since == commit:
            result["stopped"] = _same(edits, commit, given=bool(base))
        else:
            result.update(_taken_in(edits, since, commit, apply, taken))
    if apply:
        write_json_file({"published_ref": ref, "theirs": commit, "base": since, "at": utc_now_z(),
                         "stopped": result["stopped"], "pages": result["counted"], "problems": result["problems"],
                         "accept": result["accept"], "built": _built(result["pages"]),
                         "own": _own_record(taken, since, commit, result["pages"])}, record_path)
    return result


def check_publish(ref: str, edits: RepoEdits, record_path: Path, accepted: str = "") -> bool:
    """Whether the published ``ref`` is NOW still the commit the last ``--apply`` run (recorded
    in ``record_path``) took in, that run ended with no problem (or ``accepted`` is the code of
    exactly its problems: the publisher decided to lose them on the site), the own pages' sources
    in the working tree are ``HEAD``'s, and ``HEAD`` holds a step 12 build made since (each page
    the run looked at stands at ``HEAD`` with the store's or the source's text after the run);
    says so in a plain sentence either way. Read only."""
    record = read_json_if_present(record_path)
    if record is None:
        logger.error("No --apply run of the command is recorded: run it with --apply first.")
        return False
    now = edits.git.commit(ref)
    if now != record["theirs"]:
        logger.error(f"The --apply run of {record['at']} took in {record['theirs'][:12]}; {ref} is now "
                     f"{edits.git.describe(now)}, so the published branch moved since the edits were taken in: fetch "
                     "and run the command again.")
        return False
    if record["stopped"]:
        logger.error(f"The --apply run of {record['at']} stopped: its log says why. Run the command again before "
                     "you publish.")
        return False
    if record["problems"] and accepted != record.get("accept"):
        logger.error(f"The --apply run of {record['at']} ended with {record['problems']} problems"
                     + (", and --accepted is not the code of that run" if accepted else "")
                     + ": deal with them (its log says how) and run the command again; when each of them is one you "
                     "decided to lose on the site, check again with the --accepted code its closing line gives.")
        return False
    uncommitted = edits.git.uncommitted(list(SOURCES.values()))
    if uncommitted:
        logger.error(f"The working tree's {', '.join(uncommitted)} is not what HEAD holds: the edits taken in were not "
                     "committed. Run step 12, commit it with the sources, then check again.")
        return False
    if edits.git.show("HEAD", edits.index_path) is None:
        logger.error(f"HEAD holds no {edits.index_path}: run step 12 and commit it, then check again.")
        return False
    unbuilt = edits.unbuilt(record.get("built", {}))
    if unbuilt:
        logger.error(f"{edits.docs}/ at HEAD does not hold the store's text of the --apply run of {record['at']} "
                     f"({', '.join(unbuilt)}): run step 12 and commit it, then check again; if this stays, run the "
                     "command with --apply again (the store changed since).")
        return False
    logger.info(f"The published branch is still {now[:12]}, which the --apply run of {record['at']} took in "
                + (f"with {record['problems']} problems, accepted" if record["problems"] else "with no problem")
                + ", and HEAD holds a build made since: you may publish.")
    return True


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Take in the edits of the wiki pages and the site's own pages made "
                                                 "in the git repository.")
    parser.add_argument("--base", help="the pipeline's last publish (default: the newest commit of --theirs that "
                                       "changed the index file)")
    parser.add_argument("--theirs", help=f"the published branch as edited (default {REPO_CONFIG['published_ref']}; "
                                         "fetch it first)")
    parser.add_argument("--apply", action="store_true", help="save the edits (without it nothing is written)")
    parser.add_argument("--check-publish", action="store_true",
                        help="right before the publish: say whether the published branch is still what the last "
                             "--apply run took in, with no problem (read only)")
    parser.add_argument("--accepted", default="", metavar="CODE",
                        help="with --check-publish: the code the last --apply run's closing line gives for its "
                             "problems, all of which you decided to lose on the site")
    args = parser.parse_args(argv)
    setup_step_logging(STEP_12)
    edits = RepoEdits(PageFiles())
    if args.check_publish:
        if not check_publish(args.theirs or REPO_CONFIG["published_ref"], edits, RECORD_PATH, args.accepted):
            raise SystemExit(1)
        return
    result = run(base=args.base, theirs=args.theirs, apply=args.apply, edits=edits, record_path=RECORD_PATH)
    if result["stopped"] or result["problems"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
