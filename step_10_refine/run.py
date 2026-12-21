"""Step 10: tighten the text, after step 9 and the owner's moves, before proofreading (step 11).

The owner (2026-12-15): make the text better by having it shorter, less repetitive and more
precise on what it says, loyal to the main ideas of the claims; leaving claims out is
legitimate; the marks stay, so every sentence can be traced to its claims; "I decide". Since
2026-12-18 (task 125) the model does it by SMALL EDITS, and step 11 proofreads the accepted
text. How it works, in plain words:

- WHICH PAGES. Every planned page with text, read from the EFFECTIVE pages (the owner's edited
  copy when there is one) as step 8's run sees them (``page_engine.runs.page_files``). A page
  is DUE when step 10 has never read it, or when at least ``refine.resend_new_share`` of its
  sentences are ones it has not read: the step's record (``REFINE_RECORD``) keeps the
  fingerprints of the sentences of each page as it was sent, and the sentences an accepted
  refined section wrote count as read (``read``), as do the sentences the owner typed in the
  review site's Editor (the page's saves in the fixes file, task 127b: the owner's text is
  final); a sentence whose marks alone a save changed keeps the state it had, and so does a
  sentence an accepted language edit of step 11 reworded (``carried``: a proofread sentence is
  the same sentence, so proofreading never makes a page due here). A page whose fixes wait for
  the owner (step 8 or 9) is not sent, nor one step 8 or step 9 has work on (it is not kept as
  it is): both are logged and counted. ``--only PAGE [PAGE…]`` sends exactly those pages when
  they have text, due or not.
- ONE REQUEST PER DUE PAGE (``step_10_refine.refiner``: the article alone, and the answer a list
  of tightening edits), all in ONE batch by default (half price; ``--sync``: one call per
  page), stage ``refine`` (``claude-opus-5-5`` at high effort).
- THE RUN APPLIES NOTHING. Code judges each edit alone and drops what breaks a rule, and the
  kept edits of each section become one PROPOSAL in the fixes file (the page's ``refine`` list,
  ``page_engine.fixes.fixes_file``; how: ``step_10_refine.tighten``), which the owner accepts,
  rejects or accepts in a reviewer's version (``page_engine.runs.refine_store``). An edit that
  touches only sentences read before (``read``) is dropped as ``tightened``, so a page sent
  again gets edits on its new sentences only; a page sent by ``--only`` that the rule does not
  make due is read whole. A page sent again drops its still-proposed refined sections first,
  and a page sent drops its still-proposed language edits (step 11 reads the changed sentences
  again). An answer that cannot be used loses only its page: nothing is stored for it, and the
  next run sends it again; so does a page that changed while the model read it.
- THE LOG, per page: the edits returned, kept and dropped by reason, the sections proposed,
  and the page's words now and once every proposal is applied; in all, the same sums, the
  tokens and the dollars the provider reported.
- ``--estimate`` makes no call: the due pages with why, the requests, their input tokens (by
  characters, ``refine.estimate.chars_per_token``) and the dollars as a range (output at
  ``refine.estimate.output_tokens_per_call`` low and high; the batch price on the batch route).

    python -m step_10_refine.run [--estimate] [--only PAGE_ID ...] [--sync]

Output: the fixes file (above) and the record ``refine.json`` (``REFINE_RECORD``) ``{pages:
{page_id: {read: [sentence fingerprint], ask, at, made: {proposal id: [sentence
fingerprint]}}}, last_run: {page_id: {why, ask?, proposals?, problems?, warnings?, edits?:
{returned, kept, dropped}, words?: {now, after}, usage, usd} | {why, failed, usage, usd}},
metadata: {stage, model, batch, only, pages_due, sent, failed, proposals, edits, words,
waiting_pages, usage, usd, config, git_commit, generated_at}}`` (``made``: the sentences each
proposal of the page's last ask writes, which count as read once it is accepted). With nothing
due and the record newer than every input, nothing is written. The update driver stops after
this step while refined sections wait for the owner (``review_waiting``).
"""

from __future__ import annotations

import argparse
import logging
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from page_engine.fixes.fix import PageParts, base_page
from page_engine.fixes.fixes_file import (
    ACCEPTED,
    EDITOR,
    MADE,
    REFINE,
    language_edits,
    proposed,
    proposed_language,
    read_fixes,
    record_side,
    side_proposals,
    side_waiting,
    write_fixes,
)
from page_engine.fixes.refine import units
from page_engine.model.checks import sentences
from page_engine.model.text import current_text
from page_engine.runs.page_files import PageFiles, Wiki
from page_engine.runs.planner import KEEP
from step_10_refine.refiner import (
    REFINE_CONFIG,
    Asked,
    Refiner,
    RefineJob,
    usable,
    usage_totals,
)
from step_10_refine.tighten import Tightened, Tightening
from utils.config import LLM_CONFIG
from utils.file_lock import file_locks
from utils.json_io import read_json_if_present
from utils.llm_client import LLMClient
from utils.llm_client.ask import batch_route
from utils.logging_setup import git_commit, setup_step_logging
from utils.model_prices import usage_usd, usd
from utils.paths import REFINE_RECORD, STEP_10
from utils.reconcile import fingerprint, guarded_write, not_older
from utils.timestamps import utc_now_z

ESTIMATE = REFINE_CONFIG["estimate"]
MOVED = "the page changed while the model read it; it is sent again next time"
NO_ANSWER = "no usable answer (the call failed, was refused or was cut off; see the LLM log)"


@dataclass(frozen=True)
class DuePage:
    """A page this run sends: what step 8's run holds for it, the page the request shows
    (after what needs no model), why it is due, its sentences' fingerprints and those of the
    sentences that have been through tightening (``seen``: ``read``; none for a page sent by
    ``--only`` that the rule does not make due)."""

    job: RefineJob
    source: dict[str, Any]
    parts: PageParts
    why: str
    prints: list[str]
    seen: frozenset[str]


def prints_of(body: str) -> list[str]:
    """The fingerprints of the sentences of ``body``, in order."""
    return [fingerprint(sentence) for sentence in sentences(body)]


def made(fixes: Mapping[str, Any], page_id: str, known: Mapping[str, Any]) -> set[str]:
    """The fingerprints of the sentences the page's accepted refined sections wrote: as the
    record keeps them (``known``: the page's entry) for a section of the edit form; for one
    the record does not name (an older section, one edit that is the whole section), the
    sentences of its new text; and those the owner's saves in the Editor wrote (each save
    keeps them, ``fixes_file`` ``editor``)."""
    kept = known.get("made") or {}
    found: set[str] = {sentence for save in side_proposals(fixes, page_id, EDITOR)
                       if save["status"] == ACCEPTED for sentence in save["sentences"]}
    for proposal in side_proposals(fixes, page_id, REFINE):
        if proposal["status"] != ACCEPTED:
            continue
        if proposal["id"] in kept:
            found.update(kept[proposal["id"]])
        else:
            found.update(prints_of("\n\n".join(edit["new"] for edit in proposal["edits"])))
    return found


def carried(fixes: Mapping[str, Any], page_id: str) -> list[tuple[frozenset[str], frozenset[str]]]:
    """What changed sentences of the page without writing new text, each as (the sentences
    before, the sentences after), by fingerprint: an owner's save that only took a mark out of
    a sentence or put one back in (the save's ``marked``), and an accepted language edit of
    step 11 (the sentences it stood in when step 11 read the page, and those its accept made:
    ``fixes_file.MADE``)."""
    pairs = [(frozenset((was,)), frozenset((now,)))
             for save in side_proposals(fixes, page_id, EDITOR) if save["status"] == ACCEPTED
             for was, now in save["marked"]]
    return pairs + [(frozenset(edit.get("sentences") or ()), frozenset(edit.get(MADE) or ()))
                    for edit in language_edits(fixes, page_id) if edit["status"] == ACCEPTED]


def read(fixes: Mapping[str, Any], page_id: str, known: Mapping[str, Any]) -> frozenset[str]:
    """The sentences of the page that have been through tightening: those step 10 read when it
    last sent the page, and those its accepted refined sections and the owner's saves wrote
    (``made``; ``known``: the page's entry of the record); a sentence that changed without
    new text (``carried``: a mark a save took out or put back, a language edit of step 11)
    keeps the state it had: it counts when every sentence it was made from counts, whatever
    the order the changes were made in."""
    found = set(known["read"]) | made(fixes, page_id, known)
    pairs = carried(fixes, page_id)
    grew = True
    while grew:
        grew = False
        for was, now in pairs:
            if was and was <= found and not now <= found:
                found |= now
                grew = True
    return frozenset(found)


class RefinePass:
    """Which pages one run sends (see the module docstring)."""

    def __init__(self, files: PageFiles, wiki: Wiki, record: Mapping[str, Any],
                 only: Collection[str] | None, logger: logging.Logger) -> None:
        self.files, self.wiki, self.logger = files, wiki, logger
        jobs = files.runner(wiki, wiki.corpus)[1]
        written = [pid for pid in wiki.corpus.plan["pages"]
                   if pid in jobs and jobs[pid].source is not None]
        unknown = sorted(set(only or ()) - set(written))
        if unknown:
            raise ValueError(f"--only {unknown}: not a page of the plan with text; the pages "
                             f"are {written}")
        known = record.get("pages") or {}
        self.pages_due: list[str] = []      # every page due by the rule
        self.due: list[DuePage] = []        # those this run sends
        self.waiting: list[str] = []        # left alone while their fixes wait
        self.not_current: list[str] = []    # left alone while step 8 or 9 has work on them
        self.made: dict[str, dict[str, list[str]]] = {}  # by page saved: what each proposal writes
        for page_id in written:
            job = jobs[page_id]
            if proposed(wiki.fixes, page_id):
                logger.info(f"{page_id}: its fixes wait for the owner's decision; not refined "
                            "until they are decided")
                self.waiting.append(page_id)
                continue
            if job.mode != KEEP:
                logger.info(f"{page_id}: step 8 or step 9 has work on it ({job.mode}); not "
                            "refined until it is done")
                self.not_current.append(page_id)
                continue
            parts = base_page(current_text(job.source), job.context).page
            prints = prints_of(parts.body)
            seen = read(wiki.fixes, page_id, known[page_id]) if page_id in known else frozenset()
            why = self._why(page_id, prints, page_id in known, seen)
            if only is not None:
                if page_id not in only:
                    continue
                if why is None:
                    why, seen = "asked for (--only)", frozenset()
            if why is not None:
                self.due.append(DuePage(RefineJob(page_id, job.context, parts.body),
                                        job.source, parts, why, prints, seen))

    def _why(self, page_id: str, prints: Sequence[str], known: bool, seen: Collection[str]
             ) -> str | None:
        """Why the page is due by the rule (``None``: it is not); ``known``: whether the
        record holds the page."""
        if not known:
            self.pages_due.append(page_id)
            return "never refined"
        new = sum(1 for sentence in prints if sentence not in seen)
        if not prints or new / len(prints) < REFINE_CONFIG["resend_new_share"]:
            return None
        self.pages_due.append(page_id)
        return f"{new} of its {len(prints)} sentences were never refined"

    @property
    def sources(self) -> list[Path]:
        """The files whose change makes the record out of date."""
        return [path for path in (*self.wiki.corpus.sources.values(), self.files.pages.original,
                                  self.files.pages.edited, self.files.fixes) if path.is_file()]

    def estimate(self) -> list[dict[str, Any]]:
        """The due pages, why each is due, its words and its request's input tokens."""
        return [{"page": due.job.page_id, "why": due.why, "words": due.job.words,
                 "input_tokens": round(due.job.prompt_chars() / ESTIMATE["chars_per_token"])}
                for due in self.due]

    def save(self, outcomes: Mapping[str, Asked], model: str
             ) -> tuple[dict[str, dict[str, Any]], list[str]]:
        """Store the proposals of the usable answers in the fixes file; returns a row per page
        saved and the pages that changed meanwhile."""
        files, plan = self.files, self.wiki.corpus.plan
        saved, moved = {}, []
        with file_locks(files.pages.original, files.pages.edited, files.fixes):
            pages = (read_json_if_present(files.pages.edited)
                     or read_json_if_present(files.pages.original) or {}).get("pages") or {}
            fixes = read_fixes(files.fixes)
            for due in self.due:
                page_id = due.job.page_id
                if not usable(outcomes[page_id].answer):
                    continue
                if pages.get(page_id) != due.source:
                    self.logger.warning(f"{page_id}: {MOVED}")
                    moved.append(page_id)
                    continue
                found = Tightening(due.parts, due.job.context, plan, due.seen).judged(
                    outcomes[page_id].answer["edits"])
                saved[page_id] = self._stored(fixes, due, found, model)
            if saved:
                write_fixes(files.fixes, fixes)
        return saved, moved

    def _stored(self, fixes: dict[str, Any], due: DuePage, found: Tightened, model: str
                ) -> dict[str, Any]:
        """Store one page's proposals with their ask; its row of the run (logged)."""
        page_id = due.job.page_id
        sections = len(units(due.job.body))
        edits = {"returned": found.returned, "kept": found.kept, "dropped": dict(found.dropped)}
        record_side(fixes, page_id, REFINE, {
            "at": utc_now_z(), "model": model, "sections": sections,
            "unchanged": sections - len(found.proposals),
            "words": {"now": found.words["now"], "target": found.words["after"]},
            "dropped_language": len(proposed_language(fixes, page_id)),
            "odd": ([f"tightening edits dropped by code: {edits['dropped']}"]
                    if found.dropped else []),
            **edits}, found.proposals)
        number = len(fixes["pages"][page_id][REFINE]["asks"])
        stored = [item for item in side_proposals(fixes, page_id, REFINE) if item["ask"] == number]
        row = {"ask": number, "proposals": len(found.proposals),
               "problems": sum(1 for item in found.proposals if item["problem"]),
               "warnings": sum(len(item["warnings"]) for item in found.proposals),
               "edits": edits, "words": found.words}
        self.made[page_id] = {item["id"]: found.made[item["section"]] for item in stored}
        now, after = found.words["now"], found.words["after"]
        self.logger.info(f"refine:{page_id}: {found.returned} edits returned, {found.kept} kept, "
                         f"dropped {edits['dropped']}; {row['proposals']} sections proposed "
                         f"({row['problems']} cannot be accepted as they are, {row['warnings']} "
                         f"warnings); {now} words now, {after} once every proposal is applied "
                         f"({shorter(now, after)} shorter)")
        return row


def shorter(now: int, after: int) -> str:
    """How much shorter ``after`` words are than ``now``, in percent."""
    return f"{(now - after) / now:.0%}" if now else "0%"


def _estimate_usd(model: str, tokens: int, calls: int, batch: bool) -> list[float]:
    """The price of ``calls`` requests of ``tokens`` input tokens in all, low and high."""
    output = ESTIMATE["output_tokens_per_call"]
    return [round(usd(model, tokens, calls * output[end], batch=batch), 4)
            for end in ("low", "high")]


def _waiting(fixes_path: Path, written: Sequence[str]) -> dict[str, Any]:
    """The pages whose refined sections wait for the owner (the fixes file as it is now)."""
    fixes = read_fixes(fixes_path)
    pages = [page_id for page_id in written if side_waiting(fixes, page_id, REFINE)]
    return {"waiting_for_owner": pages, "review_waiting": len(pages)}


def _rows(job: RefinePass, outcomes: Mapping[str, Asked], saved: Mapping[str, Any],
          moved: Collection[str], model: str, batch: bool) -> dict[str, dict[str, Any]]:
    """What the run did per page sent, with the usage and dollars the provider reported."""
    rows = {}
    for due in job.due:
        page_id = due.job.page_id
        asked = outcomes.get(page_id, Asked(None))
        row: dict[str, Any] = {"why": due.why, "usage": usage_totals(asked.usage),
                               "usd": round(usage_usd(model, asked.usage, batch=batch), 4)}
        if page_id in saved:
            row.update(saved[page_id])
        else:
            row["failed"] = MOVED if page_id in moved else asked.error or NO_ANSWER
        rows[page_id] = row
    return rows


def _record(job: RefinePass, previous: Mapping[str, Any], saved: Mapping[str, Any]
            ) -> dict[str, Any]:
    """The record's pages: what the run read of each page it saved, the others as they were."""
    pages = dict(previous.get("pages") or {})
    for due in job.due:
        if due.job.page_id in saved:
            page_id = due.job.page_id
            pages[page_id] = {"read": due.prints, "ask": saved[page_id]["ask"],
                              "at": utc_now_z(), "made": job.made[page_id]}
    return pages


def _totals(rows: Sequence[Mapping[str, Any]]) -> tuple[dict[str, Any], dict[str, int]]:
    """The edits (returned, kept, dropped by reason) and the words (now, after) of the pages
    saved (their rows), summed."""
    edits = {key: sum(row["edits"][key] for row in rows) for key in ("returned", "kept")}
    edits["dropped"] = dict(sum((Counter(row["edits"]["dropped"]) for row in rows), Counter()))
    return edits, {key: sum(row["words"][key] for row in rows) for key in ("now", "after")}


def run(
    *,
    files: PageFiles | None = None,
    record_path: Path = REFINE_RECORD,
    only: Collection[str] | None = None,
    estimate: bool = False,
    use_batch: bool = True,
    llm: LLMClient | None = None,
) -> dict[str, Any]:
    """Propose the tightened sections of every due page; see the module docstring.

    ``files``: the pages and the files around them (default: the pipeline's,
    ``page_engine.runs.page_files.PageFiles``); ``record_path``: the step's record. ``only``:
    page ids (one that is no page of the plan with text raises ``ValueError``).
    ``estimate``: no call, nothing written; returns ``estimate`` (per page: ``page``, ``why``,
    ``words``, ``input_tokens``), ``input_tokens`` and ``usd`` (``[low, high]``).
    ``use_batch=False`` (``--sync``): one call per page. ``llm`` defaults to the ``refine``
    stage client. Returns ``pages_due`` (due by the rule), ``waiting_for_fixes``,
    ``not_current``, ``calls``, ``batch``, ``refined`` (pages saved), ``proposals``,
    ``failed``, ``usage`` and ``usd`` (as reported), ``written``, and the pages whose refined
    sections wait for the owner (``waiting_for_owner``, ``review_waiting``: the update stops for
    them).
    """
    logger = setup_step_logging(STEP_10)
    files = files or PageFiles(logger=logger)
    wiki = files.load()
    previous = read_json_if_present(record_path) or {}
    job = RefinePass(files, wiki, previous, only, logger)
    stage = REFINE_CONFIG["stage"]
    batch = batch_route(use_batch, llm, stage)
    model = llm.model if llm is not None else LLM_CONFIG["stages"][stage]["model"]
    written = [page_id for page_id in wiki.corpus.plan["pages"] if wiki.page(page_id)]
    result: dict[str, Any] = {"pages_due": job.pages_due, "waiting_for_fixes": job.waiting,
                              "not_current": job.not_current, "calls": len(job.due),
                              "batch": batch}
    logger.info(f"{len(job.pages_due)} pages are due for refining: {job.pages_due}; this run "
                f"sends {len(job.due)}: {[due.job.page_id for due in job.due]}"
                + (f"; {len(job.waiting)} wait for the owner's decisions on their fixes: "
                   f"{job.waiting}" if job.waiting else "")
                + (f"; step 8 or 9 has work on {job.not_current}" if job.not_current else ""))
    if estimate:
        rows = job.estimate()
        tokens = sum(row["input_tokens"] for row in rows)
        cost = _estimate_usd(model, tokens, len(rows), batch)
        for row in rows:
            logger.info(f"  {row['page']}: {row['why']}; {row['words']} words, about "
                        f"{row['input_tokens']} input tokens")
        logger.info(f"Refining estimate: {len(rows)} requests, about {tokens} input tokens, "
                    f"${cost[0]:.2f} to ${cost[1]:.2f}{' at the batch price' if batch else ''}")
        return {**result, **_waiting(files.fixes, written), "estimate": rows,
                "input_tokens": tokens, "usd": cost, "written": False}
    if not job.due and not_older(record_path, job.sources):
        logger.info("Nothing to refine and the record is current; no call, nothing written")
        return {**result, **_waiting(files.fixes, written), "refined": 0, "proposals": 0,
                "failed": [], "usage": usage_totals([]), "usd": 0.0, "written": False}
    outcomes: dict[str, Asked] = {}
    if job.due:
        llm = llm or LLMClient.for_stage(stage, logger=logger,
                                         max_tokens=REFINE_CONFIG["max_output_tokens"])
        usd(llm.model, 0)  # a model with no price fails here, before anything is paid for
        model = llm.model
        outcomes = Refiner(llm, logger, batch=batch).run([due.job for due in job.due])
    saved, moved = job.save(outcomes, model)
    rows = _rows(job, outcomes, saved, moved, model, batch)
    failed = [page_id for page_id, row in rows.items() if "failed" in row]
    usage = [entry for asked in outcomes.values() for entry in asked.usage]
    spent = round(usage_usd(model, usage, batch=batch), 4)
    waiting = _waiting(files.fixes, written)
    proposals = sum(row["proposals"] for row in saved.values())
    edits, words = _totals(list(saved.values()))
    guarded_write(record_path, {
        "pages": _record(job, previous, saved),
        "last_run": rows,
        "metadata": {"stage": stage, "model": model, "batch": batch,
                     "only": sorted(only) if only is not None else None,
                     "pages_due": len(job.pages_due), "sent": len(job.due),
                     "failed": len(failed), "proposals": proposals, "edits": edits,
                     "words": words,
                     "waiting_pages": waiting["review_waiting"], "usage": usage_totals(usage),
                     "usd": spent, "config": REFINE_CONFIG, "git_commit": git_commit(),
                     "generated_at": utc_now_z()},
    }, backup=False)
    for page_id, row in rows.items():
        logger.info(f"  {page_id}: {row['usage']} tokens, ${row['usd']:.4f}"
                    + (f"; failed: {row['failed']}" if "failed" in row else ""))
    logger.info(f"Tightened {len(saved)} of {len(job.due)} pages sent: {edits['returned']} "
                f"edits returned, {edits['kept']} kept, dropped {edits['dropped']}; {proposals} "
                f"sections proposed; {words['now']} words now, {words['after']} once every "
                f"proposal is applied ({shorter(words['now'], words['after'])} shorter); failed "
                f"or left for the next run: {failed}; reported usage "
                f"{usage_totals(usage)}, ${spent:.2f}; {waiting['review_waiting']} pages wait "
                f"for the owner's decisions on their refined sections: "
                f"{waiting['waiting_for_owner']}")
    return {**result, **waiting, "refined": len(saved), "proposals": proposals,
            "failed": failed, "usage": usage_totals(usage), "usd": spent, "written": True}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Step 10: tighten the text by small edits (shorter, less repetitive, more "
                    "precise); the kept edits of each section are one proposal for the owner.")
    parser.add_argument("--estimate", action="store_true",
                        help="list the pages that would be sent and the price; no call, "
                             "nothing written")
    parser.add_argument("--only", nargs="+", metavar="PAGE_ID",
                        help="send these pages only (due or not)")
    parser.add_argument("--sync", action="store_true",
                        help="call the pages one by one instead of through the batch API")
    args = parser.parse_args(argv)
    run(estimate=args.estimate, only=args.only, use_batch=not args.sync)


if __name__ == "__main__":
    main()
