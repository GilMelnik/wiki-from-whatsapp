"""What happens to each planned page in a run of step 8 or step 9 (``PagePlanner``; the run
itself is ``page_engine.runs.page_run.PageRun``), and what the mover and the fix store find a
page due for.

A page is WRITTEN in full when it has no text yet, its writer changed, ``--rebuild`` asks for
it, or more than ``pages.update.rewrite_changed_share`` of its claims changed. Otherwise it is
asked for FIXES (``update``; task 98) when its claims or brief changed since its text was
stored, or when a section move touched it and it has not been asked about that move
(``moves_due``); one request covers both. A page whose fixes still wait for the owner (the
fixes file, ``fixes_file``) and that nothing changed for since it was asked is WAITING: no call
until something changes again. A page asked again covers again what the asks whose fixes it
drops covered (their moves; their claims stay due in its delta). Every other page is KEPT.

Each step asks the update pages for its own reason (``asked_for``): step 8 those whose CLAIMS
changed, step 9 those a MOVE touched. A page due for both is in both lists and is asked once,
about everything due, by whichever step runs first; the other step then finds it waiting (its
claims asked) or no move due for it.

A page that only LOST CLAIMS IT NEVER TOLD is SETTLED by code, with no model call (task 99):
its claim delta holds only removed claims (its brief the same), no move is due for it, and
what code does before an update (``fix.base_page``) leaves its body as it is (no removed
claim has a mark in it, no sentence is deleted). Nothing is there for a model to fix: the run
stores code's changes (those claims leave its ``left_out`` and its points) with its state
advanced, as for a waiting page whose code changes are not stored yet, and it is kept (or
waiting) on the next run. This comes before the full-write share: losing such claims is no
reason to write a page again. It stays movable.

A claim whose record changed ONLY in its entity names since the page's state was stored is not
a changed claim (task 115; ``inputs.names_only``): the stored state is taken ``rebased`` on
today's before anything is compared (an ask's state too), so the claim is in no delta, makes no
page due and counts in no changed share; the run stores the page's state with its record of
today whenever it stores the page (counted in ``names_changed``). A state stored before
``facts`` existed compares as before.

A page's claims are DUE (``Job.claims_due``: no section may move from or to it) when they or its
brief changed since its text was stored and no ask whose fixes still wait covers that change,
apart from the claims moves carried (the owner is in the middle of moving: a page whose fixes
wait stays movable after a move).
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from page_engine.fixes.ask import UpdateCall
from page_engine.fixes.fix import Fix, base_page
from page_engine.fixes.fixes_file import asked_moves, latest_ask, proposed
from page_engine.fixes.moves_due import Touch, due
from page_engine.fixes.update_prompt import ClaimDelta
from page_engine.model.front_matter import LabelRule
from page_engine.model.inputs import (
    UPDATE_CONFIG,
    Corpus,
    PageContext,
    names_only,
    page_state,
    rebased,
    writer_fingerprint,
)
from page_engine.model.text import current_text
from utils.reconcile import diff_inputs

KEEP, WAITING, UPDATE, WRITE, SETTLE = "keep", "waiting", "update", "write", "settle"
# Why an update asks a page (``Job.reasons``), and so which step asks it (``asked_for``).
CLAIMS, MOVES = "claims", "moves"


def changed_share(delta: ClaimDelta, claim_count: int) -> float:
    """How much of a page's material changed: (new + changed + removed) / (now + removed)."""
    touched = len(delta.new) + len(delta.changed) + len(delta.removed)
    return touched / max(claim_count + len(delta.removed), 1)


@dataclass
class Job:
    """What happens to one page in this run: ``write``, ``update`` (ask for fixes), ``keep``,
    ``waiting`` (asked about its state already; its fixes wait for the owner) or ``settle``
    (it only lost claims it never told: code stores the change, no call).
    ``touches``: the move events it is due for; ``claims_due``: its claims or brief changed
    since its text was stored and it was not asked about that yet."""

    page_id: str
    mode: str
    context: PageContext
    state: dict[str, Any]
    source: dict[str, Any] | None = None   # the effective page (owner edits included)
    delta: ClaimDelta | None = None
    touches: list[Touch] = field(default_factory=list)
    claims_due: bool = False

    @property
    def movable(self) -> bool:
        """Whether a section may be moved from or to the page now: it is written and step 8
        has nothing to write for its claims (moves to be asked about, fixes waiting and claims
        it never told that left it do not count)."""
        return (self.mode in (KEEP, WAITING, SETTLE)
                or (self.mode == UPDATE and not self.claims_due))

    @property
    def reasons(self) -> list[str]:
        """Why an update asks the page: ``claims`` and / or ``moves``."""
        return [reason for reason, due in ((CLAIMS, self.claims_due),
                                           (MOVES, bool(self.touches))) if due]


class PagePlanner:
    """What happens to every planned page in one run (see the module docstring)."""

    def __init__(self, corpus: Corpus, previous: Mapping[str, Any], effective: Mapping[str, Any],
                 *, model: str, rebuild: bool, only: Collection[str] | None,
                 logger: logging.Logger, fixes: Mapping[str, Any] | None = None,
                 moves: Sequence[Mapping[str, Any]] = ()) -> None:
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
        self.fixes: Mapping[str, Any] = fixes or {}
        self.touches = due(moves, asked_moves(self.fixes))
        # The moves a page asked again is asked about: also those of the asks whose
        # still-proposed fixes the new request drops.
        self.asked_again = due(moves, asked_moves(self.fixes, settled=True))
        self.asks: dict[str, tuple[UpdateCall, list[Fix]]] = {}
        self.finished: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}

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
        self.logger.info(f"Entity names changed, nothing else: {self.stats['names_changed']} "
                         "claim(s) of pages not counted as changed")
        dropped = sorted(set(self.old_pages) - set(self.corpus.plan["pages"]))
        if dropped:
            self.logger.info(f"Pages no longer in the plan, dropped: {dropped}")
        self.stats["dropped"] += len(dropped)
        return self.jobs

    def _job(self, page_id: str, context: PageContext, old_page: dict[str, Any] | None) -> Job:
        state = page_state(context, self.writer)
        old_state = self.old_states.get(page_id)
        source = self.effective.get(page_id, old_page) or old_page
        if self.rebuild or old_page is None or old_state is None or old_state["writer"] != self.writer:
            return Job(page_id, WRITE, context, state)
        # A claim whose entity names alone changed is no change for the page (task 115): the
        # stored state takes its record of today, and is stored so whenever the page is.
        self.stats["names_changed"] += len(names_only(old_state, state))
        old_state = self.old_states[page_id] = rebased(old_state, state)
        touches = self.touches.get(page_id, [])
        again = self.asked_again.get(page_id, [])
        waiting = bool(proposed(self.fixes, page_id))
        if all(state[key] == old_state[key] for key in ("brief", "claims")):
            if touches:
                return Job(page_id, UPDATE, context, state, source, ClaimDelta(), again)
            return Job(page_id, WAITING if waiting else KEEP, context, {**old_state, **state},
                       source)
        diff = diff_inputs(old_state["claims"], state["claims"])
        delta = ClaimDelta(diff.new, diff.changed, diff.removed,
                           brief_changed=state["brief"] != old_state["brief"])
        if not touches and self._untold_only(context, source, delta):
            self.logger.info(f"{page_id}: lost only claims it never told "
                             f"({', '.join(delta.removed)}); code settles it, no model call")
            return Job(page_id, SETTLE, context, state, source, delta)
        share = changed_share(delta, len(context.records))
        if share > UPDATE_CONFIG["rewrite_changed_share"]:
            self.logger.info(f"{page_id}: {share:.0%} of its claims changed; rewriting in full")
            return Job(page_id, WRITE, context, state)
        claims_due = not waiting or self._unasked(page_id, state, again)
        if not claims_due and not touches:
            return Job(page_id, WAITING, context, state, source, delta)
        if source != old_page:
            self.logger.info(f"{page_id}: its manual edit is the text this update asks fixes to")
        return Job(page_id, UPDATE, context, state, source, delta, again, claims_due=claims_due)

    @staticmethod
    def _untold_only(context: PageContext, source: Mapping[str, Any], delta: ClaimDelta
                     ) -> bool:
        """Whether the page only lost claims it never told: its delta holds removed claims
        only, and code's own changes before an update (``fix.base_page``) leave its body as
        it is."""
        if not delta.removed or delta.new or delta.changed or delta.brief_changed:
            return False
        current = current_text(source)
        return base_page(current, context).page.body == current["body"]

    def _unasked(self, page_id: str, state: Mapping[str, Any], touches: Sequence[Touch]) -> bool:
        """Whether a page whose fixes wait has a claim or brief change its latest ask did not
        cover, apart from the claims of the moves due for it."""
        ask = latest_ask(self.fixes, page_id)
        if ask is None:
            return True
        asked = rebased(ask["page_state"], state)
        moved = {sid for touch in touches for sid in touch.event.claims}
        changed = {sid for sid in {*asked["claims"], *state["claims"]}
                   if asked["claims"].get(sid) != state["claims"].get(sid)}
        return bool(changed - moved) or asked["brief"] != state["brief"]

    def asked_for(self, reason: str) -> list[Job]:
        """The ``update`` jobs whose ``reasons`` hold ``reason`` (``CLAIMS``: step 8 asks them;
        ``MOVES``: step 9 does), in the plan's order."""
        return [job for job in self.jobs if job.mode == UPDATE and reason in job.reasons]
