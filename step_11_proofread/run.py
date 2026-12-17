"""Step 11: proofread the wiki's Hebrew after the placement check, once the owner's moves are made.

The order is the owner's (2026-11-13, with step 9's placement check of 2026-12-08): step 8
writes, step 9 checks which sections and paragraphs sit on the wrong page, the owner moves them
in the Outline tool (code moves the text, no model rewrites it); only then does the language
editor read the text, and step 12 publishes it. How it works, in plain words:

- Every planned page with text is read from the EFFECTIVE pages (the edited file when it
  exists, else step 8's file: ``step_9_review.inputs.effective_pages``). Its ``language_edits``
  record holds the fingerprints of the sentences that have been through the editor; every other
  sentence
  was never proofread (``step_11_proofread.proofreader.sentence_split``): text step 8 wrote or
  an update added, a sentence the owner typed by hand. A page with no such sentence is not
  sent.
- A sentence a still-proposed language edit stands in (the fixes file's ``language`` lists,
  ``page_engine.fixes.fixes_file``) is PENDING: it waits for the owner's decision, not for the
  editor. A page whose only never-proofread sentences are pending is not sent; its edits wait
  in the Proofreading tab (``waiting_for_language``).
- Every other page that has never-proofread text is sent, all in ONE batch (half price;
  ``--sync``: one call per page), to the editor (stage ``proofread``,
  ``step_11_proofread.proofreader``) with its proofread sentences frozen: an edit that touches
  one is dropped. So an update that added three sentences to a page pays for one call that may
  change only those three.
- The run APPLIES NOTHING (task 106, the owner, 2026-12-12: "I want to decide as well on
  proofreading edits"). The edits of the answer that pass the rules (``page_engine.fixes.
  language``) are stored as PROPOSALS in the fixes file, each its own; the owner accepts or
  rejects them in the review site's Proofreading tab (``review_tool.tools.proofreading``, task
  107: the mistakes at once, the rewordings one by one or rejected at once;
  ``page_engine.runs.language_store``). The page's
  text is not changed; its ``language_edits`` record says which sentences have been read
  (every sentence no proposed edit touches). A page sent again (new text arrived) drops its
  still-proposed edits first: the new request reads every unproofread sentence again.
- A page whose fixes wait for the owner (PROPOSED in the fixes file, ``page_engine.fixes.
  fixes_file``) is not sent: a language edit would change the text those fixes were written
  against, and the owner could no longer accept them. It is logged and counted
  (``waiting_for_fixes``) and proofread on a pass after its fixes are decided. The other way
  round, when step 8 or step 9 asks a page about its claims or a move, its still-proposed
  language edits are dropped (``fixes_file.record_ask``) and this step proposes again. A page
  whose refined sections (step 10) wait for the owner is not sent either, for the same reason
  (``waiting_for_refine``); when step 10 sends a page, its still-proposed language edits are
  dropped (``fixes_file.record_side``), and the sentences an accepted refined section wrote
  were never proofread.
- A failed call loses only its page: nothing is stored for it, and the next pass sends it
  again.
- The results go into the fixes file and the pages' EDITED file (created from step 8's file
  when the owner has none; the previous one backed up), under both files' locks, and only for
  pages that did not change while the editor read them. Step 8 decides by its inputs, which
  proofreading never touches, and step 9 by the claims a page cites, which it never changes
  either; an update starts from the proofread text and keeps the record.
- ``proofread.enabled: false``: the command does nothing.
- ``proofread.tighten.enabled: true`` (task 124; off by default, and then nothing of this
  runs): the same call also asks for TIGHTENING edits (``step_11_proofread.tighten``). A page is
  then due when it holds sentences that were never proofread OR never tightened
  (``tighten.untightened``). The kept tightening edits of each section are stored as one
  REFINED SECTION of the fixes file (``record_tightening``: ``record_side`` of the kind
  ``refine``, before the language edits, since a refine ask drops a page's still-proposed
  language edits), decided in the Outline's Refining view as step 10's are. The pass's result
  and record gain ``refined_sections``, its rows ``tighten`` ``{proposed, dropped}``, the
  estimate rows ``untightened_sentences``, and the pages whose refined sections wait
  (``waiting_for_tightening``) count in ``review_waiting``.

    python -m step_11_proofread.run [--estimate] [--only PAGE_ID ...] [--sync]

``--estimate``: the pages that would be sent and the characters of their prompts, and the pages
whose fixes or language edits wait; no call.
``--only``: these pages only. Output: the pages and the fixes file (above) and the pass's record
``proofread.json`` (``PROOFREAD_RECORD``) ``{pages: {page_id: {new_sentences, proposed,
dropped} | {new_sentences, failed}}, left: [page_id], metadata: {stage, model, batch, only,
pages_due, sent, failed, language_edits, pages_left, waiting_pages, config, git_commit,
generated_at, sources}}``: what the pass sent and proposed (``language_edits``: how many edits
it proposed), the pages still holding text the editor never read, and the pages whose
language edits wait for the owner. With nothing due and the record newer than every input,
nothing is written.

After a pass that ran (not ``--estimate``, not "nothing to proofread") the language asks it added
to the fixes file are appended to its record of each update (``PROOFREAD_ASKS_PATH``,
``page_engine.runs.ask_record``), with the date of the chat's latest message
(``step_4_entities.changes.chat_until_of``, found before any call; the pass fails there with a
clear error when it cannot). The Proofreading tab's "Changed by the last update" reads it.
"""

from __future__ import annotations

import argparse
import logging
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from page_engine.fixes.fixes_file import (
    LANGUAGE,
    REFINE,
    proposed,
    proposed_language,
    read_fixes,
    record_language,
    record_side,
    side_waiting,
    write_fixes,
)
from page_engine.fixes.language import PROOFREAD_CONFIG, pending
from page_engine.fixes.refine import units
from page_engine.model.checks import strip_definitions
from page_engine.model.inputs import Corpus, PageContext
from page_engine.runs.ask_record import AskRecord, recorded_asks
from page_engine.runs.language_store import stored_page
from step_4_entities.changes import chat_until_of
from step_5_same_complaint.claim_records import ClaimSources
from step_9_review.inputs import effective_pages
from step_11_proofread.proofreader import (
    Proofread,
    Proofreader,
    ProofreadJob,
    prompt_chars,
    proofread_job,
    sentence_split,
)
from step_11_proofread.tighten import TIGHTEN_CONFIG, tightened, untightened
from utils.config import LLM_CONFIG
from utils.file_lock import file_locks
from utils.json_io import read_json_if_present, write_json_file
from utils.llm_client import LLMClient
from utils.llm_client.ask import batch_route
from utils.logging_setup import git_commit, setup_step_logging
from utils.paths import (
    PAGE_FIXES_PATH,
    PROOFREAD_ASKS_PATH,
    PROOFREAD_RECORD,
    STEP_11,
    WIKI_PAGES,
    Artifact,
    resolve_threads_path,
)
from utils.reconcile import backup_file, guarded_write, not_older
from utils.timestamps import utc_now_z

MOVED = "the page changed while the editor read it; it is sent again on the next pass"


@dataclass(frozen=True)
class DuePage:
    """A page holding text that was never proofread, as the pass read it."""

    page_id: str
    page: dict[str, Any]
    context: PageContext
    new: int          # how many of its sentences were never proofread
    untightened: int = 0                # with tightening on: how many were never tightened
    seen: frozenset[str] | None = None  # with tightening on: the sentences tightened before

    @property
    def body(self) -> str:
        return strip_definitions(self.page["body_md"])

    def job(self, plan: Mapping[str, Any]) -> ProofreadJob:
        return proofread_job(self.page, self.context, plan, self.seen)


def unread(page: Mapping[str, Any], fixes: Mapping[str, Any], page_id: str) -> list[str]:
    """The page's sentences that were never proofread and that no still-proposed language
    edit waits on (``language.pending``)."""
    new = sentence_split(page)[1]
    body = strip_definitions(page["body_md"])
    waits = {body[start:end] for start, end in pending(body, proposed_language(fixes, page_id))}
    return [sentence for sentence in new if sentence not in waits]


class ProofreadPass:
    """One pass over the effective pages (see the module docstring); ``fixes``: the fixes
    file's payload; ``fixes_path``: the fixes file; ``tighten``: ``proofread.tighten.enabled``."""

    def __init__(self, corpus: Corpus, pages_artifact: Artifact, only: Collection[str] | None,
                 logger: logging.Logger, fixes: Mapping[str, Any], fixes_path: Path,
                 tighten: bool = False) -> None:
        self.corpus = corpus
        self.artifact = pages_artifact
        self.logger = logger
        self.fixes_path = fixes_path
        self.tighten = tighten
        payload, self.pages_path = effective_pages(pages_artifact)
        pages = payload.get("pages") or {}
        self.written = [pid for pid in corpus.plan["pages"] if pid in pages]
        unknown = sorted(set(only or ()) - set(self.written))
        if unknown:
            raise ValueError(f"--only {unknown}: not a written page of the plan; the pages are "
                             f"{self.written}")
        catalogue = corpus.catalogue()
        self.unproofread: list[str] = []  # every page holding text the editor never read
        self.due: list[DuePage] = []      # those this pass sends
        self.waiting: list[str] = []      # those left alone while their fixes wait
        self.refining: list[str] = []     # those left alone while their refined sections wait
        for page_id in self.written:
            loose = untightened(pages[page_id], fixes, page_id) if tighten else []
            if not unread(pages[page_id], fixes, page_id) and not loose:
                continue
            self.unproofread.append(page_id)
            if only is not None and page_id not in only:
                continue
            if proposed(fixes, page_id):
                logger.info(f"{page_id}: its fixes wait for the owner's decision; not proofread "
                            "until they are decided")
                self.waiting.append(page_id)
                continue
            if side_waiting(fixes, page_id, REFINE):
                logger.info(f"{page_id}: its refined sections (step 10) wait for the owner's "
                            "decision; not proofread until they are decided")
                self.refining.append(page_id)
                continue
            context = corpus.context(page_id, catalogue)
            if context is None:
                logger.warning(f"{page_id}: no claims on this page any more (run step 8); "
                               "not proofread")
                continue
            new = len(sentence_split(pages[page_id])[1])
            seen = tightened(pages[page_id], fixes, page_id) if tighten else None
            self.due.append(DuePage(page_id, pages[page_id], context, new, len(loose), seen))

    @property
    def sources(self) -> tuple[Path, ...]:
        return (*self.corpus.sources.values(), self.pages_path)

    def language_waiting(self, fixes: Mapping[str, Any]) -> list[str]:
        """The written pages whose language edits wait for the owner."""
        return [page_id for page_id in self.written if proposed_language(fixes, page_id)]

    def tightening_waiting(self, fixes: Mapping[str, Any]) -> list[str]:
        """The written pages whose refined sections wait for the owner."""
        return [page_id for page_id in self.written if side_waiting(fixes, page_id, REFINE)]

    def estimate(self) -> list[dict[str, Any]]:
        return [{"page": due.page_id, "chars": prompt_chars(len(due.body), self.tighten),
                 "new_sentences": due.new,
                 **({"untightened_sentences": due.untightened} if self.tighten else {})}
                for due in self.due]

    def send(self, proofreader: Proofreader) -> dict[str, Proofread]:
        return proofreader.run([due.job(self.corpus.plan) for due in self.due])

    def save(self, outcomes: Mapping[str, Proofread]) -> tuple[list[str], list[str], Path | None]:
        """Store the proposals in the fixes file and the records in the pages' edited file;
        returns the pages saved, those that changed meanwhile (left for the next pass) and
        the backup of the edited file."""
        read = {due.page_id: due for due in self.due}
        good = {pid: outcome for pid, outcome in outcomes.items() if not outcome.failed}
        if not good:
            return [], [], None
        artifact = self.artifact
        with file_locks(self.fixes_path, artifact.edited):
            payload = read_json_if_present(artifact.edited) or read_json_if_present(artifact.original)
            fixes = read_fixes(self.fixes_path)
            saved, moved = [], []
            for page_id, outcome in good.items():
                due = read[page_id]
                if payload["pages"].get(page_id) != due.page:
                    self.logger.warning(f"{page_id}: {MOVED}")
                    moved.append(page_id)
                    continue
                record = outcome.language_edits
                payload["pages"][page_id] = stored_page(due.page, due.body, record, due.context,
                                                        self.corpus)
                if outcome.tightened is not None:
                    record_tightening(fixes, due, outcome)
                ask = {"at": utc_now_z(), "model": record["model"], "new_sentences": due.new,
                       "dropped": record["dropped"]}
                record_language(fixes, page_id, ask, outcome.proposals)
                saved.append(page_id)
            backup = backup_file(artifact.edited) if saved else None
            if saved:
                write_fixes(self.fixes_path, fixes)
                write_json_file(payload, artifact.edited)
        return saved, moved, backup


def record_tightening(fixes: dict[str, Any], due: DuePage, outcome: Proofread) -> None:
    """Store the page's tightening proposals as refined sections with their ask, when the
    model gave any tightening edit (before its language edits: a refine ask drops the page's
    still-proposed language edits)."""
    found = outcome.tightened
    if not found.proposals and not found.dropped:
        return
    sections = len(units(due.body))
    ask = {"at": utc_now_z(), "model": outcome.language_edits["model"], "sections": sections,
           "unchanged": sections - len(found.proposals),
           "words": {"now": found.words["now"], "target": found.words["after"]},
           "dropped_language": len(proposed_language(fixes, due.page_id)),
           "odd": ([f"tightening edits dropped by code: {dict(found.dropped)}"]
                   if found.dropped else []),
           "dropped": dict(found.dropped)}
    record_side(fixes, due.page_id, REFINE, ask, found.proposals)


def _page_rows(due: Sequence[DuePage], outcomes: Mapping[str, Proofread],
               moved: Collection[str]) -> dict[str, dict[str, Any]]:
    rows = {}
    for page in due:
        outcome = outcomes.get(page.page_id)
        record = outcome.language_edits if outcome is not None else {}
        row: dict[str, Any] = {"new_sentences": page.new}
        if "failed" in record:
            row["failed"] = record["failed"]
        elif page.page_id in moved:
            row["failed"] = MOVED
        else:
            row.update(proposed=len(outcome.proposals) if outcome else 0,
                       dropped=record.get("dropped", {}))
            if outcome is not None and outcome.tightened is not None:
                row["tighten"] = {"proposed": len(outcome.tightened.proposals),
                                  "dropped": dict(outcome.tightened.dropped)}
        rows[page.page_id] = row
    return rows


def run(
    *,
    pages_artifact: Artifact = WIKI_PAGES,
    record_path: Path = PROOFREAD_RECORD,
    fixes_path: Path = PAGE_FIXES_PATH,
    sources: ClaimSources = ClaimSources(),
    plan_path: Path | None = None,
    assignments_path: Path | None = None,
    only: Collection[str] | None = None,
    estimate: bool = False,
    use_batch: bool = True,
    llm: LLMClient | None = None,
    threads_path: Path | None = None,
    asks_path: Path = PROOFREAD_ASKS_PATH,
) -> dict[str, Any]:
    """Propose language edits for every page holding text that was never proofread; see the
    module docstring.

    Inputs default to the effective pages, plan and assignments; ``sources``: the files the
    claim records are joined from (default: the effective claims and entities and the audit).
    ``estimate``: no call, nothing written; returns ``estimate`` (``page``, ``chars`` of the
    prompt, ``new_sentences``) and ``calls``. ``fixes_path``: the fixes file (a page with
    fixes or refined sections PROPOSED there is left alone; the proposals go there).
    ``only``: page ids (an unknown one raises ``ValueError``). ``use_batch=False`` (``--sync``): one call per page. ``llm``
    defaults to the ``proofread`` stage client. Returns ``pages_due`` (pages holding text the
    editor never read), ``waiting_for_fixes`` (those of them left alone while their fixes
    wait), ``waiting_for_refine`` (those left alone while their refined sections wait),
    ``waiting_for_language`` (the pages whose language edits wait for the owner) and
    ``review_waiting`` (how many: the update stops for them), ``calls``, ``batch``,
    ``proofread`` (pages saved), ``failed``, ``language_edits`` (edits proposed), ``left``,
    ``written`` and ``backup``. ``threads_path`` (default: the effective conversations) dates
    a pass's update before any call; ``asks_path``: the record of its asks of each update
    (``page_engine.runs.ask_record``).
    """
    logger = setup_step_logging(STEP_11)
    if not PROOFREAD_CONFIG["enabled"]:
        logger.info("Proofreading is off (proofread.enabled: false); nothing to do")
        return {"enabled": False, "calls": 0, "written": False}
    corpus = Corpus.load(sources, plan_path, assignments_path)
    tighten = TIGHTEN_CONFIG["enabled"]
    job = ProofreadPass(corpus, pages_artifact, only, logger, read_fixes(fixes_path), fixes_path,
                        tighten)
    stage = PROOFREAD_CONFIG["stage"]
    batch = batch_route(use_batch, llm, stage)
    result: dict[str, Any] = {"enabled": True, "pages_due": len(job.unproofread),
                              "waiting_for_fixes": job.waiting,
                              "waiting_for_refine": job.refining, "calls": len(job.due),
                              "batch": batch, **({"tighten": True} if tighten else {})}
    logger.info(f"{len(job.unproofread)} pages hold text that was never proofread"
                + (" or never tightened" if tighten else "") + f": "
                f"{job.unproofread}; this pass sends {len(job.due)}"
                + (f"; {len(job.waiting)} wait for the owner's decisions on their fixes: "
                   f"{job.waiting}" if job.waiting else "")
                + (f"; {len(job.refining)} wait for the owner's decisions on their refined "
                   f"sections: {job.refining}" if job.refining else ""))
    if estimate:
        rows = job.estimate()
        logger.info(f"Proofreading estimate: {len(rows)} calls, {sum(r['chars'] for r in rows)} "
                    f"prompt characters{' at the batch price' if batch else ''}")
        return {**result, **_waiting(job, fixes_path), "estimate": rows, "written": False}
    if not job.due and not_older(record_path, [p for p in job.sources if p.is_file()]):
        logger.info("Nothing to proofread and the record is current; no call, nothing written")
        return {**result, **_waiting(job, fixes_path), "proofread": 0, "failed": [],
                "language_edits": 0, "left": job.unproofread, "written": False, "backup": None}
    # Which update this pass belongs to, known before anything is asked.
    chat_until = chat_until_of(threads_path or resolve_threads_path(), "step 11")
    with recorded_asks(AskRecord(asks_path), chat_until, fixes_path, LANGUAGE):
        outcomes: dict[str, Proofread] = {}
        if job.due:
            llm = llm or LLMClient.for_stage(stage, logger=logger,
                                             max_tokens=PROOFREAD_CONFIG["max_output_tokens"])
            outcomes = job.send(Proofreader(llm, logger, batch=batch))
        saved, moved, backup = job.save(outcomes)
    failed = [pid for pid, outcome in outcomes.items() if outcome.failed] + moved
    edits = sum(len(outcomes[pid].proposals) for pid in saved)
    refined = ({"refined_sections": sum(len(outcomes[pid].tightened.proposals) for pid in saved)}
               if tighten else {})
    left = [pid for pid in job.unproofread if pid not in saved]
    waiting = _waiting(job, fixes_path)
    model = llm.model if llm is not None else LLM_CONFIG["stages"][stage]["model"]
    guarded_write(record_path, {
        "pages": _page_rows(job.due, outcomes, moved),
        "left": left,
        "metadata": {"stage": stage, "model": model, "batch": batch,
                     "only": sorted(only) if only is not None else None,
                     "pages_due": len(job.unproofread), "sent": len(job.due),
                     "failed": len(failed), "language_edits": edits, **refined,
                     "pages_left": len(left), "waiting_pages": waiting["review_waiting"],
                     "config": PROOFREAD_CONFIG, "git_commit": git_commit(),
                     "generated_at": utc_now_z(),
                     "sources": {"pages": str(job.pages_path)}},
    }, backup=False)
    logger.info(f"Proofread {len(saved)} of {len(job.due)} pages sent ({edits} language edits "
                + (f"and {refined['refined_sections']} refined sections " if tighten else "")
                + f"proposed; failed or left for the next pass: {failed}); pages backup {backup}; "
                f"{len(left)} pages still hold text that was never proofread: {left}; "
                f"{waiting['review_waiting']} pages wait for the owner's decisions on their "
                f"language edits: {waiting['waiting_for_language']}"
                + (f" or their refined sections: {waiting['waiting_for_tightening']}"
                   if tighten else ""))
    return {**result, **waiting, "proofread": len(saved), "failed": failed,
            "language_edits": edits, **refined, "left": left, "written": True,
            "backup": str(backup) if backup else None}


def _waiting(job: ProofreadPass, fixes_path: Path) -> dict[str, Any]:
    """The pages whose language edits wait for the owner (the fixes file as it is now) and,
    with tightening on, those whose refined sections wait (both stop the update)."""
    fixes = read_fixes(fixes_path)
    pages = job.language_waiting(fixes)
    if not job.tighten:
        return {"waiting_for_language": pages, "review_waiting": len(pages)}
    sections = job.tightening_waiting(fixes)
    return {"waiting_for_language": pages, "waiting_for_tightening": sections,
            "review_waiting": len(set(pages) | set(sections))}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Step 11: proofread the text that was never proofread (after the moves).")
    parser.add_argument("--estimate", action="store_true",
                        help="list the pages that would be sent; no call, nothing written")
    parser.add_argument("--only", nargs="+", metavar="PAGE_ID", help="proofread these pages only")
    parser.add_argument("--sync", action="store_true",
                        help="call the pages one by one instead of through the batch API")
    args = parser.parse_args(argv)
    run(estimate=args.estimate, only=args.only, use_batch=not args.sync)


if __name__ == "__main__":
    main()
