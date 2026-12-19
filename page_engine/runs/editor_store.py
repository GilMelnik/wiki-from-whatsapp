"""The owner's own edits of a written page, saved through the one store of the pages
(``page_engine.runs.fix_store.FixStore``, task 127b): what the review site's Editor
(``review_tool.tools.editor``) calls. No model is called.

An owner's edit is a FOURTH KIND of the store (``OWNER_EDITS``, ``fixes_file.EDITOR``) that the
owner accepts by saving it. ``EditorStore.save`` checks the new body (``page_engine.fixes.
owner_edit``: refused, or with its warnings) on the files as they are, OUTSIDE the store's locks
(the check of a long page takes a while, and other sessions' decisions would wait); under the
locks it reads the files again and goes on only when the page's digest and the check's
``basis`` (all the check read) are the same. It then files the save's record in the fixes file
(``add_save``: the page's ``editor.saves``) and takes it as an accept takes a proposal
(``FixStore._accepted``): the page is written by the code an accepted fix is written by
(``PageRun.fixed``, ``page_files.write_pages``: both pages files backed up, the front matter
built in code, the summary and the entities taken again from the new body) and the accept is
recorded for the store's undo, which takes an owner's save back like any accept (last in, first
out; the save is then ``undone``).

What is stored on the page (``EditorDecision``): the page as it is stored (not after what code
would do before an update: that stays for step 8's next run), its body, points and left-out
list as the save's record makes them (``owner_edit.saved_parts``), its stored state unchanged
(an owner's edit covers no ask and changes no claim: a page due for step 8 stays due), and its
``language_edits`` record: the sentences the owner typed join its ``sentences`` (proofread), and
a sentence whose marks alone changed is proofread when it was before (the save's ``marked``). It
works for every page with text and claims, asked before or not.

The same save is made from the command line for an edit of a page's docs file in the git
repository (``step_12_site.repo_edits``): its record also names the two commits it was taken
between (``repository``: ``{base, commit}``), and its note names the commit.

A save the check refuses is refused with its reasons; one whose warnings are not the ones the
screen showed (``warnings_digest``) is refused, so the screen shows them again. A RESTORE is a
save (``restores``: the save it puts back, ``owner_edit.EditCheck.restored``). ``digest``: the
page's ``fix_store.page_digest`` over its saves, as the Editor's screen showed it; a save on a
page that changed since is refused (``FixRefused``), so an edit made on an old screen never
overwrites a newer text.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from page_engine.fixes.fix import FixMisfit, PageParts
from page_engine.fixes.fixes_file import (
    EDITOR,
    PROPOSED,
    SIDE_LISTS,
    read_fixes,
    stored_parts,
    stored_state,
)
from page_engine.fixes.owner_edit import EditCheck, OwnerEdit, saved_parts, warnings_digest
from page_engine.model.checks import SENTENCES
from page_engine.model.inputs import rebased
from page_engine.runs.fix_store import (
    ContentDecision,
    Decision,
    FixRefused,
    FixStore,
    Proposals,
)
from page_engine.runs.page_files import PageFiles, Wiki
from page_engine.runs.planner import Job
from utils.file_lock import file_locks

# The digest of a screen that showed no warning.
NO_WARNINGS = warnings_digest([])


def add_save(payload: dict[str, Any], page_id: str, save: Mapping[str, Any]) -> dict[str, Any]:
    """Add an owner's save of ``page_id`` (``EDITOR``) to ``payload`` with its id, as one the
    store has still to take (``proposed``; the store's accept marks it ``accepted``); returns
    it."""
    page = payload["pages"].setdefault(page_id, {"asks": [], "fixes": []})
    saves = page.setdefault(EDITOR, {SIDE_LISTS[EDITOR]: []})[SIDE_LISTS[EDITOR]]
    entry = {"id": f"{page_id}:E{len(saves) + 1}", **save, "status": PROPOSED, "problem": "",
             "decided_at": None}
    saves.append(entry)
    return entry


def edit_check(wiki: Wiki, job: Job | None, page_id: str) -> EditCheck:
    """The page ``page_id`` as the Editor edits it (``job``: what step 8 would do with it);
    ``FixRefused`` when it has no text or no claims, or step 8 is to write it in full."""
    if job is None or job.source is None:
        raise FixRefused(f"The page {page_id} has no text or no claims now, or step 8 is to "
                         "write it in full: it cannot be edited.")
    return EditCheck(stored_parts(job.source), job.context, wiki.corpus.plan, wiki.fixes)


def find_save(check: EditCheck, save_id: str) -> dict[str, Any]:
    """The page's save ``save_id`` (``FixRefused`` when it has none)."""
    found = next((save for save in check.saves if save["id"] == save_id), None)
    if found is None:
        raise FixRefused(f"The page {check.page_id} has no save {save_id}.")
    return found


def checked_edit(check: EditCheck, body: str | None, restores: str | None) -> OwnerEdit:
    """What the new ``body``, or the restore of the save ``restores`` (exactly one of them),
    does to the page (``FixRefused`` when a restore cannot be made)."""
    if (body is None) == (restores is None):
        raise FixRefused("Give the new text or the save to restore, one of them.")
    if body is not None:
        return check.edited(body)
    try:
        return check.restored(find_save(check, restores))
    except FixMisfit as exc:
        raise FixRefused(exc.args[0]) from exc


class EditorDecision(ContentDecision):
    """An owner's save taken on the page as it is stored (see the module docstring)."""

    def __init__(self, files: PageFiles, wiki: Wiki, page_id: str) -> None:
        super().__init__(files, wiki, page_id)
        self.taken: list[dict[str, Any]] = []

    def first_parts(self, job: Job) -> PageParts:
        return stored_parts(job.source)

    def take(self, proposal: dict[str, Any]) -> str:
        try:
            self.parts = saved_parts(self.parts, proposal)
        except FixMisfit as exc:
            return f"It does not fit the page as it is now: {exc.args[0]}."
        self.taken.append(proposal)
        return ""

    def store(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Write the page with its stored state as it is and its typed sentences proofread."""
        job = self.job
        state = rebased(stored_state(self.wiki.previous["metadata"]["pages"][job.page_id]),
                        job.state)
        record = dict(job.source.get("language_edits") or {})
        read = set(record.get(SENTENCES) or ())
        for save in self.taken:
            read |= {*save["sentences"], *(now for was, now in save["marked"] if was in read)}
        self.job = replace(job, source={**job.source,
                                        "language_edits": {**record, SENTENCES: sorted(read)}})
        written = self.written(self.parts, state, {"ask": None, "accepted": [],
                                                   EDITOR: [save["id"] for save in self.taken]})
        return {"finished": True, "record": written}


class OwnerEdits(Proposals):
    """The owner's saves as a kind of the store (see the module docstring)."""

    name = EDITOR
    one = "save"

    def open(self, files: PageFiles, wiki: Wiki, payload: dict[str, Any],
             page_id: str) -> Decision:
        return EditorDecision(files, wiki, page_id)


OWNER_EDITS = OwnerEdits()


class EditorStore(FixStore):
    """Saves the owner's edits of the pages of ``files`` (see the module docstring)."""

    def __init__(self, files: PageFiles) -> None:
        super().__init__(files, OWNER_EDITS)

    def save(self, page_id: str, digest: str | None, *, body: str | None = None,
             restores: str | None = None, note: str = "", warnings_digest: str | None = None,
             repository: Mapping[str, str] | None = None) -> dict[str, Any]:
        """Save the new ``body`` of ``page_id``, or restore its save ``restores`` (see the
        module docstring); returns the accept's answer (``FixStore.accept``) with ``save``
        (the save's id) and what the check found: ``leaving`` (the claims the save takes off
        the page), ``returning`` (those a restore brings back), ``warnings`` and
        ``stopped``. ``warnings_digest``: ``OwnerEdit.warnings_digest`` of the warnings the
        screen showed (``None``: it showed none). ``repository``: ``{base, commit}`` of an
        edit made in the git repository (``step_12_site.repo_edits``), kept in the save's
        record."""
        wiki = self.files.load()
        self._check(wiki, wiki.fixes, page_id, digest)
        check = edit_check(wiki, self.files.runner(wiki, wiki.corpus)[1].get(page_id), page_id)
        found = checked_edit(check, body, restores)
        if found.refused:
            raise FixRefused(" ".join(found.refused))
        if (warnings_digest or NO_WARNINGS) != found.warnings_digest:
            raise FixRefused("The warnings of this change are not the ones the screen showed: "
                             "look at them again before you save.")
        with file_locks(*self.locked):
            wiki = self.files.load()
            payload = read_fixes(self.path)
            self._check(wiki, payload, page_id, digest)
            decision = EditorDecision(self.files, wiki, page_id)
            now = EditCheck(decision.parts, decision.job.context, wiki.corpus.plan, payload)
            if now.basis != check.basis:
                raise FixRefused(f"The page {page_id}, its claims or its proposals changed "
                                 "while it was saved: look at it again.")
            save = add_save(payload, page_id, found.record(note.strip(), restores, repository))
            answer = self._accepted(wiki, payload, page_id, [save], decision)
            if not answer["accepted"]:
                raise FixRefused(" ".join(answer["refused"].values()))
        return {**answer, "save": save["id"], "leaving": found.leaving,
                "returning": found.returning, "warnings": found.warnings,
                "stopped": found.stopped}

