"""The Fixes list of the Outline tool: what the update call proposed for each page, and whether
each proposed fix can be accepted NOW on the page as it stands (task 98). The list of pages
(``fixes_list``) and the last accept (``shown_accept``) also serve the language edits step 11
proposes, in the Proofreading tool (``review_tool.tools.proofreading.edits``, task 107).

Read from the Outline's snapshot (``view.OutlineView``: the wiki, the fixes file and what step
8 would do per page); the decisions themselves are ``page_engine.runs.fix_store``'s.

- ``fixes_list`` (``kind``: ``FIXES``, ``LANGUAGE`` for the language edits or ``REFINE`` for
  the refined sections of step 10, ``review_tool.tools.outline.refine``): ``{file,
  exists, counts: {proposed, accepted, rejected}, pages_waiting, pages: [{page_id, title,
  proposed, accepted, rejected, done, update, update_count}], last_accept, last_update,
  updated}``, the pages in the plan's order (``update``: ``["asked"]`` when the last update asked
  the page, ``update_count`` its proposals of those asks, ``updated`` their total;
  ``view.asks``);
  ``last_accept``: ``{id, at, page_id, title, fixes}`` of the last accept that is not undone,
  when it is of that kind (``null``: none, or one of the other kind), the one an undo puts
  back.
- ``fixes_page``: ``{page_id, title, digest, fixes: [fix + {acceptable, problem, passages}],
  code: {stripped, withheld, deleted, orphaned}, new_claims, last_accept}``; ``code``: what
  code did to the page before its latest ask, stored at that run (the claims whose marks it
  took out, the withheld claims whose sentences it deleted, how many sentences, the claims
  whose last mark went with them); ``new_claims``: the new main claims of that ask (a claim
  only rejected fixes tell is left off the page: the screen warns before a reject). A proposed fix is checked on the page as it is now (``fix.checked``, after
  what needs no model, ``fix.base_page``): ``acceptable`` and, when not, ``problem`` (why);
  a decided fix is neither. A proposed fix's edits where they stand on that page
  (``fix_highlights.fix_passages``): ``passages`` (``[{where, parts: [{kind: changed | context,
  text}]}]``, in page order: the paragraphs an edit touches in full, with the nearest
  unchanged paragraph and the headings before and after, edits close together in one
  passage; ``where``: the headings it stands under, ``[]`` the opening) and ``undrawn``
  (``[{old, new, found}]``: the edits that cannot be drawn in place); both empty for a
  decided fix (its ``edits`` are shown as proposed) and when the page has no base. ``digest``
  (``fix_store.page_digest``) goes back with a decision, which is refused when the page or
  its fixes changed since.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from page_engine.fixes.fix import Checked, PageParts, base_page, checked
from page_engine.fixes.fixes_file import (
    ACCEPTED,
    FIXES,
    PROPOSED,
    REJECTED,
    last_accept,
    latest_ask,
    page_fixes,
    page_proposals,
)
from page_engine.model.names_in_text import link_text
from page_engine.model.text import current_text
from page_engine.runs.fix_store import page_digest
from page_engine.runs.planner import Job
from review_tool.tools.outline.fix_highlights import Visible, fix_passages
from review_tool.tools.outline.version_highlights import version_passages
from review_tool.tools.outline.view import OutlineView
from utils.wiki_links import WikiLink

STATUSES = (PROPOSED, ACCEPTED, REJECTED)
# How many proposals of the listing are of the last update's asks.
UPDATED = "updated"
# A proposal checked on the page it is checked on (``fix.checked`` for a fix).
Check = Callable[[PageParts, Mapping[str, Any]], Checked]
Edits = Sequence[Mapping[str, str]]
# A proposal's edits drawn on a body, over the model's edits when it is a reviewer's version
# (``fix_drawing`` for a fix).
Draw = Callable[[str, Edits, Edits | None, Visible], dict[str, Any]]


def shown_accept(payload: Mapping[str, Any], titles: Mapping[str, str], kind: str = FIXES
                 ) -> dict[str, Any] | None:
    """The last accept that is not undone (``fixes_file.last_accept``), as the screens of
    ``kind`` show it (``None``: none, or an accept of the other kind)."""
    entry = last_accept(payload)
    if entry is None or entry.get("kind", FIXES) != kind:
        return None
    return {"id": entry["id"], "at": entry["at"], "page_id": entry["page_id"],
            "title": titles.get(entry["page_id"]), "fixes": list(entry["fixes"])}


def page_titles(view: OutlineView) -> dict[str, str]:
    return {page_id: page["title_he"] for page_id, page in view.plan["pages"].items()}


def fixes_list(view: OutlineView, path: Path, kind: str = FIXES) -> dict[str, Any]:
    """The pages that have proposals of ``kind`` (see the module docstring)."""
    payload, titles = view.wiki.fixes, page_titles(view)
    stored = list(payload.get("pages") or {})
    order = [*(pid for pid in view.page_ids() if pid in stored),
             *(pid for pid in stored if pid not in titles)]
    pages, total = [], Counter()
    asks = view.asks
    for page_id in order:
        proposals = page_proposals(payload, page_id, kind)
        counts = Counter(fix["status"] for fix in proposals)
        if not counts:
            continue
        total.update(counts)
        updated = sum(1 for fix in proposals if asks.proposal(page_id, fix, kind))
        total[UPDATED] += updated
        pages.append({"page_id": page_id, "title": titles.get(page_id),
                      **{status: counts[status] for status in STATUSES},
                      "done": counts[PROPOSED] == 0, "update": asks.page(page_id, kind),
                      "update_count": updated})
    return {"file": str(path), "exists": path.is_file(), "last_update": asks.update.summary(),
            "updated": total[UPDATED], "counts": {status: total[status] for status in STATUSES},
            "pages_waiting": sum(1 for page in pages if not page["done"]), "pages": pages,
            "last_accept": shown_accept(payload, titles, kind)}


def page_base(view: OutlineView, page_id: str) -> tuple[Job | None, PageParts | None]:
    """What step 8 would do with the page and the page its fixes are checked on (after what
    needs no model, ``fix.base_page``); ``None`` when the page has no text or no claims."""
    job = view.jobs.get(page_id)
    base = (None if job is None or job.source is None
            else base_page(current_text(job.source), job.context).page)
    return job, base


def fix_check(view: OutlineView, job: Job) -> Check:
    """How a fix of ``job``'s page is checked: as an accept checks it (``fix.checked``)."""
    return lambda base, fix: checked(base, fix, job.context, view.plan)


def fix_drawing(body: str, edits: Edits, over: Edits | None, visible: Visible
                ) -> dict[str, Any]:
    """A fix's edits where they stand on ``body`` (``fix_highlights.fix_passages``), or, a
    reviewer's version, over the model's edits ``over`` (``version_highlights.
    version_passages``, which adds ``against_model``)."""
    return (fix_passages(body, edits, visible) if over is None
            else version_passages(body, over, edits, visible))


def checked_here(view: OutlineView, job: Job | None, base: PageParts | None,
                 fix: Mapping[str, Any], over: Mapping[str, Any] | None = None,
                 check: Callable[[OutlineView, Job], Check] = fix_check,
                 draw: Draw = fix_drawing) -> dict[str, Any]:
    """A proposed fix checked on the page as it is now (``page_base``; ``check``: how a
    proposal of its kind is checked, ``draw``: how it is drawn): ``acceptable``, ``problem``
    and its edits where they stand (``passages``, ``undrawn``); ``over``: the model's fix
    that ``fix``, a reviewer's version of it, is drawn over (which adds ``against_model``)."""
    if base is None:
        return {"acceptable": False, "passages": [], "undrawn": [],
                **({} if over is None else {"against_model": False}),
                "problem": ("The page has no claims now." if job is None else
                            "Step 8 is to write the page in full: its fixes no longer apply.")}
    result = check(view, job)(base, fix)

    def visible(link: WikiLink) -> str | None:
        return link_text(link, view.plan)

    drawn = draw(base.body, fix["edits"], None if over is None else over["edits"], visible)
    return {"acceptable": result.acceptable, "problem": result.problem, **drawn}


def fixes_page(view: OutlineView, page_id: str) -> dict[str, Any]:
    """One page's fixes (see the module docstring); ``KeyError`` when it has none."""
    payload, titles = view.wiki.fixes, page_titles(view)
    fixes = page_fixes(payload, page_id)
    if not fixes:
        raise KeyError(page_id)
    job, base = page_base(view, page_id)
    shown = []
    for fix in fixes:
        here = (checked_here(view, job, base, fix) if fix["status"] == PROPOSED else
                {"acceptable": False, "problem": "", "passages": [], "undrawn": []})
        shown.append({**fix, **here, "update": view.asks.proposal(page_id, fix, FIXES)})
    ask = latest_ask(payload, page_id) or {}
    return {"page_id": page_id, "title": titles.get(page_id),
            "digest": page_digest(view.wiki.page(page_id), fixes), "fixes": shown,
            "code": {key: ask.get(key) or ([] if key != "deleted" else 0)
                     for key in ("stripped", "withheld", "deleted", "orphaned")},
            "new_claims": [sid for sid in (ask.get("delta") or {}).get("new") or []
                           if job is None or sid in job.context.main_ids],
            "last_accept": shown_accept(payload, titles)}
