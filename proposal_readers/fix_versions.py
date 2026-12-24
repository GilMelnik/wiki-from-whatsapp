"""A reviewer's own version of a fix: ``{edits: [{old, new}], claims: [{claim, as, ...}]}``, where
every claim the fix accounts for is placed ``as``

- ``sentence``: it gets text of its own (``statement``: the point in one sentence; the
  orchestrator may also name the point's ``kind``),
- ``mark``: the page says it already, only its mark is added (``to``: an older claim marked on
  the same sentence), or
- ``left_out`` (``reason``).

``as_version`` makes it a version of the site's reviews file (``reviews_file.VERSION_FIELDS``);
``unified`` gives versions of one fix that leave the page the same the same fields, so the site
shows them once with every name.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any

from page_engine.fixes.fix import FixMisfit, PageParts, applied
from page_engine.fixes.reviews_file import in_version
from page_engine.model.points import KINDS, REASONS
from page_engine.model.rules import object_schema

SENTENCE, MARK, LEFT_OUT = "sentence", "mark", "left_out"
PLACES = (SENTENCE, MARK, LEFT_OUT)
_TEXT = {"type": "string"}
_TEXT_OR_NULL = {"anyOf": [_TEXT, {"type": "null"}]}
# The fields of a placed claim that its ``as`` does not use are null.
SUGGESTION_SCHEMA = object_schema({
    "edits": {"type": "array", "items": object_schema({"old": _TEXT, "new": _TEXT})},
    "claims": {"type": "array", "items": object_schema({
        "claim": _TEXT, "as": {"type": "string", "enum": list(PLACES)},
        "statement": _TEXT_OR_NULL, "to": _TEXT_OR_NULL, "reason": _TEXT_OR_NULL})}})
# The closed left-out reason that words of a free-text reason stand for (none: ``trivial``).
_REASON_WORDS = {"repeats": ("repeat", "already"),
                 "off_scope": ("mention", "another page", "other page"),
                 "local": ("local", "one town", "one city")}


def _edit_fits(edit: Any) -> bool:
    return (isinstance(edit, dict) and set(edit) == {"old", "new"}
            and all(isinstance(text, str) for text in edit.values()))


def _place_fits(entry: Any) -> bool:
    return (isinstance(entry, dict) and isinstance(entry.get("claim"), str)
            and entry.get("as") in PLACES and entry.get("kind", KINDS[0]) in KINDS
            and set(entry) <= {"claim", "as", "statement", "to", "reason", "kind"}
            and all(isinstance(entry.get(key), str | None)
                    for key in ("statement", "to", "reason")))


def suggestion_problem(suggestion: Any) -> str:
    """What is wrong with the shape of a reviewer's own version (``""``: nothing); whether it fits
    its page is not looked at."""
    if (not isinstance(suggestion, dict) or set(suggestion) != {"edits", "claims"}
            or not all(isinstance(value, list) for value in suggestion.values())):
        return "a suggestion is {edits: [edit], claims: [placed claim]}"
    if not all(_edit_fits(edit) for edit in suggestion["edits"]):
        return "an edit of a suggestion is {old: text, new: text}"
    if not all(_place_fits(entry) for entry in suggestion["claims"]):
        return (f"a claim of a suggestion is {{claim, as: {' | '.join(PLACES)}, statement, to, "
                "reason}")
    return ""


def reason_code(text: str) -> str:
    """One of the closed left-out reasons for a reviewer's free-text reason."""
    if text in REASONS:
        return text
    low = text.lower()
    return next((code for code, words in _REASON_WORDS.items()
                 if any(word in low for word in words)), "trivial")


def as_version(fix: Mapping[str, Any], suggestion: Mapping[str, Any], mains: Collection[str]
               ) -> dict[str, Any]:
    """``suggestion`` (its shape is right) as a version of ``fix``, its ``why`` empty. Claims
    placed in a sentence with one statement share a point, whose kind is the one named, else that
    of the model's point that held the claim, else ``fact``; a claim that is not one of
    ``mains``, the page's main claims, gets no entry (it is only mentioned here)."""
    of_model = {claim: point for point in fix["points"] for claim in point["claims"]}
    points: dict[tuple[str, str], list[str]] = {}
    joins, left_out = [], []
    for entry in suggestion["claims"]:
        claim = entry["claim"]
        if claim not in mains:
            continue
        if entry["as"] == SENTENCE:
            model = of_model.get(claim, {"kind": "fact", "statement": ""})
            statement = (entry.get("statement") or model["statement"]).strip()
            points.setdefault((entry.get("kind") or model["kind"], statement), []).append(claim)
        elif entry["as"] == MARK:
            joins.append({"claim": claim, "to": entry.get("to") or ""})
        else:
            left_out.append({"claim": claim, "reason": reason_code(entry.get("reason") or "")})
    return {"why": "", "edits": [dict(edit) for edit in suggestion["edits"]], "joins": joins,
            "points": [{"kind": kind, "statement": statement, "claims": claims}
                       for (kind, statement), claims in points.items()],
            "left_out": left_out}


def effect(base: PageParts, fix: Mapping[str, Any], version: Mapping[str, Any]
           ) -> tuple[Any, ...] | None:
    """What a version leaves of the page: its text, which claims stand together in a point and
    which are left out (``None``: it does not fit)."""
    try:
        after = applied(base, in_version(fix, version))
    except FixMisfit:
        return None
    return (after.body, frozenset(frozenset(point["claims"]) for point in after.points),
            frozenset(entry["claim"] for entry in after.left_out))


def unified(base: PageParts, fix: Mapping[str, Any], reviews: list[dict[str, Any]]
            ) -> list[dict[str, Any]]:
    """The reviews of a fix, versions with one effect on the page ``base`` written with the
    fields of the first of them (each keeps its ``why``)."""
    first: dict[tuple[Any, ...], dict[str, Any]] = {}
    found = []
    for review in reviews:
        version = review["suggestion"]
        left = None if version is None else effect(base, fix, version)
        if left is not None:
            version = {**first.setdefault(left, version), "why": version["why"]}
        found.append({**review, "suggestion": version})
    return found
