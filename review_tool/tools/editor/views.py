"""What the Editor shows (task 127b), read from the Outline's snapshot of the pages and the fixes
(``review_tool.tools.outline.view.OutlineView``); the checks and the saves are the engine's
(``page_engine.fixes.owner_edit``, ``page_engine.runs.editor_store``).

- ``pages_list``: every planned page with text, in the plan's order: ``{page_id, title, path,
  words, saves, waiting, editable}`` (``saves``: the owner's saves of it that are on the page;
  ``waiting``: its proposals that wait for a decision, of every kind; ``editable``: false when
  it has no claims now or step 8 is to write it in full), with ``last_accept`` (the store's last
  accept when it is an owner's save: the one ``/undo`` takes back) and every page's title.
- ``page_view``: one page as it is: ``digest`` (``fix_store.page_digest`` over its saves),
  ``editable`` and ``why_not``, ``words``, ``sections`` (``{index, heading, text}``: the
  opening, then one per ``##`` heading with its sub-sections; their texts, joined, are the body
  exactly, so the screen sends back the body with the sections it changed), ``claims`` (by
  short id, for every mark of the page and every claim its history names: ``{number,
  statement, first, last, role}``, ``number`` the order of its first mark, ``null`` when it has
  none now) and ``history``.
- ``history``: every save of the page, the newest first, with its record (``note``,
  ``edits``, ``claims``, ``warnings``, ``restores``, ``status``, ``decided_at``), whether it can
  be restored (``restorable``, ``why_not``) and its differences drawn as a fix is drawn
  (``fix_highlights.fix_passages``: ``passages``, ``undrawn``), passage by passage
  (``owner_edit.passage_edits``): on the page as it is with the save put back, when it can be;
  else each passage alone (``alone``: no place on the page
  to name).
- ``edit_answer``: what a new body (or a restore) does, nothing stored: its ``edits`` drawn on
  the page as it is (``passages``, ``undrawn``), ``refused``, ``warnings``, ``leaving`` (the
  claims it takes off the page, each with its statement), ``returning`` (those a restore
  brings back), ``stopped`` (the waiting proposals it
  would leave unfit, each with its kind in words and the tab it is decided in: ``worded``, which
  words a save's answer the same way) and ``sentences`` (how many sentences the owner typed or
  changed), and ``warnings_digest``, which the save sends back (``OwnerEdit.warnings_digest``).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from page_engine.fixes.fixes_file import (
    ACCEPTED,
    EDITOR,
    FIXES,
    LANGUAGE,
    PROPOSED,
    REFINE,
    page_proposals,
)
from page_engine.fixes.owner_edit import WAITING_KINDS, EditCheck, OwnerEdit, passage_edits
from page_engine.model.checks import cited_ids, prose_words
from page_engine.model.names_in_text import link_text
from page_engine.model.sections import TOP, outline
from page_engine.runs.editor_store import edit_check
from page_engine.runs.fix_store import FixRefused, page_digest
from review_tool.tools.outline.fix_highlights import Visible, fix_passages
from review_tool.tools.outline.fixes import page_titles, shown_accept
from review_tool.tools.outline.view import OutlineView
from step_6_plan.model import find_node
from utils.wiki_links import WikiLink

# A waiting proposal's kind in words, and the tab it is decided in.
WAITING_WORDS = {FIXES: ("fix", "Outline › Fixes"), REFINE: ("refined section", "Outline › Refining"),
                 LANGUAGE: ("language edit", "Proofreading")}


def visible_of(view: OutlineView) -> Visible:
    def visible(link: WikiLink) -> str | None:
        return link_text(link, view.plan)

    return visible


def waiting(payload: Mapping[str, Any], page_id: str) -> int:
    """How many proposals of the page wait for a decision, of every kind."""
    return sum(1 for kind in WAITING_KINDS for proposal in page_proposals(payload, page_id, kind)
               if proposal["status"] == PROPOSED)


def pages_list(view: OutlineView) -> dict[str, Any]:
    """Every planned page with text (see the module docstring)."""
    payload, titles = view.wiki.fixes, page_titles(view)
    pages = []
    for page_id in view.page_ids():
        body = view.body(page_id)
        if body is None:
            continue
        job = view.jobs.get(page_id)
        page = view.plan["pages"][page_id]
        pages.append({
            "page_id": page_id, "title": titles[page_id],
            "path": [find_node(view.plan, node_id)[0]["title_he"] for node_id in page["path"]],
            "words": prose_words(body),
            "saves": sum(1 for save in page_proposals(payload, page_id, EDITOR)
                         if save["status"] == ACCEPTED),
            "waiting": waiting(payload, page_id),
            "editable": job is not None and job.source is not None})
    return {"pages": pages, "last_accept": shown_accept(payload, titles, EDITOR),
            "titles": titles}


def sections_of(body: str) -> list[dict[str, Any]]:
    """The body as the screen edits it: the opening, then one part per ``##`` heading (its
    sub-sections in it); the texts joined are the body."""
    starts = [0, *(section.start for section in outline(body) if section.level == TOP)]
    ends = [*starts[1:], len(body)]
    headings = ["", *(section.heading for section in outline(body) if section.level == TOP)]
    return [{"index": index, "heading": heading, "text": body[start:end]}
            for index, (heading, start, end) in enumerate(zip(headings, starts, ends))
            if body[start:end]]


def claims_of(view: OutlineView, check: EditCheck | None, body: str,
              named: Sequence[str]) -> dict[str, dict[str, Any]]:
    """What each claim of the body's marks and of ``named`` is (see the module docstring)."""
    records = {} if check is None else {record["id"]: record for record in check.context.records}
    numbers = {sid: number for number, sid in enumerate(cited_ids(body), start=1)}
    found = {}
    for sid in dict.fromkeys([*numbers, *named]):
        record, claim = records.get(sid), view.wiki.corpus.claims.get(sid)
        found[sid] = {
            "number": numbers.get(sid),
            "statement": record["text"] if record else (claim and " ".join(claim["claim_text"].split())),
            "first": record["first"] if record else (claim and claim["first_date"]),
            "last": record["last"] if record else (claim and claim["last_date"]),
            "role": record["role"] if record else None}
    return found


def _drawn(check: EditCheck, save: Mapping[str, Any], visible: Visible) -> dict[str, Any]:
    """A save's differences drawn (see the module docstring)."""
    before, edits = check.restore_body(save), passage_edits(save) or save["edits"]
    if before is not None:
        return {**fix_passages(before, edits, visible), "alone": False}
    drawn: dict[str, Any] = {"passages": [], "undrawn": [], "alone": True}
    for edit in edits:
        alone = fix_passages(edit["old"], [edit], visible, around=False)
        drawn["passages"] += alone["passages"]
        drawn["undrawn"] += alone["undrawn"]
    return drawn


def history(check: EditCheck, visible: Visible) -> list[dict[str, Any]]:
    """The page's saves, the newest first (see the module docstring)."""
    return [{**save, "restorable": not check.restorable(save), "why_not": check.restorable(save),
             **_drawn(check, save, visible)} for save in reversed(check.saves)]


def page_view(view: OutlineView, page_id: str) -> dict[str, Any]:
    """One page (see the module docstring); ``KeyError`` when it has no text."""
    body = view.body(page_id)
    if body is None:
        raise KeyError(page_id)
    saves = page_proposals(view.wiki.fixes, page_id, EDITOR)
    try:
        check: EditCheck | None = edit_check(view.wiki, view.jobs.get(page_id), page_id)
        why_not = None
    except FixRefused as exc:
        check, why_not = None, exc.args[0]
    named = [move["claim"] for save in saves for move in save["claims"]]
    return {"page_id": page_id, "title": page_titles(view).get(page_id),
            "digest": page_digest(view.wiki.page(page_id), saves),
            "editable": check is not None, "why_not": why_not, "words": prose_words(body),
            "waiting": waiting(view.wiki.fixes, page_id), "sections": sections_of(body),
            "claims": claims_of(view, check, body, named),
            "history": [] if check is None else history(check, visible_of(view)),
            "last_accept": shown_accept(view.wiki.fixes, page_titles(view), EDITOR)}


def worded(view: OutlineView, result: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """The claims an edit (``result``: its ``leaving``, ``returning`` and ``stopped``) takes off
    the page or brings back, each with its statement, and the waiting proposals it leaves
    unfit, each with its kind in words and its tab."""
    claims = view.wiki.corpus.claims

    def stated(moves: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        return [{**move, "statement": " ".join(claims[move["claim"]]["claim_text"].split())
                 if move["claim"] in claims else None} for move in moves]

    return {"leaving": stated(result["leaving"]), "returning": stated(result["returning"]),
            "stopped": [{**item, "words": WAITING_WORDS[item["kind"]][0],
                         "tab": WAITING_WORDS[item["kind"]][1]} for item in result["stopped"]]}


def edit_answer(view: OutlineView, check: EditCheck, found: OwnerEdit) -> dict[str, Any]:
    """What a new body or a restore does (see the module docstring)."""
    drawn = (fix_passages(check.parts.body, found.edits, visible_of(view)) if found.edits
             else {"passages": [], "undrawn": []})
    return {"edits": found.edits, **drawn, "refused": found.refused, "warnings": found.warnings,
            **worded(view, {"leaving": found.leaving, "returning": found.returning,
                            "stopped": found.stopped}),
            "sentences": len(found.sentences), "warnings_digest": found.warnings_digest}
