"""A FIX: one self-contained change the update call proposes for a written page (task 98).

The update call does not return the page: it returns fixes (``step_8_write_pages.
update_prompt``), and nothing reaches a page until the owner accepts a fix
(``step_8_write_pages.fixes_file``). A fix is ``{kind, why, edits, joins, points, left_out}``:

- ``kind``: one of ``pages.fixes.kinds``; ``why``: one or two English sentences for the editor;
- ``edits``: ``[{old, new}]`` on the body: each ``old`` is found exactly once in the body as it
  stands before the fix, no two edits touch the same text, an empty ``new`` deletes;
- its own claim accounting: ``points`` (new points ``{kind, statement, claims}``), ``joins``
  (``{claim, to}``: the claim joins the point that holds the claim ``to``) and ``left_out``
  (``{claim, reason}``). A claim a fix names in any of the three LEAVES the point (or the
  left-out entry) it was in first; a point left with no claim is dropped.

``base_page`` is what needs no model, done before the request is built (as the mover does):
the marks of claims that are no longer the page's are taken out (``sections.strip_marks``),
the points keep only the page's main claims (``points.tidy``). ``applied`` is one fix applied
to a page (``FixMisfit`` when it does not fit: an ``old`` not found exactly once, two edits on
the same text, a ``joins`` whose ``to`` is in no point). ``checked`` runs step 8's own checks
(``checks.problems``, with the sentences of the body before as kept text) before and after:
a problem that was not there before is NEW (a problem of the same kind whose list only shrank
is not new), and so is a main claim whose last mark the fix takes out without accounting for
it (a mention claim cannot be accounted for on this page, so its last mark may go). A fix that
does not fit or brings a new problem cannot be accepted. A fix is all or nothing.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from step_5_same_complaint.withhold import REASON as WITHHELD
from step_8_write_pages.checks import (
    AnswerRules,
    cited_ids,
    problems,
    rules_for,
    sentences,
    without_withheld,
)
from step_8_write_pages.inputs import PAGES_CONFIG, PageContext
from step_8_write_pages.points import LeftOut, Point, tidy
from step_8_write_pages.second_ask import find_once
from step_8_write_pages.sections import SentenceChange, strip_marks

FIXES_CONFIG = PAGES_CONFIG["fixes"]
FIX_KINDS = tuple(FIXES_CONFIG["kinds"])
Fix = dict[str, Any]
_BLANK_RUN = re.compile(r"\n{3,}")
_ITEMS = re.compile(r", |; ")


class FixMisfit(ValueError):
    """The fix does not fit the page as it is; ``args[0]`` says why in English."""


@dataclass(frozen=True)
class PageParts:
    """A page's body (marks, no definitions), points and left-out list (no withheld claims)."""

    body: str
    points: list[Point] = field(default_factory=list)
    left_out: list[LeftOut] = field(default_factory=list)

    def answer(self) -> dict[str, Any]:
        """The parts as ``checks.problems`` reads an answer."""
        return {"body": self.body, "points": self.points, "left_out": self.left_out}


@dataclass(frozen=True)
class Base:
    """The page as code brings it in line with its claims (``base_page``): its parts, the
    claims whose marks code took out, the sentences that lost a mark, the points left with no
    claim, the withheld claims whose sentences code deleted, how many sentences, and the
    page's claims whose last mark went with those sentences (``orphaned``: no sentence tells
    them any more, so an update asks about them as new)."""

    page: PageParts
    stripped: tuple[str, ...]
    lost: list[SentenceChange]
    gone: list[Point]
    withheld: tuple[str, ...] = ()
    deleted: int = 0
    orphaned: tuple[str, ...] = ()


def base_page(current: Mapping[str, Any], context: PageContext) -> Base:
    """``current`` (``writer.current_text``) with what needs no model done: every sentence
    that cites a withheld claim deleted whole (``checks.without_withheld``: a lone negative
    claim about a named provider never stays on a page), the marks of the other claims that
    are no longer the page's taken out (every word stays), and the points tidied to its main
    claims. A page claim whose last mark went with a deleted sentence leaves its point: it is
    ``orphaned``."""
    body, dropped = without_withheld(current["body"], context.withheld)
    if dropped:
        body = _BLANK_RUN.sub("\n\n", body).strip() + "\n"
    told = set(cited_ids(body))
    orphaned = tuple(sid for sid in cited_ids(current["body"])
                     if sid in context.ids and sid not in told)
    gone = [sid for sid in told if sid not in context.ids]
    body, lost = strip_marks(body, gone)
    left = [dict(entry) for entry in current["left_out"] if entry["reason"] != WITHHELD]
    points = [{**point, "claims": [sid for sid in point["claims"] if sid not in orphaned]}
              for point in current["points"]]
    carried = tidy(points, left, context.main_ids)
    emptied = [point for point in current["points"]
               if point["claims"] and not [sid for sid in point["claims"]
                                           if sid not in orphaned and sid in context.main_ids]]
    return Base(PageParts(body, carried.points, carried.left_out), tuple(gone), lost,
                emptied, tuple(dict.fromkeys(sid for cited in dropped for sid in cited)),
                len(dropped), orphaned)


def _joined(left: str, new: str, right: str) -> str:
    """``left + new + right``, closed up where a deletion (``new`` empty) left a gap: one
    space between words, at most one blank line between blocks, nothing at a line's start or
    the body's start. Nothing outside the join changes."""
    if new:
        return left + new + right
    if not left.strip():
        return left + right.lstrip()
    if left.endswith((" ", "\t")) and right[:1] in (" ", "\t", "\n", ""):
        left = left.rstrip(" \t")
    if left.endswith("\n"):
        right = right.lstrip(" \t")
    lines = len(left) - len(left.rstrip("\n")) + len(right) - len(right.lstrip("\n"))
    if lines > 2 or not right.strip():
        left, right = left.rstrip("\n"), right.lstrip("\n")
        right = ("\n\n" if right.strip() else "\n") + right
    return left + right


def edited_body(body: str, edits: Sequence[Mapping[str, str]]) -> str:
    """``body`` with ``edits`` made (see the module docstring); ``FixMisfit`` when one does
    not fit. A deletion is closed up where it was (``_joined``); nothing else changes."""
    spans = []
    for edit in edits:
        start = find_once(body, edit["old"])
        if start is None:
            count = body.count(edit["old"]) if edit["old"] else 0
            raise FixMisfit(f"the text «{_short(edit['old'])}» is "
                            + ("empty" if not edit["old"] else
                               "not in the page" if count == 0 else f"in the page {count} times"))
        spans.append((start, start + len(edit["old"]), edit["new"]))
    spans.sort()
    for (_, end, _), (start, _, _) in zip(spans, spans[1:]):
        if start < end:
            raise FixMisfit("two of its edits touch the same text")
    for start, end, new in reversed(spans):
        body = _joined(body[:start], new, body[end:])
    return body


def named_claims(fix: Mapping[str, Any]) -> list[str]:
    """The claims a fix accounts for: in its new points, its joins and its left-out list."""
    return list(dict.fromkeys(
        [sid for point in fix["points"] for sid in point["claims"]]
        + [join["claim"] for join in fix["joins"]] + [entry["claim"] for entry in fix["left_out"]]))


def accounted(points: Sequence[Point], left_out: Sequence[LeftOut], fix: Mapping[str, Any]
              ) -> tuple[list[Point], list[LeftOut]]:
    """The points and left-out list after the fix's accounting (see the module docstring)."""
    named = set(named_claims(fix))
    kept = [{**point, "claims": [sid for sid in point["claims"] if sid not in named]}
            for point in points]
    kept += [{"kind": point["kind"], "statement": point["statement"],
              "claims": list(dict.fromkeys(point["claims"]))} for point in fix["points"]]
    for join in fix["joins"]:
        holder = next((point for point in kept if join["to"] in point["claims"]), None)
        if holder is None:
            raise FixMisfit(f"it joins {join['claim']} to the point of {join['to']}, and no "
                            "point holds that claim")
        holder["claims"] = [*holder["claims"], join["claim"]]
    left = [dict(entry) for entry in left_out if entry["claim"] not in named]
    left += [{"claim": entry["claim"], "reason": entry["reason"]} for entry in fix["left_out"]]
    return [point for point in kept if point["claims"]], left


def applied(page: PageParts, fix: Mapping[str, Any]) -> PageParts:
    """``page`` with ``fix`` applied (``FixMisfit`` when it does not fit)."""
    body = edited_body(page.body, fix["edits"]) if fix["edits"] else page.body
    points, left_out = accounted(page.points, page.left_out, fix)
    return PageParts(body, points, left_out)


def _head_and_items(problem: str) -> tuple[str, set[str]]:
    head, _, rest = problem.partition(": ")
    return head, set(_ITEMS.split(rest))


def new_problems(before: Collection[str], after: Sequence[str]) -> list[str]:
    """The problems of ``after`` that were not there before: neither the same text nor a
    problem of the same kind (the text up to its first ": ") whose items (split at ", " and
    "; ") were all there already."""
    heads = [_head_and_items(problem) for problem in before]
    found = []
    for problem in after:
        if problem in before:
            continue
        head, items = _head_and_items(problem)
        if not any(head == old_head and items <= old_items for old_head, old_items in heads):
            found.append(problem)
    return found


def unaccounted_marks(before: str, after: str, fix: Mapping[str, Any],
                      main_ids: Collection[str]) -> list[str]:
    """The page's main claims cited before the fix and nowhere after it that the fix does not
    account for. A mention claim lives on another page and is neither in points nor left out
    here, so its last mark may go with its sentence."""
    cited, named = set(cited_ids(after)), set(named_claims(fix))
    return [sid for sid in cited_ids(before)
            if sid in main_ids and sid not in cited and sid not in named]


def fix_rules(context: PageContext, plan: Mapping[str, Any], body: str) -> AnswerRules:
    """Step 8's rules for a fix applied to ``body``: its sentences are kept text."""
    return rules_for(context.page_id, context.records, plan, required=context.required_ids(),
                     frozen=sentences(body), withheld=context.withheld)


@dataclass(frozen=True)
class Checked:
    """A fix checked on a page: the page after it (``None`` when it does not fit) and why it
    cannot be accepted (``""``: it can)."""

    after: PageParts | None
    problem: str

    @property
    def acceptable(self) -> bool:
        return self.after is not None and not self.problem


def checked(page: PageParts, fix: Mapping[str, Any], context: PageContext,
            plan: Mapping[str, Any]) -> Checked:
    """``fix`` applied to ``page`` and checked (see the module docstring)."""
    try:
        after = applied(page, fix)
    except FixMisfit as exc:
        return Checked(None, f"It does not fit the page as it is now: {exc.args[0]}.")
    if after == page:
        return Checked(after, "It changes nothing on the page as it is now.")
    rules = fix_rules(context, plan, page.body)
    found = new_problems(problems(page.answer(), rules), problems(after.answer(), rules))
    dropped = unaccounted_marks(page.body, after.body, fix, context.main_ids)
    if dropped:
        found.append(f"it takes out the last mark of claims it does not account for: "
                     f"{', '.join(dropped)}")
    return Checked(after, "" if not found else "It brings new problems to step 8's checks: "
                   + " / ".join(found))


def fix_from(raw: Any) -> Fix | None:
    """One fix of the model's answer in its stored form, or ``None`` when it is not one (the
    answer schema makes that rare)."""
    if not isinstance(raw, dict) or raw.get("kind") not in FIX_KINDS:
        return None
    try:
        return {
            "kind": raw["kind"],
            "why": str(raw.get("why") or ""),
            "edits": [{"old": str(e["old"]), "new": str(e["new"])} for e in raw.get("edits") or []],
            "joins": [{"claim": str(j["claim"]), "to": str(j["to"])} for j in raw.get("joins") or []],
            "points": [{"kind": str(p["kind"]), "statement": str(p["statement"]),
                        "claims": [str(sid) for sid in p["claims"]]}
                       for p in raw.get("points") or []],
            "left_out": [{"claim": str(e["claim"]), "reason": str(e["reason"])}
                         for e in raw.get("left_out") or []],
        }
    except (KeyError, TypeError):
        return None


def _short(text: str) -> str:
    size = FIXES_CONFIG["quoted_chars"]
    return text[:size] + ("…" if len(text) > size else "")
