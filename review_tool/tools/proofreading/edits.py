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
  paragraph and that paragraph's first sentence). An edit accepted in a reviewer's version
  (task 126) holds the model's own fields in ``model``, which is given ``edits`` too, so the
  screen draws it as a fix's model is drawn, and ``accepted_from``.

The reviews of the edits (task 126) are the Outline's code on their own file
(``outline.fix_reviews``, ``LANGUAGE_SCREENS``: ``PROOFREAD_REVIEWS_PATH``): a reviewer's
version (``{new, why}`` of the same ``old``) of a proposed edit is checked as the store checks
an accept (``LanguageCheck.alone`` on the page as it stands) and drawn in the edit's paragraph
OVER THE MODEL'S CHANGE (``version_highlights.version_passages`` with ``around=False``); each
shown version carries ``edits`` (its one ``{old, new}``) and its ``warning``
(``language.number_warning``), also when the edit is decided.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from page_engine.fixes.fixes_file import LANGUAGE, MODEL, PROPOSED, language_edits
from page_engine.fixes.language import GROUPS, edit_group, page_check
from page_engine.model.names_in_text import link_text
from page_engine.runs.fix_store import page_digest
from page_engine.runs.language_store import LANGUAGE_EDITS, page_and_context
from review_tool.tools.outline.fix_reviews import UNCHECKED, ReviewedKind, VersionShown
from review_tool.tools.outline.fixes import fixes_list, page_titles, shown_accept
from review_tool.tools.outline.fix_highlights import fix_passages
from review_tool.tools.outline.version_highlights import version_passages
from review_tool.tools.outline.view import OutlineView
from utils.wiki_links import WikiLink

NO_TEXT = "The page has no text or no claims now."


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


def change(edit: Mapping[str, Any]) -> list[dict[str, str]]:
    """An edit's one replacement as a fix's ``edits``."""
    return [{"old": edit["old"], "new": edit["new"]}]


class EditsHere:
    """A page's language edits checked and drawn on the page as it stands (see the module
    docstring); ``check`` ``None``: the page has no text or no claims now."""

    def __init__(self, view: OutlineView, page_id: str) -> None:
        found = page_and_context(view.wiki, page_id)
        self.check = None if found is None else page_check(*found, view.plan)
        self.plan = view.plan

    def visible(self, link: WikiLink) -> str | None:
        return link_text(link, self.plan)

    def checked(self, edit: Mapping[str, Any]) -> dict[str, Any]:
        """A proposed edit: ``acceptable``, ``problem`` and its paragraph (``passages``,
        ``undrawn``)."""
        if self.check is None:
            return {"acceptable": False, "problem": NO_TEXT, "passages": [], "undrawn": []}
        alone = self.check.alone(edit)
        return {"acceptable": not alone.reason, "problem": alone.problem,
                **fix_passages(self.check.body, change(edit), self.visible, around=False)}

    def version(self, edit: Mapping[str, Any], version: Mapping[str, Any]) -> dict[str, Any]:
        """A reviewer's version of ``edit`` (``version``: the edit in it): its ``edits`` and
        ``warning``, and, while the edit is proposed, its check and its drawing over the
        model's change."""
        shown = {"edits": change(version), "warning": version["warning"]}
        if edit["status"] != PROPOSED:
            return {**UNCHECKED, **shown}
        if self.check is None:
            return {**UNCHECKED, "problem": NO_TEXT, **shown}
        alone = self.check.alone(version)
        return {"acceptable": not alone.reason, "problem": alone.problem, **shown,
                **version_passages(self.check.body, change(edit), change(version), self.visible,
                                   around=False)}


def edit_versions(view: OutlineView, page_id: str) -> VersionShown:
    """How a reviewer's version of a language edit is shown on ``page_id``."""
    return EditsHere(view, page_id).version


def edits_page(view: OutlineView, page_id: str) -> dict[str, Any]:
    """One page's language edits (see the module docstring); ``KeyError`` when it has none."""
    payload, titles = view.wiki.fixes, page_titles(view)
    edits = language_edits(payload, page_id)
    if not edits:
        raise KeyError(page_id)
    here = EditsHere(view, page_id)
    shown = []
    for edit in edits:
        drawn = (here.checked(edit) if edit["status"] == PROPOSED else
                 {"acceptable": False, "problem": "", "passages": [], "undrawn": []})
        model = {MODEL: {**edit[MODEL], "edits": change(edit[MODEL])}} if MODEL in edit else {}
        shown.append({**edit, **model, "group": edit_group(edit), "edits": change(edit), **drawn,
                      "update": view.asks.proposal(page_id, edit, LANGUAGE)})
    return {"page_id": page_id, "title": titles.get(page_id),
            "digest": page_digest(view.wiki.page(page_id), edits), "fixes": shown,
            "last_accept": shown_accept(payload, titles, LANGUAGE)}


# The language edits as a kind of proposal with reviews (the Proofreading tool's screens).
LANGUAGE_SCREENS = ReviewedKind(LANGUAGE_EDITS, edits_list, edits_page, edit_versions)
