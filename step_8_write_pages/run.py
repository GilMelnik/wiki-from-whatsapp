"""Step 8: write the wiki's pages (contract C9) from the plan, the claims and their pages.

How it works, in plain words: for every page of the reviewed plan (C7) the step collects the
claims assigned to it (C8; the claim records of C6, ``step_8_write_pages.inputs``) and asks
the ``write`` stage (Opus 5.5) for the whole page in one call: first the page's points (each
one thing the page says, with every claim behind it, ``points``: the same thing said in many
conversations is one point), then the article written from them, one
statement per point: readable Hebrew prose grounded in those claims, both sides wherever
members disagree, dates only where they help the reader decide, and Wikipedia-style links to
other pages and labels (``prompts``). Code then enforces what must not be left to the model
(``checks``): only the page's own claims are cited, only planned pages and labels are linked,
disputed claims are cited, every main claim is accounted for in a point or left out with a
reason, every point is said and no point is told
again and again (one second ask that names the problems and takes only the changes,
``second_ask``, then repair); the OKF front matter is
written in code (``front_matter``). A negative statement about a named entity that fewer
than two members reported never reaches the writer (``withhold`` in ``config.json``): code adds
it to its page's ``left_out`` with reason ``withheld`` and lists it in ``metadata.withheld``. The body keeps
its ``[^g-…]`` marks (short ids) only: step 11 renders
the references from the claims (a body stored with definitions keeps them until its text
changes; step 11 ignores them). The points and the claims left out are stored with the page:
an update starts from them.

Re-runs (C14) work per page. ``metadata.pages[page_id]`` keeps a fingerprint of the writer
(model + ``pages.prompt_version``), of the page's plan fields and of every claim record (by
short id), and
``input_fingerprint`` combines them (what happens to each page: ``step_8_write_pages.jobs``):
- unchanged page -> its text is untouched, including a manual edit in the edited file (only
  code-owned front matter such as the breadcrumb or the labels is brought up to date);
- page not written yet, or a new writer -> full write;
- claims or plan fields changed, or a section move touched the page and it was not asked
  about that move -> one UPDATE call (stage ``update``) from the current EFFECTIVE page (owner
  edits and stored points included) that returns FIXES, never the page (task 98,
  ``update_prompt``, ``fixes``): they go to the fixes file (``fixes_file``, ``PAGE_FIXES_PATH``)
  as proposals, and no word of the model reaches the page until the owner accepts a fix in
  the review site (``fix_store``). What code does before the request IS stored at the run
  (``fixes.base_page``: the marks of claims that left the page taken out, every sentence on a
  withheld claim deleted, the points tidied), with the stored state advanced for exactly
  those claims (``fixes_file.code_state``); the fixes are proposals against that page. A page
  whose fixes wait and that nothing changed for is not asked again (``waiting``). A page whose
  answer holds no fix, or whose fixes are all decided, is stored with its state advanced by
  what the ask covered (``fixes_file.finished_state``; never back past a move made since).
  Above ``pages.update.rewrite_changed_share`` a full rewrite (its waiting fixes are dropped
  and the moves made before it count as covered);
- a page that left the plan, or has no claims any more, is dropped.
The step does not proofread: the Hebrew language edit runs after the placement check and the
owner's moves (``step_10_proofread.run``) and writes into the EDITED file. A page stored after
fixes carries its ``language_edits`` record over, so only the sentences that changed are
proofread on the next pass; a page written in full drops it (all its text is new).
Proofreading changes no fingerprint: it never makes a page due here.
The calls go through the provider's batch API (half price; results within minutes to about
an hour) when ``pages.batch`` is on and both stages' clients have one: every page's first
request in one batch per stage, the second asks of the written answers that failed their
checks in a second round (an update has none; ``step_8_write_pages.batch``). ``--sync``
(``run(use_batch=False)``) keeps one call per page, ``pages.concurrency`` at a time, for a
few pages wanted right away. Both routes send the same requests and check, ask again and fail
an answer the same way, and share the LLM disk
cache (an answer one route got is not asked again by the other). A page whose first answer
is unusable (or whose call or batch failed; an unusable second answer by edits keeps the first
answer instead) is listed in ``metadata.run.failed`` and keeps its old
text and state, so the next run asks for it again; there is no fallback from an update to a
full write. A batch the run did not see finish stops the run before anything is written; the
next run with the same requests picks it up (``LLMClient`` keeps its id under
``llm.batch_state_dir``) and takes every answer already fetched from the cache.
The pages are written through ``utils.reconcile`` once per run (front matter and fingerprint
are refresh keys, so a kept manual edit gets current front matter); under their locks, a page
whose stored item or effective text changed while the run went on (an accept or a move in the
review site) is put back as it is stored now, the run storing nothing of its own for it and
dropping its ask, so it stays due (``run_guard``). Then the fixes file, under its lock and read
again there, so a decision the owner made meanwhile stays. A crash costs nothing on the
re-run: prompts are deterministic and answers are in the LLM disk cache. Nothing is written
when nothing changed, unless an input file (the moves log too) is newer than the output (the
review tool's stale
notice then clears).

    python -m step_8_write_pages.run [--sync] [--rebuild] [--only PAGE_ID ...] [--estimate]

Output: ``wiki_pages.json`` (C9) ``{pages: {page_id: {front_matter, body_md, points,
left_out, language_edits?, input_fingerprint}}, metadata: {sources, inputs, pages, as_of,
models, batch, config, git_commit, generated_at, run, summary, withheld}}``; ``points`` = ``[{kind,
statement, claims}]``, ``left_out`` = ``[{claim, reason}]`` (short ids); ``language_edits`` =
the last proofreading of the text (``step_10_proofread.proofreader``), carried over by an update;
``withheld`` = ``[{claim, page_id, entity_ids, supporter_count}]`` (ids and numbers only);
``batch`` = whether this run's calls went through the batch API;
``sources`` = the files read, by role (``claims``, ``entities``, ``audit``, ``contradictions``
when present, ``plan``, ``assignments``).
"""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Collection, Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from step_4_entities.match_judge import CALL_ERRORS
from step_5_same_complaint.claim_records import ClaimSources
from step_8_write_pages.batch import BatchRounds
from step_8_write_pages.checks import problems, rules_for, strip_definitions
from step_8_write_pages.fixes import FIXES_CONFIG, Fix, PageParts, checked
from step_8_write_pages.fixes_file import (
    STATE_KEYS,
    code_state,
    finished_parts,
    finished_state,
    proposed,
    read_fixes,
    summary,
    record_run,
    stored_parts,
)
from step_8_write_pages.front_matter import page_front_matter
from step_8_write_pages.inputs import (
    PAGES_CONFIG,
    Corpus,
    input_fingerprint,
)
from step_8_write_pages.jobs import (
    KEEP,
    UPDATE_CONFIG,
    WAITING,
    WRITE,
    Job,
    PagePlanner,
)
from step_8_write_pages.points import LeftOut, Point
from step_8_write_pages.run_guard import changed_since, unchanged, with_current
from step_5_same_complaint.withhold import WITHHOLD_CONFIG
from step_8_write_pages.update_prompt import update_request
from step_8_write_pages.writer import (
    PageCall,
    PageText,
    PageWriter,
    UpdateCall,
    current_text,
    text_report,
)
from utils.json_io import read_json_if_present
from utils.llm_client import LLMClient, _flatten
from utils.logging_setup import git_commit, setup_step_logging
from utils.paths import PAGE_FIXES_PATH, SECTION_MOVES_PATH, STEP_8, WIKI_PAGES, Artifact
from utils.reconcile import load_previous, write_reconciled
from utils.timestamps import utc_now_z
from utils.token_counters import AnthropicTokenCounter, TokenCounter

WRITE_CONFIG = PAGES_CONFIG["write"]
REFRESH_KEYS = ("front_matter", "input_fingerprint")
FIXES_MODE = FIXES_CONFIG["mode"]


class PagesRun(PagePlanner):
    """One run of the step over the current inputs and the stored pages."""

    def update_call(self, writer: PageWriter, job: Job) -> UpdateCall:
        """The request for fixes of an ``update`` job (``update_prompt.update_request``)."""
        pages = {**self.old_pages, **self.effective}
        request = update_request(
            job.context, current_text(job.source), job.delta, job.touches,
            {pid: page.get("points") or [] for pid, page in pages.items()},
            {pid: page["title_he"] for pid, page in self.corpus.plan["pages"].items()})
        return writer.update_call(job.context, request)

    def _call(self, writer: PageWriter, job: Job) -> PageCall | UpdateCall:
        return writer.write_call(job.context) if job.mode == WRITE else self.update_call(writer, job)

    def write(self, writer: PageWriter, *, batch: bool) -> dict[str, PageText]:
        """Run the model calls of every ``write`` / ``update`` job, through the batch API or
        one sync call per page (a failed page is logged and keeps its old text, so the next run
        tries again). The pages written are returned; the fixes of each page asked go to
        ``asks``."""
        texts: dict[str, PageText] = {}
        if batch:
            calls = {}
            for job in self.due():
                try:
                    calls[job.page_id] = self._call(writer, job)
                except CALL_ERRORS as exc:
                    self.failed[job.page_id] = repr(exc)
            texts, fixes, failed = BatchRounds(writer, self.logger).run(calls)
            self.asks.update({page_id: (calls[page_id], found) for page_id, found in fixes.items()})
            self.failed.update(failed)
        else:
            with ThreadPoolExecutor(max_workers=PAGES_CONFIG["concurrency"]) as pool:
                futures = {job.page_id: pool.submit(self._sync, writer, job) for job in self.due()}
                for page_id, future in futures.items():
                    try:
                        done = future.result()
                    except CALL_ERRORS as exc:
                        self.failed[page_id] = repr(exc)
                        continue
                    if isinstance(done, PageText):
                        texts[page_id] = done
                    else:
                        self.asks[page_id] = done
        for page_id, why in self.failed.items():
            self.logger.error(f"{page_id}: writing failed, old text kept: {why}")
        return texts

    def _sync(self, writer: PageWriter, job: Job) -> PageText | tuple[UpdateCall, list[Fix]]:
        if job.mode == WRITE:
            return writer.complete(writer.write_call(job.context))
        call = self.update_call(writer, job)
        return call, writer.ask_fixes(call)

    def estimate(self, writer: PageWriter, count_tokens: TokenCounter, *,
                 batch: bool) -> dict[str, Any]:
        """Input tokens of every call this run would make and its route (no writing call)."""
        rows = []
        for job in self.due():
            call = self._call(writer, job)
            tokens = count_tokens(call.system, _flatten(call.user))
            rows.append({"page": job.page_id, "mode": job.mode, "reasons": job.reasons,
                         "claims": len(job.context.records), "input_tokens": tokens})
            self.logger.info(f"estimate {job.mode:6} {job.page_id} {job.reasons}: "
                             f"{len(job.context.records)} claims, {tokens} input tokens")
        total = sum(row["input_tokens"] for row in rows)
        reasons = Counter(reason for row in rows for reason in row["reasons"])
        waiting = [job.page_id for job in self.jobs if proposed(self.fixes, job.page_id)]
        self.logger.info(f"estimate: {len(rows)} calls, {total} input tokens; updates due for "
                         f"claims {reasons['claims']}, for moves {reasons['moves']}; "
                         f"{len(waiting)} pages wait for the owner's decisions on their fixes; "
                         f"{sum(1 for job in self.jobs if job.mode == KEEP)} pages untouched; "
                         f"route: {route(batch)}")
        return {"estimate": rows, "input_tokens": total, "written": False, "batch": batch,
                "modes": dict(Counter(job.mode for job in self.jobs)),
                "reasons": dict(reasons), "waiting": len(waiting)}

    # ----------------------------------------------------------------- payload

    def item(self, job: Job, *, body: str, questions: list[str],
             related: list[dict[str, str]], points: list[Point], left_out: list[LeftOut],
             generated_at: str, language_edits: dict[str, Any] | None) -> dict[str, Any]:
        """The C9 item of ``job``'s page with this text (front matter built in code, the
        withheld claims accounted for in ``left_out``, the fingerprint of ``job.state``)."""
        front_matter = page_front_matter(
            job.context, self.corpus, body=body, questions=questions,
            related=related, labels=self.labels(job.page_id), model=self.model,
            generated_at=generated_at)
        item = {"front_matter": front_matter, "body_md": body, "points": points,
                "left_out": self.corpus.accounted_left_out(job.page_id, left_out)}
        if language_edits is not None:
            item["language_edits"] = language_edits
        return {**item, "input_fingerprint": input_fingerprint(job.state)}

    def _from_text(self, job: Job, text: PageText) -> dict[str, Any]:
        source = job.source
        same = source is not None and text.body == strip_definitions(source["body_md"]) and all(
            source["front_matter"].get(key, default) == value for key, value, default in (
                ("questions", text.questions, []), ("related", text.related, [])))
        generated_at = source["front_matter"]["generated"]["at"] if same else utc_now_z()
        # An unchanged body keeps its proofreading record; a page written in full is new.
        carried = source is not None and text.body == strip_definitions(source["body_md"])
        language_edits = source.get("language_edits") if carried else None
        return self.item(job, body=text.body, questions=text.questions,
                          related=text.related, points=text.points, left_out=text.left_out,
                          generated_at=generated_at, language_edits=language_edits)

    def kept(self, job: Job) -> dict[str, Any]:
        """An unchanged page: the step's own body and points, front matter rebuilt from the
        effective page (its citations, its lead as the summary and its model-owned fields),
        ``generated.at`` unchanged."""
        source = current_text(job.source)
        old_page = self.old_pages[job.page_id]
        own = current_text(old_page)
        item = self.item(
            job, body=job.source["body_md"], questions=source["questions"],
            related=[{"slug": r["page_id"], "relation": r["relation"]} for r in source["related"]],
            points=own["points"], left_out=own["left_out"],
            generated_at=job.source["front_matter"]["generated"]["at"],
            language_edits=old_page.get("language_edits"))
        return {**item, "body_md": old_page["body_md"]}

    def fixed(self, job: Job, parts: PageParts, state: Mapping[str, Any],
              record: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        """The C9 item and the ``metadata.pages`` state of ``job``'s page stored with ``parts``
        (fixes applied by code, never written by the model) and the page state ``state``;
        ``record``: what the report says about the fixes. The page's questions, related pages
        and ``language_edits`` stay (proofreading then reads only the sentences that changed);
        ``generated.at`` changes only with the body."""
        source = job.source
        same = parts.body == strip_definitions(source["body_md"])
        stored = Job(job.page_id, FIXES_MODE, job.context, dict(state))
        item = self.item(stored, body=parts.body,
                         questions=list(source["front_matter"].get("questions") or []),
                         related=list(source["front_matter"].get("related") or []),
                         points=parts.points, left_out=parts.left_out,
                         generated_at=(source["front_matter"]["generated"]["at"] if same
                                       else utc_now_z()),
                         language_edits=source.get("language_edits"))
        rules = rules_for(job.context.page_id, job.context.records, self.corpus.plan,
                          required=job.context.required_ids(), withheld=job.context.withheld)
        report = {"calls": 0, "first_problems": [], "repairs": [],
                  "final_problems": problems(parts.answer(), rules),
                  **text_report(parts.answer(), rules, job.context), FIXES_MODE: dict(record)}
        return item, {**state, "mode": FIXES_MODE, "report": report}

    def record_asks(self, model: str) -> dict[str, tuple[dict[str, Any], list[Fix], list[str]]]:
        """Each asked page's ask record, fixes and why each cannot be accepted (``""``: it
        can). What code did to the page before the request (``fixes.base_page``: marks of
        claims that left it out, sentences on withheld claims deleted, points tidied) is stored
        with it now, its state advanced for exactly those claims (``fixes_file.code_state``), so
        the fixes are proposals against the stored page; a page whose answer holds no fix is
        stored as decided (``fixes_file.finished_state``)."""
        asks = {}
        for page_id, (call, fixes) in self.asks.items():
            job = next(job for job in self.jobs if job.page_id == page_id)
            base = call.request.base
            found = [checked(base.page, fix, job.context, self.corpus.plan).problem
                     for fix in fixes]
            ask = {"at": utc_now_z(), "model": model, "reasons": job.reasons,
                   "delta": call.request.delta.as_dict(), "moves": list(call.request.moves),
                   "page_state": {key: job.state[key] for key in STATE_KEYS},
                   "stripped": list(base.stripped), "withheld": list(base.withheld),
                   "deleted": base.deleted}
            asks[page_id] = (ask, fixes, found)
            self.stats["asked"] += 1
            self.stats["fixes"] += len(fixes)
            stored = code_state(self.old_states[page_id], job.state)
            record = {"ask": None, "accepted": [], "code": {
                "stripped": ask["stripped"], "withheld": ask["withheld"], "deleted": base.deleted}}
            if not fixes:
                parts = finished_parts(base.page, [], job.context.main_ids)
                state = finished_state(stored, job.state, ask, parts, job.context)
                self.finished[page_id] = self.fixed(job, parts, state, record)
            elif (base.page != stored_parts(job.source)
                  or stored["claims"] != self.old_states[page_id]["claims"]):
                self.finished[page_id] = self.fixed(job, base.page, stored, record)
        return asks

    def payload(self, texts: Mapping[str, PageText], sources: Mapping[str, Path],
                models: Mapping[str, str], *, batch: bool) -> dict[str, Any]:
        pages: dict[str, Any] = dict(self.carried)
        states = {pid: self.old_states[pid] for pid in self.carried if pid in self.old_states}
        for job in self.jobs:
            if job.mode == KEEP or (job.mode == WAITING and job.delta is None):
                pages[job.page_id] = self.kept(job)
                states[job.page_id] = job.state
            elif job.page_id in texts:
                text = texts[job.page_id]
                pages[job.page_id] = self._from_text(job, text)
                states[job.page_id] = {**job.state, "mode": job.mode, "report": text.report}
                self.stats[job.mode] += 1
            elif job.page_id in self.finished:
                pages[job.page_id], states[job.page_id] = self.finished[job.page_id]
            elif job.page_id in self.old_pages and job.page_id in self.old_states:
                pages[job.page_id] = self.old_pages[job.page_id]
                states[job.page_id] = self.old_states[job.page_id]
        order = [pid for pid in self.corpus.plan["pages"] if pid in pages]
        pages = {pid: pages[pid] for pid in order}
        states = {pid: states[pid] for pid in order if pid in states}
        inputs = {pid: input_fingerprint(states[pid]) for pid in states}
        self.stats["kept"] = sum(1 for job in self.jobs if job.mode == KEEP) + len(self.carried)
        self.stats["waiting"] = sum(1 for job in self.jobs if job.mode == WAITING)
        reports = [s["report"] for s in states.values() if "report" in s]
        withheld = self.corpus.withheld_list()
        return {
            "pages": pages,
            "metadata": {
                "sources": {name: str(path) for name, path in sources.items()},
                "inputs": inputs,
                "pages": states,
                "as_of": self.corpus.as_of,
                "models": dict(models),
                "batch": batch,
                "config": PAGES_CONFIG,
                "git_commit": git_commit(),
                "generated_at": utc_now_z(),
                "run": {**self.stats, "failed": self.failed,
                        "skipped_claims": len(self.corpus.skipped)},
                "summary": {
                    "pages": len(pages),
                    # a page written before task 27b keeps its old report (no points)
                    "left_out_share": {pid: s["report"]["left_out_share"]
                                       for pid, s in states.items()
                                       if "left_out_share" in s.get("report", {})},
                    "unaccounted": sum(len(r.get("unaccounted", [])) for r in reports),
                    "uncited_required": sum(len(r["uncited_required"]) for r in reports),
                    "withheld": len(withheld),
                },
                "withheld": withheld,
            },
        }


def route(batch: bool) -> str:
    """The route of a run's calls, as the log names it."""
    return "the batch API (half price)" if batch else "one sync call per page"


def run(
    *,
    sources: ClaimSources = ClaimSources(),
    plan_path: Path | None = None,
    assignments_path: Path | None = None,
    artifact: Artifact = WIKI_PAGES,
    only: Collection[str] | None = None,
    rebuild: bool = False,
    estimate: bool = False,
    use_batch: bool = True,
    llm: LLMClient | None = None,
    update_llm: LLMClient | None = None,
    count_tokens: TokenCounter | None = None,
    moves_path: Path = SECTION_MOVES_PATH,
    fixes_path: Path = PAGE_FIXES_PATH,
) -> dict[str, Any]:
    """Write, update or keep every planned page; see the module docstring.

    ``sources``: the files the claim records are joined from (default: the effective claims
    and entities, the audit and the manual contradictions); the plan and the assignments
    default to their effective (edited) files. ``only``: work on
    these page ids only (every other page stays as it is). ``rebuild``: write every page (in
    ``only``) in full; without ``only`` the edited file is backed up and replaced.
    ``estimate``: no writing call; returns the input tokens of every call the run would make
    and ``batch``, the route it would take. ``use_batch=False`` (``--sync``): one sync call per
    page; otherwise the batch API when ``pages.batch`` is on and both clients have one.
    ``llm`` / ``update_llm`` default to the ``pages.write`` / ``pages.update`` stages.
    ``moves_path`` / ``fixes_path``: the moves log and the fixes file. Returns the run counters
    (``write``, ``asked``, ``fixes``, ``kept``, ``waiting``, ``dropped``, ``no_claims``,
    ``failed``, ``skipped_claims``), ``summary``, ``batch``, ``written``, ``backup`` and
    ``review_waiting`` (pages whose fixes wait for the owner: the update run stops for them).
    """
    logger = setup_step_logging(STEP_8)
    corpus = Corpus.load(sources, plan_path, assignments_path)
    withheld = corpus.withheld_list()
    logger.info(f"Withheld from every page: {len(withheld)} claims (negative, about a named "
                f"entity, fewer than {WITHHOLD_CONFIG['min_supporters']} members) on "
                f"{len({w['page_id'] for w in withheld})} pages: "
                f"{[w['claim'] for w in withheld]}")
    if corpus.skipped:
        logger.warning(f"{len(corpus.skipped)} claims have no assignment record (run the "
                       "assignment step); they are on no page this run")
    llm = llm or LLMClient.for_stage(WRITE_CONFIG["stage"], logger=logger,
                                     max_tokens=WRITE_CONFIG["max_output_tokens"])
    update_llm = update_llm or LLMClient.for_stage(UPDATE_CONFIG["stage"], logger=logger,
                                                   max_tokens=UPDATE_CONFIG["max_output_tokens"])
    full_rebuild = rebuild and only is None
    previous = {} if full_rebuild else load_previous(artifact)
    edited = None if full_rebuild else read_json_if_present(artifact.edited)
    effective = (edited or previous).get("pages") or {}
    moves = (read_json_if_present(moves_path) or {}).get("moves") or []
    job = PagesRun(corpus, previous, effective, model=llm.model, rebuild=rebuild, only=only,
                   logger=logger, fixes=read_fixes(fixes_path), moves=moves)
    job.plan()
    batch = (use_batch and bool(PAGES_CONFIG["batch"]) and llm.supports_batch()
             and update_llm.supports_batch())
    writer = PageWriter(llm, update_llm, corpus.plan, logger)
    if estimate:
        return job.estimate(writer, count_tokens or AnthropicTokenCounter(llm.model), batch=batch)
    logger.info(f"Pages: {len(job.due())} to write or update, route: {route(batch)}")
    texts = job.write(writer, batch=batch)
    asks = job.record_asks(update_llm.model)
    models = {"write": llm.model, "update": update_llm.model}
    payload = job.payload(texts, corpus.sources, models, batch=batch)
    result = {**payload["metadata"]["run"], "summary": payload["metadata"]["summary"],
              "batch": batch, "backup": None}
    inputs = [*corpus.sources.values(), *([moves_path] if moves_path.is_file() else [])]
    changed: set[str] = set()

    def settle(fresh: dict[str, Any]) -> dict[str, Any]:
        found, now = changed_since(previous, effective, artifact)
        changed.update(found)
        return with_current(fresh, found, now)

    if not full_rebuild and unchanged(payload, previous, artifact.original, inputs):
        changed.update(changed_since(previous, effective, artifact)[0])
        logger.info(f"Pages unchanged ({len(payload['pages'])} pages); nothing written")
        written = {**result, "written": False}
    else:
        report = write_reconciled(artifact, payload, items_key="pages", id_key=None,
                                  refresh_keys=REFRESH_KEYS, rebuild=full_rebuild,
                                  settle=None if full_rebuild else settle)
        logger.info(f"Pages written: {len(payload['pages'])} pages; run "
                    f"{payload['metadata']['run']}; backup {report.backup}")
        written = {**result, "written": True,
                   "backup": str(report.backup) if report.backup else None}
    if changed:
        logger.warning(f"Pages changed while the run went on (an accept or a move in the review "
                       f"site): {sorted(changed)}; the run stored nothing of its own for them and "
                       "they stay due")
    rewritten = {pid: {move for touch in job.asked_again.get(pid, []) for move in touch.event.moves}
                 for pid in texts if pid not in changed}
    record_run(fixes_path, {pid: ask for pid, ask in asks.items() if pid not in changed},
               rewritten, logger)
    return {**written, "review_waiting": summary(read_fixes(fixes_path))["waiting_pages"]}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Step 8: write the wiki pages (C9).")
    parser.add_argument("--rebuild", action="store_true",
                        help="write every page in full (after backing up the edited file)")
    parser.add_argument("--only", nargs="+", metavar="PAGE_ID", help="work on these pages only")
    parser.add_argument("--estimate", action="store_true",
                        help="count the input tokens of the calls a run would make; write nothing")
    parser.add_argument("--sync", action="store_true",
                        help="call the pages one by one instead of through the batch API")
    args = parser.parse_args(argv)
    run(rebuild=args.rebuild, only=args.only, estimate=args.estimate, use_batch=not args.sync)


if __name__ == "__main__":
    main()
