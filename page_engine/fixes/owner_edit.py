"""The owner's own edit of a written page (task 127b): what a new body changes, what it brings
to the page's checks, and the record a save keeps. No model, no file: the review site's Editor
(``review_tool.tools.editor``) shows it, the store (``page_engine.runs.editor_store``) saves it.

``EditCheck`` holds one page as it is stored (its effective body, points and left-out list,
``fixes_file.stored_parts``: nothing of what code would do before an update is done here, so
the owner edits the text they see), its claims now, the plan and the fixes file. Its
``edited(body)`` is an ``OwnerEdit``:

- ``edits``: the differences, the fewest replacements ``{old, new}``, each ``old`` once in the
  page and each ``new`` once in the new body (``page_engine.model.body_diff``), each with its
  ``passage``: the whole sentences of the new body its ``new`` stands in (a heading line and a
  list item are sentences; the passages of two replacements that overlap or touch are one).
  That list is the save's record ("a copy of just the differences").
- REFUSED, with the reason, and never saved: a body left empty; a body that changes nothing; a
  reference mark the page did not hold (the Editor deletes and moves marks, never adds one;
  only a restore brings one back); a footnote definition line (``[^…]: …``: the site makes the
  references from the claims, and every reader of the pages file takes such lines out).
- THE CLAIMS (``claims``: one move per claim whose place in the account changes,
  ``page_engine.fixes.owner_claims``, made one after another): a main claim whose last mark
  leaves the page is left out by the owner's decision (``left_out`` with
  ``pages.fixes.editor_reason``) and taken out of its point; a point the page told before and
  no sentence tells now (none of its claims has a mark left) is dropped, its other claims left
  out the same way (``untold``); a point left with no claim is dropped. So the page's account
  holds and no later run counts a claim as missing. A mention claim whose mark goes is only
  told (it belongs to another page's account).
- WARNINGS, never a refusal (``page_engine.fixes.owner_warnings``): every problem of step 8's
  checks the new body brings that the page did not have (``checks.new_problems``, with the
  sentences of the page before as kept text, as an accepted fix is checked), and a new heading
  line of level 1. ``warnings_digest`` is their fingerprint: a save is made only with the
  digest of the warnings the owner saw.
- ``stopped``: the proposals that wait for the owner (fixes, refined sections, language
  edits) whose text fits the page now and would not after the save.
- ``sentences``: the fingerprints of the sentences the owner TYPED: those of the new body whose
  words (marks left out) the page did not hold; the save records them as proofread, so step 11
  does not send the page for them, step 12 does not count them unproofread and step 10 counts
  them as read. ``marked``: ``[before, after]`` fingerprints of each sentence whose words stay
  and whose marks alone changed: it keeps the state the sentence had (proofread, read by step
  10) and is not typed.

A RESTORE puts an earlier save back where the save made it: each replacement's ``new`` is put
back to its ``old`` inside its ``passage``, offered only for a save that is on the page and whose
every passage stands exactly once in the page now (``restorable`` says why not;
``restore_body``). ``restored(save)`` is the edit of that body. It records no typed sentence
(``sentences``) and, as an edit does, the sentences whose marks alone it changed (``marked``:
they keep the state they had). It may bring marks back, never one of a claim withheld now or no
longer a claim of the page (refused, naming it); it makes the save's claim moves backwards where each claim still is where the save
put it, and a main claim whose mark comes back goes back to the point an owner's save took it
from; one left out now for another reason (a model's fix left it out since, with its own) makes
the restore refused, with that reason. So after a save or a restore no claim the body cites is
left out, and an edit followed by its restore leaves the body, the points and the left-out list
exactly as they were. ``basis`` fingerprints everything the check reads: a check made outside
the store's locks still holds under them when its basis is the same.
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
from page_engine.fixes.owner_claims import (
    BACK,
    GONE,
    TOLD,
    UNTOLD,
    Place,
    bare,
    moved,
    place_of,
    reversed_move,
)
from page_engine.fixes.owner_warnings import owner_warning, title_warning
from page_engine.model.body_diff import applied, replacements, reversed_edits
from page_engine.model.checks import (
    any_marks,
    cited_ids,
    new_problems,
    problems,
    sentence_spans,
    sentences,
    statements,
    strip_definitions,
)
from page_engine.model.edits import find_once, locate, spliced, touching
from page_engine.model.inputs import MAIN, PageContext
from page_engine.model.points import EDITOR_REASON, citing
from utils.reconcile import fingerprint

# A save that the owner typed, and one that puts an earlier save back.
EDIT, RESTORE = "edit", "restore"
# The proposals waiting on a page that a save may leave unfit, by kind.
WAITING_KINDS = (FIXES, REFINE, LANGUAGE)
_ANY_MARK = re.compile(r"\[\^[^\]\s]+\]")
_SPACE_BEFORE_STOP = re.compile(r"\s+(?=[.,;:!?)\]»])")


def normalized(body: str) -> str:
    """A body as the Editor stores it: line ends as ``\\n``, no blank lines before it, one line
    end after it."""
    return body.replace("\r\n", "\n").replace("\r", "\n").lstrip("\n").rstrip() + "\n"


def words_of(sentence: str) -> str:
    """A sentence's words: its marks left out, white space made single."""
    return " ".join(_SPACE_BEFORE_STOP.sub("", _ANY_MARK.sub("", sentence)).split())


def saved_parts(parts: PageParts, save: Mapping[str, Any]) -> PageParts:
    """``parts`` with an owner's save applied: its edits made (``FixMisfit`` when they do not
    fit) and its claims moved."""
    body = edited_body(parts.body, save["edits"])
    return moved(PageParts(body, parts.points, parts.left_out), save["claims"])


def with_passages(body: str, edits: Sequence[Mapping[str, str]]) -> list[dict[str, str]]:
    """``edits`` (made, giving ``body``) each with its ``passage`` in ``body`` (see the module
    docstring)."""
    spans = sentence_spans(body)
    found = []
    for edit in edits:
        start = find_once(body, edit["new"])
        if start is None:
            raise ValueError(f"the replacement «{edit['new']}» does not stand once in the body")
        end = start + len(edit["new"])
        touched = [span for span in spans if span[0] < end and start < span[1]]
        found.append([min([start, *(span[0] for span in touched)]),
                      max([end, *(span[1] for span in touched)])])
    merged: list[list[int]] = []
    for span in sorted(found):
        if merged and span[0] <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], span[1])
        else:
            merged.append(span)
    out = []
    for edit, (start, end) in zip(edits, found):
        first, last = next(span for span in merged if span[0] <= start and end <= span[1])
        out.append({"old": edit["old"], "new": edit["new"], "passage": body[first:last]})
    return out


def passage_edits(save: Mapping[str, Any]) -> list[dict[str, str]] | None:
    """A save's replacements as whole passages: ``{old: the passage as it was before the save,
    new: the passage}``, one per passage (``None``: a replacement is not in its passage)."""
    groups: dict[str, list[Mapping[str, str]]] = {}
    for edit in save["edits"]:
        groups.setdefault(edit["passage"], []).append(edit)
    out = []
    for passage, edits in groups.items():
        found = [locate(passage, {"old": edit["new"], "new": edit["old"]}) for edit in edits]
        if any(place is None for place in found) or any(touching(found)):
            return None
        out.append({"old": spliced(passage, [place for place in found if place]),
                    "new": passage})
    return out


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
    marked: list[list[str]]
    after: PageParts | None

    @property
    def leaving(self) -> list[dict[str, Any]]:
        """The claims the save takes off the page: their marks gone, or their point untold."""
        return [move for move in self.claims if move["mark"] in (GONE, UNTOLD)]

    @property
    def returning(self) -> list[dict[str, Any]]:
        """The claims a restore brings back to the page: their marks, or their point, back."""
        return [move for move in self.claims if move["mark"] in (BACK, TOLD)]

    @property
    def warnings_digest(self) -> str:
        return warnings_digest(self.warnings)

    def record(self, note: str, restores: str | None = None,
               repository: Mapping[str, str] | None = None) -> dict[str, Any]:
        """The save's record in the fixes file (``fixes_file``, ``editor``); ``repository``:
        the commits of an edit made in the git repository (``step_12_site.repo_edits``)."""
        return {"kind": RESTORE if restores else EDIT, "note": note, "edits": self.edits,
                "claims": self.claims, "warnings": [warning["text"] for warning in self.warnings],
                "sentences": self.sentences, "marked": self.marked, "restores": restores,
                **({"repository": dict(repository)} if repository else {})}


def warnings_digest(warnings: Sequence[Mapping[str, Any]]) -> str:
    """The fingerprint of the warnings a screen showed."""
    return fingerprint([dict(warning) for warning in warnings])


def refused_edit(reasons: list[str]) -> OwnerEdit:
    return OwnerEdit([], reasons, [], [], [], [], [], None)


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

    @property
    def basis(self) -> str:
        """A fingerprint of all the check reads (see the module docstring)."""
        return fingerprint({
            "page": self.parts.answer(), "roles": self.roles,
            "required": self.context.required_ids(), "withheld": sorted(self.context.withheld),
            "targets": [sorted(self.plan["pages"]), sorted(self.plan["labels"])],
            "proposals": [[item["id"], item["status"]] for kind in (*WAITING_KINDS, EDITOR)
                          for item in page_proposals(self.payload, self.page_id, kind)]})

    def restorable(self, save: Mapping[str, Any]) -> str:
        """Why ``save`` cannot be restored now (``""``: it can)."""
        if save["status"] != ACCEPTED:
            return "This save was undone: its change is not on the page."
        if self.restore_body(save) is None:
            return ("The text has changed since this save: what it changed is shown, to be "
                    "typed again by hand.")
        return ""

    def restore_body(self, save: Mapping[str, Any]) -> str | None:
        """The body with ``save`` put back inside its passages, or ``None`` when one of them
        does not stand once in the page now (or the save is undone)."""
        edits = passage_edits(save)
        if save["status"] != ACCEPTED or edits is None:
            return None
        return applied(self.parts.body, reversed_edits(edits))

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
        for mark in added if restoring else ():
            if mark in self.context.withheld:
                found.append(f"It would bring back the reference to the claim {mark}, which is "
                             "withheld from the wiki now: no page may cite it.")
            elif mark not in self.context.ids:
                found.append(f"It would bring back the reference to {mark}, which is no longer "
                             "a claim of this page.")
        return found

    def _owner_left(self, claim: str, now: Place) -> Place:
        """The place an owner's save took ``claim`` from when it put it where it is now
        (``None``: no save did)."""
        for save in reversed(self.saves):
            if save["status"] != ACCEPTED:
                continue
            move = next((move for move in save["claims"] if move["claim"] == claim
                         and move["mark"] in (GONE, UNTOLD) and bare(move["to"]) == bare(now)),
                        None)
            if move is not None:
                return move["from"]
        return None

    def _claims(self, body: str, restoring: Mapping[str, Any] | None
                ) -> tuple[list[dict[str, Any]], list[str]]:
        """The claim moves of the module docstring, made one after another, and why a restore
        cannot be made."""
        before = self.parts.body
        current, moves, refused = self.parts, [], []

        def make(move: dict[str, Any]) -> None:
            nonlocal current
            moves.append(move)
            current = moved(current, [move])

        def move_of(claim: str, mark: str, to: Place) -> dict[str, Any]:
            return {"claim": claim, "role": self.roles.get(claim), "mark": mark,
                    "from": place_of(current, claim), "to": to}

        told_before, told = set(cited_ids(before)), cited_ids(body)
        if restoring is not None:
            for move in reversed(restoring["claims"]):
                now = place_of(current, move["claim"])
                if bare(move["to"]) != bare(move["from"]) and bare(now) == bare(move["to"]):
                    make(reversed_move(move, now))
            done = {move["claim"] for move in moves}
            for claim in told:
                if claim in told_before or claim in done or self.roles.get(claim) != MAIN:
                    continue
                now = place_of(current, claim)
                if now is not None and "point" in now:
                    continue
                source = self._owner_left(claim, now)
                if source is not None and "point" in source:
                    make(move_of(claim, BACK, source))
                elif now is None:
                    refused.append(f"The claim {claim} is in no point of the page now: a "
                                   "restore would cite it with no point to tell.")
                else:
                    refused.append(f"The claim {claim} is left out of the page now, not by a "
                                   f"save of yours (reason: {now['left_out']}): a restore "
                                   "would cite it again.")
        done = {move["claim"] for move in moves}
        for claim in cited_ids(before):
            if claim not in told and claim not in done:
                to = ({"left_out": EDITOR_REASON} if claim in self.context.main_ids
                      else place_of(current, claim))
                make(move_of(claim, GONE, to))
        done = {move["claim"] for move in moves}
        stated_before, stated_after = statements(before), statements(body)
        for point in list(current.points):
            was = next((old for old in self.parts.points if (old["kind"], old["statement"])
                        == (point["kind"], point["statement"])), point)
            if citing(was, stated_before) and not citing(point, stated_after):
                for claim in point["claims"]:
                    if claim not in done:
                        make(move_of(claim, UNTOLD, {"left_out": EDITOR_REASON}))
        return moves, refused

    def _stopped(self, after: str) -> list[dict[str, str]]:
        before = self.parts.body

        def fits(body: str, proposal: Mapping[str, Any], kind: str) -> bool:
            return applied(body, [proposal] if kind == LANGUAGE else proposal["edits"]) is not None

        return [{"kind": kind, "id": proposal["id"]} for kind in WAITING_KINDS
                for proposal in page_proposals(self.payload, self.page_id, kind)
                if proposal["status"] == PROPOSED and fits(before, proposal, kind)
                and not fits(after, proposal, kind)]

    def _typed(self, body: str) -> tuple[list[str], list[list[str]]]:
        """``sentences`` and ``marked`` of the module docstring."""
        olds = sentences(self.parts.body)
        held = {fingerprint(sentence) for sentence in olds}
        by_words: dict[str, str] = {}
        for sentence in olds:
            by_words.setdefault(words_of(sentence), fingerprint(sentence))
        typed, marked = set(), []
        for sentence in sentences(body):
            now = fingerprint(sentence)
            if now in held:
                continue
            was = by_words.get(words_of(sentence))
            if was is None:
                typed.add(now)
            elif [was, now] not in marked:
                marked.append([was, now])
        return sorted(typed), marked

    def edited(self, body: str, restoring: Mapping[str, Any] | None = None) -> OwnerEdit:
        """What the new ``body`` does (see the module docstring); ``restoring``: the save it
        puts back."""
        body = normalized(body)
        refused = self._refused(body, restoring is not None)
        if refused:
            return refused_edit(refused)
        claims, refused = self._claims(body, restoring)
        if refused:
            return refused_edit(refused)
        before = self.parts.body
        edits = with_passages(body, replacements(before, body))
        after = moved(PageParts(body, self.parts.points, self.parts.left_out), claims)
        rules = fix_rules(self.context, self.plan, before)
        found = new_problems(problems(self.parts.answer(), rules), problems(after.answer(), rules))
        warnings = [owner_warning(problem, before, body) for problem in found]
        title = title_warning(before, body)
        typed, marked = self._typed(body)
        if restoring is not None:  # a restore types nothing; its ``marked`` keep their state
            typed = []
        return OwnerEdit(edits, [], [*warnings, *([title] if title else [])], claims,
                         self._stopped(body), typed, marked, after)
