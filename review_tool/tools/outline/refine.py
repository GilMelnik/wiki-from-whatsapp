"""The refined sections step 10 proposed (task 120), as the Outline tool serves them for the
screen of task 121: a page's proposals, each checked on the page as it stands now and drawn
where it stands, by the code the Fixes view uses (``fixes``, ``fix_reviews``).

- The list is ``fixes.fixes_list`` of the kind ``REFINE`` (the pages with refined sections and
  their counts by status, ``last_accept`` when the last accept is one of refined sections).
- ``refine_page``: ``{page_id, title, digest, fixes: [proposal + {acceptable, problem, passages,
  undrawn, update}], ask: {at, model, sections, unchanged, words, dropped_language, odd} | null,
  last_accept}``. ``fixes`` holds the page's refined sections in order with their stored fields
  (``section``, ``heading``, ``why``: the model's note, ``edits``, ``left_out`` with the model's
  ``why``, ``warnings``, ``status``, ``problem`` as stored at the run …), and for a proposed one
  ``acceptable`` and ``problem`` worked out NOW by the check of an accept
  (``refine.refine_checked``, ``refine_check``: its claims left out resolved on the page as it
  stands, the page's other still-proposed sections not applied) and its edit drawn where it
  stands (``passages``, ``undrawn``); a decided one is not checked or drawn. ``update`` is
  ``[]`` (step 10 keeps no record of an update's asks). ``ask``: the page's latest refine ask.
  ``digest`` goes back with a decision, refused when the page or its refined sections changed.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from page_engine.fixes.fix import Checked, PageParts
from page_engine.fixes.fixes_file import PROPOSED, REFINE, latest_of, side_proposals, side_waiting
from page_engine.fixes.refine import refine_checked
from page_engine.runs.fix_store import page_digest
from page_engine.runs.planner import Job
from review_tool.tools.outline.fixes import (
    Check,
    checked_here,
    page_base,
    page_titles,
    shown_accept,
)
from review_tool.tools.outline.view import OutlineView

DECIDED = {"acceptable": False, "problem": "", "passages": [], "undrawn": []}
ASK_KEYS = ("at", "model", "sections", "unchanged", "words", "dropped_language", "odd")


def refine_check(view: OutlineView, job: Job) -> Check:
    """How a refined section of ``job``'s page is checked: as an accept checks it, the page's
    other still-proposed refined sections not applied."""

    def check(base: PageParts, proposal: Mapping[str, Any]) -> Checked:
        others = [other for other in side_waiting(view.wiki.fixes, job.page_id, REFINE)
                  if other["id"] != proposal["id"]]
        return refine_checked(base, proposal, others, job.context, view.plan)

    return check


def refine_page(view: OutlineView, page_id: str) -> dict[str, Any]:
    """One page's refined sections (see the module docstring); ``KeyError`` when it has none."""
    payload, titles = view.wiki.fixes, page_titles(view)
    proposals = side_proposals(payload, page_id, REFINE)
    if not proposals:
        raise KeyError(page_id)
    job, base = page_base(view, page_id)
    shown = [{**proposal,
              **(checked_here(view, job, base, proposal, check=refine_check)
                 if proposal["status"] == PROPOSED else DECIDED),
              "update": []} for proposal in proposals]
    ask = latest_of(payload, page_id, REFINE)
    return {"page_id": page_id, "title": titles.get(page_id),
            "digest": page_digest(view.wiki.page(page_id), proposals), "fixes": shown,
            "ask": None if ask is None else {key: ask.get(key) for key in ASK_KEYS},
            "last_accept": shown_accept(payload, titles, REFINE)}
