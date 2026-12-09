"""The owner's decisions on the fixes the update call proposed: accept, reject, undo the last
accept (task 98, part D). The Outline tool of the review site calls these; no model is called.

Every decision takes the cross-process locks of the files it may write (the pages, their
edited copy, the fixes file) and works on the files as they are then:

- ``accept(page_id, fix_ids)`` applies the fixes in order to the EFFECTIVE page (the owner's
  edited copy when there is one) after what needs no model (``fixes.base_page``: the marks of
  claims that are no longer the page's taken out). A fix that does not fit the page as it is
  now or brings a new problem to step 8's checks (``fixes.checked``) is not applied; it stays
  proposed and the answer says why. The page is stored as a move stores it
  (``PagesRun.fixed``: front matter built in code, the summary from the opening paragraph,
  ``language_edits`` kept so proofreading reads only the changed sentences) with a backup of
  each file; the accept is recorded for its undo.
- ``reject(page_id, fix_ids)`` marks the fixes rejected; the page is not written, unless that
  decided its last fix.
- When every fix of the page's latest ask is decided, the page is stored with its stored state
  advanced by what that ask covered and still holds (``fixes_file.finished_state``; a move made
  since keeps what it stored), so step 8 keeps it and the mover and step 10 see a current
  page; a new claim that only rejected fixes accounted for is left out with the editor's reason
  (``fixes_file.finished_parts``). A page that left the plan or has no claims any more stores
  nothing: its fixes are only marked rejected.
- ``undo(accept_id)`` puts the pages' files of the LAST accept that is not undone back exactly
  as they were before it, only when nothing changed them since and the page was not asked
  again since, and sets its fixes back to proposed.

``fix_ids`` ``None``: every still-proposed fix of the page. ``digest``: the page's
``page_digest`` as the owner's screen showed it; a decision whose page or fixes changed since
is refused, so a decision made on an old screen is never applied to a changed page.
``FixRefused`` (nothing written) says in English why a decision cannot be made.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any

from step_8_write_pages.fixes import PageParts, base_page, checked
from step_8_write_pages.fixes_file import (
    ACCEPTED,
    PROPOSED,
    REJECTED,
    STATE_KEYS,
    finished_parts,
    finished_state,
    latest_ask,
    page_fixes,
    read_fixes,
    write_fixes,
)
from step_8_write_pages.jobs import Job
from step_8_write_pages.run import PagesRun
from step_8_write_pages.section_move import SectionMover, Wiki
from step_8_write_pages.section_store import changed_since, restore_written, write_pages
from step_8_write_pages.writer import current_text
from utils.file_lock import file_lock
from utils.reconcile import fingerprint
from utils.timestamps import utc_now_z


class FixRefused(Exception):
    """The decision cannot be made now; ``args[0]`` says why in English. Nothing was written."""


def page_digest(page: Mapping[str, Any] | None, fixes: Sequence[Mapping[str, Any]]) -> str:
    """A fingerprint of what a decision on a page's fixes rests on: the effective page's body,
    points and left-out list, and each fix's id and status."""
    return fingerprint({
        "body": None if page is None else page["body_md"],
        "points": None if page is None else page.get("points"),
        "left_out": None if page is None else page.get("left_out"),
        "fixes": [[fix["id"], fix["status"]] for fix in fixes]})


class FixStore:
    """Decides fixes on the mover's files (``SectionMover``: the pages, the assignments, the
    moves log and the fixes file)."""

    def __init__(self, mover: SectionMover) -> None:
        self.mover = mover
        self.path = mover.fixes
        self.logger = mover.logger

    @contextmanager
    def _locked(self) -> Iterator[None]:
        files = (self.mover.pages.original, self.mover.pages.edited, self.path)
        with ExitStack() as stack:
            for path in sorted({path.resolve() for path in files}):
                stack.enter_context(file_lock(path))
            yield

    def _chosen(self, payload: dict[str, Any], page_id: str, fix_ids: Sequence[str] | None
                ) -> list[dict[str, Any]]:
        fixes = page_fixes(payload, page_id)
        if not fixes:
            raise FixRefused(f"The page {page_id} has no fixes.")
        if fix_ids is None:
            waiting = [fix for fix in fixes if fix["status"] == PROPOSED]
            if not waiting:
                raise FixRefused(f"No fix of the page {page_id} waits for a decision.")
            return waiting
        by_id = {fix["id"]: fix for fix in fixes}
        unknown = [fix_id for fix_id in fix_ids if fix_id not in by_id]
        if unknown:
            raise FixRefused(f"The page {page_id} has no fixes {', '.join(unknown)}.")
        decided = [fix_id for fix_id in fix_ids if by_id[fix_id]["status"] != PROPOSED]
        if decided:
            raise FixRefused(f"These fixes are already decided: {', '.join(decided)}.")
        return [by_id[fix_id] for fix_id in fix_ids]

    @staticmethod
    def _check(wiki: Wiki, payload: Mapping[str, Any], page_id: str, digest: str | None) -> None:
        if digest is not None and digest != page_digest(wiki.page(page_id),
                                                       page_fixes(payload, page_id)):
            raise FixRefused(f"The page {page_id} or its fixes changed since this screen was "
                             "loaded: look at them again.")

    def _page(self, wiki: Wiki, page_id: str) -> tuple[PagesRun, Job]:
        run, jobs = self.mover.runner(wiki, wiki.corpus)
        job = jobs.get(page_id)
        if job is None or job.source is None:
            raise FixRefused(f"The page {page_id} has no text or no claims now.")
        return run, job

    def accept(self, page_id: str, fix_ids: Sequence[str] | None = None,
               digest: str | None = None) -> dict[str, Any]:
        """Accept fixes (see the module docstring); returns ``{accepted, refused: {fix id:
        why}, accept: the accept's id or None, finished}``."""
        with self._locked():
            wiki = self.mover.load()
            payload = read_fixes(self.path)
            self._check(wiki, payload, page_id, digest)
            chosen = self._chosen(payload, page_id, fix_ids)
            run, job = self._page(wiki, page_id)
            parts = base_page(current_text(job.source), job.context).page
            accepted, refused = [], {}
            for fix in chosen:
                result = checked(parts, fix, job.context, wiki.corpus.plan)
                if result.acceptable:
                    parts = result.after
                    accepted.append(fix)
                else:
                    refused[fix["id"]] = result.problem
            if not accepted:
                return {"accepted": [], "refused": refused, "accept": None, "finished": False}
            now = utc_now_z()
            for fix in accepted:
                fix.update(status=ACCEPTED, decided_at=now)
            finished = self._store(wiki, payload, run, job, parts)
            ask = latest_ask(payload, page_id)
            entry = {"id": len(payload["accepts"]) + 1, "at": now, "page_id": page_id,
                     "ask": ask["ask"] if ask else None,
                     "fixes": [fix["id"] for fix in accepted], **finished.pop("record")}
            payload["accepts"].append(entry)
            write_fixes(self.path, payload)
        ids = entry["fixes"]
        self.logger.info(f"Accepted fixes {ids} of {page_id} (accept {entry['id']}); not "
                         f"applied: {refused}; backups {entry['backups']}")
        return {"accepted": ids, "refused": refused, "accept": entry["id"], **finished}

    def reject(self, page_id: str, fix_ids: Sequence[str] | None = None,
               digest: str | None = None) -> dict[str, Any]:
        """Reject fixes (see the module docstring); returns ``{rejected, finished}``."""
        with self._locked():
            wiki = self.mover.load()
            payload = read_fixes(self.path)
            self._check(wiki, payload, page_id, digest)
            chosen = self._chosen(payload, page_id, fix_ids)
            now = utc_now_z()
            for fix in chosen:
                fix.update(status=REJECTED, decided_at=now)
            finished = {"finished": False}
            gone = self.mover.runner(wiki, wiki.corpus)[1].get(page_id) is None
            if gone:  # the page left the plan or has no claims: nothing to store
                finished = {"finished": True}
            elif not any(fix["status"] == PROPOSED for fix in page_fixes(payload, page_id)):
                run, job = self._page(wiki, page_id)
                finished = self._store(wiki, payload, run, job,
                                       base_page(current_text(job.source), job.context).page)
                finished.pop("record")
            write_fixes(self.path, payload)
        self.logger.info(f"Rejected fixes {[fix['id'] for fix in chosen]} of {page_id}")
        return {"rejected": [fix["id"] for fix in chosen], **finished}

    def _store(self, wiki: Wiki, payload: dict[str, Any], run: PagesRun, job: Job,
               parts: PageParts) -> dict[str, Any]:
        """Write the page with ``parts``: with its stored state advanced by what its latest ask
        covered (``fixes_file.finished_state``) when no fix of that ask is proposed any more,
        else with its stored state as it is. Returns ``finished`` and the ``record`` (backups
        and written files) an undo needs."""
        page_id = job.page_id
        ask = latest_ask(payload, page_id)
        fixes = [fix for fix in page_fixes(payload, page_id) if ask and fix["ask"] == ask["ask"]]
        finished = ask is not None and not any(fix["status"] == PROPOSED for fix in fixes)
        stored = wiki.previous["metadata"]["pages"][page_id]
        state = {key: stored[key] for key in STATE_KEYS}
        if finished:
            parts = finished_parts(parts, fixes, job.context.main_ids)
            state = finished_state(state, job.state, ask, parts, job.context)
        record = {"ask": ask["ask"] if ask else None, "finished": finished,
                  "accepted": [fix["id"] for fix in fixes if fix["status"] == ACCEPTED]}
        item, stored_state = run.fixed(job, parts, state, record)
        backups, written = write_pages(wiki, self.mover.pages, {page_id: item},
                                       {page_id: stored_state})
        return {"finished": finished,
                "record": {"backups": {name: str(path) if path else None
                                       for name, path in backups.items()},
                           "written": written}}

    def last_accept(self) -> dict[str, Any] | None:
        """The last accept that is not undone (``None``: none)."""
        return next((entry for entry in reversed(read_fixes(self.path)["accepts"])
                     if not entry.get("undone")), None)

    def undo(self, accept_id: int) -> dict[str, Any]:
        """Undo the accept ``accept_id`` (see the module docstring); returns its record."""
        with self._locked():
            payload = read_fixes(self.path)
            entry = next((entry for entry in reversed(payload["accepts"])
                          if not entry.get("undone")), None)
            if entry is None or entry["id"] != accept_id:
                raise FixRefused("Only the last accept that is not undone can be undone"
                                 + (f" (accept {entry['id']} of {entry['at']})." if entry
                                    else "; there is none."))
            ask = latest_ask(payload, entry["page_id"])
            if entry.get("ask") is not None and ask is not None and ask["ask"] != entry["ask"]:
                raise FixRefused(f"The page {entry['page_id']} was asked again since the accept "
                                 "(its fixes are newer), so the accept cannot be undone.")
            changed = changed_since(entry)
            if changed:
                raise FixRefused(f"{changed} since the accept, so it cannot be undone; its "
                                 f"backups are listed in {Path(self.path).name}.")
            restore_written(entry)
            for fix in page_fixes(payload, entry["page_id"]):
                if fix["id"] in entry["fixes"]:
                    fix.update(status=PROPOSED, decided_at=None)
            entry["undone"] = utc_now_z()
            write_fixes(self.path, payload)
        self.logger.info(f"Undid accept {accept_id}: fixes {entry['fixes']} of "
                         f"{entry['page_id']} are proposed again")
        return entry
