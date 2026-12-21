"""Step 7: put every claim on its page(s) and labels (contract C8).

How it works, in plain words: after the owner has reviewed the page plan, the cheap
classifier (stage ``assign.stage``, Jev) reads each claim's text and entity names and places
it in two steps (``step_7_assign.asker``): first it picks the ``assign.shortlist.size`` most
probable pages from every page's title and one-sentence description (in the same request it
answers which labels apply), then it chooses among those pages from their titles and full
scopes. ``step_7_assign.rules`` turns the second answer's probabilities into pages (one, two
when the classifier clearly splits between two, or none) and labels. Claims that fit no page
are not forced onto one: they are handed to the ``propose`` chat stage
(``step_7_assign.proposals``), which proposes a missing page, label or wider scope. The
step never applies a proposal; only the owner does, in the plan tool.

Re-runs (C14, custom merge): the run starts from the current EDITED assignments.
``metadata.texts`` holds a fingerprint of each claim's text and ``metadata.inputs`` one of what
the classifier read of it (text and entity names) when it was last new or its text last
changed, both keyed by short id (``step_7_assign.fingerprints``); ``metadata.plan`` one per
page and label (what the questions say about it: a page's title, description and scope). New
claims and claims whose text changed are asked in full; an older claim whose entity names alone
changed is left where it is with its stored fingerprints (the owner's rule for an update;
counted in ``run.names_changed``); a claim without a ``texts`` entry (a file of before it) is
compared by text and names. Removed claims are dropped. A plan change: merged ids are
followed, deleted ones cleared, and a new or re-worded label is asked of every claim on its own.
What a page added, re-scoped (re-worded) or removed makes the run place again (both steps, with
the claim's text and names of today) is the mode ``assign.after_plan_change``, which
``--after-plan-change`` overrides for one run:

- ``unplaced`` (the owner's rule): only the automatic claims on no page once merges and
  deletions are followed (among them those whose every page was deleted); a claim on a page
  stays where it is, also on a re-scoped page, and nothing is screened;
- ``all``: claims on a re-scoped or deleted page, claims that leaned towards a re-scoped page
  and all unplaced claims, and every other claim is screened with one cheap yes/no question per
  new or re-scoped page (those it lets in are placed again too). Use it after splitting a page
  in the plan tool: only then are the old page's claims spread over the two pages.

Records the owner set by hand (``manual: true``) are never re-decided, only followed through
merges and cleared of deleted ids (one that loses all its pages that way is asked again and
reported). Proposals keep the owner's status; a claim already named by a proposal, or already
shown to the proposer (``metadata.considered``, keyed by short id), is not proposed again.
Nothing is written when nothing changed (unless an input file is newer than the output, so the
review tool's stale notice clears).

    python -m step_7_assign.run [--rebuild] [--only SHORT_ID ...] [--estimate]
                                [--after-plan-change {unplaced,all}]

Before anything is sent the run checks its largest classifier requests (request one: the
longest claim with the shortlist question, which lists every page's title and description, and
the largest chunk of label questions; request two: the longest claim with the page question
over the pages with the longest scopes; ``Asker.size_checks``) against the classifier's size
limits, by estimate; when one does not fit, the run refuses with the numbers and the longest
descriptions or scopes to shorten.

``--estimate`` asks nothing and writes nothing: in the run's mode it counts the claims the
classifier would ask (in full, the page again, screened), the classifier requests it would send
with their estimated input tokens and dollars (request one and the screening requests exactly
as they would be sent, less the cached ones; request two, whose shortlist is not known before
asking, as the page question over ``assign.shortlist.size`` scopes of the plan's mean scope
length), apart from them the upper bound of the page questions of the screened claims, and the
same size checks, and gives an upper bound of the proposal calls (the step's only chat calls)
and whether they go by the batch route (``assign.proposals.batch``).

Output: ``assignments.json`` == ``assignments_edited.json`` (C8)::

    {"assignments": {short_id: {pages, labels, p, label_p, manual?}},   # C6 record order
     "proposals": [{id, kind, claims, title_he, description, reason, status, ...}],
     "metadata": {source, plan_source, inputs, texts, plan, considered, params,
                  classifier, git_commit, generated_at, run, summary}}
"""

from __future__ import annotations

import argparse
import copy
import logging
import math
from collections.abc import Collection, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from step_5_same_complaint.claim_records import ClaimSources, load_claim_records
from step_5_same_complaint.claim_records import Record as Claim
from step_6_plan.model import PlanError, validation_errors
from step_7_assign.asker import Asker, Questions, size_refusal
from step_7_assign.estimate import report
from step_7_assign.fingerprints import input_fingerprint, state_fingerprint, text_fingerprint
from step_7_assign.proposals import PROPOSALS_CONFIG, Proposer, proposal_batch, proposed_claims
from step_7_assign.rules import (
    AFTER_PLAN_CHANGE,
    ASSIGN_CONFIG,
    Record,
    claims_on_page,
    follow_all,
    plan_changes,
    plan_snapshot,
    redecide,
)
from utils.json_io import read_json_file, read_json_if_present
from utils.llm_client import Classifier, LLMClient
from utils.logging_setup import git_commit, setup_step_logging
from utils.model_prices import usd
from utils.paths import (
    ASSIGNMENTS,
    PLAN,
    STEP_7,
    Artifact,
    resolve,
    resolve_claims_path,
)
from utils.reconcile import diff_inputs, guarded_write, unchanged
from utils.timestamps import utc_now

COMPARED = ("assignments", "proposals")
COMPARED_METADATA = ("inputs", "texts", "plan", "considered")


def _update(record: Record | None, result: Mapping[str, Any], *, full: bool) -> Record:
    """A record with fresh answers: ``full`` replaces every probability, otherwise only the
    page probabilities (if asked) and the labels that were asked."""

    record = copy.deepcopy(record) if record else {"pages": [], "labels": [], "p": {}, "label_p": {}}
    if "p" in result:
        record["p"] = result["p"]
    asked = result["label_p"]
    floor = ASSIGN_CONFIG["kept_probability"]
    base = {} if full else {k: v for k, v in record["label_p"].items() if k not in asked}
    record["label_p"] = {**base, **{k: v for k, v in asked.items() if v >= floor}}
    return record


def summary(assignments: Mapping[str, Record], plan: Mapping[str, Any]) -> dict[str, Any]:
    """Page sizes (all / as primary), unplaced, two-page, manual and label counts."""

    records = list(assignments.values())
    return {
        "claim_count": len(records),
        "unplaced": sum(1 for r in records if not r["pages"]),
        "two_pages": sum(1 for r in records if len(r["pages"]) > 1),
        "manual": sum(1 for r in records if r.get("manual")),
        "page_sizes": {pid: {"all": len(claims_on_page(assignments, pid)),
                             "primary": len(claims_on_page(assignments, pid, primary_only=True))}
                       for pid in plan["pages"]},
        "label_counts": {lid: sum(1 for r in records if lid in r["labels"]) for lid in plan["labels"]},
    }


class AssignmentRun:
    """One run of the step over the current claims, plan and stored assignments."""

    def __init__(self, claims: Sequence[Claim], plan: dict[str, Any],
                 state: Mapping[str, Any], base: Mapping[str, Any], *, rebuild: bool,
                 only: Collection[str] | None, after_plan_change: str,
                 logger: logging.Logger) -> None:
        self.claims = {claim["short_id"]: claim for claim in claims}
        self.plan = plan
        self.logger = logger
        self.rebuild = rebuild
        self.after_plan_change = after_plan_change
        self.scope = None if only is None else set(only)
        meta = {} if rebuild else state.get("metadata") or {}
        stored = copy.deepcopy(state.get("assignments") or {})
        self.records: dict[str, Record] = (
            {sid: r for sid, r in stored.items() if r.get("manual")} if rebuild else stored
        )
        self.base = base.get("assignments") or {}
        self.proposals: list[dict[str, Any]] = copy.deepcopy(state.get("proposals") or [])
        self.old_inputs: dict[str, str] = meta.get("inputs") or {}
        self.old_texts: dict[str, str] = meta.get("texts") or {}
        self.snapshot = meta.get("plan")
        self.considered: dict[str, str] = dict(meta.get("considered") or {})
        # A claim whose text is unchanged keeps the fingerprint it was read with (fingerprints).
        self.inputs = {sid: input_fingerprint(c, self.old_inputs, self.old_texts)
                       for sid, c in self.claims.items()}
        self.texts = {sid: text_fingerprint(c) for sid, c in self.claims.items()}
        self.stats: dict[str, Any] = {"after_plan_change": after_plan_change}

    def in_scope(self, short_id: str) -> bool:
        return self.scope is None or short_id in self.scope

    def automatic(self, ids: Iterable[str]) -> list[str]:
        """``ids`` that are current claims in scope without a manual record, in record order."""
        wanted = set(ids)
        return [sid for sid in self.claims if sid in wanted and self.in_scope(sid)
                and not self.records.get(sid, {}).get("manual")]

    def follow_plan(self) -> tuple[set[str], tuple[str, ...], tuple[str, ...]]:
        """Follow plan changes; returns (claims to ask the page again, pages to screen for,
        labels to ask again)."""

        changes = plan_changes(self.snapshot, self.plan)
        was_manual = {sid for sid, record in self.records.items() if record.get("manual")}
        edit = follow_all(self.records, changes, self.plan, self.after_plan_change)
        self.records = edit.assignments
        manual_cleared = {sid: ids for sid, ids in edit.cleared.items() if sid in was_manual}
        self.stats["cleared_manual"] = manual_cleared
        if manual_cleared:
            self.logger.warning(f"Deleted plan ids taken off manual assignments: {manual_cleared}")
        if self.snapshot is None:
            return set(), (), ()
        self.stats["plan_changes"] = {
            "created_pages": list(changes.created_pages), "rescoped_pages": list(changes.rescoped_pages),
            "removed_pages": list(changes.removed_pages), "changed_labels": list(changes.changed_labels),
            "removed_labels": list(changes.removed_labels),
        }
        return set(edit.reask), edit.screen_pages, changes.changed_labels

    def full_set(self, diff_ids: Iterable[str]) -> set[str]:
        """Claims asked every question: new or changed, without a record, un-pinned by the
        owner (manual in the last output, not any more), everything on rebuild or ``only``."""

        unpinned = {sid for sid, r in self.records.items()
                    if not r.get("manual") and self.base.get(sid, {}).get("manual")}
        missing = {sid for sid in self.claims if sid not in self.records}
        forced = set(self.claims) if self.rebuild or self.scope is not None else set()
        return set(self.automatic({*diff_ids, *unpinned, *missing, *forced}))

    def questions(self) -> Questions:
        """Drop removed claims, follow the plan's changes and say what to ask of which claim
        (before screening)."""

        diff = diff_inputs(
            {sid: fp for sid, fp in self.old_inputs.items() if self.in_scope(sid)},
            {sid: fp for sid, fp in self.inputs.items() if self.in_scope(sid)},
        )
        for sid in diff.removed:
            self.records.pop(sid, None)
        self.stats["removed"] = len(diff.removed)
        reask, screen_pages, changed_labels = self.follow_plan()
        full = self.full_set((*diff.new, *diff.changed))
        names_changed = sum(1 for sid, claim in self.claims.items() if self.in_scope(sid)
                            and sid not in full and self.inputs[sid] != state_fingerprint(claim))
        self.stats["names_changed"] = names_changed
        self.logger.info(f"Entity names changed, text not: {names_changed} older claim(s) left "
                         "where they are")
        page_only = set(self.automatic(reask)) - full
        rest = self.automatic(sid for sid in self.claims if sid not in full and sid not in page_only)
        label_ids = list(self.plan["labels"])
        labels = {sid: label_ids for sid in full}
        labels.update({sid: list(changed_labels) for sid in self.automatic(self.claims)
                       if sid not in full and changed_labels})
        return Questions(full, page_only, labels, rest if screen_pages else [], screen_pages)

    def assign(self, asker: Asker) -> None:
        """Ask what has to be asked and re-decide every automatic record."""

        work = self.questions()
        full, labels = work.full, work.labels
        page_only = set(work.page_only)
        if work.screened:
            page_only |= asker.screen({sid: self.claims[sid] for sid in work.screened},
                                      work.screen_pages)
        asked = [sid for sid in self.claims if sid in full or sid in page_only or sid in labels]
        results = asker.ask({sid: self.claims[sid] for sid in asked}, full | page_only, labels)
        for sid, result in results.items():
            self.records[sid] = _update(self.records.get(sid), result, full=sid in full)
        self.records = {sid: redecide(self.records[sid], list(self.plan["labels"]))
                        for sid in self.claims if sid in self.records}
        self.stats.update(full=len(full), page_only=len(page_only),
                          label_only=len(set(labels) - full - page_only),
                          classifier_requests=asker.requests)

    def estimate(self, asker: Asker, batch: bool) -> dict[str, Any]:
        """What ``assign`` + ``propose`` would do, without asking anything.

        The classifier requests are those ``assign`` sends (``Asker.estimate``): counted
        exactly for the claims asked in full, asked their page again or only labels, and the
        screening requests (mode ``"all"`` after a page change), less those the disk cache
        answers; as a separate upper bound, the page question of every screened claim (the
        screen may let any of them in). Priced with ``utils.model_prices.usd``.

        A proposal candidate is an automatic claim, not named by a proposal and not shown to
        the proposer with its current text, that can be unplaced after the run: one asked in
        full, asked its page again or screened, or unplaced now (after the plan's merges and
        deletions are followed). ``batch``: whether the proposal calls would go by
        the batch route (reported as such)."""

        work = self.questions()
        changes = plan_changes(self.snapshot, self.plan)
        plan_changed = self.snapshot is not None and any((
            changes.created_pages, changes.rescoped_pages, changes.removed_pages,
            changes.changed_labels, changes.removed_labels))
        unplaced = {sid for sid, record in self.records.items() if not record["pages"]}
        reach = self.automatic({*work.full, *work.page_only, *work.screened, *unplaced})
        named = proposed_claims(self.proposals)
        candidates = [sid for sid in reach
                      if sid not in named and self.considered.get(sid) != self.inputs[sid]]
        calls = (0 if len(candidates) < PROPOSALS_CONFIG["min_claims"]
                 else math.ceil(len(candidates) / PROPOSALS_CONFIG["max_claims_per_call"]))
        sent = asker.estimate(self.claims, work)
        model = asker.classifier.model

        def dollars(tokens: int | None) -> float | None:
            return None if tokens is None else round(usd(model, tokens), 4)

        return {"estimate": True, "after_plan_change": self.after_plan_change,
                "plan_changed": plan_changed, "claims_asked": len(work.full),
                "claims_page_asked": len(work.page_only), "claims_screened": len(work.screened),
                "proposal_candidates_max": len(candidates), "proposal_calls_max": calls,
                "proposal_batch": batch,
                "classifier_requests": sent["requests"],
                "classifier_second_requests": sent["second_requests"],
                "classifier_screen_requests": sent["screen_requests"],
                "classifier_cached": sent["cached"],
                "classifier_input_tokens": sent["input_tokens"],
                "classifier_usd": dollars(sent["input_tokens"]),
                "upper_bound_requests": sent["bound_requests"],
                "upper_bound_input_tokens": sent["bound_input_tokens"],
                "upper_bound_usd": dollars(sent["bound_input_tokens"]),
                "written": False}

    def propose(self, llm: LLMClient | None, *, ask: bool = True) -> None:
        """Ask for proposals for unplaced claims not yet named or shown (at least
        ``proposals.min_claims`` of them). ``ask=False`` only counts them: nothing is sent,
        and they stay unshown, so a later run can still propose for them."""

        named = proposed_claims(self.proposals)
        candidates = [sid for sid in self.automatic(self.records)
                      if not self.records[sid]["pages"] and sid not in named
                      and self.considered.get(sid) != self.inputs[sid]]
        self.stats["proposal_candidates"] = len(candidates)
        if not ask or len(candidates) < PROPOSALS_CONFIG["min_claims"]:
            self.stats["proposal_calls"] = 0
            return
        llm = llm or LLMClient.for_stage(PROPOSALS_CONFIG["stage"], logger=self.logger,
                                         max_tokens=PROPOSALS_CONFIG["max_output_tokens"])
        proposer = Proposer(llm, self.logger)
        made = proposer.propose(self.plan, [self.claims[sid] for sid in candidates], self.proposals)
        self.proposals += made
        self.considered.update({sid: self.inputs[sid] for sid in candidates})
        self.stats.update(proposal_calls=proposer.calls, proposal_batch=proposer.batch,
                          new_proposals=[p["title_he"] for p in made])

    def carried(self, stored: Mapping[str, str], fresh: Mapping[str, str]) -> dict[str, str]:
        """Fingerprints to write, in record order: ``fresh`` for the claims in scope, the
        ``stored`` ones for current claims out of scope of an ``--only`` run."""

        merged = {sid: fp for sid, fp in stored.items()
                  if sid in self.claims and not self.in_scope(sid)}
        merged.update({sid: fp for sid, fp in fresh.items() if self.in_scope(sid)})
        return {sid: merged[sid] for sid in self.claims if sid in merged}

    def payload(self, source: Path, plan_source: Path, classifier: Classifier) -> dict[str, Any]:
        snapshot = (plan_snapshot(self.plan) if self.scope is None or self.snapshot is None
                    else self.snapshot)
        return {
            "assignments": self.records,
            "proposals": self.proposals,
            "metadata": {
                "source": str(source),
                "plan_source": str(plan_source),
                "inputs": self.carried(self.old_inputs, self.inputs),
                "texts": self.carried(self.old_texts, self.texts),
                "plan": snapshot,
                "considered": {sid: fp for sid, fp in self.considered.items() if sid in self.claims},
                "params": ASSIGN_CONFIG,
                "classifier": f"{classifier.provider}/{classifier.model}",
                "git_commit": git_commit(),
                "generated_at": utc_now(),
                "run": self.stats,
                "summary": summary(self.records, self.plan),
            },
        }


def run(
    *,
    sources: ClaimSources = ClaimSources(),
    plan_path: Path | None = None,
    artifact: Artifact = ASSIGNMENTS,
    only: Collection[str] | None = None,
    rebuild: bool = False,
    classifier: Classifier | None = None,
    llm: LLMClient | None = None,
    estimate: bool = False,
    after_plan_change: str | None = None,
    proposals: bool = True,
) -> dict[str, Any]:
    """Assign the claims to the plan's pages and labels; see the module docstring.

    ``sources``: the files the claim records are joined from (default: the effective claims
    and entities and the audit); ``plan_path`` defaults to the
    effective (edited) plan. ``only``: (re)assign exactly these claims (short ids; asked in
    full, cached answers are free) and leave every other record and the stored plan snapshot
    as they are. ``rebuild``: ask every automatic claim again (manual records and proposals
    stay). ``classifier`` / ``llm``
    default to the configured stages (the chat client is built only when proposals are due).
    ``estimate``: ask nothing, write nothing; return ``AssignmentRun.estimate`` with the
    size checks of the largest requests (``largest_requests``: one ``{request, fits, tokens,
    limit, part}`` per ``Asker.size_checks``) and ``refused`` (``step_7_assign.estimate``). A
    run raises ``ValueError`` (``asker.size_refusal``) before any classifier call when one of
    them does not fit the classifier's limits. ``after_plan_change``: what a page change makes this run ask again,
    ``"unplaced"`` or ``"all"`` (``rules.follow_all``, which refuses any other value; default
    ``assign.after_plan_change``). ``proposals=False``: the claims left on no page are not
    sent to the proposer (``AssignmentRun.propose`` with ``ask=False``).
    Returns the run counters (``full``, ``page_only``, ``label_only``, ``names_changed``,
    ``classifier_requests``, ``proposal_calls``, ...), ``summary``, ``written`` and ``backup``.
    """

    logger = setup_step_logging(STEP_7)
    source = sources.claims or resolve_claims_path()
    plan_source = plan_path or resolve(PLAN)
    claims = load_claim_records(sources)
    plan = read_json_file(plan_source)
    errors = validation_errors(plan)
    if errors:
        raise PlanError([f"{plan_source} is not a valid C7 plan; fix it in the plan tool", *errors])
    base = read_json_if_present(artifact.original) or {}
    before = read_json_if_present(artifact.edited) or base
    job = AssignmentRun(claims, plan, before, base, rebuild=rebuild, only=only,
                        after_plan_change=after_plan_change or ASSIGN_CONFIG["after_plan_change"],
                        logger=logger)
    classifier = classifier or Classifier.for_stage(ASSIGN_CONFIG["stage"], logger=logger)
    asker = Asker(plan, classifier)
    checks = asker.size_checks(claims)
    refusal = size_refusal(checks)
    if estimate:
        return report(job.estimate(asker, proposal_batch(llm)), checks, refusal,
                      classifier.model, logger)
    if refusal:
        raise ValueError(refusal)
    job.assign(asker)
    job.propose(llm, ask=proposals)
    payload = job.payload(source, plan_source, classifier)
    result = {**job.stats, "summary": payload["metadata"]["summary"], "backup": None}
    if not rebuild and unchanged(payload, before, artifact.original,
                                 (*sources.files().values(), plan_source), COMPARED,
                                 COMPARED_METADATA):
        logger.info(f"Assignments unchanged ({len(job.records)} claims); nothing written")
        return {**result, "written": False}
    backup = guarded_write(artifact.edited, payload, backup=True)
    guarded_write(artifact.original, payload, backup=False)
    stats = payload["metadata"]["summary"]
    logger.info(
        f"Assignments written: {stats['claim_count']} claims, {stats['unplaced']} unplaced, "
        f"{stats['two_pages']} on two pages, {stats['manual']} manual; run {job.stats}; "
        f"backup {backup}"
    )
    return {**result, "written": True, "backup": str(backup) if backup else None}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Step 7: assign claims to pages (C8).")
    parser.add_argument("--rebuild", action="store_true",
                        help="ask every automatic claim again (manual records and proposals stay)")
    parser.add_argument("--only", nargs="+", metavar="SHORT_ID",
                        help="(re)assign only these claims (their short ids, g-xxxxxxxx)")
    parser.add_argument("--estimate", action="store_true",
                        help="count what a run would ask; ask nothing, write nothing")
    parser.add_argument("--after-plan-change", choices=AFTER_PLAN_CHANGE,
                        default=ASSIGN_CONFIG["after_plan_change"],
                        help="what a page added, re-worded or removed in the plan makes this run "
                             "ask again: 'unplaced' only the claims on no page (claims on a page "
                             "stay); 'all' also the claims on a re-worded or deleted page or "
                             "leaning to a re-worded one, and screens every other claim for the "
                             "new and re-worded pages. Use 'all' after splitting a page, so its "
                             "claims are spread over the two pages (default: config.json "
                             f"assign.after_plan_change, now {ASSIGN_CONFIG['after_plan_change']})")
    parser.add_argument("--no-proposals", action="store_true",
                        help="do not ask for proposals (a new page, label or wider scope) for "
                             "the claims left on no page; a later run without this flag still "
                             "can")
    args = parser.parse_args(argv)
    run(rebuild=args.rebuild, only=args.only, estimate=args.estimate,
        after_plan_change=args.after_plan_change, proposals=not args.no_proposals)


if __name__ == "__main__":
    main()
