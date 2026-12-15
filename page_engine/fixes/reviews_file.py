"""The reviews of the proposed fixes (task 116): what the orchestrator and independent readers
say of each fix before the owner decides it. ``FIX_REVIEWS_PATH``, 2-space JSON, written by the
orchestrator's script while the review site runs; the site and this module only read it::

    {"version": 1,
     "pages": {page_id: {fix_id: {
         "of": sha1 of the fix's edits as the model proposed them (``fix_of``),
         "reviews": [{"by": "orchestrator" | "reader-<n>",
                      "verdict": "sound" | "minor" | "fault",
                      "note": "One or two English sentences.",
                      "suggestion": null | {why, edits, joins, points, left_out}}]}}}}

A SUGGESTION is a whole other version of the model's fix: the fields of a stored fix but its
``kind`` (``VERSION_FIELDS``); its ``old`` texts are pieces of the page as it stands, exactly as
in a fix. ``in_version`` puts it in place of the model's fields; it is checked as an accept
checks a fix (``fix.checked`` on ``fix.base_page``). ``of`` ties the reviews to the fix as the
model wrote it (``fixes_file.model_version``, so also once the owner accepted a reviewer's
version): reviews whose ``of`` does not match are for an earlier version of the fix and are
neither shown nor counted (``reviews_of``: ``stale``). A fix is SOUND for the reviews when at
least ``needs`` reviews are for it and every one says ``sound`` (``FixReviews.sound``).

``shape_problems`` checks the shape of the file; ``page_engine.runs.reviews_check.check`` also checks it against the fixes file
and the pages as they are (every page and fix exists and is still proposed, ``of`` matches,
every suggestion fits the page). ``python -m page_engine.runs.reviews_check FILE`` runs
``check`` for the orchestrator: read only, it logs each problem by fix id (quoted page text
taken out) and the counts, and exits with 1 when there is any problem.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from page_engine.fixes.fix import FIX_KINDS, fix_from
from page_engine.fixes.fixes_file import model_version
from utils.json_io import read_json_if_present
from utils.reconcile import fingerprint

VERSION = 1
SOUND, MINOR, FAULT = "sound", "minor", "fault"
VERDICTS = (SOUND, MINOR, FAULT)
# The fields a suggestion puts in place of the model's (the fix's kind stays).
VERSION_FIELDS = ("why", "edits", "joins", "points", "left_out")
_REVIEWER = re.compile(r"orchestrator|reader-[1-9][0-9]*")


def fix_of(fix: Mapping[str, Any]) -> str:
    """The ``of`` of a fix's reviews: the sha1 of the canonical JSON of its edits as the model
    proposed them."""
    return fingerprint(model_version(fix)["edits"])


def read_reviews(path: Path) -> dict[str, Any]:
    """The reviews file as it is (an empty one when there is none); not checked."""
    return read_json_if_present(path) or {"version": VERSION, "pages": {}}


def in_version(fix: Mapping[str, Any], suggestion: Mapping[str, Any]) -> dict[str, Any]:
    """``fix`` with a suggestion's fields in place of the model's."""
    return {**fix, **{key: suggestion[key] for key in VERSION_FIELDS}}


def same_version(one: Mapping[str, Any], other: Mapping[str, Any]) -> bool:
    """Whether two suggestions make the same change (their ``why`` aside)."""
    return all(one[key] == other[key] for key in VERSION_FIELDS if key != "why")


def _suggestion_problem(suggestion: Any) -> str:
    if not isinstance(suggestion, dict) or set(suggestion) != set(VERSION_FIELDS):
        return f"a suggestion has exactly the fields {', '.join(VERSION_FIELDS)}"
    if fix_from({"kind": FIX_KINDS[0], **suggestion}) != {"kind": FIX_KINDS[0], **suggestion}:
        return "a suggestion's fields have the shape of a fix's"
    return ""


def _review_problem(review: Any) -> str:
    if not isinstance(review, dict) or set(review) != {"by", "verdict", "note", "suggestion"}:
        return "a review has exactly the fields by, verdict, note, suggestion"
    if not isinstance(review["by"], str) or not _REVIEWER.fullmatch(review["by"]):
        return f"a review's by is orchestrator or reader-<n>, not {review['by']!r}"
    if review["verdict"] not in VERDICTS:
        return f"a review's verdict is one of {', '.join(VERDICTS)}, not {review['verdict']!r}"
    if not isinstance(review["note"], str) or not review["note"].strip():
        return "a review's note is a non-empty text"
    return "" if review["suggestion"] is None else _suggestion_problem(review["suggestion"])


def _entry_problems(fix_id: str, entry: Any) -> list[str]:
    if (not isinstance(entry, dict) or set(entry) != {"of", "reviews"}
            or not isinstance(entry["of"], str) or not isinstance(entry["reviews"], list)):
        return [f"{fix_id}: an entry is {{of: text, reviews: [review]}}"]
    found = [f"{fix_id}: {problem}" for problem in map(_review_problem, entry["reviews"])
             if problem]
    names = [review["by"] for review in entry["reviews"] if isinstance(review, dict)]
    if not found and len(set(names)) != len(names):
        found.append(f"{fix_id}: a reviewer reviews a fix once")
    return found


def shape_problems(payload: Any) -> list[str]:
    """What is wrong with the shape of a reviews file (``[]``: nothing)."""
    if not isinstance(payload, dict) or payload.get("version") != VERSION:
        return [f"the file is an object with \"version\": {VERSION}"]
    pages = payload.get("pages")
    if not isinstance(pages, dict) or set(payload) != {"version", "pages"}:
        return ["the file is {version, pages: {page id: {fix id: entry}}}"]
    found = []
    for page_id, entries in pages.items():
        if not isinstance(entries, dict):
            found.append(f"{page_id}: a page is {{fix id: entry}}")
            continue
        for fix_id, entry in entries.items():
            if not fix_id.startswith(f"{page_id}:"):
                found.append(f"{fix_id}: a fix of another page is under {page_id}")
            found += _entry_problems(fix_id, entry)
    return found


@dataclass(frozen=True)
class FixReviews:
    """The reviews of one fix as it is now and how many are for an earlier version of it."""

    reviews: list[dict[str, Any]] = field(default_factory=list)
    stale: int = 0

    def sound(self, needs: int) -> bool:
        """At least ``needs`` reviews, every one ``sound``."""
        return len(self.reviews) >= needs and all(review["verdict"] == SOUND
                                                  for review in self.reviews)


def reviews_of(payload: Mapping[str, Any], page_id: str, fix: Mapping[str, Any]) -> FixReviews:
    """The reviews of ``fix`` in a reviews file whose shape is right (``shape_problems``)."""
    entry = ((payload.get("pages") or {}).get(page_id) or {}).get(fix["id"])
    if entry is None:
        return FixReviews()
    if entry["of"] != fix_of(fix):
        return FixReviews(stale=len(entry["reviews"]))
    return FixReviews(list(entry["reviews"]))
