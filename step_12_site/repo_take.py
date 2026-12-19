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
- a clean merge that differs: the replacements from OURS to the merged text (``page_engine.
  model.body_diff``) are made on the stored body, each ``old`` found there exactly once, and the
  new body, built and read back, must be the merged text; then it is the owner's edit, checked
  and saved by the Editor's engine (``page_engine.runs.editor_store``: what it refuses is
  reported and not stored, what it warns about is stored and reported) with the note
  ``site.repo_edits.note`` and the record ``repository: {base, commit}``; otherwise the page is
  ``not placed`` and nothing of it is stored;
- a conflict (the owner and the pipeline changed the same words differently): ``not placed``,
  with both sides' passages.

One exception, the owner's later decision in the Editor: when the page's last save made by the
command was undone or restored since, and THEIRS' text of the page is still the text of that
save's commit (a commit git no longer has counts as no record), the page is ``left out``; when
THEIRS changed since, it is ``not placed`` (the newer edit is to be made in the Editor).

The owner's anchors (``## כותרת {#my-anchor}``): every heading of THEIRS with an anchor that
the page's text holds after the take-in (taken now, or already in the store) and whose anchor
the stored record does not give it is stored in ``heading_anchors.json``
(``heading_anchors.with_owner_anchors``, checked before the save: an anchor in use refuses the
page) after the text is saved; when that fails the page is ``failed`` ("text saved, anchors NOT
stored: run again") and the next run stores them. A heading without an anchor is reported (the
next step 12 asks the model for one). A front matter change is reported and not taken in.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from page_engine.fixes.fixes_file import UNDONE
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


def _text_headings(text: str) -> set[tuple[int, str]]:
    """``(level, text)`` of the headings of a page's text (``heading_anchors``' levels)."""
    return {(level, words) for _, level, words in heading_scan(text.split("\n"), FENCE_OPEN_UNINDENTED)
            if level in LEVELS}


@dataclass(frozen=True)
class PageEdit:
    """One page's docs file at BASE (``base``, the commit) and at THEIRS (``commit``; ``theirs``,
    the file): their texts, the front matter keys that differ and THEIRS' headings without an
    anchor."""

    page_id: str
    base: str
    commit: str
    theirs: str
    base_text: str
    theirs_text: str
    front_matter: list[str]
    unanchored: list[str]

    @staticmethod
    def of(page_id: str, commits: tuple[str, str], before: str, theirs: str) -> PageEdit:
        name = page_file(page_id)
        old = read_docs_page(before, TWINS.labels_dir, f"{name} at BASE")
        new = read_docs_page(theirs, TWINS.labels_dir, f"{name} at THEIRS")
        keys = sorted({*old.front_matter, *new.front_matter})
        return PageEdit(page_id, *commits, theirs, old.text, new.text,
                        [key for key in keys if old.front_matter.get(key) != new.front_matter.get(key)],
                        [heading.text for heading, carries in _headings(theirs) if not carries])


@dataclass
class Outcome:
    """What became of one page; ``expected``: the page's text once taken in."""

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

    def as_json(self) -> dict[str, Any]:
        return dict(self.__dict__)


def _misfit(body: str, edits: Sequence[Mapping[str, str]]) -> str:
    """Why ``edits`` cannot be made on the stored ``body``."""
    missing = [f"«{edit['old']}»" for edit in edits if find_once(body, edit["old"]) is None]
    if missing:
        return "These are not found exactly once in the page's text as it is stored now: " + ", ".join(missing)
    return "Two of its replacements touch the same text in the page as it is stored now."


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
                       reasons=list(reasons), **found)

    def _undone(self, edit: PageEdit, saves: Sequence[Mapping[str, Any]]) -> Outcome | None:
        """The page's outcome when its last save made by the command was undone or restored
        in the Editor since (see the module docstring); ``None`` otherwise."""
        save = next((save for save in reversed(saves) if save.get("repository")), None)
        if save is None:
            return None
        restored = next((other["id"] for other in saves if other.get("restores") == save["id"]), None)
        if save["status"] != UNDONE and restored is None:
            return None
        commit = save["repository"]["commit"]
        then = self.git.show(commit, f"{self.folder}/{page_file(edit.page_id)}")
        if then is None:
            return None
        how = f"restored by {restored}" if restored else "undone"
        if read_docs_page(then, TWINS.labels_dir, f"{page_file(edit.page_id)} at {commit[:12]}").text == edit.theirs_text:
            return self._outcome(edit, LEFT_OUT, [f"Taken in before (save {save['id']}, commit {commit[:12]}) and "
                                                  f"{how} in the Editor since: left out."])
        return self._outcome(edit, NOT_PLACED, [
            f"An edit taken in before (save {save['id']}, commit {commit[:12]}) was {how} in the Editor, and the "
            "published branch holds a newer edit of the page since: make the newer edit in the Editor."])

    def _anchors(self, edit: PageEdit, text: str) -> tuple[PageAnchors | None, list[str]]:
        """The page's anchors record with the owner's anchors that ``text`` (the page's text
        after the take-in) holds and the stored record lacks (``None``: none to store), and
        those anchors as said; ``ValueError`` when they cannot be stored."""
        record = load_records(self.anchors_path).get(edit.page_id, PageAnchors())
        held = _text_headings(text)
        stored = {heading.text: heading.anchor for heading in record.headings}
        page = anchored(edit.theirs)
        given = [heading for heading in page
                 if (heading.level, heading.text) in held and stored.get(heading.text) != heading.anchor]
        if not given:
            return None, []
        new = with_owner_anchors(self.anchors_path, edit.page_id, record, given, page, [words for _, words in held])
        return (None if new == record else new), [f"{heading.text} {{#{heading.anchor}}}" for heading in given]

    def take(self, edit: PageEdit, saves: Sequence[Mapping[str, Any]], apply: bool) -> Outcome:
        """The page's outcome; with ``apply`` the edit is saved and its anchors stored."""
        undone = self._undone(edit, saves)
        if undone is not None:
            return undone
        site, page_id = self.site, edit.page_id
        if page_file(page_id) not in site.files:
            return self._outcome(edit, NOT_PLACED, ["A build would not publish the page now."])
        ours = body_text(site.docs_body(page_id), TWINS.labels_dir)
        merged = merge_texts(ours, edit.base_text, edit.theirs_text)
        if merged.text is None:
            return self._outcome(edit, NOT_PLACED, [
                "The owner and the pipeline changed the same words differently: "
                + "; ".join(f"the store has «{mine.strip()}», the published branch «{theirs.strip()}»"
                            for mine, theirs in merged.conflicts)])
        try:
            record, anchors = self._anchors(edit, merged.text)
        except ValueError as exc:
            return self._outcome(edit, REFUSED, [f"Its anchors cannot be stored: {exc}"])
        done = TAKEN if apply else WOULD_TAKE
        if merged.text == ours:
            status = IN_STORE if edit.theirs_text == ours else UP_TO_DATE
            reasons = [] if status == IN_STORE else ["The published branch lacks only what the pipeline changed "
                                                     "since BASE."]
            if record is None:
                return self._outcome(edit, status, reasons, expected=ours)
            if apply:
                store_records(self.anchors_path, {page_id: record})
            return self._outcome(edit, done, [f"Its text is {status}; its anchors are taken in."],
                                 anchors=anchors, expected=ours)
        return self._save(edit, ours, merged.text, (record, anchors), apply)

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
