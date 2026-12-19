"""The owner's own edit of a written page (task 127b): what a new body changes, what it brings
to the page's checks, and the record a save keeps. No model, no file: the review site's Editor
(``review_tool.tools.editor``) shows it, the store (``page_engine.runs.editor_store``) saves it.

``EditCheck`` holds one page as it is stored (its effective body, points and left-out list,
``fixes_file.stored_parts``: nothing of what code would do before an update is done here, so
the owner edits the text they see), its claims now, the plan and the fixes file. Its
``edited(body)`` is an ``OwnerEdit``:

- ``edits``: the differences, the fewest replacements ``{old, new}``, each ``old`` once in the
  page and each ``new`` once in the new body (``page_engine.model.body_diff``). That list is the
  save's record ("a copy of just the differences").
- REFUSED, with the reason, and never saved: a body left empty; a body that changes nothing; a
  reference mark the page did not hold (the Editor deletes and moves marks, never adds one;
  only a restore brings one back); a footnote definition line (``[^…]: …``: the site makes the
  references from the claims, and every reader of the pages file takes such lines out).
- THE CLAIMS (``claims``, one move per claim whose place in the account changes): a main claim
  whose last mark leaves the page is left out by the owner's decision (``left_out`` with
  ``pages.fixes.editor_reason``) and taken out of its point; a point the page told before and
  no sentence tells now (none of its claims has a mark left) is dropped, its other claims left
  out the same way (``untold``); a point left with no claim is dropped. So the page's account
  holds and no later run counts a claim as missing. A mention claim whose mark goes is only
  told (it belongs to another page's account).
- WARNINGS, never a refusal: every problem of step 8's checks the new body brings that the
  page did not have (``checks.new_problems``, with the sentences of the page before as kept
  text, as an accepted fix is checked), in plain English, with the sections it stands in
  (``where``: the headings, ``[]`` for the opening). A disputed claim that loses its last
  mark is one of them ("must stay cited"); so is a new heading line of level 1 (``#``, the
  level of the page's title, which the site shows above the text).
- ``stopped``: the proposals that wait for the owner (fixes, refined sections, language
  edits) whose text fits the page now and would not after the save.
- ``sentences``: the fingerprints of the sentences the owner typed or changed (those of the
  new body the page did not hold); the save records them as proofread, so step 11 does not
  send the page for them and step 12 does not count them unproofread.

``restore_body(save)`` is the body with an earlier save put back (each ``new`` back to its
``old``), offered only for a save that is on the page and whose every ``new`` still stands
once in it (``restorable`` says why not); ``restored(save)`` is the edit of that body: it may
bring marks back, and it moves each claim the save moved back where it was (when it is still
where the save put it). ``saved_parts`` applies a save's record to a page, as the store does.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from page_engine.fixes.fix import FixMisfit, PageParts, edited_body, fix_rules
from page_engine.fixes.fixes_file import (
    ACCEPTED,
    EDITOR,
    FIXES,
    LANGUAGE,
    PROPOSED,
    REFINE,
    page_proposals,
)
from page_engine.model.body_diff import applied, replacements, reversed_edits
from page_engine.model.checks import (
    CITATION,
    any_marks,
    cited_ids,
    new_problems,
    problems,
    sentences,
    statements,
    strip_definitions,
)
from page_engine.model.inputs import PageContext
from page_engine.model.points import EDITOR_REASON, Point, citing
from page_engine.model.sections import outline
from utils.reconcile import fingerprint

# What a save did to a claim's marks: they all left the page, came back, or the claim's point is
# told by no sentence any more (its own marks were gone already), or is told again.
GONE, BACK, UNTOLD, TOLD = "gone", "back", "untold", "told"
# A save that the owner typed, and one that puts an earlier save back.
EDIT, RESTORE = "edit", "restore"
# The proposals waiting on a page that a save may leave unfit, by kind.
WAITING_KINDS = (FIXES, REFINE, LANGUAGE)
Place = dict[str, Any] | None
_QUOTED = re.compile(r"«([^»]*)»")
_TITLE_LINE = re.compile(r"^#[ \t].*$", re.MULTILINE)
TITLE_WARNING = ("A line is a heading of level 1 (#), the level of the page's title: the site "
                 "would show it as a second title. Use ## or ###")
# Step 8's problems as the owner reads them: the start of a problem (its text up to ": "), and
# the plain words said in its place; ``{0}`` takes a number of the start.
_WORDINGS = (
    (re.compile(r"cites claims that may appear on no page"),
     "It cites claims that are withheld and may appear on no page"),
    (re.compile(r"cites ids that are not claims of this page"),
     "It cites claims that are not this page's claims now"),
    (re.compile(r"links to targets that are not in"),
     "These links go to no page or label of the plan, or to this page itself (the site shows "
     "them as plain text)"),
    (re.compile(r"malformed links"),
     "These links are not written as [[page_id|text]] or [[label:label_id|text]] (the site "
     "shows them as plain text)"),
    (re.compile(r"these claims are disputed or contradicted"),
     "These claims are disputed or contradicted and must stay cited, so the page shows both "
     "sides"),
    (re.compile(r"these open with a word in Latin letters"),
     "These open with a word in Latin letters though they hold Hebrew (the wiki starts them "
     "with a Hebrew word)"),
    (re.compile(r"these words hold letters of two alphabets"),
     "These words mix two alphabets, or hold a digit inside a Hebrew word"),
    (re.compile(r"the body cites claims listed in left_out"),
     "The text cites claims the page lists as left out"),
    (re.compile(r"these points are carried by no statement"),
     "No sentence tells these points of the page any more"),
    (re.compile(r"these points are told in more than (\d+) statements"),
     "These points are told in more than {0} sentences after the opening"),
    (re.compile(r"these main claims are in no point"),
     "These claims of the page are in no point and not left out"),
    (re.compile(r"these claims are listed more than once"),
     "These claims are listed more than once in the page's points"),
)


def normalized(body: str) -> str:
    """A body as the Editor stores it: line ends as ``\\n``, no blank lines before it, one line
    end after it."""
    return body.replace("\r\n", "\n").replace("\r", "\n").lstrip("\n").rstrip() + "\n"


def place_of(parts: PageParts, claim: str) -> Place:
    """Where the page accounts for ``claim``: its point, its left-out reason, or ``None``."""
    point = next((point for point in parts.points if claim in point["claims"]), None)
    if point is not None:
        return {"point": {"kind": point["kind"], "statement": point["statement"]}}
    entry = next((entry for entry in parts.left_out if entry["claim"] == claim), None)
    return None if entry is None else {"left_out": entry["reason"]}


def _same_point(point: Point, place: Mapping[str, Any]) -> bool:
    return (point["kind"], point["statement"]) == (place["kind"], place["statement"])


def moved(parts: PageParts, moves: Sequence[Mapping[str, Any]]) -> PageParts:
    """``parts`` with each claim of ``moves`` taken out of where it is and put ``to`` its
    place (a point found by its kind and statement, made again when it is gone; a left-out
    entry; nowhere); a point left with no claim is dropped."""
    points = [{**point, "claims": list(point["claims"])} for point in parts.points]
    left_out = [dict(entry) for entry in parts.left_out]
    for move in moves:
        if move["to"] == move["from"]:
            continue
        claim, to = move["claim"], move["to"]
        for point in points:
            point["claims"] = [sid for sid in point["claims"] if sid != claim]
        left_out = [entry for entry in left_out if entry["claim"] != claim]
        if to is not None and "point" in to:
            holder = next((point for point in points if _same_point(point, to["point"])), None)
            if holder is None:
                points.append({**to["point"], "claims": [claim]})
            else:
                holder["claims"].append(claim)
        elif to is not None:
            left_out.append({"claim": claim, "reason": to["left_out"]})
    return PageParts(parts.body, [point for point in points if point["claims"]], left_out)


def saved_parts(parts: PageParts, save: Mapping[str, Any]) -> PageParts:
    """``parts`` with an owner's save applied: its edits made (``FixMisfit`` when they do not
    fit) and its claims moved."""
    body = edited_body(parts.body, save["edits"])
    return moved(PageParts(body, parts.points, parts.left_out), save["claims"])


def _fits(body: str, proposal: Mapping[str, Any], kind: str) -> bool:
    edits = [proposal] if kind == LANGUAGE else proposal["edits"]
    return applied(body, edits) is not None


def where_at(body: str, index: int) -> list[str]:
    """The headings the text at ``index`` of ``body`` stands under (``[]``: the opening)."""
    found = [section for section in outline(body) if section.start <= index < section.end]
    if not found:
        return []
    section = found[-1]
    return [section.parent, section.heading] if section.parent else [section.heading]


def _item_place(item: str, before: str, after: str) -> list[str] | None:
    """Where one item of a problem stands: a claim by its mark (in the new body, else where it
    stood before), a quoted text by its start in the new body."""
    if CITATION.fullmatch(f"[^{item}]"):
        for body in (after, before):
            index = body.find(f"[^{item}]")
            if index >= 0:
                return where_at(body, index)
        return None
    quoted = _QUOTED.search(item)
    if quoted:
        index = after.find(quoted.group(1).rstrip("…"))
        return where_at(after, index) if index >= 0 else None
    index = after.find(item)
    return where_at(after, index) if item and index >= 0 else None


def owner_warning(problem: str, before: str, after: str) -> dict[str, Any]:
    """A problem of step 8's checks as the owner reads it: ``{text, where}`` (``where``: the
    headings of each place it names, each once)."""
    head, _, rest = problem.partition(": ")
    words = next((wording.format(*match.groups()) for pattern, wording in _WORDINGS
                  if (match := pattern.match(head))), head[:1].upper() + head[1:])
    items = [item for item in re.split(r", |; ", rest) if item] if rest else []
    places: list[list[str]] = []
    for item in items:
        place = _item_place(item, before, after)
        if place is not None and place not in places:
            places.append(place)
    return {"text": f"{words}: {rest}" if rest else words, "where": places}


@dataclass(frozen=True)
class OwnerEdit:
    """What one new body does to the page (see the module docstring); ``after`` is ``None``
    when it is refused."""

    edits: list[dict[str, str]]
    refused: list[str]
    warnings: list[dict[str, Any]]
    claims: list[dict[str, Any]]
    stopped: list[dict[str, str]]
    sentences: list[str]
    after: PageParts | None

    @property
    def leaving(self) -> list[dict[str, Any]]:
        """The claims the save takes off the page: their marks gone, or their point untold."""
        return [move for move in self.claims if move["mark"] in (GONE, UNTOLD)]

    @property
    def returning(self) -> list[dict[str, Any]]:
        """The claims a restore brings back to the page: their marks, or their point, back."""
        return [move for move in self.claims if move["mark"] in (BACK, TOLD)]

    def record(self, note: str, restores: str | None = None) -> dict[str, Any]:
        """The save's record in the fixes file (``fixes_file``, ``editor``)."""
        return {"kind": RESTORE if restores else EDIT, "note": note, "edits": self.edits,
                "claims": self.claims, "warnings": [warning["text"] for warning in self.warnings],
                "sentences": self.sentences, "restores": restores}


class EditCheck:
    """One stored page and what an owner's edit of it does (see the module docstring)."""

    def __init__(self, parts: PageParts, context: PageContext, plan: Mapping[str, Any],
                 payload: Mapping[str, Any]) -> None:
        self.parts = parts
        self.context = context
        self.plan = plan
        self.payload = payload
        self.page_id = context.page_id
        self.roles = {record["id"]: record["role"] for record in context.records}

    @property
    def saves(self) -> list[dict[str, Any]]:
        return page_proposals(self.payload, self.page_id, EDITOR)

    def restorable(self, save: Mapping[str, Any]) -> str:
        """Why ``save`` cannot be restored now (``""``: it can)."""
        if save["status"] != ACCEPTED:
            return "This save was undone: its change is not on the page."
        if applied(self.parts.body, reversed_edits(save["edits"])) is None:
            return ("The text has changed since this save: what it changed is shown, to be "
                    "typed again by hand.")
        return ""

    def restore_body(self, save: Mapping[str, Any]) -> str | None:
        """The body with ``save`` put back, or ``None`` when it cannot be (``restorable``)."""
        return None if self.restorable(save) else applied(self.parts.body,
                                                            reversed_edits(save["edits"]))

    def restored(self, save: Mapping[str, Any]) -> OwnerEdit:
        """The edit that puts ``save`` back (``FixMisfit`` when it cannot be)."""
        body = self.restore_body(save)
        if body is None:
            raise FixMisfit(self.restorable(save))
        return self.edited(body, save)

    def _refused(self, body: str, restoring: bool) -> list[str]:
        before = self.parts.body
        if not body.strip():
            return ["The page's text may not be empty."]
        if body == before:
            return ["The text is the same as the page's: there is nothing to save."]
        found = []
        if strip_definitions(body) != body:
            found.append("A line starts a footnote definition ([^…]: …): the site writes the "
                         "references from the claims, so the page holds marks only.")
        added = [mark for mark in any_marks(body) if mark not in set(any_marks(before))]
        if added and not restoring:
            found.append("It adds reference marks the page did not hold: "
                         f"{', '.join(added)}. The Editor deletes and moves marks; only a "
                         "restore brings one back.")
        return found

    def _move(self, parts: PageParts, claim: str, mark: str, to: Place) -> dict[str, Any]:
        return {"claim": claim, "role": self.roles.get(claim), "mark": mark,
                "from": place_of(parts, claim), "to": to}

    def _claims(self, body: str, restoring: Mapping[str, Any] | None) -> list[dict[str, Any]]:
        """The claim moves of the module docstring, in the order they are made."""
        before, parts = self.parts.body, self.parts
        moves = []
        if restoring is not None:
            for move in restoring["claims"]:
                if move["to"] != move["from"] and place_of(parts, move["claim"]) == move["to"]:
                    back = BACK if move["mark"] == GONE else TOLD
                    moves.append(self._move(parts, move["claim"], back, move["from"]))
        told = set(cited_ids(body))
        mains = set(self.context.main_ids)
        for claim in cited_ids(before):
            if claim not in told:
                to = {"left_out": EDITOR_REASON} if claim in mains else place_of(parts, claim)
                moves.append(self._move(parts, claim, GONE, to))
        middle = moved(parts, moves)
        stated_before, stated_after = statements(before), statements(body)
        for point in middle.points:
            was = next((old for old in parts.points if _same_point(old, point)), point)
            if citing(was, stated_before) and not citing(point, stated_after):
                moves += [self._move(middle, claim, UNTOLD, {"left_out": EDITOR_REASON})
                          for claim in point["claims"]]
        return moves

    def _stopped(self, after: str) -> list[dict[str, str]]:
        before = self.parts.body
        return [{"kind": kind, "id": proposal["id"]} for kind in WAITING_KINDS
                for proposal in page_proposals(self.payload, self.page_id, kind)
                if proposal["status"] == PROPOSED and _fits(before, proposal, kind)
                and not _fits(after, proposal, kind)]

    def edited(self, body: str, restoring: Mapping[str, Any] | None = None) -> OwnerEdit:
        """What the new ``body`` does (see the module docstring); ``restoring``: the save it
        puts back."""
        body = normalized(body)
        refused = self._refused(body, restoring is not None)
        if refused:
            return OwnerEdit([], refused, [], [], [], [], None)
        before = self.parts.body
        edits = replacements(before, body)
        claims = self._claims(body, restoring)
        after = moved(PageParts(body, self.parts.points, self.parts.left_out), claims)
        rules = fix_rules(self.context, self.plan, before)
        found = new_problems(problems(self.parts.answer(), rules), problems(after.answer(), rules))
        old = {fingerprint(sentence) for sentence in sentences(before)}
        typed = sorted({fingerprint(sentence) for sentence in sentences(body)} - old)
        warnings = [owner_warning(problem, before, body) for problem in found]
        titles = [line for line in _TITLE_LINE.finditer(body)
                  if line.group(0) not in _TITLE_LINE.findall(before)]
        if titles:
            warnings.append({"text": TITLE_WARNING,
                             "where": [where_at(body, line.start()) for line in titles]})
        return OwnerEdit(edits, [], warnings, claims, self._stopped(body), typed, after)

