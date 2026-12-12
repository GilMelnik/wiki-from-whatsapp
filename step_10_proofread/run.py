"""Step 10: proofread the wiki's Hebrew after the placement check, once the owner's moves are made.

The order is the owner's (2026-11-13, with step 9's placement check of 2026-12-08): step 8
writes, step 9 checks which sections and paragraphs sit on the wrong page, the owner moves them
in the Outline tool (code moves the text, no model rewrites it); only then does the language
editor read the text, and step 11 publishes it. How it works, in plain words:

- Every planned page with text is read from the EFFECTIVE pages (the edited file when it
  exists, else step 8's file: ``step_9_review.inputs.effective_pages``). Its ``language_edits``
  record holds the fingerprints of the sentences that have been through the editor; every other
  sentence
  was never proofread (``step_10_proofread.proofreader.sentence_split``): text step 8 wrote or
  an update added, a sentence the owner typed by hand. A page with no such sentence is not
  sent.
- Every page that has one is sent, all in ONE batch (half price; ``--sync``: one call per
  page), to the editor (stage ``proofread``, ``step_10_proofread.proofreader``) with its
  proofread sentences frozen: an edit that touches one is dropped. So an update that added three
  sentences to a page pays for one call that may change only those three.
- A page whose fixes wait for the owner (PROPOSED in the fixes file, ``step_8_write_pages.
  fixes_file``) is not sent: a language edit would change the text those fixes were written
  against, and the owner could no longer accept them. It is logged and counted
  (``waiting_for_fixes``) and proofread on a pass after its fixes are decided.
- A page whose edits break a check keeps its body and is recorded as proofread with no edit
  applied, so it is not paid for again. A failed call loses only its page: nothing is stored
  for it, and the next pass sends it again.
- The results go into the pages' EDITED file (created from step 8's file when the owner has
  none; the previous one backed up), under the file's lock, and only for pages that did not
  change while the editor read them. Step 8 decides by its inputs, which proofreading never
  touches, and step 9 by the claims a page cites, which it never changes either; an update
  starts from the proofread text and keeps the record. A page's summary is
  always its lead (``step_8_write_pages.front_matter.lead_summary``) and its ``entities`` the
  names its text holds (``page_entities``): an edited page gets both again here, and step 8's
  next run copies them into the step's own file (no call).
- ``proofread.enabled: false``: the command does nothing.

    python -m step_10_proofread.run [--estimate] [--only PAGE_ID ...] [--sync]

``--estimate``: the pages that would be sent and the characters of their prompts, and the pages
whose fixes wait; no call.
``--only``: these pages only. Output: the pages (above) and the pass's record ``proofread.json``
(``PROOFREAD_RECORD``) ``{pages: {page_id: {new_sentences, applied, dropped, reverted?} |
{new_sentences, failed}}, left: [page_id], metadata: {stage, model, batch, only, pages_due,
sent, failed, language_edits, pages_left, config, git_commit, generated_at, sources}}``: what
the pass sent and did, and the pages still holding text that was never proofread. With nothing
due and the record newer than every input, nothing is written.
"""

from __future__ import annotations

import argparse
import logging
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from step_5_same_complaint.claim_records import ClaimSources
from step_8_write_pages.checks import strip_definitions
from step_8_write_pages.fixes_file import proposed, read_fixes
from step_8_write_pages.front_matter import lead_summary, page_entities
from step_8_write_pages.inputs import Corpus, PageContext
from step_9_review.inputs import batch_available, effective_pages
from step_10_proofread.proofreader import (
    PROOFREAD_CONFIG,
    Proofread,
    Proofreader,
    ProofreadJob,
    prompt_chars,
    proofread_job,
    sentence_split,
)
from utils.config import LLM_CONFIG
from utils.file_lock import file_lock
from utils.json_io import read_json_if_present, write_json_file
from utils.llm_client import LLMClient
from utils.logging_setup import git_commit, setup_step_logging
from utils.paths import PAGE_FIXES_PATH, PROOFREAD_RECORD, STEP_10, WIKI_PAGES, Artifact
from utils.reconcile import backup_file, guarded_write
from utils.timestamps import utc_now_z

MOVED = "the page changed while the editor read it; it is sent again on the next pass"


@dataclass(frozen=True)
class DuePage:
    """A page holding text that was never proofread, as the pass read it."""

    page_id: str
    page: dict[str, Any]
    context: PageContext
    done: list[str]   # its proofread sentences (frozen)
    new: int          # how many of its sentences were never proofread

    @property
    def body(self) -> str:
        return strip_definitions(self.page["body_md"])

    def job(self, plan: Mapping[str, Any]) -> ProofreadJob:
        text = {"body": self.body, "points": self.page.get("points") or [],
                "left_out": self.page.get("left_out") or []}
        return proofread_job(self.context, plan, text, self.done)


def proofread_page(due: DuePage, outcome: Proofread, corpus: Corpus) -> dict[str, Any]:
    """The page ``due`` read after a successful pass: the edited body (when an edit was
    applied, with the front matter's summary and entities taken again from it,
    ``step_8_write_pages.front_matter``) and the pass's ``language_edits`` record."""
    page = due.page
    out = {key: value for key, value in page.items()
           if key not in ("language_edits", "input_fingerprint")}
    if outcome.language_edits["applied"]:
        out["body_md"] = outcome.body
        front_matter = {**page["front_matter"], "summary": lead_summary(outcome.body, corpus.plan),
                        "entities": page_entities(due.context, corpus, outcome.body)}
        out["front_matter"] = {key: value for key, value in front_matter.items()
                               if key != "summary" or value}
    out["language_edits"] = dict(outcome.language_edits)
    if "input_fingerprint" in page:
        out["input_fingerprint"] = page["input_fingerprint"]
    return out


class ProofreadPass:
    """One pass over the effective pages (see the module docstring); ``fixes``: the fixes
    file's payload."""

    def __init__(self, corpus: Corpus, pages_artifact: Artifact, only: Collection[str] | None,
                 logger: logging.Logger, fixes: Mapping[str, Any]) -> None:
        self.corpus = corpus
        self.artifact = pages_artifact
        self.logger = logger
        payload, self.pages_path = effective_pages(pages_artifact)
        pages = payload.get("pages") or {}
        written = [pid for pid in corpus.plan["pages"] if pid in pages]
        unknown = sorted(set(only or ()) - set(written))
        if unknown:
            raise ValueError(f"--only {unknown}: not a written page of the plan; the pages are "
                             f"{written}")
        catalogue = corpus.catalogue()
        self.unproofread: list[str] = []  # every page holding never-proofread text
        self.due: list[DuePage] = []      # those this pass sends
        self.waiting: list[str] = []      # those left alone while their fixes wait
        for page_id in written:
            done, new = sentence_split(pages[page_id])
            if not new:
                continue
            self.unproofread.append(page_id)
            if only is not None and page_id not in only:
                continue
            if proposed(fixes, page_id):
                logger.info(f"{page_id}: its fixes wait for the owner's decision; not proofread "
                            "until they are decided")
                self.waiting.append(page_id)
                continue
            context = corpus.context(page_id, catalogue)
            if context is None:
                logger.warning(f"{page_id}: no claims on this page any more (run step 8); "
                               "not proofread")
                continue
            self.due.append(DuePage(page_id, pages[page_id], context, done, len(new)))

    @property
    def sources(self) -> tuple[Path, ...]:
        return (*self.corpus.sources.values(), self.pages_path)

    def estimate(self) -> list[dict[str, Any]]:
        return [{"page": due.page_id, "chars": prompt_chars(len(due.body)),
                 "new_sentences": due.new} for due in self.due]

    def send(self, proofreader: Proofreader) -> dict[str, Proofread]:
        return proofreader.run([due.job(self.corpus.plan) for due in self.due])

    def save(self, outcomes: Mapping[str, Proofread]) -> tuple[list[str], list[str], Path | None]:
        """Write the proofread pages into the edited file; returns the pages saved, those that
        changed meanwhile (left for the next pass) and the backup of the edited file."""
        read = {due.page_id: due for due in self.due}
        good = {pid: outcome for pid, outcome in outcomes.items() if not outcome.failed}
        if not good:
            return [], [], None
        artifact = self.artifact
        with file_lock(artifact.edited):
            payload = read_json_if_present(artifact.edited) or read_json_if_present(artifact.original)
            saved, moved = [], []
            for page_id, outcome in good.items():
                if payload["pages"].get(page_id) != read[page_id].page:
                    self.logger.warning(f"{page_id}: {MOVED}")
                    moved.append(page_id)
                    continue
                payload["pages"][page_id] = proofread_page(read[page_id], outcome, self.corpus)
                saved.append(page_id)
            backup = backup_file(artifact.edited) if saved else None
            if saved:
                write_json_file(payload, artifact.edited)
        return saved, moved, backup

    def current(self, record_path: Path) -> bool:
        """The record is not older than anything the pass reads."""
        newest = max(path.stat().st_mtime_ns for path in self.sources if path.is_file())
        return record_path.is_file() and record_path.stat().st_mtime_ns >= newest


def _page_rows(due: Sequence[DuePage], outcomes: Mapping[str, Proofread],
               moved: Collection[str]) -> dict[str, dict[str, Any]]:
    rows = {}
    for page in due:
        record = outcomes[page.page_id].language_edits if page.page_id in outcomes else {}
        row: dict[str, Any] = {"new_sentences": page.new}
        if "failed" in record:
            row["failed"] = record["failed"]
        elif page.page_id in moved:
            row["failed"] = MOVED
        else:
            row.update(applied=len(record.get("applied", [])), dropped=record.get("dropped", {}))
            if "reverted" in record:
                row["reverted"] = record["reverted"]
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
) -> dict[str, Any]:
    """Proofread every page holding text that was never proofread; see the module docstring.

    Inputs default to the effective pages, plan and assignments; ``sources``: the files the
    claim records are joined from (default: the effective claims and entities, the audit and
    the manual contradictions). ``estimate``: no call,
    nothing written; returns ``estimate`` (``page``, ``chars`` of the prompt, ``new_sentences``)
    and ``calls``. ``fixes_path``: the fixes file (a page with fixes PROPOSED there is left
    alone). ``only``: page ids (an unknown one raises ``ValueError``). ``use_batch=False``
    (``--sync``): one call per page. ``llm`` defaults to the ``proofread`` stage client.
    Returns ``pages_due`` (pages holding never-proofread text), ``waiting_for_fixes`` (those of
    them left alone while their fixes wait), ``calls``, ``batch``,
    ``proofread`` (pages saved), ``failed``, ``language_edits``, ``left``, ``written`` and
    ``backup``.
    """
    logger = setup_step_logging(STEP_10)
    if not PROOFREAD_CONFIG["enabled"]:
        logger.info("Proofreading is off (proofread.enabled: false); nothing to do")
        return {"enabled": False, "calls": 0, "written": False}
    corpus = Corpus.load(sources, plan_path, assignments_path)
    job = ProofreadPass(corpus, pages_artifact, only, logger, read_fixes(fixes_path))
    stage = PROOFREAD_CONFIG["stage"]
    batch = use_batch and (llm.supports_batch() if llm is not None else batch_available(stage))
    result: dict[str, Any] = {"enabled": True, "pages_due": len(job.unproofread),
                              "waiting_for_fixes": job.waiting, "calls": len(job.due),
                              "batch": batch}
    logger.info(f"{len(job.unproofread)} pages hold text that was never proofread: "
                f"{job.unproofread}; this pass sends {len(job.due)}"
                + (f"; {len(job.waiting)} wait for the owner's decisions on their fixes: "
                   f"{job.waiting}" if job.waiting else ""))
    if estimate:
        rows = job.estimate()
        logger.info(f"Proofreading estimate: {len(rows)} calls, {sum(r['chars'] for r in rows)} "
                    f"prompt characters{' at the batch price' if batch else ''}")
        return {**result, "estimate": rows, "written": False}
    if not job.due and job.current(record_path):
        logger.info("Nothing to proofread and the record is current; no call, nothing written")
        return {**result, "proofread": 0, "failed": [], "language_edits": 0,
                "left": job.unproofread, "written": False, "backup": None}
    outcomes: dict[str, Proofread] = {}
    if job.due:
        llm = llm or LLMClient.for_stage(stage, logger=logger,
                                         max_tokens=PROOFREAD_CONFIG["max_output_tokens"])
        outcomes = job.send(Proofreader(llm, logger, batch=batch))
    saved, moved, backup = job.save(outcomes)
    failed = [pid for pid, outcome in outcomes.items() if outcome.failed] + moved
    edits = sum(len(outcomes[pid].language_edits["applied"]) for pid in saved)
    left = [pid for pid in job.unproofread if pid not in saved]
    model = llm.model if llm is not None else LLM_CONFIG["stages"][stage]["model"]
    guarded_write(record_path, {
        "pages": _page_rows(job.due, outcomes, moved),
        "left": left,
        "metadata": {"stage": stage, "model": model, "batch": batch,
                     "only": sorted(only) if only is not None else None,
                     "pages_due": len(job.unproofread), "sent": len(job.due),
                     "failed": len(failed), "language_edits": edits, "pages_left": len(left),
                     "config": PROOFREAD_CONFIG, "git_commit": git_commit(),
                     "generated_at": utc_now_z(),
                     "sources": {"pages": str(job.pages_path)}},
    }, backup=False)
    logger.info(f"Proofread {len(saved)} of {len(job.due)} pages sent ({edits} language edits; "
                f"failed or left for the next pass: {failed}); pages backup {backup}; "
                f"{len(left)} pages still hold text that was never proofread: {left}")
    return {**result, "proofread": len(saved), "failed": failed, "language_edits": edits,
            "left": left, "written": True, "backup": str(backup) if backup else None}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Step 10: proofread the text that was never proofread (after the moves).")
    parser.add_argument("--estimate", action="store_true",
                        help="list the pages that would be sent; no call, nothing written")
    parser.add_argument("--only", nargs="+", metavar="PAGE_ID", help="proofread these pages only")
    parser.add_argument("--sync", action="store_true",
                        help="call the pages one by one instead of through the batch API")
    args = parser.parse_args(argv)
    run(estimate=args.estimate, only=args.only, use_batch=not args.sync)


if __name__ == "__main__":
    main()
