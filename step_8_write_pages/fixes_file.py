"""The fixes file: what each written page was asked about, the fixes the update call proposed
and the owner's decisions on them (task 98, part D). ``PAGE_FIXES_PATH``, 2-space JSON,
written under its lock::

    {"pages": {page_id: {
        "asks": [{ask, at, model, reasons, delta: {new, changed, removed, brief_changed},
                  moves: [move id], page_state: {writer, brief, claims}, stripped: [short id],
                  fixes}],
        "fixes": [{id, ask, kind, why, edits, joins, points, left_out,
                   status, problem, decided_at}]}},
     "accepts": [{id, at, page_id, fixes: [fix id], backups: {name: path | null},
                  written: {name: {path, sha1 | null}}, undone?}],
     "metadata": {generated_at, git_commit, summary: {asks, proposed, accepted, rejected,
                  waiting_fixes, waiting_pages}}}

An ASK is one update request of one page: when, the model, why the page was due
(``reasons``: ``claims`` and / or ``moves``), its claim delta, the moves it covered, the page
state (``inputs.page_state``) the request was built from, the claims whose marks code took out
before it (``fixes.base_page``) and how many fixes it proposed. A FIX keeps the model's fields
(``step_8_write_pages.fixes``), a stable ``id`` (``<page_id>:<ask>.<n>``), its ``status``
(``proposed``, ``accepted`` or ``rejected``), ``decided_at`` (``null`` until decided) and
``problem``: why it could not be accepted when it was proposed (``""``: it could; the Outline
works it out again on the page as it is when it shows it). When a page is asked again its
still-proposed fixes are dropped; its decided ones and every ask stay as history.

``accepts`` is the record each accept leaves for its undo (``step_8_write_pages.fix_store``).
Short ids, ids and the model's edits only; the file is private like the pages.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from step_8_write_pages.fixes import Fix, PageParts, named_claims
from step_8_write_pages.inputs import PageContext
from step_8_write_pages.points import EDITOR_REASON
from utils.json_io import read_json_if_present, write_json_file
from utils.logging_setup import git_commit
from utils.timestamps import utc_now_z

PROPOSED, ACCEPTED, REJECTED = "proposed", "accepted", "rejected"
STATE_KEYS = ("writer", "brief", "claims")


def empty() -> dict[str, Any]:
    return {"pages": {}, "accepts": []}


def read_fixes(path: Path) -> dict[str, Any]:
    """The fixes file (an empty one when there is none)."""
    return {**empty(), **(read_json_if_present(path) or {})}


def write_fixes(path: Path, payload: dict[str, Any]) -> None:
    """Write the fixes file with its metadata; the caller holds its lock."""
    payload["metadata"] = {"generated_at": utc_now_z(), "git_commit": git_commit(),
                           "summary": summary(payload)}
    write_json_file(payload, path)


def summary(payload: Mapping[str, Any]) -> dict[str, int]:
    """The counts of the file: asks, fixes proposed (every fix any ask returned), accepted,
    rejected, and the fixes and pages that wait for the owner."""
    pages = payload.get("pages") or {}
    fixes = [fix for page in pages.values() for fix in page["fixes"]]
    return {
        "asks": sum(len(page["asks"]) for page in pages.values()),
        "proposed": sum(ask["fixes"] for page in pages.values() for ask in page["asks"]),
        "accepted": sum(1 for fix in fixes if fix["status"] == ACCEPTED),
        "rejected": sum(1 for fix in fixes if fix["status"] == REJECTED),
        "waiting_fixes": sum(1 for fix in fixes if fix["status"] == PROPOSED),
        "waiting_pages": sum(1 for page_id in pages if proposed(payload, page_id)),
    }


def asked_moves(payload: Mapping[str, Any]) -> dict[str, set[int]]:
    """By page, the ids of every move it was asked about."""
    return {page_id: {move for ask in page["asks"] for move in ask["moves"]}
            for page_id, page in (payload.get("pages") or {}).items()}


def latest_ask(payload: Mapping[str, Any], page_id: str) -> dict[str, Any] | None:
    asks = ((payload.get("pages") or {}).get(page_id) or {}).get("asks") or []
    return asks[-1] if asks else None


def page_fixes(payload: Mapping[str, Any], page_id: str) -> list[dict[str, Any]]:
    return list(((payload.get("pages") or {}).get(page_id) or {}).get("fixes") or [])


def proposed(payload: Mapping[str, Any], page_id: str) -> list[dict[str, Any]]:
    """The page's fixes still waiting for the owner, in order."""
    return [fix for fix in page_fixes(payload, page_id) if fix["status"] == PROPOSED]


def asked_about(state: Mapping[str, Any], ask: Mapping[str, Any] | None) -> bool:
    """Whether ``ask`` was built from the page state ``state``."""
    return ask is not None and all(ask["page_state"][key] == state[key] for key in STATE_KEYS)


def record_ask(payload: dict[str, Any], page_id: str, ask: Mapping[str, Any],
               fixes: Sequence[Fix], problems: Sequence[str]) -> dict[str, Any]:
    """Add one ask of ``page_id`` and its fixes (``problems``: why each cannot be accepted,
    ``""`` when it can) to ``payload``; the page's still-proposed fixes are dropped. Returns the
    stored ask."""
    page = payload["pages"].setdefault(page_id, {"asks": [], "fixes": []})
    number = len(page["asks"]) + 1
    stored = {"ask": number, **ask, "fixes": len(fixes)}
    page["asks"].append(stored)
    drop_proposed(payload, page_id)
    page["fixes"] += [{"id": f"{page_id}:{number}.{index}", "ask": number, **fix,
                       "status": PROPOSED, "problem": problem, "decided_at": None}
                      for index, (fix, problem) in enumerate(zip(fixes, problems), start=1)]
    return stored


def drop_proposed(payload: dict[str, Any], page_id: str) -> int:
    """Drop the page's still-proposed fixes (it is asked again, or written in full); returns
    how many."""
    page = (payload.get("pages") or {}).get(page_id)
    if page is None:
        return 0
    kept = [fix for fix in page["fixes"] if fix["status"] != PROPOSED]
    dropped, page["fixes"] = len(page["fixes"]) - len(kept), kept
    return dropped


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


def finished_state(ask: Mapping[str, Any], parts: PageParts, context: PageContext
                   ) -> dict[str, Any]:
    """The state a page is stored with once every fix of ``ask`` is decided: the state it was
    asked about, without the new claims the page still does not account for (they stay due,
    and a later run asks again)."""
    accounted = _accounted(parts)
    mains = set(context.main_ids)
    open_claims = {sid for sid in ask["delta"]["new"] if sid in mains and sid not in accounted}
    state = ask["page_state"]
    return {"writer": state["writer"], "brief": state["brief"],
            "claims": {sid: fp for sid, fp in state["claims"].items() if sid not in open_claims}}


def carried_state(stored: Mapping[str, Any], before: Mapping[str, Any],
                  after: Mapping[str, Any]) -> dict[str, Any]:
    """The state a move stores for a page whose stored state was ``stored`` and whose current
    state goes from ``before`` to ``after``: ``after``, except that what the move did not
    change keeps its stored value, so a change the page has not been written for (its fixes
    wait) stays due. For a current page (``stored`` is ``before``) it is ``after``."""
    old, was, now = stored["claims"], before["claims"], after["claims"]
    claims = {sid: (old[sid] if was.get(sid) == fp else fp)
              for sid, fp in now.items() if was.get(sid) != fp or sid in old}
    claims.update({sid: fp for sid, fp in old.items() if sid not in was and sid not in now})
    brief = stored["brief"] if before["brief"] == after["brief"] else after["brief"]
    return {"writer": after["writer"], "brief": brief, "claims": claims}
