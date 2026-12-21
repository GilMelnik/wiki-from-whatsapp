"""One run over the planned pages and the stored ones (``PageRun``): the request for fixes of
an ``update`` job, and what is stored for every page.

``PageRun`` is the planner (``page_engine.runs.planner.PagePlanner``: what happens to every
page) with what a run stores: the C9 item of a page (``item``: front matter built in code, the
withheld claims accounted for in ``left_out``, the fingerprint of its state), a page written in
full (``_from_text``), a page kept as it is (``kept``), a page stored with fixes applied by code
(``fixed``), the asks of the run with what code did to each page before its request
(``record_asks``), a page code settles with no call (``code_only``) and the whole pages file
(``payload``, contract C9). Step 8 writes its pages through it (``step_8_write_pages.run``); the
section mover (``step_9_review.section_move``) and the fix store
(``page_engine.runs.fix_store``) store a page as a run stores it.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from page_engine.fixes.ask import FixAsker, UpdateCall
from page_engine.fixes.fix import FIXES_CONFIG, Fix, PageParts, base_page, checked
from page_engine.fixes.fixes_file import (
    STATE_KEYS,
    code_state,
    finished_parts,
    finished_state,
    stored_parts,
    stored_state,
)
from page_engine.fixes.update_prompt import update_request
from page_engine.model.checks import problems, rules_for, strip_definitions
from page_engine.model.front_matter import page_front_matter
from page_engine.model.inputs import PAGES_CONFIG, input_fingerprint
from page_engine.model.points import LeftOut, Point
from page_engine.model.text import PageText, current_text, text_report
from page_engine.runs.planner import KEEP, SETTLE, WAITING, Job, PagePlanner
from utils.logging_setup import git_commit
from utils.timestamps import utc_now_z

FIXES_MODE = FIXES_CONFIG["mode"]


class PageRun(PagePlanner):
    """One run over the current inputs and the stored pages."""

    def update_call(self, asker: FixAsker, job: Job) -> UpdateCall:
        """The request for fixes of an ``update`` job (``update_prompt.update_request``)."""
        pages = {**self.old_pages, **self.effective}
        request = update_request(
            job.context, current_text(job.source), job.delta, job.touches,
            {pid: page.get("points") or [] for pid, page in pages.items()},
            {pid: page["title_he"] for pid, page in self.corpus.plan["pages"].items()})
        return asker.update_call(job.context, request)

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
        can). What code did to the page before the request (``fix.base_page``: marks of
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
                   "page_state": stored_state(job.state),
                   "stripped": list(base.stripped), "withheld": list(base.withheld),
                   "deleted": base.deleted, "orphaned": list(base.orphaned)}
            asks[page_id] = (ask, fixes, found)
            self.stats["asked"] += 1
            self.stats["fixes"] += len(fixes)
            stored = code_state(self.old_states[page_id], job.state, base.orphaned)
            record = {"ask": None, "accepted": [], "code": {
                key: ask[key] for key in ("stripped", "withheld", "deleted", "orphaned")}}
            if not fixes:
                parts = finished_parts(base.page, [], job.context.main_ids)
                state = finished_state(stored, job.state, ask, parts, job.context)
                self.finished[page_id] = self.fixed(job, parts, state, record)
            elif (base.page != stored_parts(job.source)
                  or stored["claims"] != self.old_states[page_id]["claims"]):
                self.finished[page_id] = self.fixed(job, base.page, stored, record)
        return asks

    def code_only(self, job: Job) -> tuple[dict[str, Any], dict[str, Any]] | None:
        """A waiting page whose code changes (``fix.base_page``) are not stored yet (a run
        that died between the fixes file and the pages), or a page that only lost claims it
        never told (``settle``: they leave its ``left_out`` and points): stored now, as at an
        ask, with nothing in the fixes file."""
        base = base_page(current_text(job.source), job.context)
        stored = code_state(self.old_states[job.page_id], job.state, base.orphaned)
        old_state = self.old_states[job.page_id]
        if base.page == stored_parts(job.source) and all(
                stored[key] == old_state[key] for key in STATE_KEYS):
            return None
        return self.fixed(job, base.page, stored, {"ask": None, "accepted": [], "code": {
            "stripped": list(base.stripped), "withheld": list(base.withheld),
            "deleted": base.deleted, "orphaned": list(base.orphaned)}})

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
            elif job.mode in (WAITING, SETTLE) and (stored := self.code_only(job)) is not None:
                pages[job.page_id], states[job.page_id] = stored
            elif job.page_id in self.old_pages and job.page_id in self.old_states:
                pages[job.page_id] = self.old_pages[job.page_id]
                states[job.page_id] = self.old_states[job.page_id]
        order = [pid for pid in self.corpus.plan["pages"] if pid in pages]
        pages = {pid: pages[pid] for pid in order}
        states = {pid: states[pid] for pid in order if pid in states}
        inputs = {pid: input_fingerprint(states[pid]) for pid in states}
        self.stats["kept"] = sum(1 for job in self.jobs if job.mode == KEEP) + len(self.carried)
        self.stats["waiting"] = sum(1 for job in self.jobs if job.mode == WAITING)
        self.stats["settled"] = sum(1 for job in self.jobs if job.mode == SETTLE)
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
