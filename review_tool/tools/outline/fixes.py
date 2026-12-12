"""The Fixes list of the Outline tool: what the update call proposed for each page, and whether
each proposed fix can be accepted NOW on the page as it stands (task 98); and the Language list,
the same for the language edits step 10 proposed (task 106).

Read from the Outline's snapshot (``view.OutlineView``: the wiki, the fixes file and what step
8 would do per page); the decisions themselves are ``page_engine.runs.fix_store``'s.

- ``fixes_list`` (``kind``: ``FIXES``, or ``LANGUAGE`` for the language edits): ``{file,
  exists, counts: {proposed, accepted, rejected}, pages_waiting, pages: [{page_id, title,
  proposed, accepted, rejected, done}], last_accept}``, the pages in the plan's order;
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
  (``highlights.fix_passages``): ``passages`` (``[{where, parts: [{kind: changed | context,
  text}]}]``, in page order: the paragraphs an edit touches in full, with the nearest
  unchanged paragraph and the headings before and after, edits close together in one
  passage; ``where``: the headings it stands under, ``[]`` the opening) and ``undrawn``
  (``[{old, new, found}]``: the edits that cannot be drawn in place); both empty for a
  decided fix (its ``edits`` are shown as proposed) and when the page has no base. ``digest``
  (``fix_store.page_digest``) goes back with a decision, which is refused when the page or
  its fixes changed since.
- ``language_page``: one page's language edits in the same shape (``{page_id, title, digest,
  fixes, last_accept}``), each edit with ``edits`` (its one ``{old, new}``, so it is drawn as a
  fix is), its ``warning`` and, while proposed, ``acceptable`` / ``problem`` (``language.
  LanguageCheck.alone`` on the page as it stands, as the store checks it) and its passage
  drawn without context (``fix_passages(context=False)``: the paragraph it stands in only).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from page_engine.fixes.fix import base_page, checked
from page_engine.fixes.fixes_file import (
    ACCEPTED,
    FIXES,
    LANGUAGE,
    PROPOSED,
    REJECTED,
    language_edits,
    last_accept,
    latest_ask,
    page_fixes,
    page_proposals,
)
from page_engine.fixes.language import page_check
from page_engine.model.names_in_text import link_text
from page_engine.model.text import current_text
from page_engine.runs.fix_store import page_digest
from page_engine.runs.language_store import page_and_context
from review_tool.tools.outline.highlights import fix_passages
from review_tool.tools.outline.view import OutlineView

STATUSES = (PROPOSED, ACCEPTED, REJECTED)


def shown_accept(payload: Mapping[str, Any], titles: Mapping[str, str], kind: str = FIXES
                 ) -> dict[str, Any] | None:
    """The last accept that is not undone (``fixes_file.last_accept``), as the screens of
    ``kind`` show it (``None``: none, or an accept of the other kind)."""
    entry = last_accept(payload)
    if entry is None or entry.get("kind", FIXES) != kind:
        return None
    return {"id": entry["id"], "at": entry["at"], "page_id": entry["page_id"],
            "title": titles.get(entry["page_id"]), "fixes": list(entry["fixes"])}


def _titles(view: OutlineView) -> dict[str, str]:
    return {page_id: page["title_he"] for page_id, page in view.plan["pages"].items()}


def fixes_list(view: OutlineView, path: Path, kind: str = FIXES) -> dict[str, Any]:
    """The pages that have proposals of ``kind`` (see the module docstring)."""
    payload, titles = view.wiki.fixes, _titles(view)
    stored = list(payload.get("pages") or {})
    order = [*(pid for pid in view.page_ids() if pid in stored),
             *(pid for pid in stored if pid not in titles)]
    pages, total = [], Counter()
    for page_id in order:
        counts = Counter(fix["status"] for fix in page_proposals(payload, page_id, kind))
        if not counts:
            continue
        total.update(counts)
        pages.append({"page_id": page_id, "title": titles.get(page_id),
                      **{status: counts[status] for status in STATUSES},
                      "done": counts[PROPOSED] == 0})
    return {"file": str(path), "exists": path.is_file(),
            "counts": {status: total[status] for status in STATUSES},
            "pages_waiting": sum(1 for page in pages if not page["done"]), "pages": pages,
            "last_accept": shown_accept(payload, titles, kind)}


def fixes_page(view: OutlineView, page_id: str) -> dict[str, Any]:
    """One page's fixes (see the module docstring); ``KeyError`` when it has none."""
    payload, titles = view.wiki.fixes, _titles(view)
    fixes = page_fixes(payload, page_id)
    if not fixes:
        raise KeyError(page_id)
    job = view.jobs.get(page_id)
    base = (None if job is None or job.source is None
            else base_page(current_text(job.source), job.context).page)
    shown = []
    for fix in fixes:
        acceptable, problem = False, ""
        drawn: dict[str, list[dict[str, Any]]] = {"passages": [], "undrawn": []}
        if fix["status"] == PROPOSED:
            if base is None:
                problem = ("The page has no claims now." if job is None else
                           "Step 8 is to write the page in full: its fixes no longer apply.")
            else:
                result = checked(base, fix, job.context, view.plan)
                acceptable, problem = result.acceptable, result.problem
                drawn = fix_passages(base.body, fix["edits"],
                                     lambda link: link_text(link, view.plan))
        shown.append({**fix, "acceptable": acceptable, "problem": problem, **drawn})
    ask = latest_ask(payload, page_id) or {}
    return {"page_id": page_id, "title": titles.get(page_id),
            "digest": page_digest(view.wiki.page(page_id), fixes), "fixes": shown,
            "code": {key: ask.get(key) or ([] if key != "deleted" else 0)
                     for key in ("stripped", "withheld", "deleted", "orphaned")},
            "new_claims": [sid for sid in (ask.get("delta") or {}).get("new") or []
                           if job is None or sid in job.context.main_ids],
            "last_accept": shown_accept(payload, titles)}


def language_page(view: OutlineView, page_id: str) -> dict[str, Any]:
    """One page's language edits (see the module docstring); ``KeyError`` when it has none."""
    payload, titles = view.wiki.fixes, _titles(view)
    edits = language_edits(payload, page_id)
    if not edits:
        raise KeyError(page_id)
    found = page_and_context(view.wiki, page_id)
    check = None if found is None else page_check(*found, view.plan)
    shown = []
    for edit in edits:
        acceptable, problem = False, ""
        drawn: dict[str, list[dict[str, Any]]] = {"passages": [], "undrawn": []}
        if edit["status"] == PROPOSED:
            if check is None:
                problem = "The page has no text or no claims now."
            else:
                alone = check.alone(edit)
                acceptable, problem = not alone.reason, alone.problem
                drawn = fix_passages(check.body, [edit], lambda link: link_text(link, view.plan),
                                     context=False)
        shown.append({**edit, "edits": [{"old": edit["old"], "new": edit["new"]}],
                      "acceptable": acceptable, "problem": problem, **drawn})
    return {"page_id": page_id, "title": titles.get(page_id),
            "digest": page_digest(view.wiki.page(page_id), edits), "fixes": shown,
            "last_accept": shown_accept(payload, titles, LANGUAGE)}
