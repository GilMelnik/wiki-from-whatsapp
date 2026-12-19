"""The reviews of the proposals before the owner decides them: what the orchestrator and
independent readers say of each proposed fix (task 116), refined section (task 120) and language
edit (task 126). ``FIX_REVIEWS_PATH`` (fixes), ``REFINE_REVIEWS_PATH`` (refined sections, step
10) and ``PROOFREAD_REVIEWS_PATH`` (language edits, step 11), 2-space JSON, written by the
orchestrator's script while the review site runs; the site and this module only read them::

    {"version": 1,
     "kind": "refine" | "language",   # none in a file of fixes
     "pages": {page_id: {fix_id: {
         "of": the fingerprint of the proposal as the model proposed it (``fix_of``),
         "reviews": [{"by": "orchestrator" | "reader-<n>",
                      "verdict": "sound" | "minor" | "fault",
                      "note": "One or two English sentences.",
                      "suggestion": null | a reviewer's version}]}}}}

A SUGGESTION is a reviewer's version of the proposal: the fields that take the place of the
model's (``Versions.fields``; the rest of the proposal stays). Of a fix or a refined section:
the fields of a stored fix but its ``kind`` (``VERSION_FIELDS``: ``why, edits, joins, points,
left_out``), its ``old`` texts pieces of the page as it stands, exactly as in a fix; in a file of
refined sections an entry of its ``left_out`` may also hold ``why`` (a few words, as the model's
entries do). Of a language edit (its id ``<page_id>:L<ask>.<n>``): ``{new, why}``, another
replacement of the SAME ``old`` (its ``kind`` stays), whose ``warning``
(``language.number_warning``) is worked out from it. ``in_version`` puts a suggestion in place of
the model's fields; it is checked as an accept checks the proposal (a fix's by ``fix.checked``
on ``fix.base_page``, a refined section's by ``refine.refine_checked``, a language edit's by
``language.LanguageCheck.alone`` on the page as it stands).

``of`` ties the reviews to the proposal as the model wrote it (``fixes_file.model_version``, so
also once the owner accepted a reviewer's version): of a fix or a refined section the sha1 of
the canonical JSON of its ``edits``; of a language edit that of ``{old, new}``. Reviews whose
``of`` does not match are for an earlier version and are neither shown nor counted
(``reviews_of``: ``stale``). A proposal is SOUND for the reviews when at least ``needs`` reviews
are for it and every one says ``sound`` (``FixReviews.sound``).

What differs by kind is a ``Versions`` (``VERSIONS``, by the kind's name; the store's kinds,
``fix_store.Proposals.versions``, use the same). ``shape_problems`` checks the shape of the
file; ``page_engine.runs.reviews_check.check`` also checks it against the fixes file and the
pages as they are (every page and proposal exists and is still proposed, ``of`` matches, every
suggestion fits the page). ``python -m page_engine.runs.reviews_check FILE`` runs ``check`` for
the orchestrator: read only, it logs each problem by id (quoted page text taken out) and the
counts, and exits with 1 when there is any problem.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from page_engine.fixes.fix import FIX_KINDS, fix_from
from page_engine.fixes.fixes_file import FIX_FIELDS, FIXES, LANGUAGE, REFINE, model_version
from page_engine.fixes.language import EDIT_KEYS, number_warning
from utils.json_io import read_json_if_present
from utils.reconcile import fingerprint

VERSION = 1
# The kinds of proposal a reviews file may be of (a file of fixes names none).
REVIEWED_KINDS = (FIXES, REFINE, LANGUAGE)
SOUND, MINOR, FAULT = "sound", "minor", "fault"
VERDICTS = (SOUND, MINOR, FAULT)
# The fields a suggestion of a fix or a refined section puts in place of the model's (the
# fix's kind stays).
VERSION_FIELDS = ("why", "edits", "joins", "points", "left_out")
_REVIEWER = re.compile(r"orchestrator|reader-[1-9][0-9]*")


class Versions:
    """What the reviews of one kind of proposal differ by: the fields the model proposed (kept
    in ``fixes_file.MODEL`` once a reviewer's version is accepted), those a version puts in
    their place, how ``of`` is taken and the shape of a version. This one: the fixes and, with
    ``left_out_why``, the refined sections (an entry of a version's ``left_out`` may hold
    ``why``)."""

    model_fields: tuple[str, ...] = FIX_FIELDS
    fields: tuple[str, ...] = VERSION_FIELDS

    def __init__(self, left_out_why: bool = False) -> None:
        self.left_out_why = left_out_why

    def model_version(self, proposal: Mapping[str, Any]) -> dict[str, Any]:
        """The proposal as the model proposed it."""
        return model_version(proposal, self.model_fields)

    def of(self, proposal: Mapping[str, Any]) -> str:
        """The ``of`` of a proposal's reviews: the sha1 of the canonical JSON of its edits as the
        model proposed them."""
        return fingerprint(self.model_version(proposal)["edits"])

    def in_version(self, proposal: Mapping[str, Any], suggestion: Mapping[str, Any]
                   ) -> dict[str, Any]:
        """``proposal`` with a suggestion's fields in place of the model's."""
        return {**proposal, **{key: suggestion[key] for key in self.fields}}

    def same(self, one: Mapping[str, Any], other: Mapping[str, Any]) -> bool:
        """Whether two suggestions make the same change (their ``why`` aside)."""
        return all(one[key] == other[key] for key in self.fields if key != "why")

    def problem(self, suggestion: Any) -> str:
        """What is wrong with the shape of a suggestion (``""``: nothing)."""
        if not isinstance(suggestion, dict) or set(suggestion) != set(self.fields):
            return f"a suggestion has exactly the fields {', '.join(self.fields)}"
        left_out = suggestion["left_out"]
        if (self.left_out_why and isinstance(left_out, list)
                and all(isinstance(entry, dict) for entry in left_out)):
            if not all(isinstance(entry.get("why", ""), str) for entry in left_out):
                return "a left-out entry's why is a text"
            left_out = [{key: value for key, value in entry.items() if key != "why"}
                        for entry in left_out]
        shaped = {"kind": FIX_KINDS[0], **suggestion, "left_out": left_out}
        if fix_from(shaped) != shaped:
            return "a suggestion's fields have the shape of a fix's"
        return ""


class EditVersions(Versions):
    """The reviews of the language edits: a version is ``{new, why}`` of the same ``old``, with
    its own ``warning``; ``of`` is taken of the model's ``{old, new}``."""

    model_fields = (*EDIT_KEYS, "warning")
    fields = ("new", "why")

    def of(self, proposal: Mapping[str, Any]) -> str:
        model = self.model_version(proposal)
        return fingerprint({"old": model["old"], "new": model["new"]})

    def in_version(self, proposal: Mapping[str, Any], suggestion: Mapping[str, Any]
                   ) -> dict[str, Any]:
        """The edit with the version's ``new``, ``why`` and the ``warning`` of its numbers."""
        edit = super().in_version(proposal, suggestion)
        return {**edit, "warning": number_warning(edit["old"], edit["new"])}

    def problem(self, suggestion: Any) -> str:
        if (not isinstance(suggestion, dict) or set(suggestion) != set(self.fields)
                or not all(isinstance(suggestion[key], str) for key in self.fields)):
            return "a suggestion of a language edit is {new: text, why: text}"
        return ""


# What differs by kind of proposal, by the kind's name.
VERSIONS: dict[str, Versions] = {FIXES: Versions(), REFINE: Versions(left_out_why=True),
                                 LANGUAGE: EditVersions()}


def fix_of(fix: Mapping[str, Any], kind: str = FIXES) -> str:
    """The ``of`` of the reviews of a proposal of ``kind`` (see the module docstring)."""
    return VERSIONS[kind].of(fix)


def read_reviews(path: Path, kind: str = FIXES) -> dict[str, Any]:
    """The reviews file as it is (an empty one of ``kind`` when there is none); not checked."""
    empty = {"version": VERSION, **({"kind": kind} if kind != FIXES else {}), "pages": {}}
    return read_json_if_present(path) or empty


def reviews_kind(payload: Any) -> str:
    """The kind of proposal a reviews file is of (``FIXES`` when it names none)."""
    return payload.get("kind", FIXES) if isinstance(payload, dict) else FIXES


def in_version(fix: Mapping[str, Any], suggestion: Mapping[str, Any], kind: str = FIXES
               ) -> dict[str, Any]:
    """A proposal of ``kind`` with a suggestion's fields in place of the model's."""
    return VERSIONS[kind].in_version(fix, suggestion)


def same_version(one: Mapping[str, Any], other: Mapping[str, Any], kind: str = FIXES) -> bool:
    """Whether two suggestions of ``kind`` make the same change (their ``why`` aside)."""
    return VERSIONS[kind].same(one, other)


def _review_problem(review: Any, kind: str) -> str:
    if not isinstance(review, dict) or set(review) != {"by", "verdict", "note", "suggestion"}:
        return "a review has exactly the fields by, verdict, note, suggestion"
    if not isinstance(review["by"], str) or not _REVIEWER.fullmatch(review["by"]):
        return f"a review's by is orchestrator or reader-<n>, not {review['by']!r}"
    if review["verdict"] not in VERDICTS:
        return f"a review's verdict is one of {', '.join(VERDICTS)}, not {review['verdict']!r}"
    if not isinstance(review["note"], str) or not review["note"].strip():
        return "a review's note is a non-empty text"
    return ("" if review["suggestion"] is None
            else VERSIONS[kind].problem(review["suggestion"]))


def _entry_problems(fix_id: str, entry: Any, kind: str) -> list[str]:
    if (not isinstance(entry, dict) or set(entry) != {"of", "reviews"}
            or not isinstance(entry["of"], str) or not isinstance(entry["reviews"], list)):
        return [f"{fix_id}: an entry is {{of: text, reviews: [review]}}"]
    found = [f"{fix_id}: {problem}" for problem in
             (_review_problem(review, kind) for review in entry["reviews"]) if problem]
    names = [review["by"] for review in entry["reviews"] if isinstance(review, dict)]
    if not found and len(set(names)) != len(names):
        found.append(f"{fix_id}: a reviewer reviews a fix once")
    return found


def shape_problems(payload: Any, kind: str | None = None) -> list[str]:
    """What is wrong with the shape of a reviews file (``[]``: nothing); ``kind``: the kind of
    proposal it must be of (``None``: any)."""
    if not isinstance(payload, dict) or payload.get("version") != VERSION:
        return [f"the file is an object with \"version\": {VERSION}"]
    found_kind = reviews_kind(payload)
    if found_kind not in REVIEWED_KINDS or "kind" in payload and found_kind == FIXES:
        return [f"a file's kind is {REFINE!r}, {LANGUAGE!r} or none (fixes), not "
                f"{payload['kind']!r}"]
    if kind is not None and found_kind != kind:
        return [f"the file holds reviews of {found_kind}, not of {kind}"]
    pages = payload.get("pages")
    if not isinstance(pages, dict) or set(payload) - {"kind"} != {"version", "pages"}:
        return ["the file is {version, kind?, pages: {page id: {fix id: entry}}}"]
    found = []
    for page_id, entries in pages.items():
        if not isinstance(entries, dict):
            found.append(f"{page_id}: a page is {{fix id: entry}}")
            continue
        for fix_id, entry in entries.items():
            if not fix_id.startswith(f"{page_id}:"):
                found.append(f"{fix_id}: a fix of another page is under {page_id}")
            found += _entry_problems(fix_id, entry, found_kind)
    return found


@dataclass(frozen=True)
class FixReviews:
    """The reviews of one proposal as it is now and how many are for an earlier version of it."""

    reviews: list[dict[str, Any]] = field(default_factory=list)
    stale: int = 0

    def sound(self, needs: int) -> bool:
        """At least ``needs`` reviews, every one ``sound``."""
        return len(self.reviews) >= needs and all(review["verdict"] == SOUND
                                                  for review in self.reviews)


def reviews_of(payload: Mapping[str, Any], page_id: str, fix: Mapping[str, Any]) -> FixReviews:
    """The reviews of ``fix`` (a proposal of the file's kind) in a reviews file whose shape is
    right (``shape_problems``)."""
    entry = ((payload.get("pages") or {}).get(page_id) or {}).get(fix["id"])
    if entry is None:
        return FixReviews()
    if entry["of"] != fix_of(fix, reviews_kind(payload)):
        return FixReviews(stale=len(entry["reviews"]))
    return FixReviews(list(entry["reviews"]))
