"""The take-in of one page edited in the git repository (``step_12_site.repo_edits``): a
three-way merge of three texts of the page, all as ``agent_hook.read_docs_page`` reads a docs
file back (front matter, anchors and references off, links as wiki links, marks kept):

- BASE: the page's docs file at the pipeline's last publish;
- THEIRS: its docs file on the published branch as the owner edited it;
- OURS: the page's stored body as step 12 would write it now, read back the same way
  (``content.Site.docs_body``).

They are merged word by word by git's own three-way merge (``repo_git.merge_texts``), so a run
never makes an edit twice and never reads the pipeline's own changes since BASE as the owner's:

- a clean merge equal to OURS takes nothing in (``already in the store`` when THEIRS is OURS,
  else ``nothing to take in``: THEIRS lacks only what the pipeline changed since BASE);
- a clean merge that differs is accepted only when each of its sentences (as
  ``checks.sentence_spans`` cuts them: a heading line and a list item too) stands, marks
  included, in OURS or in THEIRS: a word merge can put one side's words into the other side's
  sentence (the owner moves a sentence the pipeline changed), and such a page is ``not placed``,
  its lines showing the sentence and both sides' versions;
- then the replacements from OURS to the merged text (``page_engine.
  model.body_diff``) are made on the stored body, each ``old`` found there exactly once, and the
  new body, built and read back, must be the merged text; then it is the owner's edit, checked
  and saved by the Editor's engine (``page_engine.runs.editor_store``: what it refuses is
  reported and not stored, what it warns about is stored and reported) with the note
  ``site.repo_edits.note`` and the record ``repository: {base, commit}``; otherwise the page is
  ``not placed`` and nothing of it is stored;
- a conflict (the owner and the pipeline changed the same words differently): ``not placed``,
  with both sides' passages.

What was taken in since BASE is not read as new again. BASE does not move until the next
publish (``repo_edits``: the build stamp), so the page's latest save made by the command with this run's BASE (its
``repository.base``) marks where the merge starts: from the page's text at that save's commit
(a commit git no longer has counts as no such save), since the store held all of it then.
What the store changed since (an undo, a restore or a hand change in the Editor, the pipeline)
is then OURS' change and stands; what the published branch changed since is THEIRS' and comes
in, also when it takes the earlier edit out again. When the merge takes nothing in although
the store no longer holds all that save took in, the page is ``left out``. One case goes back
to BASE: the store holds nothing of what that save took in any more, and at a commit of the
published branch's own line after the save's commit the page's text was BASE's again (a
publish took the edit off the site without changing the index, or the owner did by hand); what
THEIRS holds now is the owner's newer word, taken in as any edit (also the same edit made
again).

The owner's anchors (``## כותרת {#my-anchor}``): every heading of THEIRS with an anchor that
the page's text holds after the take-in (taken now, or already in the store) and whose anchor
the stored record does not give it is stored in ``heading_anchors.json``
(``heading_anchors.with_owner_anchors``, checked before the save: an anchor in use refuses the
page) after the text is saved; when storing fails the page is ``failed`` ("text saved, anchors
NOT stored: run again") and the next run stores them. An owner's anchor (one THEIRS' file gives
a heading and BASE's did not) that is neither stored so nor in the stored record already is
said as not kept: its heading is not in the page's text after the take-in (the pipeline renamed
it, or the edit was not taken in), or the heading's text holds a link (the docs file and the
page's text write a link differently, so it is never matched). A heading without an anchor is reported (the
next step 12 asks the model for one). A front matter change is reported and not taken in, until a build writes the
key as THEIRS has it (the change was made in the plan).
"""

from __future__ import annotations

import difflib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from page_engine.fixes.fixes_file import UNDONE
from page_engine.fixes.owner_edit import normalized
from page_engine.model.body_diff import applied, replacements
from page_engine.model.checks import sentences
from page_engine.model.edits import find_once
from page_engine.runs.editor_store import EditorStore, edit_check
from page_engine.runs.fix_store import page_digest
from page_engine.runs.page_files import PageFiles, Refused
from step_12_site.agent_hook import body_text, read_docs_page
from step_12_site.agent_pages import TWINS
from step_12_site.content import Site, page_file
from step_12_site.heading_anchors import (
    LEVELS,
    PageAnchors,
    StoredHeading,
    load_records,
    read_page,
    store_records,
    with_owner_anchors,
)
from step_12_site.repo_git import Git, merge_texts
from utils.config import section
from utils.markdown import FENCE_OPEN_UNINDENTED, heading_scan

REPO_CONFIG = section("site")["repo_edits"]
# What became of a page (see the module docstring).
TAKEN, WOULD_TAKE, IN_STORE, UP_TO_DATE = "taken", "would take", "already in the store", "nothing to take in"
LEFT_OUT, REFUSED, NOT_PLACED, GONE, FAILED = "left out", "refused", "not placed", "gone", "failed"
# The outcomes that leave an owner's edit out of the store; the command's exit status says so.
PROBLEMS = (FAILED, REFUSED, NOT_PLACED)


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


def anchored(text: str) -> list[StoredHeading]:
    """The headings of a docs file that carry an anchor, as stored headings."""
    return [heading for heading, given in _headings(text) if given]


def owner_headings(before: str, theirs: str) -> tuple[list[str], list[StoredHeading]]:
    """THEIRS' headings without an anchor, and the owner's anchors: the anchored headings of
    the docs file ``theirs`` that the file ``before`` (BASE's) lacks."""
    was = anchored(before)
    return ([heading.text for heading, carries in _headings(theirs) if not carries],
            [heading for heading in anchored(theirs) if heading not in was])


def _text_headings(text: str) -> set[tuple[int, str]]:
    """``(level, text)`` of the headings of a page's text (``heading_anchors``' levels)."""
    return {(level, words) for _, level, words in heading_scan(text.split("\n"), FENCE_OPEN_UNINDENTED)
            if level in LEVELS}


@dataclass(frozen=True)
class PageEdit:
    """One page's docs file at BASE (``base``, the commit) and at THEIRS (``commit``; ``theirs``,
    the file): their texts, the front matter keys the owner changed (they differ between the
    two, and a build now writes them otherwise than THEIRS has them), THEIRS' headings without
    an anchor and the owner's anchors (the anchored headings of THEIRS that BASE's file lacks)."""

    page_id: str
    base: str
    commit: str
    theirs: str
    base_text: str
    theirs_text: str
    front_matter: list[str]
    unanchored: list[str]
    owner_anchors: list[StoredHeading]

    @staticmethod
    def of(page_id: str, commits: tuple[str, str], before: str, theirs: str, built: str | None) -> PageEdit:
        """``built``: the page's docs file as a build writes it now (``None``: it writes none)."""
        name = page_file(page_id)
        old = read_docs_page(before, TWINS.labels_dir, f"{name} at BASE")
        new = read_docs_page(theirs, TWINS.labels_dir, f"{name} at THEIRS")
        now = None if built is None else read_docs_page(built, TWINS.labels_dir, f"{name} as built").front_matter
        return PageEdit(page_id, *commits, theirs, old.text, new.text,
                        changed_keys(old.front_matter, new.front_matter, now), *owner_headings(before, theirs))


def changed_keys(before: Mapping[str, Any], theirs: Mapping[str, Any], built: Mapping[str, Any] | None) -> list[str]:
    """The front matter keys that differ between BASE's (``before``) and THEIRS' and that a
    build writes otherwise than THEIRS has them (``built``; ``None``: it writes no such file)."""
    return [key for key in sorted({*before, *theirs}) if before.get(key) != theirs.get(key)
            and (built is None or built.get(key) != theirs.get(key))]


@dataclass
class Outcome:
    """What became of one page; ``expected``: the page's text once taken in. For one of the
    site's own pages (``step_12_site.repo_own``), ``source``: its source file, ``undone``: each
    part of the owner's edit that is not taken in, said in a line (each a problem), and
    ``unkept``: those parts that are differences, for the record."""

    page_id: str
    status: str
    edits: list[dict[str, str]] = field(default_factory=list)
    front_matter: list[str] = field(default_factory=list)
    anchors: list[str] = field(default_factory=list)
    unanchored: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    leaving: list[str] = field(default_factory=list)
    save: str | None = None
    expected: str = ""
    lost_anchors: list[str] = field(default_factory=list)
    source: str = ""
    undone: list[str] = field(default_factory=list)
    unkept: list[dict[str, Any]] = field(default_factory=list)

    def as_json(self) -> dict[str, Any]:
        return dict(self.__dict__)


def _misfit(body: str, edits: Sequence[Mapping[str, str]]) -> str:
    """Why ``edits`` cannot be made on the stored ``body``."""
    missing = [f"«{edit['old']}»" for edit in edits if find_once(body, edit["old"]) is None]
    if missing:
        return "These are not found exactly once in the page's text as it is stored now: " + ", ".join(missing)
    return "Two of its replacements touch the same text in the page as it is stored now."


def taken_since(saves: Sequence[Mapping[str, Any]], base: str) -> Mapping[str, Any] | None:
    """The page's latest save made by the command in a run whose BASE was ``base`` (``None``:
    it has none)."""
    return next((save for save in reversed(saves) if (save.get("repository") or {}).get("base") == base), None)


@dataclass(frozen=True)
class Before:
    """The page's latest take-in since BASE: the page's ``text`` at its commit (the merge starts
    from it), whether the store still holds all of that text (``held``), the save as said and
    how the store came to differ (``how``)."""

    text: str
    held: bool
    said: str
    how: str


def taken_held(ours: str, base_text: str, taken: str, later: Iterable[str | None]) -> bool | None:
    """Whether ``ours`` holds all of a take-in since BASE whose page text was ``taken`` (the
    merge then starts from ``taken``); ``None`` when the merge starts from BASE's text again:
    ``ours`` holds nothing of that take-in any more and ``later`` (the page's texts at the
    published branch's own commits after the take-in, read as needed) shows BASE's text again
    (see the module docstring)."""
    held = merge_texts(ours, base_text, taken).text == ours
    if not held and merge_texts(ours, taken, base_text).text == ours and any(text == base_text for text in later):
        return None
    return held


def owner_anchors(anchors_path: Path, edit: PageEdit, text: str) -> tuple[PageAnchors | None, list[str]]:
    """The page's anchors record with the owner's anchors that ``text`` (the page's text after
    the take-in) holds and the stored record (in ``anchors_path``) lacks (``None``: none to
    store), and those anchors as said; ``ValueError`` when they cannot be stored."""
    record = load_records(anchors_path).get(edit.page_id, PageAnchors())
    held = _text_headings(text)
    stored = {heading.text: heading.anchor for heading in record.headings}
    page = anchored(edit.theirs)
    given = [heading for heading in page
             if (heading.level, heading.text) in held and stored.get(heading.text) != heading.anchor]
    if not given:
        return None, []
    new = with_owner_anchors(anchors_path, edit.page_id, record, given, page, [words for _, words in held])
    return (None if new == record else new), [f"{heading.text} {{#{heading.anchor}}}" for heading in given]


def lost_anchors(anchors_path: Path, edit: PageEdit, kept: Sequence[str]) -> list[str]:
    """The owner's anchors that a take-in does not keep (``kept``: those it does) and the
    stored record does not give their headings (see the module docstring)."""
    stored = {heading.text: heading.anchor
              for heading in load_records(anchors_path).get(edit.page_id, PageAnchors()).headings}
    said = [f"{heading.text} {{#{heading.anchor}}}" for heading in edit.owner_anchors
            if stored.get(heading.text) != heading.anchor]
    return [anchor for anchor in said if anchor not in kept]


def unwritten(merged: str, ours: str, theirs: str) -> list[str]:
    """The sentences of ``merged`` (as ``checks.sentence_spans`` cuts them: a heading line and a
    list item are sentences too) that stand, marks included, in neither ``ours`` nor
    ``theirs``, each said with the nearest sentence of both sides."""
    mine, their, made = sentences(ours), sentences(theirs), sentences(merged)
    written = {*mine, *their}

    def aligned(side: list[str], index: int) -> str:
        """The sentences of ``side`` that stand where the merged sentence ``index`` stands."""
        for _, first, last, start, end in difflib.SequenceMatcher(None, made, side, autojunk=False).get_opcodes():
            if first <= index < last:
                return " ".join(side[start:end])
        return ""

    return [f"«{sentence}» stands in neither side: the store has «{aligned(mine, index)}», the published "
            f"branch «{aligned(their, index)}»" for index, sentence in enumerate(made) if sentence not in written]


def differences(built: str, wanted: str, what: str) -> list[str]:
    return [f"the build has «{one['old']}» where {what} has «{one['new']}»" for one in replacements(built, wanted)]


class PageTake:
    """Takes in one page (see the module docstring) on ``files`` with the site ``site`` built
    from them before the run, its anchors in ``anchors_path``."""

    def __init__(self, files: PageFiles, site: Site, anchors_path: Path, git: Git, folder: str) -> None:
        self.files = files
        self.site = site
        self.anchors_path = anchors_path
        self.git = git
        self.folder = folder

    def _outcome(self, edit: PageEdit, status: str, reasons: Sequence[str] = (), **found: Any) -> Outcome:
        return Outcome(edit.page_id, status, front_matter=edit.front_matter, unanchored=edit.unanchored,
                       reasons=list(reasons), lost_anchors=lost_anchors(self.anchors_path, edit, found.get("anchors", ())),
                       **found)

    def _before(self, edit: PageEdit, saves: Sequence[Mapping[str, Any]], ours: str) -> Before | None:
        """The page's latest take-in since BASE, from whose commit's text the merge starts (see
        the module docstring); ``None`` when the merge starts from BASE's text."""
        save = taken_since(saves, edit.base)
        if save is None:
            return None
        commit = save["repository"]["commit"]
        text = self._text_at(edit.page_id, commit)
        if text is None:
            return None
        held = taken_held(ours, edit.base_text, text, (self._text_at(edit.page_id, later)
                                                       for later in self.git.line_since(commit, edit.commit)))
        if held is None:
            return None
        restored = next((other["id"] for other in saves if other.get("restores") == save["id"]), None)
        how = ("undone in the Editor" if save["status"] == UNDONE
               else f"restored by {restored} in the Editor" if restored
               else "changed in the Editor or by the pipeline since")
        return Before(text, held, f"save {save['id']} (commit {commit[:12]})", how)

    def _text_at(self, page_id: str, commit: str) -> str | None:
        """The page's text at ``commit`` (``None``: no such file there, or one that is no page file)."""
        name = page_file(page_id)
        file = self.git.show(commit, f"{self.folder}/{name}")
        try:
            return None if file is None else read_docs_page(file, TWINS.labels_dir, f"{name} at {commit[:12]}").text
        except ValueError:
            return None

    def take(self, edit: PageEdit, saves: Sequence[Mapping[str, Any]], apply: bool) -> Outcome:
        """The page's outcome; with ``apply`` the edit is saved and its anchors stored."""
        site, page_id = self.site, edit.page_id
        if page_file(page_id) not in site.files:
            return self._outcome(edit, NOT_PLACED, ["A build would not publish the page now."])
        ours = body_text(site.docs_body(page_id), TWINS.labels_dir)
        before = self._before(edit, saves, ours)
        merged = merge_texts(ours, edit.base_text if before is None else before.text, edit.theirs_text)
        if merged.text is None:
            return self._outcome(edit, NOT_PLACED, [
                "The owner and the pipeline changed the same words differently: "
                + "; ".join(f"the store has «{mine.strip()}», the published branch «{theirs.strip()}»"
                            for mine, theirs in merged.conflicts)])
        try:
            record, anchors = owner_anchors(self.anchors_path, edit, merged.text)
        except ValueError as exc:
            return self._outcome(edit, REFUSED, [f"Its anchors cannot be stored: {exc}"])
        done = TAKEN if apply else WOULD_TAKE
        if merged.text == ours:
            if before is not None and not before.held:
                status, reasons = LEFT_OUT, [
                    f"The published branch holds nothing newer than the page's latest take-in ({before.said}), and "
                    f"the store does not hold all of that text ({before.how}): left out."]
            elif edit.theirs_text == ours:
                status, reasons = IN_STORE, []
            else:
                status, reasons = UP_TO_DATE, ["The published branch lacks only what the pipeline changed since BASE."]
            if record is None:
                return self._outcome(edit, status, reasons, expected=ours)
            if apply:
                store_records(self.anchors_path, {page_id: record})
            return self._outcome(edit, done, [f"Its text is {status}; its anchors are taken in."],
                                 anchors=anchors, expected=ours)
        strange = unwritten(merged.text, ours, edit.theirs_text)
        if strange:
            return self._outcome(edit, NOT_PLACED, ["The merge writes a sentence neither the store nor the published "
                                                    "branch has: " + "; ".join(strange)])
        outcome = self._save(edit, ours, merged.text, (record, anchors), apply)
        if before is not None and not before.held:
            outcome.reasons.insert(0, f"Merged from the page's latest take-in ({before.said}): what the store does "
                                      f"not hold of that text ({before.how}) stays out, the published branch's newer "
                                      "edits come in.")
        return outcome

    def _save(self, edit: PageEdit, ours: str, text: str, anchors: tuple[PageAnchors | None, list[str]],
              apply: bool) -> Outcome:
        """The merged ``text`` made on the stored body and saved (see the module docstring)."""
        page_id, (record, said) = edit.page_id, anchors
        edits = replacements(ours, text)
        found: dict[str, Any] = {"edits": edits, "anchors": said, "expected": text}
        wiki = self.files.load()
        page = wiki.page(page_id)
        if page is None:
            return self._outcome(edit, NOT_PLACED, ["The page has no text in the store."], **found)
        body = applied(page["body_md"], edits)
        if body is None:
            return self._outcome(edit, NOT_PLACED, [_misfit(page["body_md"], edits)], **found)
        built = body_text(self.site.docs_body(page_id, normalized(body)), TWINS.labels_dir)
        if built != text:
            return self._outcome(edit, NOT_PLACED, ["The body it would store does not read as the merged text: "
                                                    + "; ".join(differences(built, text, "the merged text"))],
                                 **found)
        try:
            check = edit_check(wiki, self.files.runner(wiki, wiki.corpus)[1].get(page_id), page_id)
            edited = check.edited(body)
            if edited.refused:
                return self._outcome(edit, REFUSED, edited.refused, **found)
            found.update(warnings=[warning["text"] for warning in edited.warnings],
                         leaving=[move["claim"] for move in edited.leaving])
            if not apply:
                return self._outcome(edit, WOULD_TAKE, **found)
            repository = {"base": edit.base, "commit": edit.commit}
            answer = EditorStore(self.files).save(
                page_id, page_digest(page, check.saves), body=body, note=REPO_CONFIG["note"].format(**repository),
                warnings_digest=edited.warnings_digest, repository=repository)
        except Refused as exc:
            return self._outcome(edit, REFUSED, [exc.args[0]], **found)
        found["save"] = answer["save"]
        if record is not None:
            try:
                store_records(self.anchors_path, {page_id: record})
            except (OSError, ValueError) as exc:
                return self._outcome(edit, FAILED, [f"Text saved (save {answer['save']}), anchors NOT stored "
                                                    f"({type(exc).__name__}: {exc}): run again."], **found)
        return self._outcome(edit, TAKEN, **found)
