"""The fixes file: what each written page was asked about, the fixes the update call proposed
and the owner's decisions on them (task 98, part D). ``PAGE_FIXES_PATH``, 2-space JSON,
written under its lock::

    {"pages": {page_id: {
        "asks": [{ask, at, model, reasons, delta: {new, changed, removed, brief_changed},
                  moves: [move id], page_state: {writer, brief, claims, facts?},
                  stripped: [short id],
                  withheld: [short id], deleted: n, orphaned: [short id], fixes: n,
                  keys: [fix fingerprint]}],
        "fixes": [{id, ask, kind, why, edits, joins, points, left_out,
                   status, problem, decided_at, model?, accepted_from?}],
        "covered": [move id],
        "language": {
            "asks": [{ask, at, model, new_sentences, edits: n, dropped: {reason: n}}],
            "edits": [{id, ask, old, new, kind, why, warning, sentences: [fingerprint],
                       status, problem, decided_at, made?, model?, accepted_from?}]},
        "refine": {
            "asks": [{ask, at, model, sections, proposals, unchanged, words: {now, target},
                      dropped_language, odd: [text]}],
            "proposals": [{id, ask, section, heading, kind: "refine", why, edits, joins,
                           points, left_out: [{claim, reason, why}], warnings: [text],
                           status, problem, decided_at, model?, accepted_from?}]}}},
     "accepts": [{id, at, page_id, ask, fixes: [fix id], backups: {name: path | null},
                  written: {name: {path, sha1 | null}}, kind?, undone?}],
     "metadata": {generated_at, git_commit, summary: {asks, proposed, accepted, rejected,
                  waiting_fixes, waiting_pages, language: {asks, proposed, accepted,
                  rejected, waiting_edits, waiting_pages}, refine: {asks, proposed,
                  accepted, rejected, waiting_proposals, waiting_pages}}}}

An ASK is one update request of one page: when, the model, why the page was due
(``reasons``: ``claims`` and / or ``moves``), its claim delta, the moves it covered, the page
state (``inputs.page_state``) the request was built from, what code did to the page before it
(``fix.base_page``, stored with the page at the run: the claims whose marks it took out, the
withheld claims whose sentences it deleted, how many sentences, and the page's claims whose
last mark went with those sentences, asked about as new) and how many fixes it
proposed, with a fingerprint of each (``keys``: an ask answered again from the cache proposes
nothing new). ``covered``: the moves a page written in full no longer has to be asked about. A FIX keeps the model's fields
(``page_engine.fixes.fix``), a stable ``id`` (``<page_id>:<ask>.<n>``), its ``status``
(``proposed``, ``accepted`` or ``rejected``), ``decided_at`` (``null`` until decided) and
``problem``: why it could not be accepted when it was proposed (``""``: it could; the Outline
works it out again on the page as it is when it shows it). When a page is asked again its
still-proposed fixes are dropped (the new request covers again what their asks covered); its
decided ones and every ask stay as history. When a move is undone, the still-proposed fixes of
the asks that covered it are dropped. A fix the owner accepted in a reviewer's version (task 116,
``fix_store.FixStore.accept_as``) holds that version's fields (what was applied), the model's
own fields in ``model`` (``FIX_FIELDS``; ``model_version``) and who proposed the version in
``accepted_from`` (``["reader-2"]``); an undo of that accept gives it back the model's fields.

``language`` holds the LANGUAGE EDITS step 11 proposed for the page (task 106,
``page_engine.fixes.language``), apart from its asks and fixes so that nothing that reads those
sees them (the planner, ``summary``, ``proposed``): one ask per step-11 run that read the page
(how many sentences it had never read, how many edits it proposed and how many it dropped, by
reason) and one entry per edit: the editor's fields, a stable ``id``
(``<page_id>:L<ask>.<n>``), ``warning`` (``language.number_warning``, ``null``: none),
``sentences`` (the fingerprints of the sentences its ``old`` stood in at the run), ``status``,
``problem``, ``decided_at`` and, once accepted, ``made`` (the fingerprints of the sentences its
new text stands in). An edit accepted in a reviewer's version (task 126) holds that version's
``new``, ``why`` and ``warning``, the model's ``old, new, kind, why, warning`` in ``model`` and
``accepted_from``, as a fix does. A page step 11 reads again, or that step 8 or step 9 asks
(``record_ask``) or writes in full, drops its still-proposed language edits; the decided ones
and every ask stay.
A file written before task 106 has no ``language`` lists and is read as it is.

``refine`` holds the REFINED SECTIONS step 10 proposed for the page (task 120,
``page_engine.fixes.refine``), apart in the same way: one ask per step-10 run that sent the page
(how many sections it changed, how many proposals were stored and how many sections came back
unchanged, the page's words and the target, how many still-proposed language edits the send
dropped, what of the answer could not be used) and one PROPOSAL per changed section: a fix's
fields (``kind`` ``refine``; ``why``: the model's note; ``edits``: one, the section's text as it
stood → its new text; ``joins`` and ``points`` empty; ``left_out``: the entries of the model's
page-wide list for the main claims whose marks stood in the section, each with the model's
``why``), the section's number and heading line, a stable ``id`` (``<page_id>:R<ask>.<n>``),
``warnings`` (short English lines for the owner) and the fields of a fix's decision. A page step
10 sends again, or that step 8 or step 9 asks or writes in full, drops its still-proposed
refined sections; a page step 10 sends drops its still-proposed language edits.

``editor`` holds the OWNER'S OWN EDITS of the page, made in the review site's Editor (task
127b, ``page_engine.fixes.owner_edit``, ``page_engine.runs.editor_store``): one SAVE per
"Save", never a proposal (nothing reads it as one: the planner, ``summary``, ``proposed`` and
the Outline and Proofreading screens read only the other lists): ``{id: "<page_id>:E<n>",
kind: "edit" | "restore", note, edits: [{old, new}], claims: [{claim, role, mark, from, to}],
warnings: [text], sentences: [fingerprint], restores: save id | null, status, problem,
decided_at, undone_at?}``. ``edits`` is the save's record of what changed, the fewest
replacements (``page_engine.model.body_diff``); ``claims`` how the save moved each claim
whose marks or point it changed (``mark``: ``gone``, ``back``, ``untold``, ``told``; ``from``
/ ``to``: ``{"point": {kind, statement}}``, ``{"left_out": reason}`` or ``null``);
``sentences`` the sentences the owner typed or changed, recorded proofread on the page;
``restores`` the save a restore puts back. ``status`` is ``accepted`` (the save is on the
page) or ``undone`` (the store's undo put the files back, ``undone_at``); ``decided_at`` is
when it was saved. A page that only has saves has empty ``asks`` and ``fixes``.

``accepts`` is the record each accept leaves for its undo (``page_engine.runs.fix_store``), of
fixes or (``kind``: ``language``, ``refine`` or ``editor``) of the other kinds. Short ids, ids
and the edits only; the file is private like the pages.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from page_engine.fixes.fix import Fix, PageParts, named_claims
from page_engine.model.checks import cited_ids
from page_engine.model.inputs import (
    FACTS,
    PageContext,
    matching_facts,
    rebased,
    with_facts,
)
from page_engine.model.points import EDITOR_REASON
from page_engine.model.text import current_text
from step_5_same_complaint.withhold import REASON as WITHHELD
from utils.json_io import read_json_if_present, write_json_file
from utils.logging_setup import git_commit
from utils.reconcile import fingerprint
from utils.timestamps import utc_now_z

PROPOSED, ACCEPTED, REJECTED = "proposed", "accepted", "rejected"
# The status of an owner's save the store's undo took back (``editor``).
UNDONE = "undone"
STATE_KEYS = ("writer", "brief", "claims")
# The three kinds of proposal and the owner's own edits (an accept of any but the fixes records
# its kind).
FIXES, LANGUAGE, REFINE, EDITOR = "fixes", "language", "refine", "editor"
# Where a page keeps the items of a kind other than the fixes: its own list of them.
SIDE_LISTS = {LANGUAGE: "edits", REFINE: "proposals", EDITOR: "saves"}
MADE = "made"
# A fix's model fields; a fix accepted in a reviewer's version keeps the model's in ``MODEL``.
FIX_FIELDS = ("kind", "why", "edits", "joins", "points", "left_out")
MODEL, ACCEPTED_FROM = "model", "accepted_from"


def empty() -> dict[str, Any]:
    return {"pages": {}, "accepts": []}


def read_fixes(path: Path) -> dict[str, Any]:
    """The fixes file (an empty one when there is none)."""
    return {**empty(), **(read_json_if_present(path) or {})}


def write_fixes(path: Path, payload: dict[str, Any]) -> None:
    """Write the fixes file with its metadata; the caller holds its lock."""
    payload["metadata"] = {"generated_at": utc_now_z(), "git_commit": git_commit(),
                           "summary": {**summary(payload),
                                       LANGUAGE: language_summary(payload),
                                       REFINE: side_summary(payload, REFINE)}}
    write_json_file(payload, path)


def summary(payload: Mapping[str, Any]) -> dict[str, int]:
    """The counts of the file: asks, fixes proposed (every fix any ask returned), accepted,
    rejected, and the fixes and pages that wait for the owner."""
    pages = payload.get("pages") or {}
    fixes = [fix for page in pages.values() for fix in page["fixes"]]
    return {
        "asks": sum(len(page["asks"]) for page in pages.values()),
        "proposed": sum(_distinct_fixes(page["asks"]) for page in pages.values()),
        "accepted": sum(1 for fix in fixes if fix["status"] == ACCEPTED),
        "rejected": sum(1 for fix in fixes if fix["status"] == REJECTED),
        "waiting_fixes": sum(1 for fix in fixes if fix["status"] == PROPOSED),
        "waiting_pages": sum(1 for page_id in pages if proposed(payload, page_id)),
    }


def language_summary(payload: Mapping[str, Any]) -> dict[str, int]:
    """The counts of the language edits: asks, edits proposed (every edit any ask kept),
    accepted, rejected, and the edits and pages that wait for the owner."""
    return side_summary(payload, LANGUAGE)


def side_summary(payload: Mapping[str, Any], kind: str) -> dict[str, int]:
    """The counts of the proposals of ``kind`` (``LANGUAGE`` or ``REFINE``): asks, proposals
    made (every one any ask kept), accepted, rejected, and those and the pages that wait for
    the owner (``waiting_edits`` / ``waiting_proposals``)."""
    pages = payload.get("pages") or {}
    items = SIDE_LISTS[kind]
    lists = [page.get(kind) or {} for page in pages.values()]
    found = [item for side in lists for item in side.get(items) or ()]
    return {
        "asks": sum(len(side.get("asks") or ()) for side in lists),
        "proposed": sum(ask[items] for side in lists for ask in side.get("asks") or ()),
        "accepted": sum(1 for item in found if item["status"] == ACCEPTED),
        "rejected": sum(1 for item in found if item["status"] == REJECTED),
        f"waiting_{items}": sum(1 for item in found if item["status"] == PROPOSED),
        "waiting_pages": sum(1 for page_id in pages if side_waiting(payload, page_id, kind)),
    }


def _distinct_fixes(asks: Sequence[Mapping[str, Any]]) -> int:
    """How many different fixes the asks of one page proposed (an ask recorded before ``keys``
    counts its number)."""
    keys = {key for ask in asks for key in ask.get("keys") or ()}
    return len(keys) + sum(ask["fixes"] for ask in asks if "keys" not in ask)


def fix_key(fix: Mapping[str, Any]) -> str:
    """A fingerprint of what a fix proposes (its model fields)."""
    return fingerprint({key: fix[key] for key in FIX_FIELDS})


def model_version(fix: Mapping[str, Any], fields: Sequence[str] = FIX_FIELDS) -> dict[str, Any]:
    """The proposal as the model proposed it (its ``fields``: a fix's by default), also once
    it was accepted in a reviewer's version."""
    return dict(fix.get(MODEL) or {key: fix[key] for key in fields})


def asked_moves(payload: Mapping[str, Any], *, settled: bool = False) -> dict[str, set[int]]:
    """By page, the ids of every move it was asked about (or a write in full covered);
    ``settled``: only those of asks none of whose fixes still waits (a page asked again drops
    those fixes, so it is asked about their moves again)."""
    found = {}
    for page_id, page in (payload.get("pages") or {}).items():
        waiting = {fix["ask"] for fix in page["fixes"] if fix["status"] == PROPOSED}
        found[page_id] = {move for ask in page["asks"]
                          if not (settled and ask["ask"] in waiting) for move in ask["moves"]}
        found[page_id] |= set(page.get("covered") or ())
    return found


def covered(payload: dict[str, Any], page_id: str, moves: Collection[int]) -> None:
    """Record that a page written in full no longer has to be asked about ``moves``."""
    page = payload["pages"].setdefault(page_id, {"asks": [], "fixes": []})
    page["covered"] = sorted({*(page.get("covered") or ()), *moves})


def drop_for_move(payload: dict[str, Any], move_id: int) -> list[str]:
    """Drop the still-proposed fixes of every ask that covered the move ``move_id`` (it was
    undone); returns the pages that lost fixes."""
    pages = []
    for page_id, page in (payload.get("pages") or {}).items():
        asks = {ask["ask"] for ask in page["asks"] if move_id in ask["moves"]}
        kept = [fix for fix in page["fixes"]
                if not (fix["status"] == PROPOSED and fix["ask"] in asks)]
        if len(kept) != len(page["fixes"]):
            page["fixes"] = kept
            pages.append(page_id)
    return pages


def last_accept(payload: Mapping[str, Any]) -> dict[str, Any] | None:
    """The record of the last accept that is not undone (the one an undo puts back), or
    ``None``."""
    return next((entry for entry in reversed(payload.get("accepts") or [])
                 if not entry.get("undone")), None)


def latest_ask(payload: Mapping[str, Any], page_id: str) -> dict[str, Any] | None:
    asks = ((payload.get("pages") or {}).get(page_id) or {}).get("asks") or []
    return asks[-1] if asks else None


def _side(payload: Mapping[str, Any], page_id: str, kind: str) -> Mapping[str, Any]:
    return ((payload.get("pages") or {}).get(page_id) or {}).get(kind) or {}


def side_proposals(payload: Mapping[str, Any], page_id: str, kind: str) -> list[dict[str, Any]]:
    """The page's proposals of ``kind`` (``LANGUAGE`` or ``REFINE``), or its saves
    (``EDITOR``), in order."""
    return list(_side(payload, page_id, kind).get(SIDE_LISTS[kind]) or [])


def side_waiting(payload: Mapping[str, Any], page_id: str, kind: str) -> list[dict[str, Any]]:
    """The page's proposals of ``kind`` (``LANGUAGE`` or ``REFINE``) still waiting for the
    owner, in order."""
    return [item for item in side_proposals(payload, page_id, kind) if item["status"] == PROPOSED]


def language_edits(payload: Mapping[str, Any], page_id: str) -> list[dict[str, Any]]:
    """The page's language edits, in order."""
    return side_proposals(payload, page_id, LANGUAGE)


def proposed_language(payload: Mapping[str, Any], page_id: str) -> list[dict[str, Any]]:
    """The page's language edits still waiting for the owner, in order."""
    return side_waiting(payload, page_id, LANGUAGE)


def page_proposals(payload: Mapping[str, Any], page_id: str, kind: str) -> list[dict[str, Any]]:
    """The page's proposals of ``kind`` (``FIXES``, ``LANGUAGE`` or ``REFINE``), or its saves
    (``EDITOR``), in order."""
    return page_fixes(payload, page_id) if kind == FIXES else side_proposals(payload, page_id, kind)


def latest_of(payload: Mapping[str, Any], page_id: str, kind: str) -> dict[str, Any] | None:
    """The page's latest ask of ``kind`` (``None``: none)."""
    if kind == FIXES:
        return latest_ask(payload, page_id)
    asks = _side(payload, page_id, kind).get("asks") or []
    return asks[-1] if asks else None


def record_side(payload: dict[str, Any], page_id: str, kind: str, ask: Mapping[str, Any],
                items: Sequence[Mapping[str, Any]]) -> None:
    """Add one ask of ``page_id`` of ``kind`` (``LANGUAGE``: step 11, its edits each with its
    ``warning`` and ``sentences``; ``REFINE``: step 10, its refined sections) to ``payload``;
    the page's still-proposed proposals of that kind are dropped first, and step 10's ask
    also drops the page's still-proposed language edits (step 11 reads the changed sentences
    again)."""
    page = payload["pages"].setdefault(page_id, {"asks": [], "fixes": []})
    name = SIDE_LISTS[kind]
    found = page.setdefault(kind, {"asks": [], name: []})
    drop_side(payload, page_id, kind)
    if kind == REFINE:
        drop_side(payload, page_id, LANGUAGE)
    number = len(found["asks"]) + 1
    found["asks"].append({"ask": number, **ask, name: len(items)})
    prefix = "L" if kind == LANGUAGE else "R"
    found[name] += [{"id": f"{page_id}:{prefix}{number}.{index}", "ask": number, **item,
                     "status": PROPOSED, "problem": item.get("problem") or "",
                     "decided_at": None}
                    for index, item in enumerate(items, start=1)]


def add_save(payload: dict[str, Any], page_id: str, save: Mapping[str, Any]) -> dict[str, Any]:
    """Add an owner's save of ``page_id`` (``EDITOR``) to ``payload`` with its id, as one the
    store has still to take (``proposed``; the store's accept marks it ``accepted``); returns
    it."""
    page = payload["pages"].setdefault(page_id, {"asks": [], "fixes": []})
    saves = page.setdefault(EDITOR, {SIDE_LISTS[EDITOR]: []})[SIDE_LISTS[EDITOR]]
    entry = {"id": f"{page_id}:E{len(saves) + 1}", **save, "status": PROPOSED, "problem": "",
             "decided_at": None}
    saves.append(entry)
    return entry


def record_language(payload: dict[str, Any], page_id: str, ask: Mapping[str, Any],
                    edits: Sequence[Mapping[str, Any]]) -> None:
    """``record_side`` of a step-11 ask."""
    record_side(payload, page_id, LANGUAGE, ask, edits)


def drop_side(payload: dict[str, Any], page_id: str, kind: str) -> int:
    """Drop the page's still-proposed proposals of ``kind`` (``LANGUAGE`` or ``REFINE``);
    returns how many."""
    found = ((payload.get("pages") or {}).get(page_id) or {}).get(kind)
    if not found:
        return 0
    name = SIDE_LISTS[kind]
    kept = [item for item in found[name] if item["status"] != PROPOSED]
    dropped, found[name] = len(found[name]) - len(kept), kept
    return dropped


def drop_language(payload: dict[str, Any], page_id: str) -> int:
    """Drop the page's still-proposed language edits; returns how many."""
    return drop_side(payload, page_id, LANGUAGE)


def page_fixes(payload: Mapping[str, Any], page_id: str) -> list[dict[str, Any]]:
    return list(((payload.get("pages") or {}).get(page_id) or {}).get("fixes") or [])


def proposed(payload: Mapping[str, Any], page_id: str) -> list[dict[str, Any]]:
    """The page's fixes still waiting for the owner, in order."""
    return [fix for fix in page_fixes(payload, page_id) if fix["status"] == PROPOSED]


def record_ask(payload: dict[str, Any], page_id: str, ask: Mapping[str, Any],
               fixes: Sequence[Fix], problems: Sequence[str]) -> None:
    """Add one ask of ``page_id`` and its fixes (``problems``: why each cannot be accepted,
    ``""`` when it can) to ``payload``; the page's still-proposed fixes, language edits and
    refined sections are dropped (step 10 and step 11 propose again once its fixes are
    decided)."""
    page = payload["pages"].setdefault(page_id, {"asks": [], "fixes": []})
    number = len(page["asks"]) + 1
    page["asks"].append({"ask": number, **ask, "fixes": len(fixes),
                         "keys": [fix_key(fix) for fix in fixes]})
    drop_proposed(payload, page_id)
    drop_language(payload, page_id)
    drop_side(payload, page_id, REFINE)
    page["fixes"] += [{"id": f"{page_id}:{number}.{index}", "ask": number, **fix,
                       "status": PROPOSED, "problem": problem, "decided_at": None}
                      for index, (fix, problem) in enumerate(zip(fixes, problems), start=1)]


def drop_proposed(payload: dict[str, Any], page_id: str) -> int:
    """Drop the page's still-proposed fixes (it is asked again, or written in full); returns
    how many."""
    page = (payload.get("pages") or {}).get(page_id)
    if page is None:
        return 0
    kept = [fix for fix in page["fixes"] if fix["status"] != PROPOSED]
    dropped, page["fixes"] = len(page["fixes"]) - len(kept), kept
    return dropped


def stored_parts(page: Mapping[str, Any]) -> PageParts:
    """A stored page's body, points and left-out list (no withheld claims), as fixes read it."""
    text = current_text(page)
    return PageParts(text["body"], text["points"],
                     [entry for entry in text["left_out"] if entry["reason"] != WITHHELD])


def _accounted(parts: PageParts) -> set[str]:
    return ({sid for point in parts.points for sid in point["claims"]}
            | {entry["claim"] for entry in parts.left_out})


def finished_parts(parts: PageParts, fixes: Collection[Mapping[str, Any]],
                   main_ids: Collection[str]) -> PageParts:
    """``parts`` once every fix of an ask is decided: a main claim that only rejected fixes
    accounted for, and that the page does not account for, is left out with the editor's
    reason (``points.EDITOR_REASON``)."""
    accepted = {sid for fix in fixes if fix["status"] == ACCEPTED for sid in named_claims(fix)}
    rejected = [sid for fix in fixes if fix["status"] == REJECTED for sid in named_claims(fix)]
    done = _accounted(parts)
    editor = [sid for sid in dict.fromkeys(rejected)
              if sid in main_ids and sid not in accepted and sid not in done]
    return PageParts(parts.body, parts.points,
                     [*parts.left_out, *({"claim": sid, "reason": EDITOR_REASON} for sid in editor)])


def stored_state(state: Mapping[str, Any]) -> dict[str, Any]:
    """The page state of a stored ``metadata.pages`` entry or a job's: ``STATE_KEYS`` and its
    ``facts`` when it has them (a state stored before task 115 has none)."""
    return {key: state[key] for key in (*STATE_KEYS, FACTS) if key in state}


def _state(stored: Mapping[str, Any], claims: Mapping[str, str], brief: str,
           *sources: Mapping[str, Any]) -> dict[str, Any]:
    """A state of ``stored``'s writer with ``claims`` and ``brief``, and the ``facts`` of each
    claim whose record ``stored`` or one of ``sources`` holds."""
    return with_facts({"writer": stored["writer"], "brief": brief, "claims": dict(claims)},
                      matching_facts(claims, stored, *sources))


def code_state(stored: Mapping[str, Any], current: Mapping[str, Any],
               orphaned: Collection[str] = ()) -> dict[str, Any]:
    """The stored state advanced by what code did to the page at a run (``fix.base_page``):
    the claims that are no longer the page's (their marks taken out, or the sentences of a
    withheld one deleted) leave it, and so do the page's claims whose last mark went with a
    deleted sentence (``orphaned``): they stay due as new claims until a fix tells them or
    leaves them out. Nothing else changes, apart from the claims whose entity names alone
    changed (``inputs.rebased``)."""
    stored = rebased(stored, current)
    now = current["claims"]
    return _state(stored, {sid: fp for sid, fp in stored["claims"].items()
                           if sid in now and sid not in orphaned}, stored["brief"])


def finished_state(stored: Mapping[str, Any], current: Mapping[str, Any],
                   ask: Mapping[str, Any], parts: PageParts, context: PageContext
                   ) -> dict[str, Any]:
    """The state a page is stored with once every fix of ``ask`` is decided: its stored state
    as it is now (a move since the ask may have advanced it), advanced only by what the ask
    covered and what still holds: a new or changed claim takes the fingerprint it was asked
    with while it still has it (a new claim the page does not account for stays open: a later
    run asks again); a removed claim leaves while it is still gone; the brief takes the asked
    one when it changed and still is the same. A move-only ask changes no state. A claim whose
    entity names alone changed since the stored or the asked state counts as the same
    (``inputs.rebased``)."""
    stored = rebased(stored, current)
    asked = rebased(ask["page_state"], current)
    now, delta = current["claims"], ask["delta"]
    accounted = _accounted(parts)
    mains = set(context.main_ids)
    told = set(cited_ids(parts.body))
    orphaned = set(ask.get("orphaned") or ())
    claims = dict(stored["claims"])
    for sid in [*delta["new"], *delta["changed"]]:
        if sid in mains and sid in delta["new"] and sid not in accounted:
            continue
        if sid in orphaned and sid not in told and sid not in accounted:
            continue
        if sid in asked["claims"] and now.get(sid) == asked["claims"][sid]:
            claims[sid] = asked["claims"][sid]
    for sid in delta["removed"]:
        if sid not in now:
            claims.pop(sid, None)
    brief = (asked["brief"] if delta["brief_changed"] and current["brief"] == asked["brief"]
             else stored["brief"])
    return _state(stored, claims, brief, current, asked)


def carried_state(stored: Mapping[str, Any], before: Mapping[str, Any],
                  after: Mapping[str, Any]) -> dict[str, Any]:
    """The state a move stores for a page whose stored state was ``stored`` and whose current
    state goes from ``before`` to ``after``: ``after``, except that what the move did not
    change keeps its stored value, so a change the page has not been written for (its fixes
    wait) stays due. For a current page (``stored`` is ``before``) it is ``after``. A claim
    whose entity names alone changed since ``stored`` counts as the same (``inputs.rebased``)."""
    stored = rebased(stored, before)
    old, was, now = stored["claims"], before["claims"], after["claims"]
    claims = {sid: (old[sid] if was.get(sid) == fp else fp)
              for sid, fp in now.items() if was.get(sid) != fp or sid in old}
    claims.update({sid: fp for sid, fp in old.items() if sid not in was and sid not in now})
    brief = stored["brief"] if before["brief"] == after["brief"] else after["brief"]
    return _state(after, claims, brief, before, stored)


def record_run(fixes: dict[str, Any],
               asks: Mapping[str, tuple[Mapping[str, Any], Sequence[Fix], Sequence[str]]],
               rewritten: Mapping[str, Collection[int]]) -> bool:
    """Put a run's asks (``{page_id: (ask, fixes, problems)}``, ``record_ask``) into the
    fixes file's payload ``fixes``; a page written in full (``rewritten``: the moves made
    before its new text) drops its waiting fixes, language edits and refined sections and no
    longer has to be asked about those moves. Returns whether anything changed (the caller
    writes the file)."""
    if not asks and not any(moves or proposed(fixes, pid) or proposed_language(fixes, pid)
                            or side_waiting(fixes, pid, REFINE)
                            for pid, moves in rewritten.items()):
        return False
    for page_id, (ask, found, why) in asks.items():
        record_ask(fixes, page_id, ask, found, why)
    for page_id, moves in rewritten.items():
        drop_proposed(fixes, page_id)
        drop_language(fixes, page_id)
        drop_side(fixes, page_id, REFINE)
        if moves:
            covered(fixes, page_id, moves)
    return True
