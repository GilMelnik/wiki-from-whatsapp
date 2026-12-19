"""Take in the edits the owner made to the wiki pages' docs files in the git repository:
``python -m step_12_site.repo_edits [--base REF] [--theirs REF] [--apply | --check-publish [--accepted CODE]]``
(not run by step 12 by itself).

The owner may edit a page on GitHub, also from a phone and with the pipeline's computer off:
the commit on the published branch is built and deployed as it is (the mkdocs hook makes the
agents' copies from the edited docs file, ``step_12_site.agent_hook``). The next step 12 would
write the page over again from the store; this command takes the edits into the store first,
so they stay.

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
page whose file THEIRS no longer has (deleted or renamed) is named as such; any other file the
owner changed, under ``docs/`` or the mkdocs file, is named and not taken in (step 12 writes
it, or the pipeline's branch holds it). What one page raises is
reported under it (``failed``) and the others go on. A PROBLEM is what of the owner's the next
publish (which makes the published branch's ``docs/`` exactly step 12's) would undo on the site:
a page ``failed``, ``refused``, ``not placed`` or ``gone``, a front matter change, an owner's
anchor not kept, another file the owner changed, a page taken in that a build would not write
as taken in (``problems_of``). Each is
logged as a warning or an error with what to do, the log ends with the pages counted by status
and the problems, and the exit status is 1 when there is a problem (or the run stopped): 0 means
the next publish loses nothing the owner did.

Without ``--apply`` nothing is written: it logs, page by page, what an apply would do. With it,
it saves, checks that a step 12 build on the data now writes each page taken in with the text it
took in and THEIRS' anchors (naming any page where that does not hold), and records what it read
and how it ended in ``site.repo_edits.record_file`` (step 12's data folder). ``--check-publish``,
read only, right before the publish: whether the published ref is NOW still the commit that run
took in, the run ended with no problem, and ``docs/`` at ``HEAD`` holds each page the run
looked at with the store's text after the run (exit status 1 and a plain sentence when not: an
edit pushed since, or one taken in and not built, would be lost by the publish). ``--accepted CODE``
lets it pass with that run's problems, each of which the publisher decided to lose on the site:
the code is in the run's closing line and names exactly those problems on that commit.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from page_engine.fixes.fixes_file import EDITOR, page_proposals
from page_engine.runs.page_files import PageFiles, Refused
from step_12_site.agent_hook import read_docs_page
from step_12_site.agent_pages import TWINS
from step_12_site.content import Site, page_file
from step_12_site.heading_anchors import HEADING_ANCHORS_PATH, HeadingAnchors
from step_12_site.link_check import WEB_LINKS_PATH, LinkChecks
from step_12_site.repo_git import Git, RepoError
from step_12_site.repo_take import (
    FAILED,
    GONE,
    IN_STORE,
    LEFT_OUT,
    PROBLEMS,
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
PAGE_ERRORS = (Refused, RepoError, ValueError, KeyError, OSError)
# The pages whose owner's edit is not in the store after the run.
NOT_TAKEN = (*PROBLEMS, LEFT_OUT, GONE)


class NoBase(RuntimeError):
    """The default BASE cannot be found or is not a publish; ``args[0]`` says why."""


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
                 docs_folder: str = DOCS_DIR.relative_to(PROJECT_ROOT).as_posix(),
                 mkdocs_file: str = MKDOCS_PATH.relative_to(PROJECT_ROOT).as_posix()) -> None:
        self.files = files
        self.build = build
        self.git = git
        self.docs = docs_folder
        self.mkdocs = mkdocs_file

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

    def site(self) -> Site:
        """A step 12 build of the data as it is now, in memory (no model, no link check)."""
        files, build = self.files, self.build
        return build_site(
            plan_path=files.plan_path, pages_path=resolve(files.pages), sources=files.sources,
            threads_path=build.threads_path, decisions_path=build.decisions_path, numbers_files=None,
            links=lambda pages: LinkChecks(build.links_path, {
                page_id: find_addresses(page["body_md"]) for page_id, page in pages.items()}))[0]

    def outcomes(self, base: str, theirs: str, apply: bool) -> tuple[list[Outcome], list[str]]:
        """Each changed page's outcome (taken in with ``apply``), and the other changed files."""
        index = self.git.show(base, self.index_path)
        published = [] if index is None else [entry["id"] for entry in json.loads(index)["pages"]]
        changes = {change.path: change for change in self.git.changes(base, theirs, self.docs)}
        paths = {f"{self.docs}/{page_file(page_id)}": page_id for page_id in published}
        others = self._others([path for path in changes if path not in paths], base, theirs)
        payload = self.files.load().fixes
        # also a page taken in since BASE whose file is BASE's again: the owner took the edit back
        considered = [page_id for path, page_id in paths.items()
                      if path in changes or taken_since(page_proposals(payload, page_id, EDITOR), base)]
        if not considered:
            return [], others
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
            _log(outcome)
        return outcomes, others

    def _others(self, changed: Sequence[str], base: str, theirs: str) -> list[str]:
        """The files that are no wiki page's and that the owner changed since BASE: ``changed``
        (under the docs folder) and the mkdocs file when it differs between BASE and THEIRS,
        without the pipeline's own: a file THEIRS holds as the pipeline's branch (``HEAD``) holds
        it now, or as a commit of that branch since BASE gave it. Such a file was published
        since BASE by a publish that left the index alone, and the next publish writes it as
        ``HEAD`` has it. (When ``HEAD`` holds THEIRS itself, the published branch merged back
        or checked out, nothing is left out.)"""
        found = [*changed, *([self.mkdocs] if self.git.differ(base, theirs, self.mkdocs) else [])]
        if self.git.is_ancestor(theirs, "HEAD"):
            return found
        return [path for path in found if self.git.differ("HEAD", theirs, path)
                and self.git.blob(theirs, path) not in self.git.blobs_since(base, "HEAD", path)]

    def unbuilt(self, built: dict[str, str]) -> list[str]:
        """The pages of ``built`` (``{page id: digest of the store's text}``) whose docs file at
        ``HEAD`` does not hold that text: step 12 was not run and committed since."""
        found = []
        for page_id, digest in built.items():
            name = page_file(page_id)
            file = self.git.show("HEAD", f"{self.docs}/{name}")
            if file is None or _digest(read_docs_page(file, TWINS.labels_dir, name).text) != digest:
                found.append(page_id)
        return found

    def checked(self, outcomes: Sequence[Outcome], theirs: str) -> dict[str, list[str]]:
        """``{page id: what differs}`` for each page taken in whose docs file a step 12 build on
        the data as it is now would not write with the text taken in and THEIRS' anchors."""
        site = self.site()
        found = {}
        for outcome in outcomes:
            docs_file = page_file(outcome.page_id)
            if docs_file not in site.files:
                found[outcome.page_id] = ["A build would not publish the page."]
                continue
            built = read_docs_page(site.files[docs_file], TWINS.labels_dir, docs_file).text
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


def _log(outcome: Outcome) -> None:
    """What became of one page, line by line: a warning (an error for ``failed``) for a page
    whose edit, or part of it, the next publish would undo on the site."""
    level = (logging.ERROR if outcome.status == FAILED
             else logging.WARNING if outcome.status in NOT_TAKEN or outcome.front_matter or outcome.lost_anchors
             else logging.INFO)
    logger.log(level, f"{outcome.page_id}: {outcome.status}" + (f" (save {outcome.save})" if outcome.save else ""))
    lines = [f"  replace «{edit['old']}» with «{edit['new']}»" for edit in outcome.edits]
    lines += [f"  {why}" for why in outcome.reasons]
    if outcome.status == GONE:
        lines.append("  the next publish puts the file back: a page is removed or renamed in the plan")
    elif outcome.status == LEFT_OUT:
        lines.append("  the next publish puts the store's text on the site")
    elif outcome.status in NOT_TAKEN and outcome.save is None:
        lines.append("  the next publish takes this edit off the site unless it is made in the Editor first")
    lines += [f"  warning: {warning}" for warning in outcome.warnings]
    lines += [f"  the claim {claim} leaves the page (its last mark is deleted)" for claim in outcome.leaving]
    if outcome.front_matter:
        lines.append(f"  the front matter changed ({', '.join(outcome.front_matter)}) and is not taken in: make the "
                     "change in the plan (the Plan tool), or the next publish puts the line back on the published "
                     "branch")
    lines += [f"  the owner's anchor is kept: {anchor}" for anchor in outcome.anchors]
    lines += [f"  the owner's anchor is not kept: {anchor} (the page's text has no such heading after the take-in, "
              "or the heading's text holds a link, which the anchors cannot follow): a link to it breaks at the "
              "next publish" for anchor in outcome.lost_anchors]
    lines += [f"  a heading without an anchor (the next step 12 asks the model for one): «{heading}»"
              for heading in outcome.unanchored]
    for line in lines:
        logger.log(level, line)


def problems_of(outcomes: Sequence[Outcome], others: Sequence[str], check: Mapping[str, Any]) -> list[str]:
    """What of the owner's the next publish would undo on the site, each named in a line: the
    pages ``failed``, ``refused``, ``not placed`` or ``gone``, each page's front matter change,
    each page's owner's anchors not kept, each other changed file (``RepoEdits._others``) and
    each other page taken in that a step 12 build would not write as taken in (``check``)."""
    lost = {outcome.page_id for outcome in outcomes if outcome.lost_anchors}
    return ([f"{outcome.page_id}: {outcome.status}" for outcome in outcomes if outcome.status in (*PROBLEMS, GONE)]
            + [f"{outcome.page_id}: front matter {', '.join(outcome.front_matter)}"
               for outcome in outcomes if outcome.front_matter]
            + [f"{outcome.page_id}: anchors not kept {', '.join(outcome.lost_anchors)}"
               for outcome in outcomes if outcome.lost_anchors]
            + [f"{path}: another file changed" for path in others]
            + [f"{page_id}: not built as taken in" for page_id in check if page_id not in lost])


def accept_code(commit: str, problems: Sequence[str]) -> str:
    """The code that accepts exactly these problems of a run on THEIRS ``commit`` at the publish
    check (``""``: there are none)."""
    return _digest("\n".join([commit, *sorted(problems)]))[:8] if problems else ""


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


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


def _taken_in(edits: RepoEdits, since: str, commit: str, apply: bool) -> dict[str, Any]:
    """The pages, the other files, the check after ``apply`` and the problems (see ``run``)."""
    outcomes, others = edits.outcomes(since, commit, apply)
    for path in others:
        logger.warning(f"{path} changed and is not a wiki page's docs file: not taken in; the next publish writes it "
                       "over as the pipeline's branch has it (step 12 makes it from config.json and the plan): make "
                       "the change there")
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
    return {page["page_id"]: _digest(page["expected"]) for page in pages
            if page["status"] in (TAKEN, IN_STORE, UP_TO_DATE, LEFT_OUT) and page["expected"]}


def run(*, base: str | None = None, theirs: str | None = None, apply: bool = False,
        edits: RepoEdits | None = None, record_path: Path = RECORD_PATH) -> dict[str, Any]:
    """Take in the edits between BASE and THEIRS (see the module docstring); with ``apply``
    they are saved and checked, and what the run read and how it ended is recorded in
    ``record_path`` (``check_publish``). Returns ``base`` (``None`` also when the pipeline has
    not published on THEIRS yet: nothing to take in, not stopped) and ``commit`` (the two
    commits), ``applied``, ``stopped`` (no BASE, or nothing to compare while ``docs/`` at ``HEAD``
    differs from THEIRS'), ``pages`` (each page's ``Outcome``), ``other_files`` (the other changed files
    under the docs folder, not taken in), ``check`` (``{page id: what differs}`` after
    ``apply``), ``counted`` (the pages by status), ``problems`` (how many: ``problems_of``) and
    ``accept`` (``accept_code``)."""
    edits = edits or RepoEdits(PageFiles())
    ref = theirs or REPO_CONFIG["published_ref"]
    commit = edits.git.commit(ref)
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
            result.update(_taken_in(edits, since, commit, apply))
    if apply:
        write_json_file({"published_ref": ref, "theirs": commit, "base": since, "at": utc_now_z(),
                         "stopped": result["stopped"], "pages": result["counted"], "problems": result["problems"],
                         "accept": result["accept"], "built": _built(result["pages"])}, record_path)
    return result


def check_publish(ref: str, edits: RepoEdits, record_path: Path, accepted: str = "") -> bool:
    """Whether the published ``ref`` is NOW still the commit the last ``--apply`` run (recorded
    in ``record_path``) took in, that run ended with no problem (or ``accepted`` is the code of
    exactly its problems: the publisher decided to lose them on the site), and ``HEAD`` holds a step 12 build
    made since (each page the run looked at stands at ``HEAD`` with the store's text after the
    run); says so in a plain sentence either way. Read only."""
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
    parser = argparse.ArgumentParser(description="Take in the edits of the wiki pages made in the git repository.")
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
