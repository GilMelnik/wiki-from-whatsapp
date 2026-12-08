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
``input_fingerprint`` combines them:
- unchanged page -> its text is untouched, including a manual edit in the edited file (only
  code-owned front matter such as the breadcrumb or the labels is brought up to date);
- page not written yet, or a new writer -> full write;
- claims or plan fields changed -> UPDATE call (stage ``update``) from the current EFFECTIVE
  page (owner edits and stored points included) + the new / changed / removed claims; "no
  change needed" keeps the text and ``generated.at`` (the points may still change: a new claim
  joined one); above ``pages.update.rewrite_changed_share`` a full rewrite;
- a page that left the plan, or has no claims any more, is dropped.
The step does not proofread: the Hebrew language edit runs after the placement check and the
owner's moves (``step_10_proofread.run``) and writes into the EDITED file. An update starts from
that effective, proofread text and carries the page's ``language_edits`` record over, so only
the sentences it adds are proofread on the next pass; a page written in full drops it (all its
text is new). Proofreading changes no fingerprint: it never makes a page due here.
The calls go through the provider's batch API (half price; results within minutes to about
an hour) when ``pages.batch`` is on and both stages' clients have one: every page's first
request in one batch per stage, the second asks of the answers that failed their checks in a
second round (``step_8_write_pages.batch``). ``--sync`` (``run(use_batch=False)``) keeps one
call per page, ``pages.concurrency`` at a time, for a few pages wanted right away. Both routes
send the same requests and check, ask again and fail an answer the same way, and share the LLM disk
cache (an answer one route got is not asked again by the other). A page whose first answer
is unusable (or whose call or batch failed; an unusable second answer by edits keeps the first
answer instead) is listed in ``metadata.run.failed`` and keeps its old
text and state, so the next run asks for it again; there is no fallback from an update to a
full write. A batch the run did not see finish stops the run before anything is written; the
next run with the same requests picks it up (``LLMClient`` keeps its id under
``llm.batch_state_dir``) and takes every answer already fetched from the cache.
Pages are written through ``utils.reconcile`` once per run (front matter and fingerprint are
refresh keys, so a kept manual edit gets current front matter). A crash costs nothing on the
re-run: prompts are deterministic and answers are in the LLM disk cache. Nothing is written
when nothing changed, unless an input file is newer than the output (the review tool's stale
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
import logging
from collections import Counter
from collections.abc import Collection, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from step_4_entities.match_judge import CALL_ERRORS
from step_5_same_complaint.claim_records import ClaimSources
from step_8_write_pages.batch import BatchRounds
from step_8_write_pages.checks import strip_definitions
from step_8_write_pages.front_matter import LabelRule, page_front_matter
from step_8_write_pages.inputs import (
    PAGES_CONFIG,
    Corpus,
    PageContext,
    input_fingerprint,
    page_state,
    writer_fingerprint,
)
from step_8_write_pages.points import LeftOut, Point
from step_5_same_complaint.withhold import WITHHOLD_CONFIG
from step_8_write_pages.writer import (
    ClaimDelta,
    PageCall,
    PageText,
    PageWriter,
    changed_share,
    current_text,
)
from utils.json_io import read_json_if_present
from utils.llm_client import LLMClient, _flatten
from utils.logging_setup import git_commit, setup_step_logging
from utils.paths import STEP_8, WIKI_PAGES, Artifact
from utils.reconcile import diff_inputs, load_previous, write_reconciled
from utils.timestamps import utc_now_z
from utils.token_counters import AnthropicTokenCounter, TokenCounter

WRITE_CONFIG = PAGES_CONFIG["write"]
UPDATE_CONFIG = PAGES_CONFIG["update"]
REFRESH_KEYS = ("front_matter", "input_fingerprint")
COMPARED_METADATA = ("inputs", "pages", "withheld")


@dataclass
class Job:
    """What happens to one page in this run: ``write``, ``update`` or ``keep``."""

    page_id: str
    mode: str
    context: PageContext
    state: dict[str, Any]
    source: dict[str, Any] | None = None   # the effective page (owner edits included)
    delta: ClaimDelta | None = None


class PagesRun:
    """One run of the step over the current inputs and the stored pages."""

    def __init__(self, corpus: Corpus, previous: Mapping[str, Any], effective: Mapping[str, Any],
                 *, model: str, rebuild: bool, only: Collection[str] | None,
                 logger: logging.Logger) -> None:
        self.corpus = corpus
        self.model = model
        self.writer = writer_fingerprint(model)
        self.logger = logger
        self.rebuild = rebuild
        self.scope = None if only is None else set(only)
        self.old_pages: dict[str, Any] = dict(previous.get("pages") or {})
        meta = previous.get("metadata") or {}
        self.old_inputs: dict[str, str] = dict(meta.get("inputs") or {})
        self.old_states: dict[str, Any] = dict(meta.get("pages") or {})
        self.effective = effective
        self.labels = LabelRule(corpus, list(corpus.plan["pages"]))
        self.stats: Counter[str] = Counter()
        self.carried: dict[str, Any] = {}
        self.jobs: list[Job] = []
        self.failed: dict[str, str] = {}

    def plan(self) -> list[Job]:
        """Decide what happens to every planned page (see the module docstring)."""
        catalogue = self.corpus.catalogue()
        for page_id in self.corpus.plan["pages"]:
            old_page = self.old_pages.get(page_id)
            if self.scope is not None and page_id not in self.scope:
                if old_page is not None:
                    self.carried[page_id] = old_page
                continue
            context = self.corpus.context(page_id, catalogue)
            if context is None:
                self.stats["no_claims"] += 1
                self.logger.info(f"{page_id}: no claims on this page; not written"
                                 + (" (its old text is dropped)" if old_page else ""))
                continue
            self.jobs.append(self._job(page_id, context, old_page))
        dropped = sorted(set(self.old_pages) - set(self.corpus.plan["pages"]))
        if dropped:
            self.logger.info(f"Pages no longer in the plan, dropped: {dropped}")
        self.stats["dropped"] += len(dropped)
        return self.jobs

    def _job(self, page_id: str, context: PageContext, old_page: dict[str, Any] | None) -> Job:
        state = page_state(context, self.writer)
        old_state = self.old_states.get(page_id)
        source = self.effective.get(page_id, old_page)
        if self.rebuild or old_page is None or old_state is None or old_state["writer"] != self.writer:
            return Job(page_id, "write", context, state)
        if all(state[key] == old_state[key] for key in ("brief", "claims")):
            return Job(page_id, "keep", context, {**old_state, **state}, source or old_page)
        diff = diff_inputs(old_state["claims"], state["claims"])
        delta = ClaimDelta(diff.new, diff.changed, diff.removed,
                           brief_changed=state["brief"] != old_state["brief"])
        share = changed_share(delta, len(context.records))
        if share > UPDATE_CONFIG["rewrite_changed_share"]:
            self.logger.info(f"{page_id}: {share:.0%} of its claims changed; rewriting in full")
            return Job(page_id, "write", context, state)
        if source is not None and source != old_page:
            self.logger.info(f"{page_id}: its manual edit is the starting text of this update (the "
                             "reconcile line lists it as superseded; the edit is carried over)")
        return Job(page_id, "update", context, state, source or old_page, delta)

    @staticmethod
    def _page_call(writer: PageWriter, job: Job) -> PageCall:
        if job.mode == "write":
            return writer.write_call(job.context)
        return writer.update_call(job.context, current_text(job.source), job.delta)

    def due(self) -> list[Job]:
        """The jobs that make a model call (``write`` and ``update``)."""
        return [job for job in self.jobs if job.mode != "keep"]

    def write(self, writer: PageWriter, *, batch: bool) -> dict[str, PageText]:
        """Run the model calls of every ``write`` / ``update`` job, through the batch API or
        one sync call per page (a failed page is logged and keeps its old text, so the next run
        tries again)."""
        texts: dict[str, PageText] = {}
        if batch:
            calls = {}
            for job in self.due():
                try:
                    calls[job.page_id] = self._page_call(writer, job)
                except CALL_ERRORS as exc:
                    self.failed[job.page_id] = repr(exc)
            texts, failed = BatchRounds(writer, self.logger).run(calls)
            self.failed.update(failed)
        else:
            with ThreadPoolExecutor(max_workers=PAGES_CONFIG["concurrency"]) as pool:
                futures = {job.page_id: pool.submit(
                    lambda job: writer.complete(self._page_call(writer, job)), job)
                    for job in self.due()}
                for page_id, future in futures.items():
                    try:
                        texts[page_id] = future.result()
                    except CALL_ERRORS as exc:
                        self.failed[page_id] = repr(exc)
        for page_id, why in self.failed.items():
            self.logger.error(f"{page_id}: writing failed, old text kept: {why}")
        return texts

    def estimate(self, writer: PageWriter, count_tokens: TokenCounter, *,
                 batch: bool) -> dict[str, Any]:
        """Input tokens of every call this run would make and its route (no writing call)."""
        rows = []
        for job in self.due():
            call = self._page_call(writer, job)
            tokens = count_tokens(call.system, _flatten(call.user))
            rows.append({"page": job.page_id, "mode": job.mode, "claims": len(job.context.records),
                         "input_tokens": tokens})
            self.logger.info(f"estimate {job.mode:6} {job.page_id}: {len(job.context.records)} "
                             f"claims, {tokens} input tokens")
        total = sum(row["input_tokens"] for row in rows)
        self.logger.info(f"estimate: {len(rows)} calls (+ second asks), {total} input tokens; "
                         f"{sum(1 for job in self.jobs if job.mode == 'keep')} pages untouched; "
                         f"route: {route(batch)}")
        return {"estimate": rows, "input_tokens": total, "written": False, "batch": batch,
                "modes": dict(Counter(job.mode for job in self.jobs))}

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
        # An update (or an unchanged body) keeps the proofread text and its record: only the
        # sentences it added are proofread on the next pass. A page written in full is new.
        carried = source is not None and (
            job.mode == "update" or text.body == strip_definitions(source["body_md"]))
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

    def payload(self, texts: Mapping[str, PageText], sources: Mapping[str, Path],
                models: Mapping[str, str], *, batch: bool) -> dict[str, Any]:
        pages: dict[str, Any] = dict(self.carried)
        states = {pid: self.old_states[pid] for pid in self.carried if pid in self.old_states}
        for job in self.jobs:
            if job.mode == "keep":
                pages[job.page_id] = self.kept(job)
                states[job.page_id] = job.state
            elif job.page_id in texts:
                text = texts[job.page_id]
                pages[job.page_id] = self._from_text(job, text)
                states[job.page_id] = {**job.state, "mode": job.mode, "report": text.report}
                self.stats["no_change" if not text.changed else job.mode] += 1
            elif job.page_id in self.old_pages and job.page_id in self.old_states:
                pages[job.page_id] = self.old_pages[job.page_id]
                states[job.page_id] = self.old_states[job.page_id]
        order = [pid for pid in self.corpus.plan["pages"] if pid in pages]
        pages = {pid: pages[pid] for pid in order}
        states = {pid: states[pid] for pid in order if pid in states}
        inputs = {pid: input_fingerprint(states[pid]) for pid in states}
        self.stats["kept"] = sum(1 for job in self.jobs if job.mode == "keep") + len(self.carried)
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


def _unchanged(payload: Mapping[str, Any], before: Mapping[str, Any], original: Path,
               inputs: Collection[Path]) -> bool:
    """Same pages and per-page state as before, and the output is not older than its inputs."""
    old_meta = before.get("metadata") or {}
    newest_input = max(path.stat().st_mtime_ns for path in inputs)
    return (original.is_file() and original.stat().st_mtime_ns >= newest_input
            and payload["pages"] == before.get("pages")
            and all(payload["metadata"][key] == old_meta.get(key) for key in COMPARED_METADATA))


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
    ``llm`` / ``update_llm`` default to the ``pages.write`` / ``pages.update`` stages. Returns
    the run counters (``write``, ``update``, ``no_change``, ``kept``, ``dropped``,
    ``no_claims``, ``failed``, ``skipped_claims``), ``summary``, ``batch``, ``written`` and
    ``backup``.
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
    job = PagesRun(corpus, previous, effective, model=llm.model, rebuild=rebuild, only=only,
                   logger=logger)
    job.plan()
    batch = (use_batch and bool(PAGES_CONFIG["batch"]) and llm.supports_batch()
             and update_llm.supports_batch())
    writer = PageWriter(llm, update_llm, corpus.plan, logger)
    if estimate:
        return job.estimate(writer, count_tokens or AnthropicTokenCounter(llm.model), batch=batch)
    logger.info(f"Pages: {len(job.due())} to write or update, route: {route(batch)}")
    texts = job.write(writer, batch=batch)
    models = {"write": llm.model, "update": update_llm.model}
    payload = job.payload(texts, corpus.sources, models, batch=batch)
    result = {**payload["metadata"]["run"], "summary": payload["metadata"]["summary"],
              "batch": batch, "backup": None}
    if not full_rebuild and _unchanged(payload, previous, artifact.original,
                                       corpus.sources.values()):
        logger.info(f"Pages unchanged ({len(payload['pages'])} pages); nothing written")
        return {**result, "written": False}
    report = write_reconciled(artifact, payload, items_key="pages", id_key=None,
                              refresh_keys=REFRESH_KEYS, rebuild=full_rebuild)
    logger.info(f"Pages written: {len(payload['pages'])} pages; run {payload['metadata']['run']}; "
                f"backup {report.backup}")
    return {**result, "written": True, "backup": str(report.backup) if report.backup else None}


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
