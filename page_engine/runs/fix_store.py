"""The owner's decisions on proposals: accept, reject, undo the last accept (task 98, part D;
task 106). The review site calls these (the Outline tool for the fixes, the Proofreading tool
for the language edits, task 107); no model is called.

There are three kinds of proposal, decided by ONE store (``FixStore``): the FIXES the update
call proposed (``CONTENT``, this module), the LANGUAGE EDITS step 11 proposed
(``page_engine.runs.language_store.LANGUAGE_EDITS``) and the REFINED SECTIONS step 10 proposed
(``page_engine.runs.refine_store.REFINED_SECTIONS``); the owner's own edits in the review
site's Editor are SAVED through it too, as a fourth kind that the owner accepts by saving
(``page_engine.runs.editor_store``, task 127b). The store's code is the same for all:
the locks, the check that the owner's screen is current, the choice of the proposals, the
accept record and its undo. A kind (``Proposals``) says only what differs: where its
proposals are in the fixes file, how one is checked and applied on the page as it stands
(``Proposals.open``: a ``Decision``), what is stored on the page after a decision, and
whether an accept of several tries again, in more passes, those that could not be taken yet
(``Proposals.passes``: the refined sections, whose claims left out depend on the order).

Every decision works on the files of a ``page_engine.runs.page_files.PageFiles`` (the section
mover is one): it takes the cross-process locks of the files it may write (the pages, their
edited copy, the fixes file) and works on the files as they are then. For fixes:

- ``accept(page_id, fix_ids)`` applies the fixes in order to the EFFECTIVE page (the owner's
  edited copy when there is one) after what needs no model (``fix.base_page``: the marks of
  claims that are no longer the page's taken out). A fix that does not fit the page as it is
  now or brings a new problem to step 8's checks (``fix.checked``) is not applied; it stays
  proposed and the answer says why. The page is stored as a move stores it
  (``PageRun.fixed``: front matter built in code, the summary from the opening paragraph,
  ``language_edits`` kept so proofreading reads only the changed sentences) with a backup of
  each file; the accept is recorded for its undo.
- ``accept_as(page_id, fix_id, version, of, by)`` accepts one fix in a reviewer's version
  (``page_engine.fixes.reviews_file``: a suggestion of a review) the same way: the version's
  fields take the place of the model's, which the fix keeps (``fixes_file.MODEL``), with who
  proposed the version (``ACCEPTED_FROM``). A refined section or a language edit is accepted in
  a version the same way (task 126); which fields a version replaces and how its ``of`` is
  taken is the kind's (``Proposals.versions``).
- ``reject(page_id, fix_ids)`` marks the fixes rejected; the page is not written, unless that
  decided its last fix.
- When every fix of the page's latest ask is decided, the page is stored with its stored state
  advanced by what that ask covered and still holds (``fixes_file.finished_state``; a move made
  since keeps what it stored), so step 8 keeps it and the mover and step 11 see a current
  page; a new claim that only rejected fixes accounted for is left out with the editor's reason
  (``fixes_file.finished_parts``). A page that left the plan, has no claims any more or is due
  for a full write stores nothing: its fixes are only marked rejected.
- ``undo(accept_id)`` puts the pages' files of the LAST accept that is not undone (of either
  kind) back exactly as they were before it, only when nothing changed them since and the page
  was not asked again since (by an ask of the accept's kind), and sets its proposals back to
  proposed (a fix accepted in a reviewer's version gets the model's fields back); an owner's
  save it undoes is marked ``undone`` (``undone_at``), never proposed.

``fix_ids`` ``None``: every still-proposed proposal of the page (a kind may hold some back:
language edits with a warning are decided one by one, ``Proposals.held_back``), or with
``group`` every still-proposed one of that group (``Proposals.group_of``: the language edits'
mistakes or rewordings, task 107; fixes have no group). ``digest``: the
page's ``page_digest`` as the owner's screen showed it; a decision whose page or proposals
changed since is refused, so a decision made on an old screen is never applied to a changed
page. ``FixRefused`` (nothing written) says in English why a decision cannot be made (its base,
``page_files.Refused``, when no page is written yet).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from page_engine.fixes.fix import PageParts, base_page, checked
from page_engine.fixes.fixes_file import (
    ACCEPTED,
    ACCEPTED_FROM,
    EDITOR,
    FIXES,
    LANGUAGE,
    MADE,
    MODEL,
    PROPOSED,
    REFINE,
    REJECTED,
    UNDONE,
    finished_parts,
    finished_state,
    last_accept,
    latest_ask,
    latest_of,
    page_fixes,
    page_proposals,
    read_fixes,
    stored_state,
    write_fixes,
)
from page_engine.fixes.reviews_file import VERSIONS, Versions
from page_engine.model.inputs import rebased
from page_engine.model.text import current_text
from page_engine.runs.planner import Job
from page_engine.runs.page_files import (
    PageFiles,
    Refused,
    Wiki,
    changed_since,
    restore_written,
    write_pages,
)
from utils.file_lock import file_locks
from utils.reconcile import fingerprint
from utils.timestamps import utc_now_z

# How the messages name the proposals of each kind.
PLURALS = {FIXES: "fixes", LANGUAGE: "language edits", REFINE: "refined sections",
           EDITOR: "saves"}


class FixRefused(Refused):
    """The decision cannot be made now; ``args[0]`` says why in English. Nothing was written."""


def page_digest(page: Mapping[str, Any] | None, fixes: Sequence[Mapping[str, Any]]) -> str:
    """A fingerprint of what a decision on a page's proposals rests on: the effective page's
    body, points and left-out list, and each proposal's id and status."""
    return fingerprint({
        "body": None if page is None else page["body_md"],
        "points": None if page is None else page.get("points"),
        "left_out": None if page is None else page.get("left_out"),
        "fixes": [[fix["id"], fix["status"]] for fix in fixes]})


class Decision:
    """Proposals of one page applied one after another on the page as it stands."""

    def take(self, proposal: dict[str, Any]) -> str:
        """Apply ``proposal`` when it can be accepted; returns why not (``""``: applied)."""
        raise NotImplementedError

    def store(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Write the page with what was taken (``payload``: the fixes file, its proposals
        decided); returns ``finished`` and the ``record`` (backups and written files) an undo
        needs."""
        raise NotImplementedError


class Proposals:
    """One kind of proposal (see the module docstring); ``name``: its key in the fixes file,
    ``one``: one of them in words. This one: the fixes."""

    name = FIXES
    one = "fix"
    # Whether an accept of several takes, in more passes, those a pass could not take yet.
    passes = False

    @property
    def plural(self) -> str:
        return PLURALS[self.name]

    @property
    def versions(self) -> Versions:
        """What a reviewer's version of one of them is (``reviews_file.VERSIONS``)."""
        return VERSIONS[self.name]

    def held_back(self, waiting: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        """The still-proposed proposals "accept all" leaves for the owner (none)."""
        return []

    def group_of(self, proposal: Mapping[str, Any]) -> str | None:
        """The group a proposal is decided in, in bulk (none)."""
        return None

    def open(self, files: PageFiles, wiki: Wiki, payload: dict[str, Any],
             page_id: str) -> Decision:
        """The page as it stands, to take proposals on (``FixRefused``: it has no text)."""
        return ContentDecision(files, wiki, page_id)

    def rejected(self, files: PageFiles, wiki: Wiki, payload: dict[str, Any], page_id: str,
                 chosen: Sequence[dict[str, Any]]) -> dict[str, Any]:
        """Store what rejecting ``chosen`` (marked rejected in ``payload``) changes on the
        page; returns ``finished``."""
        job = files.runner(wiki, wiki.corpus)[1].get(page_id)
        if job is None or job.source is None:
            # the page left the plan, has no claims or is due for a full write: no text of
            # it to store, its fixes are only decided
            return {"finished": True}
        if any(fix["status"] == PROPOSED for fix in page_fixes(payload, page_id)):
            return {"finished": False}
        finished = ContentDecision(files, wiki, page_id).store(payload)
        finished.pop("record")
        return finished


class ContentDecision(Decision):
    """Fixes applied to the page after what needs no model (``fix.base_page``;
    ``first_parts``)."""

    def __init__(self, files: PageFiles, wiki: Wiki, page_id: str) -> None:
        self.files = files
        self.wiki = wiki
        self.run, jobs = files.runner(wiki, wiki.corpus)
        job = jobs.get(page_id)
        if job is None or job.source is None:
            raise FixRefused(f"The page {page_id} has no text or no claims now.")
        self.job = job
        self.parts: PageParts = self.first_parts(job)

    def first_parts(self, job: Job) -> PageParts:
        """The page the proposals are taken on: after what needs no model."""
        return base_page(current_text(job.source), job.context).page

    def take(self, proposal: dict[str, Any]) -> str:
        result = checked(self.parts, proposal, self.job.context, self.wiki.corpus.plan)
        if result.acceptable:
            self.parts = result.after
        return result.problem

    def store(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Write the page with its parts: with its stored state advanced by what its latest
        ask covered (``fixes_file.finished_state``) when no fix of that ask is proposed any
        more, else with its stored state as it is."""
        job, parts, wiki = self.job, self.parts, self.wiki
        page_id = job.page_id
        ask = latest_ask(payload, page_id)
        fixes = [fix for fix in page_fixes(payload, page_id) if ask and fix["ask"] == ask["ask"]]
        finished = ask is not None and not any(fix["status"] == PROPOSED for fix in fixes)
        # a claim whose entity names alone changed takes its record of today (task 115)
        state = rebased(stored_state(wiki.previous["metadata"]["pages"][page_id]), job.state)
        if finished:
            parts = finished_parts(parts, fixes, job.context.main_ids)
            state = finished_state(state, job.state, ask, parts, job.context)
        record = {"ask": ask["ask"] if ask else None, "finished": finished,
                  "accepted": [fix["id"] for fix in fixes if fix["status"] == ACCEPTED]}
        return {"finished": finished, "record": self.written(parts, state, record)}

    def written(self, parts: PageParts, state: Mapping[str, Any],
                record: Mapping[str, Any]) -> dict[str, Any]:
        """Store the page with ``parts`` and the page state ``state`` as a fix stores it
        (``PageRun.fixed``; ``record``: what its report says); returns the backups and the
        written files an undo needs."""
        page_id = self.job.page_id
        item, stored = self.run.fixed(self.job, parts, state, record)
        backups, written = write_pages(self.wiki, self.files.pages, {page_id: item},
                                       {page_id: stored})
        return {"backups": {name: str(path) if path else None for name, path in backups.items()},
                "written": written}


CONTENT = Proposals()


class FixStore:
    """Decides proposals of ``kind`` (default: the fixes) on ``files``
    (``page_files.PageFiles``: the pages, the assignments, the moves log and the fixes
    file)."""

    def __init__(self, files: PageFiles, kind: Proposals = CONTENT) -> None:
        self.files = files
        self.kind = kind
        self.path = files.fixes
        self.logger = files.logger

    @property
    def locked(self) -> tuple[Path, ...]:
        """The files a decision may write, each locked while it is made."""
        return (self.files.pages.original, self.files.pages.edited, self.path)

    def _waiting(self, payload: Mapping[str, Any], page_id: str,
                 group: str | None) -> list[dict[str, Any]]:
        """The page's still-proposed proposals (of ``group`` when one is named)."""
        return [proposal for proposal in page_proposals(payload, page_id, self.kind.name)
                if proposal["status"] == PROPOSED
                and (group is None or self.kind.group_of(proposal) == group)]

    def _chosen(self, payload: dict[str, Any], page_id: str, fix_ids: Sequence[str] | None,
                held: Sequence[dict[str, Any]] = (), group: str | None = None
                ) -> list[dict[str, Any]]:
        kind = self.kind
        fixes = page_proposals(payload, page_id, kind.name)
        if not fixes:
            raise FixRefused(f"The page {page_id} has no {kind.plural}.")
        if fix_ids is None:
            kept = {fix["id"] for fix in held}
            waiting = [fix for fix in self._waiting(payload, page_id, group)
                       if fix["id"] not in kept]
            if not waiting:
                named = f" ({group})" if group else ""
                raise FixRefused(f"No {kind.one}{named} of the page {page_id} waits for a "
                                 "decision" + (" (those with a warning are decided one by one)."
                                               if held else "."))
            return waiting
        by_id = {fix["id"]: fix for fix in fixes}
        unknown = [fix_id for fix_id in fix_ids if fix_id not in by_id]
        if unknown:
            raise FixRefused(f"The page {page_id} has no {kind.plural} {', '.join(unknown)}.")
        decided = [fix_id for fix_id in fix_ids if by_id[fix_id]["status"] != PROPOSED]
        if decided:
            raise FixRefused(f"These {kind.plural} are already decided: {', '.join(decided)}.")
        return [by_id[fix_id] for fix_id in fix_ids]

    def _check(self, wiki: Wiki, payload: Mapping[str, Any], page_id: str,
               digest: str | None) -> None:
        proposals = page_proposals(payload, page_id, self.kind.name)
        if digest is not None and digest != page_digest(wiki.page(page_id), proposals):
            raise FixRefused(f"The page {page_id} or its {self.kind.plural} changed since this "
                             "screen was loaded: look at them again.")

    def accept(self, page_id: str, fix_ids: Sequence[str] | None = None,
               digest: str | None = None, group: str | None = None) -> dict[str, Any]:
        """Accept proposals (see the module docstring); returns ``{accepted, refused:
        {id: why}, accept: the accept's id or None, finished}`` (language edits: and ``left``,
        the ids "accept all" held back)."""
        kind = self.kind
        with file_locks(*self.locked):
            wiki = self.files.load()
            payload = read_fixes(self.path)
            self._check(wiki, payload, page_id, digest)
            held = kind.held_back(self._waiting(payload, page_id, group)) if fix_ids is None else []
            chosen = self._chosen(payload, page_id, fix_ids, held, group)
            left = {"left": [proposal["id"] for proposal in held]} if kind.name != FIXES else {}
            return {**self._accepted(wiki, payload, page_id, chosen), **left}

    def accept_as(self, page_id: str, fix_id: str, version: Mapping[str, Any], of: str,
                  by: Sequence[str], digest: str | None = None) -> dict[str, Any]:
        """Accept the proposed fix ``fix_id`` in a reviewer's version (``version``: the fields
        of the kind's ``versions.fields``: a fix's ``reviews_file.VERSION_FIELDS``, a language
        edit's ``new`` and ``why``) as ``accept`` accepts it, with the same checks; ``of``: the
        ``reviews_file.fix_of`` the version was proposed for (a proposal that changed since is
        refused), ``by``: who proposed it. The proposal keeps the model's fields in
        ``fixes_file.MODEL`` and ``by`` in ``ACCEPTED_FROM`` (a language edit also takes the
        version's ``warning``); a version that does not fit leaves it as the model wrote it
        (``refused``). Returns what ``accept`` returns."""
        versions = self.kind.versions
        with file_locks(*self.locked):
            wiki = self.files.load()
            payload = read_fixes(self.path)
            self._check(wiki, payload, page_id, digest)
            [fix] = self._chosen(payload, page_id, [fix_id])
            if versions.of(fix) != of:
                raise FixRefused(f"The {self.kind.one} {fix_id} is not the one that was "
                                 "reviewed: look at it again.")
            fix.update({**versions.in_version(fix, version), MODEL: versions.model_version(fix),
                        ACCEPTED_FROM: list(by)})
            return self._accepted(wiki, payload, page_id, [fix])

    def _accepted(self, wiki: Wiki, payload: dict[str, Any], page_id: str,
                  chosen: Sequence[dict[str, Any]], decision: Decision | None = None
                  ) -> dict[str, Any]:
        """Take ``chosen`` in order on the page as it stands (``decision``: the page opened
        already, else opened here) and store what was taken with the accept's record (the
        caller holds the locks); see ``accept``."""
        kind = self.kind
        decision = decision or kind.open(self.files, wiki, payload, page_id)
        accepted, refused, left = [], {}, list(chosen)
        while left:
            refused = {}
            for fix in left:
                problem = decision.take(fix)
                if problem:
                    refused[fix["id"]] = problem
                else:
                    accepted.append(fix)
            taken = len(left) - len(refused)
            left = [fix for fix in left if fix["id"] in refused]
            if not kind.passes or not taken:
                break
        if not accepted:
            return {"accepted": [], "refused": refused, "accept": None, "finished": False}
        now = utc_now_z()
        for fix in accepted:
            fix.update(status=ACCEPTED, decided_at=now)
        finished = decision.store(payload)
        ask = latest_of(payload, page_id, kind.name)
        entry = {"id": len(payload["accepts"]) + 1, "at": now, "page_id": page_id,
                 "ask": ask["ask"] if ask else None,
                 "fixes": [fix["id"] for fix in accepted], **finished.pop("record"),
                 **({"kind": kind.name} if kind.name != FIXES else {})}
        payload["accepts"].append(entry)
        write_fixes(self.path, payload)
        ids = entry["fixes"]
        self.logger.info(f"Accepted {kind.plural} {ids} of {page_id} (accept {entry['id']}); "
                         f"not applied: {refused}; backups {entry['backups']}")
        return {"accepted": ids, "refused": refused, "accept": entry["id"], **finished}

    def reject(self, page_id: str, fix_ids: Sequence[str] | None = None,
               digest: str | None = None, group: str | None = None) -> dict[str, Any]:
        """Reject proposals (see the module docstring); returns ``{rejected, finished}``."""
        with file_locks(*self.locked):
            wiki = self.files.load()
            payload = read_fixes(self.path)
            self._check(wiki, payload, page_id, digest)
            chosen = self._chosen(payload, page_id, fix_ids, group=group)
            now = utc_now_z()
            for fix in chosen:
                fix.update(status=REJECTED, decided_at=now)
            finished = self.kind.rejected(self.files, wiki, payload, page_id, chosen)
            write_fixes(self.path, payload)
        self.logger.info(f"Rejected {self.kind.plural} {[fix['id'] for fix in chosen]} of "
                         f"{page_id}")
        return {"rejected": [fix["id"] for fix in chosen], **finished}

    def undo(self, accept_id: int) -> dict[str, Any]:
        """Undo the accept ``accept_id`` (see the module docstring); returns its record."""
        with file_locks(*self.locked):
            payload = read_fixes(self.path)
            entry = last_accept(payload)
            if entry is None or entry["id"] != accept_id:
                raise FixRefused("Only the last accept that is not undone can be undone"
                                 + (f" (accept {entry['id']} of {entry['at']})." if entry
                                    else "; there is none."))
            kind, page_id = entry.get("kind", FIXES), entry["page_id"]
            ask = latest_of(payload, page_id, kind)
            if entry.get("ask") is not None and ask is not None and ask["ask"] != entry["ask"]:
                raise FixRefused(f"The page {page_id} was asked again since the accept (its "
                                 f"{PLURALS[kind]} are newer), so the accept cannot be undone.")
            changed = changed_since(entry)
            if changed:
                raise FixRefused(f"{changed} since the accept, so it cannot be undone; its "
                                 f"backups are listed in {Path(self.path).name}.")
            restore_written(entry)
            now = utc_now_z()
            for fix in page_proposals(payload, page_id, kind):
                if fix["id"] not in entry["fixes"]:
                    continue
                if kind == EDITOR:
                    fix.update(status=UNDONE, undone_at=now)
                    continue
                fix.update(status=PROPOSED, decided_at=None, **fix.pop(MODEL, {}))
                fix.pop(MADE, None)
                fix.pop(ACCEPTED_FROM, None)
            entry["undone"] = now
            write_fixes(self.path, payload)
        self.logger.info(f"Undid accept {accept_id}: {PLURALS[kind]} {entry['fixes']} of "
                         f"{page_id} are " + ("undone" if kind == EDITOR else "proposed again"))
        return entry
