"""The language edits step 11 proposes, as the second kind of proposal of the one store
(``page_engine.runs.fix_store.FixStore``, task 106): what differs from a fix, and how a page is
stored with its proofreading record (``stored_page``, which step 11's run uses too).

- Where they are: the page's ``language.edits`` of the fixes file
  (``page_engine.fixes.fixes_file``).
- How one is checked and applied: ALONE on the effective page as it stands (the owner's edited
  copy when there is one), by the rules the run kept it by (``page_engine.fixes.language``:
  ``page_check``, ``LanguageCheck.alone``), one after another when several are accepted at
  once. One that no longer fits (its text changed under it: a move, a hand edit, a fix) or
  breaks a rule now cannot be accepted, and the answer says why. An edit accepted in a
  reviewer's version (``FixStore.accept_as``, task 126: another ``new`` and ``why`` for the
  same ``old``, ``reviews_file.EditVersions``) is checked and applied the same way with the
  version's text; one that does not pass stays as the model wrote it.
- What is stored on the page: its body with the accepted edits made, its summary and
  ``entities`` taken again from it (``page_engine.model.front_matter``: ``lead_summary``,
  ``page_entities``), and its ``language_edits`` record: each accepted edit is added to
  ``applied``, and the sentences the decision settles join ``sentences`` (proofread). Only the
  pages' EDITED file is written (made from step 8's file when the owner has none; backed up),
  as step 11 always wrote; an undo puts it back.

When a sentence becomes proofread (the brief's rule): an ACCEPTED edit marks the sentences its
new text stands in; a REJECTED one the sentences its ``old`` stands in, as they are. Neither
marks a sentence another still-proposed edit of the page touches (it is pending until that one
is decided too), nor one whose text is not what the run read: the sentences the edit touches
on the page before the decision must each be a sentence it stood in at the run, or one an
accepted edit of the same ask made (``fixes_file.MADE``), and an accepted edit's new sentences
must not reach past them. So a sentence that something else (a fix, a move, a hand edit)
added or changed after the run stays unproofread, and step 11 reads it.

An edit is decided in its group (``language.edit_group``: a mistake or a rewording, by its
kind): the Proofreading tab accepts the mistakes in bulk and rejects the rewordings in bulk
(``FixStore.accept`` / ``reject`` with a ``group``). A bulk accept holds back the edits with a
warning (``language.number_warning``): the owner decides those one by one.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from typing import Any

from page_engine.fixes.fixes_file import (
    ACCEPTED,
    LANGUAGE,
    MADE,
    language_edits,
    proposed_language,
)
from page_engine.fixes.language import (
    EDIT_KEYS,
    Span,
    edit_group,
    page_check,
    pending,
    sentence_prints,
    touched,
)
from page_engine.model.checks import SENTENCES, strip_definitions
from page_engine.model.edits import locate, spliced
from page_engine.model.front_matter import lead_summary, page_entities
from page_engine.model.inputs import Corpus, PageContext
from page_engine.runs.fix_store import Decision, FixRefused, Proposals
from page_engine.runs.page_files import PageFiles, Wiki
from utils.json_io import write_json_file
from utils.reconcile import backup_file, file_sha1, fingerprint


def stored_page(page: Mapping[str, Any], body: str, record: Mapping[str, Any],
                context: PageContext, corpus: Corpus) -> dict[str, Any]:
    """``page`` stored with ``body`` (when it changed: with its summary and entities taken
    again from it) and the proofreading record ``record`` (``language_edits``)."""
    out = {key: value for key, value in page.items()
           if key not in ("language_edits", "input_fingerprint")}
    if body != strip_definitions(page["body_md"]):
        out["body_md"] = body
        front_matter = {**page["front_matter"], "summary": lead_summary(body, corpus.plan),
                        "entities": page_entities(context, corpus, body)}
        out["front_matter"] = {key: value for key, value in front_matter.items()
                               if key != "summary" or value}
    out["language_edits"] = dict(record)
    if "input_fingerprint" in page:
        out["input_fingerprint"] = page["input_fingerprint"]
    return out


def page_and_context(wiki: Wiki, page_id: str) -> tuple[dict[str, Any], PageContext] | None:
    """The effective page and its context now (``None``: it has no text, is no page of the
    plan or has no claims)."""
    page = wiki.page(page_id)
    if page is None or page_id not in wiki.corpus.plan["pages"]:
        return None
    context = wiki.corpus.context(page_id, wiki.corpus.catalogue())
    return None if context is None else (page, context)


class LanguageDecision(Decision):
    """A page's language edits decided on the page as it stands (see the module docstring)."""

    def __init__(self, files: PageFiles, wiki: Wiki, payload: Mapping[str, Any],
                 page_id: str) -> None:
        found = page_and_context(wiki, page_id)
        if found is None:
            raise FixRefused(f"The page {page_id} has no text or no claims now.")
        page, context = found
        self.files, self.wiki, self.payload = files, wiki, payload
        self.page_id, self.context, self.page = page_id, context, page
        self.body = strip_definitions(page["body_md"])
        self.record = dict(page.get("language_edits") or {})
        self.read = set(self.record.get(SENTENCES) or ())
        self.applied = list(self.record.get("applied") or [])
        self.taken: set[str] = set()  # the edits accepted in this decision

    def _now(self) -> dict[str, Any]:
        """The page as the decision has it now."""
        return {**self.page, "body_md": self.body,
                "language_edits": {**self.record, SENTENCES: sorted(self.read)}}

    def _known(self, edit: Mapping[str, Any]) -> set[str]:
        """The sentences the run read that ``edit`` may stand in now: its own, and those the
        accepted edits of its ask made."""
        made = {sentence for other in language_edits(self.payload, self.page_id)
                if other["ask"] == edit["ask"]
                and (other["status"] == ACCEPTED or other["id"] in self.taken)
                for sentence in other.get(MADE) or ()}
        return set(edit.get("sentences") or ()) | made

    def _mark(self, spans: Sequence[Span]) -> None:
        """Mark the sentences at ``spans`` of the body proofread, but those a still-proposed
        edit of the page touches."""
        others = [edit for edit in proposed_language(self.payload, self.page_id)
                  if edit["id"] not in self.taken]
        busy = pending(self.body, others)
        self.read.update(fingerprint(self.body[start:end]) for start, end in spans
                         if (start, end) not in busy)

    def take(self, proposal: dict[str, Any]) -> str:
        alone = page_check(self._now(), self.context, self.wiki.corpus.plan).alone(proposal)
        if alone.reason:
            return alone.problem
        place, before = alone.place, self.body
        was = touched(before, place.start, place.end)
        known = bool(was) and all(fingerprint(before[start:end]) in self._known(proposal)
                                  for start, end in was)
        self.body = spliced(before, [place])
        shift = len(place.new) - (place.end - place.start)
        now = touched(self.body, place.start, place.start + len(place.new))
        proposal[MADE] = sentence_prints(self.body, now)
        self.taken.add(proposal["id"])
        self.applied.append({key: proposal[key] for key in EDIT_KEYS})
        if known and now and now[0][0] >= was[0][0] and now[-1][1] - shift <= was[-1][1]:
            self._mark(now)
        return ""

    def rejected(self, edit: Mapping[str, Any]) -> None:
        """Mark the sentences a rejected ``edit`` stands in proofread, as they are."""
        place = locate(self.body, edit)
        if place is None:
            return
        spans = touched(self.body, place.start, place.end)
        known = self._known(edit)
        if spans and all(fingerprint(self.body[start:end]) in known for start, end in spans):
            self._mark(spans)

    def store(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Write the page into the pages' edited file (see the module docstring)."""
        path = self.files.pages.edited
        record = {**self.record, "applied": self.applied, SENTENCES: sorted(self.read)}
        edited = copy.deepcopy(self.wiki.edited or self.wiki.previous)
        edited["pages"][self.page_id] = stored_page(self.page, self.body, record, self.context,
                                                    self.wiki.corpus)
        backup = backup_file(path)
        write_json_file(edited, path)
        return {"finished": not proposed_language(payload, self.page_id),
                "record": {"backups": {"pages_edited": str(backup) if backup else None},
                           "written": {"pages_edited": {"path": str(path),
                                                        "sha1": file_sha1(path)}}}}


class LanguageEdits(Proposals):
    """The language edits as a kind of proposal (see the module docstring)."""

    name = LANGUAGE
    one = "language edit"

    def held_back(self, waiting: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        """The edits with a warning: decided one by one."""
        return [edit for edit in waiting if edit.get("warning")]

    def group_of(self, proposal: Mapping[str, Any]) -> str | None:
        return edit_group(proposal)

    def open(self, files: PageFiles, wiki: Wiki, payload: dict[str, Any],
             page_id: str) -> Decision:
        return LanguageDecision(files, wiki, payload, page_id)

    def rejected(self, files: PageFiles, wiki: Wiki, payload: dict[str, Any], page_id: str,
                 chosen: Sequence[dict[str, Any]]) -> dict[str, Any]:
        """Mark the sentences of the rejected edits proofread (the page is written when that
        changed its record); a page with no text or claims now is not written."""
        try:
            decision = LanguageDecision(files, wiki, payload, page_id)
        except FixRefused:
            return {"finished": True}
        read = set(decision.read)
        for edit in chosen:
            decision.rejected(edit)
        if decision.read == read:
            return {"finished": not proposed_language(payload, page_id)}
        finished = decision.store(payload)
        finished.pop("record")
        return finished


LANGUAGE_EDITS = LanguageEdits()
