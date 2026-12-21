"""The refined sections step 10 proposed (task 120), as the Outline tool serves them for the
screen of task 121: a page's proposals, each checked on the page as it stands now and drawn
where it stands, by the code the Fixes view uses (``fixes``, ``fix_reviews``).

- The list is ``fixes.fixes_list`` of the kind ``REFINE`` (the pages with refined sections and
  their counts by status, ``last_accept`` when the last accept is one of refined sections).
- ``refine_page``: ``{page_id, title, digest, fixes: [proposal + {acceptable, problem, passages,
  undrawn, update}], ask: {at, model, sections, proposals, unchanged, words, dropped_language,
  odd} | null, claims: {short id: text}, last_accept}``. ``fixes`` holds the page's refined
  sections in order with their stored fields (``section``, ``heading``, ``why``: the model's
  note, ``edits``, ``left_out`` with the model's ``why``, ``warnings``, ``status``, ``problem``
  as stored at the run …), and for a proposed one ``acceptable`` and ``problem`` worked out NOW
  by the check of an accept (``refine.refine_checked``, ``refine_check``: its claims left out
  resolved on the page as it stands, the page's other still-proposed sections not applied) and
  its edit drawn where it stands (``passages``, ``undrawn``: ``section_drawing``); a decided one
  is not checked or drawn. ``update`` is ``[]`` (step 10 keeps no record of an update's asks).
  ``ask``: the page's latest refine ask (``sections``: how many the page has, ``proposals``:
  how many it changed, ``unchanged``: how many the model gave back as they were). ``claims``:
  the text of each claim a proposal leaves out or whose mark stands in a refined section as it
  is now (so a reviewer's version that leaves out another claim of the section is named too),
  from the page's claim records. ``digest`` goes back with a decision, refused when the page or
  its refined sections changed.

A refined section is drawn WHOLE (``section_drawing``): one passage of every paragraph of the
section in page order, the step's change in it word by word as a fix's is
(``fix_highlights.drawable``; a reviewer's version over the model's change,
``version_highlights.version_marked``), each run of paragraphs it does not touch a CONTEXT part,
each run it changes a CHANGED part; ``where`` is the section's heading (``[]``: the opening).
A drawing that reaches outside the section is drawn as a fix's is
(``fix_highlights.marked_passages``).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from page_engine.fixes.fix import Checked, PageParts
from page_engine.fixes.fixes_file import PROPOSED, REFINE, latest_of, side_proposals, side_waiting
from page_engine.fixes.refine import refine_checked
from page_engine.model.checks import cited_ids, plain as checks_plain
from page_engine.model.paragraphs import blocks_in
from page_engine.model.sections import TOP, outline
from page_engine.runs.fix_store import page_digest
from page_engine.runs.planner import Job
from review_tool.tools.outline.fix_highlights import Visible, drawable, marked_passages
from review_tool.tools.outline.fixes import (
    Check,
    Edits,
    checked_here,
    page_base,
    page_titles,
    shown_accept,
)
from review_tool.tools.outline.highlights import (
    ADDED,
    CHANGED,
    CONTEXT,
    OPEN,
    REMOVED,
    Edit,
    edited,
)
from review_tool.tools.outline.version_highlights import READS, version_marked
from review_tool.tools.outline.view import OutlineView

DECIDED = {"acceptable": False, "problem": "", "passages": [], "undrawn": []}
ASK_KEYS = ("at", "model", "sections", "proposals", "unchanged", "words", "dropped_language",
            "odd")


def refine_check(view: OutlineView, job: Job) -> Check:
    """How a refined section of ``job``'s page is checked: as an accept checks it, the page's
    other still-proposed refined sections not applied."""

    def check(base: PageParts, proposal: Mapping[str, Any]) -> Checked:
        others = [other for other in side_waiting(view.wiki.fixes, job.page_id, REFINE)
                  if other["id"] != proposal["id"]]
        return refine_checked(base, proposal, others, job.context, view.plan)

    return check


def _section_of(body: str, start: int, visible: Visible) -> tuple[int, int, list[str]]:
    """The bounds of the section of ``body`` that ``start`` stands in (section 0: before the
    first ``##``; a ``##``: from after its heading line to the next ``##``) and its heading as
    a reader sees it (``[]``: the opening)."""
    tops = [section for section in outline(body) if section.level == TOP]
    found = [section for section in tops if section.start <= start]
    if not found:
        return 0, tops[0].start if tops else len(body), []
    top = found[-1]
    return top.text_start, top.end, [checks_plain(top.heading, visible)]


def section_passages(body: str, spans: Sequence[Edit], visible: Visible,
                     reads: tuple[str, str]) -> list[dict[str, Any]]:
    """The marked ``spans`` of ``body`` drawn as one passage of the whole section they stand
    in (see the module docstring); ``reads``: the kinds to drop to read the page before and
    after, for a drawing that reaches outside the section."""
    if not spans:
        return []
    first, last, where = _section_of(body, min(span[0] for span in spans), visible)
    if any(span[0] < first or span[1] > last for span in spans):
        return marked_passages(body, spans, visible, reads=reads)
    marked = edited(body, first, last, spans)[0]
    runs: list[list[Any]] = []  # [kind, start, end]
    for block in blocks_in(marked, 0, len(marked)):
        kind = CHANGED if OPEN in block.text else CONTEXT
        if runs and runs[-1][0] == kind:
            runs[-1][2] = block.end
        else:
            runs.append([kind, block.start, block.end])
    return [{"where": where,
             "parts": [{"kind": kind, "text": marked[start:end]} for kind, start, end in runs]}]


def section_drawing(body: str, edits: Edits, over: Edits | None, visible: Visible
                    ) -> dict[str, Any]:
    """A refined section's edit drawn on ``body`` as the whole section (``section_passages``),
    or, a reviewer's version, over the model's edits ``over`` (``against_model``; ``False``,
    drawn against the page alone, when the model's edits cannot be drawn whole)."""
    if over is not None:
        found = version_marked(body, over, edits)
        if found is not None:
            spans, undrawn = found
            return {"passages": section_passages(body, spans, visible, (READS["P"], READS["R"])),
                    "undrawn": undrawn, "against_model": True}
    drawing = drawable(body, edits)
    spans = [(group.first, group.last, group.marked) for group in drawing.groups]
    return {"passages": section_passages(body, spans, visible, (ADDED, REMOVED)),
            "undrawn": drawing.undrawn, **({} if over is None else {"against_model": False})}


def claim_texts(job: Job | None, proposals: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """The text of each claim the ``proposals`` leave out or whose mark stands in the text they
    change, from the page's claim records (``{}``: the page has no claims now)."""
    if job is None:
        return {}
    named = {entry["claim"] for proposal in proposals for entry in proposal["left_out"]}
    named |= {sid for proposal in proposals for edit in proposal["edits"]
              for sid in cited_ids(edit["old"])}
    return {record["id"]: record["text"] for record in job.context.records
            if record["id"] in named}


def refine_page(view: OutlineView, page_id: str) -> dict[str, Any]:
    """One page's refined sections (see the module docstring); ``KeyError`` when it has none."""
    payload, titles = view.wiki.fixes, page_titles(view)
    proposals = side_proposals(payload, page_id, REFINE)
    if not proposals:
        raise KeyError(page_id)
    job, base = page_base(view, page_id)
    shown = [{**proposal,
              **(checked_here(view, job, base, proposal, check=refine_check,
                              draw=section_drawing)
                 if proposal["status"] == PROPOSED else DECIDED),
              "update": []} for proposal in proposals]
    ask = latest_of(payload, page_id, REFINE)
    return {"page_id": page_id, "title": titles.get(page_id),
            "digest": page_digest(view.wiki.page(page_id), proposals), "fixes": shown,
            "ask": None if ask is None else {key: ask.get(key) for key in ASK_KEYS},
            "claims": claim_texts(job, proposals),
            "last_accept": shown_accept(payload, titles, REFINE)}
