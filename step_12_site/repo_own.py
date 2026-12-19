"""The take-in of the owner's edits of the site's own pages made in the git repository (for
``step_12_site.repo_edits``): the about, terms and accessibility pages, and the home page's
opening. Their text lives in md sources (``step_12_site.info_pages``); an edit of their docs file
on the published branch is put into the source, so the next step 12 writes it again.

The texts compared (``own_text``) are the docs file without its front matter and without its
headings' anchors (``agent_hook.split_page``, ``agent_hook.without_anchors``); of the home page,
only what stands before its first heading (``agent_hook.opening``): the rest is the plan's tree.
BASE's and THEIRS' are their docs files' at those commits; OURS is the docs file step 12 writes
now from the source in the working tree, with the numbers counted as a build counts them.

The record of the ``--apply`` runs keeps, per own page and per BASE, the page's latest take-in
since that BASE, wholly or in part (``own_record``): the commit of THEIRS, the pipeline's branch's
``HEAD`` at the take-in, and each difference that take-in did not keep (``unkept``: its old and new
text; a title, marked ``title``). A run reads and writes only its own BASE's entry; a run that found
its BASE by itself drops the entries of the BASEs before it (a publish happened since). From where
the merge starts (``start``):

- a page with an entry for this BASE is always looked at. When THEIRS holds its file as a commit
  of the pipeline's branch made since the take-in's ``HEAD`` gave it, that build holds the
  take-in: THEIRS is the pipeline's own publish and the merge starts at THEIRS' own text. Else
  it starts at the page's text at the take-in's commit (``repo_take.taken_held`` decides as for a
  wiki page whether the source still holds all of that take-in, its differences not kept left
  aside; in the one case it names it starts at BASE's text again). So what the published branch
  changed since comes in or goes out (an edit the owner takes back leaves the source, also when
  the text is then one the pipeline built before the take-in), what the source changed since
  stands, and a sentence both changed is a conflict;
- a page without one starts at THEIRS' own text when THEIRS holds the file as the pipeline's
  branch gave it since BASE (nothing of it is the owner's), else at BASE's text.

A difference an earlier take-in did not keep is said again, and counts as a problem, on every
run while the published branch still holds it and the source does not: it ends when the owner
takes it back or a publish put the source's text there. When the published branch holds nothing
newer than the take-in, the page is ``already in the source`` (``left out`` when the source no
longer holds all of it), with those problems.

The merge is ``repo_git.merge_texts(OURS, start, THEIRS)``; a conflict, or a merged sentence
neither side wrote (``repo_take.unwritten``), leaves the page ``not placed``, and so does a
heading the owner put into the home page's opening (everything from the first heading on is the
plan's tree): nothing of such an edit is written. The differences from OURS to the merged text
(``body_diff.replacements``) are put into the source one by one: one is kept only when its
``old`` stands exactly once in the source's body and the source with it, rendered, is OURS with
it; one that cannot be kept (it changes what the build fills in, a counted number, a model's
name, a month or the contact address, or text that stands more than once in the source, or it
would not build) is said with its old and new text in ``undone`` and counts as a problem: the
next publish undoes it on the site. At the end the new source, rendered, must be OURS with the
kept differences exactly, and carry the title it is given; if not, nothing is written and the
page is ``failed``.

A ``title`` THEIRS' front matter changed since the start goes into the source's front matter
while the source still holds the start's title; when both changed, or when the owner deleted the
title, it is a problem. Another front-matter change counts as for a wiki page
(``repo_take.changed_keys``). On the home page a change after the opening (the titles and
descriptions of the plan's categories and pages) is a problem while a build writes that part
otherwise than THEIRS has it (against BASE's). The owner's anchors are kept as for a wiki page
(``repo_take.owner_anchors``). ``--apply`` writes the source file in the working tree
(``Outcome.save`` names it) and the anchors; a dry run writes nothing.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from page_engine.model.body_diff import applied, replacements, reversed_edits
from page_engine.model.edits import find_once
from step_12_site.agent_hook import opening, read_docs_page, split_page, without_anchors
from step_12_site.agent_pages import TWINS
from step_12_site.content import Site, front_matter_block
from step_12_site.heading_anchors import store_records
from step_12_site.info_pages import HOME_FILE, INFO_FILES, SOURCES, split_source
from step_12_site.repo_git import Git, merge_texts
from step_12_site.repo_take import (
    FAILED,
    LEFT_OUT,
    NOT_PLACED,
    REFUSED,
    TAKEN,
    UP_TO_DATE,
    WOULD_TAKE,
    Outcome,
    PageEdit,
    changed_keys,
    lost_anchors,
    owner_anchors,
    owner_headings,
    taken_held,
    unwritten,
)

OWN_FILES = (HOME_FILE, *INFO_FILES)
TITLE = "title"
IN_SOURCE = "already in the source"
HEADING_IN_OPENING = ("A heading was put into the home page's opening, which holds none: everything from the first "
                      "heading on is the plan's tree. Nothing of this edit is taken in: take the heading out, or make "
                      "the change in the plan.")
WHY_NOT_KEPT = ("it touches what the build fills in (a counted number, a model's name, a month, the contact "
                "address) or text that stands more than once in the source")
Difference = dict[str, Any]
# What of the owner's edit is not taken in: the difference (``None``: none to record) and its line.
Undone = tuple[Difference | None, str]


def own_text(docs_file: str, text: str) -> str:
    """The text compared of an own page's docs file ``text`` (see the module docstring)."""
    body = without_anchors(split_page(text, docs_file)[1])
    return opening(body)[0] + "\n" if docs_file == HOME_FILE else body


def compared_text(docs_file: str, file: str) -> str:
    """The text compared of the docs file ``file``: an own page's (``own_text``), or a wiki
    page's (``agent_hook.read_docs_page``)."""
    return own_text(docs_file, file) if docs_file in OWN_FILES else read_docs_page(file, TWINS.labels_dir, docs_file).text


def own_record(taken: Mapping[str, Any], commits: tuple[str | None, str], git: Git,
               pages: Sequence[Mapping[str, Any]], found: bool) -> dict[str, Any]:
    """Per own page and per BASE (``{page id: {BASE: entry}}``), its latest take-in since that
    BASE (see the module docstring): the earlier record's entries, but, when this run ``found``
    its BASE by itself (the pipeline's last publish, not one given with ``--base``), for those of
    a BASE that is an ancestor of it and not it (a publish happened since: they cannot matter any
    more); and this run's (``commits``: its BASE, ``None`` when it found none, and THEIRS), with
    the pipeline's branch's ``HEAD`` at the take-in and the differences not kept."""
    since, commit = commits
    record = {page_id: {base: entry for base, entry in entries.items()
                        if not found or since is None or base == since or not git.is_ancestor(base, since)}
              for page_id, entries in taken.items()}
    for page in pages:
        if page["source"] and page["save"] and since is not None:
            record.setdefault(page["page_id"], {})[since] = {"commit": commit, "head": git.commit("HEAD"),
                                                             "unkept": page["unkept"]}
    return {page_id: entries for page_id, entries in record.items() if entries}


def _tree(text: str) -> str:
    """What stands on the home page from its first heading on (the plan's tree)."""
    return opening(without_anchors(split_page(text, HOME_FILE)[1]))[1]


def _heading_in_opening(theirs: str, start: str) -> bool:
    """Whether the home page's docs file ``theirs`` holds a heading before the first heading of
    the tree of ``start``."""
    body, tree = without_anchors(split_page(theirs, HOME_FILE)[1]), _tree(start).split("\n", 1)[0]
    return bool(tree) and opening(body, tree)[0] != opening(body)[0]


def _without(text: str, differences: Sequence[Difference]) -> str:
    """``text`` with those of ``differences`` it holds taken back (each ``new`` made its ``old``)."""
    held = [difference for difference in differences
            if not difference.get(TITLE) and find_once(text, difference["new"]) is not None]
    return applied(text, reversed_edits(held)) or text


def _said(difference: Difference, why: str = WHY_NOT_KEPT) -> Undone:
    if not difference.get(TITLE):
        return difference, f"not kept: replace «{difference['old']}» with «{difference['new']}»: {why}"
    if not difference["new"]:
        return difference, f"the title was deleted: the next publish puts «{difference['old']}» back"
    return difference, (f"the title «{difference['new']}»: the source's title changed since too "
                        f"(«{difference['old']}»): {why}")


@dataclass(frozen=True)
class Placed:
    """The differences put into the source: the source after them, OURS after them (what a
    build writes then), the differences kept and those not kept, each said."""

    source: str
    expected: str
    kept: list[dict[str, str]]
    unkept: list[Undone]


class OwnTake:
    """Takes in one own page (see the module docstring) on the site ``site`` (built with its
    numbers counted, its own pages from the working tree), the anchors in ``anchors_path``;
    ``pipelines``: whether THEIRS holds a path as the pipeline's branch gave it."""

    def __init__(self, git: Git, folder: str, site: Site, anchors_path: Path, pipelines: Callable[[str], bool]) -> None:
        self.git = git
        self.folder = folder
        self.site = site
        self.anchors_path = anchors_path
        self.pipelines = pipelines

    def _file(self, commit: str, docs_file: str) -> str | None:
        return self.git.show(commit, f"{self.folder}/{docs_file}")

    def _text_at(self, commit: str, docs_file: str) -> str | None:
        file = self._file(commit, docs_file)
        try:
            return None if file is None else own_text(docs_file, file)
        except ValueError:
            return None

    def _built_since(self, head: str, theirs: str, path: str) -> bool:
        """Whether THEIRS (the commit ``theirs``) holds ``path`` as a commit of the pipeline's
        branch made since ``head`` gave it (never when ``HEAD`` holds THEIRS itself)."""
        return (not self.git.is_ancestor(theirs, "HEAD")
                and self.git.blob(theirs, path) in self.git.blobs_since(head, "HEAD", path))

    def _start(self, edit: PageEdit, before: str, ours: str, recorded: Mapping[str, Any] | None
               ) -> tuple[str, bool]:
        """The docs file the merge starts from (see the module docstring), and whether the source
        holds all of the latest take-in since BASE (``True`` without one)."""
        docs_file = f"{edit.page_id}.md"
        file = None if recorded is None else self._file(recorded["commit"], docs_file)
        if recorded is not None and file is not None:
            if self._built_since(recorded["head"], edit.commit, f"{self.folder}/{docs_file}"):
                return edit.theirs, True
            held = taken_held(ours, edit.base_text, _without(own_text(docs_file, file), recorded.get("unkept", [])),
                              (self._text_at(later, docs_file)
                               for later in self.git.line_since(recorded["commit"], edit.commit)))
            return (before, True) if held is None else (file, held)
        if self.pipelines(f"{self.folder}/{docs_file}"):
            return edit.theirs, True
        return before, True

    def take(self, docs_file: str, commits: tuple[str, str], files: tuple[str, str], taken: Mapping[str, Any] | None,
             apply: bool) -> Outcome:
        """The page's outcome from its docs file at BASE and at THEIRS (``files``) and its record
        for this BASE (``taken``); with ``apply`` the source is written and the anchors stored."""
        built, (before, theirs) = self.site.files[docs_file], files
        ours = own_text(docs_file, built)
        heads = [split_page(text, docs_file)[0] for text in (before, theirs, built)]
        keys = [key for key in changed_keys(*heads) if key != TITLE or docs_file == HOME_FILE]
        edit = PageEdit(docs_file.removesuffix(".md"), *commits, theirs, own_text(docs_file, before),
                        own_text(docs_file, theirs), keys, *owner_headings(before, theirs))
        start, held = self._start(edit, before, ours, taken)
        merged = merge_texts(ours, own_text(docs_file, start), edit.theirs_text)
        title, outside = self._outside(docs_file, start, before, theirs, built)
        standing = [*outside, *self._standing(docs_file, (taken or {}).get("unkept", []), theirs, ours)]
        source = SOURCES[docs_file]

        def outcome(status: str, reasons: list[str], unkept: Sequence[Undone] = (), **found: Any) -> Outcome:
            known = [difference for difference, _ in standing]
            said = [*standing, *(pair for pair in unkept if pair[0] not in known)]
            return Outcome(edit.page_id, status, front_matter=keys, unanchored=edit.unanchored, reasons=reasons,
                           lost_anchors=lost_anchors(self.anchors_path, edit, found.get("anchors", ())),
                           source=source, undone=[line for _, line in said],
                           unkept=[difference for difference, _ in said if difference is not None], **found)

        if docs_file == HOME_FILE and _heading_in_opening(theirs, start):
            standing = []
            return outcome(NOT_PLACED, [HEADING_IN_OPENING])
        if merged.text is None:
            return outcome(NOT_PLACED, ["The owner and the source changed the same words differently: " + "; ".join(
                f"the source gives «{mine.strip()}», the published branch «{their.strip()}»"
                for mine, their in merged.conflicts)])
        whole = merged.text if docs_file != HOME_FILE else merged.text + "\n" + _tree(built)
        try:
            record, anchors = owner_anchors(self.anchors_path, edit, whole)
        except ValueError as exc:
            return outcome(REFUSED, [f"Its anchors cannot be stored: {exc}"])
        if merged.text == ours and title is None:
            unkept = [difference for difference, _ in standing if difference is not None]
            status, reasons = (
                (IN_SOURCE, []) if _without(edit.theirs_text, unkept) == ours
                else (LEFT_OUT, ["The published branch holds nothing newer than the page's latest take-in, and the "
                                 "source does not hold all of it (changed on the pipeline's branch since): left out."])
                if not held else (UP_TO_DATE, ["The published branch lacks only what the source changed since."]))
            if record is None:
                return outcome(status, reasons, expected=ours)
            if apply:
                store_records(self.anchors_path, {edit.page_id: record})
            return outcome(TAKEN if apply else WOULD_TAKE, [f"Its text is {status}; its anchors are taken in."],
                           anchors=anchors, expected=ours)
        strange = unwritten(merged.text, ours, edit.theirs_text)
        if strange:
            return outcome(NOT_PLACED, ["The merge writes a sentence neither the source nor the published branch has: "
                                        + "; ".join(strange)])
        placed = self._placed(docs_file, ours, merged.text, title)
        if not placed.kept and title is None:
            return outcome(NOT_PLACED, ["None of its differences can be put into the source: "
                                        + "; ".join(line for _, line in placed.unkept)])
        if (own_text(docs_file, self.site.own_file(docs_file, placed.source)) != placed.expected
                or (title is not None and self.site.own.title(docs_file, placed.source) != title)):
            return outcome(FAILED, ["The source with the differences put in does not give the text taken in: nothing "
                                    "written."])
        found: dict[str, Any] = {"edits": placed.kept, "anchors": anchors, "expected": placed.expected}
        if title is not None:
            found["edits"] = [{"old": f"title: {split_page(start, docs_file)[0].get(TITLE)}", "new": f"title: {title}"},
                              *placed.kept]
        if not apply:
            return outcome(WOULD_TAKE, [], placed.unkept, **found)
        self.site.own.sources.path(docs_file).write_text(placed.source, encoding="utf-8")
        if record is not None:
            store_records(self.anchors_path, {edit.page_id: record})
        return outcome(TAKEN, [], placed.unkept, save=source, **found)

    def _standing(self, docs_file: str, unkept: Sequence[Difference], theirs: str, ours: str) -> list[Undone]:
        """The differences an earlier take-in did not keep that the published branch still holds
        and the source does not, said again."""
        if docs_file == HOME_FILE:
            title = source_title = None
        else:
            title, source_title = split_page(theirs, docs_file)[0].get(TITLE), self.site.own.title(docs_file)
        text = own_text(docs_file, theirs)
        return [_said(difference) for difference in unkept
                if (difference.get(TITLE) and (title or "") == difference["new"] != source_title)
                or (not difference.get(TITLE) and difference["new"] in text and difference["new"] not in ours)]

    def _outside(self, docs_file: str, start: str, before: str, theirs: str, built: str
                 ) -> tuple[str | None, list[Undone]]:
        """The owner's edit outside the source's body: the title to put into the source
        (``None``: none), and what cannot be taken in: a title both sides changed or the owner
        deleted, a change of the home page's tree (against BASE's, ``before``) that a build does
        not write."""
        if docs_file == HOME_FILE:
            tree = _tree(theirs)
            return None, ([] if tree in (_tree(before), _tree(built)) else [(
                None, "the home page changed after its opening (the plan's tree: the titles and descriptions of its "
                "categories and pages come from the plan): make the change in the plan (the Plan tool)")])
        title, source = split_page(theirs, docs_file)[0].get(TITLE), self.site.own.title(docs_file)
        was = split_page(start, docs_file)[0].get(TITLE)
        if title == was or title == source:
            return None, []
        if source == was and isinstance(title, str) and title:
            return title, []
        return None, [_said({"old": source, "new": title if isinstance(title, str) else "", TITLE: True},
                            f"make the change in {SOURCES[docs_file]} on the pipeline's branch")]

    def _placed(self, docs_file: str, ours: str, merged: str, title: str | None) -> Placed:
        """The differences OURS -> ``merged`` put into the source one by one, and ``title`` into
        its front matter (see the module docstring)."""
        own = self.site.own
        text = own.sources.read(docs_file)
        head, body = split_source(docs_file, text, str(own.sources.path(docs_file)))
        prefix = text[:len(text) - len(body)]
        if title is not None:
            prefix = front_matter_block({**head, TITLE: title})
        kept, unkept, expected = [], [], ours
        for difference in replacements(ours, merged):
            new_body, wanted = applied(body, [difference]), applied(expected, [difference])
            why = WHY_NOT_KEPT
            if new_body is not None and wanted is not None:
                try:
                    if own_text(docs_file, self.site.own_file(docs_file, prefix + new_body)) == wanted:
                        body, expected = new_body, wanted
                        kept.append(difference)
                        continue
                except ValueError as exc:  # it writes a placeholder nothing fills
                    why = f"the source would not build with it ({exc})"
            unkept.append(_said(difference, why))
        return Placed(prefix + body, expected, kept, unkept)
