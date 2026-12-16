"""The language edits step 11 proposed, as the Proofreading tool shows them (task 106, in a tab
of their own and in two groups since task 107). Read from the Outline's snapshot
(``review_tool.tools.outline.view.OutlineView``); the decisions are
``page_engine.runs.fix_store``'s, with ``language_store.LANGUAGE_EDITS``.

- ``edits_list``: the Outline's list of pages (``outline.fixes.fixes_list`` of ``LANGUAGE``:
  ``{file, exists, counts, pages_waiting, pages: [{page_id, title, proposed, accepted,
  rejected, done}], last_accept}``, the pages in the plan's order), each page with
  ``waiting``: ``{mistake: n, rewording: n}``, its still-proposed edits of each group
  (``language.edit_group``), the list with the same two totals, and ``titles``: every planned
  page's title by id (a wiki link with no text of its own is shown as its page's title).
- ``edits_page``: one page's language edits ``{page_id, title, digest, fixes, last_accept}``
  (the shape of the Outline's page of fixes), each edit with its ``group``, ``edits`` (its one
  ``{old, new}``, so it is drawn as a fix is), its ``warning`` and, while proposed,
  ``update`` (``["new"]`` when it is of step 11's asks in the last update, ``view.asks``), and
  ``acceptable`` / ``problem`` (``language.LanguageCheck.alone`` on the page as it stands, as
  the store checks it) and its passage (``fix_passages(around=False)``: the paragraph it
  stands in, then, as context, the start of what follows: the headings up to the next
  paragraph and that paragraph's first sentence).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from page_engine.fixes.fixes_file import LANGUAGE, PROPOSED, language_edits
from page_engine.fixes.language import GROUPS, edit_group, page_check
from page_engine.model.names_in_text import link_text
from page_engine.runs.fix_store import page_digest
from page_engine.runs.language_store import page_and_context
from review_tool.tools.outline.fixes import fixes_list, page_titles, shown_accept
from review_tool.tools.outline.fix_highlights import fix_passages
from review_tool.tools.outline.view import OutlineView


def waiting_groups(edits: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    """How many of ``edits`` are still proposed, by group."""
    counts = Counter(edit_group(edit) for edit in edits if edit["status"] == PROPOSED)
    return {group: counts[group] for group in GROUPS}


def edits_list(view: OutlineView, path: Path) -> dict[str, Any]:
    """The pages that have language edits (see the module docstring)."""
    listing = fixes_list(view, path, LANGUAGE)
    payload = view.wiki.fixes
    pages = [{**page, "waiting": waiting_groups(language_edits(payload, page["page_id"]))}
             for page in listing["pages"]]
    return {**listing, "pages": pages,
            "waiting": {group: sum(page["waiting"][group] for page in pages) for group in GROUPS},
            "titles": page_titles(view)}


def edits_page(view: OutlineView, page_id: str) -> dict[str, Any]:
    """One page's language edits (see the module docstring); ``KeyError`` when it has none."""
    payload, titles = view.wiki.fixes, page_titles(view)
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
                                     around=False)
        shown.append({**edit, "group": edit_group(edit),
                      "edits": [{"old": edit["old"], "new": edit["new"]}],
                      "acceptable": acceptable, "problem": problem, **drawn,
                      "update": view.asks.proposal(page_id, edit, LANGUAGE)})
    return {"page_id": page_id, "title": titles.get(page_id),
            "digest": page_digest(view.wiki.page(page_id), edits), "fixes": shown,
            "last_accept": shown_accept(payload, titles, LANGUAGE)}
