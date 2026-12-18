"""STEP 10'S TIGHTENING EDITS (task 125; first built inside step 11 by task 124), judged and
kept as REFINED SECTIONS.

The answer (``step_10_refine.refiner``) is a list of replacements ``{old, new, kind, why}``
that make the article shorter, less repetitive and more precise. Nothing is applied. Code
judges each edit ALONE, in the model's order, on the body the request showed (the page after
what needs no model, ``fix.base_page``), and drops it, counted under its reason (the keys of
``dropped``; the page is never failed for it), when

- ``malformed``, ``no_change``, ``not_unique``: as a language edit (``page_engine.fixes.language``);
- ``two_sections``: it does not lie inside one section (``page_engine.fixes.refine.units``: the
  opening, then one per ``##`` with its heading line);
- ``heading``: it touches a heading line, or its new text holds one;
- ``tightened``: every sentence it touches has been through tightening already (``seen``: the
  sentences step 10 read before and those its accepted sections wrote, ``step_10_refine.run``);
- ``overlap``: it touches a sentence that an earlier kept edit of the same answer touches;
- ``added``: its new text holds a reference mark, a number, a month name, a word in Latin
  letters, an address or a link target that its old text does not hold (``refine.new_tokens``,
  ``language.numbers``): these may be kept or taken out, never added or changed;
- ``unmarked``: a sentence it writes states something with no reference mark
  (``step_10_refine.proposals.new_unmarked``, on the whole sentences the edit touches, before
  and after it);
- ``odd_word``: it writes a word with letters of two alphabets or a digit inside a Hebrew word
  that the sentences it touches do not hold now (``page_engine.model.odd_words``);
- ``both_sides``: whatever its kind, it takes out the last mark of a claim that is disputed or
  contradicted, once every edit kept by the rules above is made: step 8's check that every such
  claim is cited (``checks.uncited_required``) would refuse its section;
- ``last_mark``: its kind is not a left-out reason (``shorter``) and it takes out the last mark
  of a main claim on the page, once every edit kept by the rules above is made. Only an edit of
  a kind that is a left-out reason (``repeats``, ``trivial``) may leave a claim out.

The last two are worked out after the others (``both_sides`` first), so the sentences their
edits touch still count for ``overlap``; dropping an edit only puts marks back, so no other
edit loses a last mark through it. Each drops only its own edits: the section's other edits are
kept.

The kept edits of one section become ONE refined-section proposal in the stored shape
(``fixes_file.record_side``; decided by ``page_engine.runs.refine_store``, shown by the
Outline's Refining view): ``section``, ``heading``, ``kind`` ``refine``, ``why`` (each edit's
kind and reason), ``edits`` (``{old, new}``, in the model's order), ``joins`` and ``points``
empty, ``left_out``, ``problem`` and ``warnings``. ``left_out`` is worked out by code: a main
claim whose mark an edit's old text holds and its new text does not, and that has no mark on
the page once every proposal of the page is applied, with that edit's kind as its reason and
its ``why``; a claim whose mark still stands elsewhere is not left out (``refine_checked``
resolves it on the page as it stands when a section is accepted). ``problem``:
``refine_checked`` on the page, the page's other proposals not applied; ``warnings``:
``proposals.section_warnings``, for the section before and after. A section with no kept edit
gets no proposal. ``made`` (by section number): the fingerprints of the sentences the section's
new text holds and its text now does not; the run keeps them in its record, so the sentences an
accepted section wrote count as read.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from page_engine.fixes.fix import PageParts, edited_body, fix_rules
from page_engine.fixes.fixes_file import REFINE
from page_engine.fixes.language import (
    EDIT_KEYS,
    MALFORMED,
    NO_CHANGE,
    NOT_UNIQUE,
    OVERLAP,
    Span,
    numbers,
    touched,
)
from page_engine.fixes.refine import new_tokens, refine_checked, units
from page_engine.model.checks import cited_ids, prose_words, sentences, uncited_required
from page_engine.model.edits import Located, locate, spliced, touches
from page_engine.model.inputs import PageContext
from page_engine.model.odd_words import odd_words
from page_engine.model.points import REASONS
from page_engine.model.sections import TOP, heading_lines, outline
from step_10_refine.proposals import new_unmarked, section_warnings
from utils.reconcile import fingerprint

HEADING, TWO_SECTIONS, SEEN = "heading", "two_sections", "tightened"
ADDED, UNMARKED, ODD_WORD = "added", "unmarked", "odd_word"
BOTH_SIDES, LAST_MARK = "both_sides", "last_mark"


def added(old: str, new: str) -> bool:
    """Whether ``new`` holds a mark, a number, a month name, a word in Latin letters, an address
    or a link target that ``old`` does not hold."""
    return bool(set(cited_ids(new)) - set(cited_ids(old)) or new_tokens(new, old)
                or {number.value for number in numbers(new)}
                - {number.value for number in numbers(old)})


@dataclass(frozen=True)
class Kept:
    """A tightening edit a run keeps: its fields, where it stands on the body, its section and
    the spans of the sentences it touches."""

    edit: dict[str, str]
    place: Located
    section: int
    spans: list[Span]


@dataclass(frozen=True)
class Tightened:
    """A page's outcome: its proposals, how many edits were kept, those dropped by reason, the
    sentences each proposal wrote (``made``, by section number) and the page's words now and
    once every proposal is applied."""

    proposals: list[dict[str, Any]]
    kept: int
    dropped: Counter[str]
    made: dict[int, list[str]]
    words: dict[str, int]

    @property
    def returned(self) -> int:
        """How many edits the answer held."""
        return self.kept + sum(self.dropped.values())


class Tightening:
    """A page's tightening edits judged and grouped (see the module docstring): ``parts`` is
    the page after what needs no model (``fix.base_page``), whose body the request showed and
    the proposals are checked on; ``seen`` the fingerprints of the sentences that have been
    through tightening."""

    def __init__(self, parts: PageParts, context: PageContext, plan: Mapping[str, Any],
                 seen: Collection[str]) -> None:
        self.parts, self.context, self.plan = parts, context, plan
        self.seen = frozenset(seen)

    @property
    def body(self) -> str:
        return self.parts.body

    def judged(self, edits: Sequence[Any]) -> Tightened:
        """The proposals of the answer's ``edits``."""
        busy: set[Span] = set()
        kept: list[Kept] = []
        dropped: Counter[str] = Counter()
        for edit in edits:
            found = self._alone(edit, busy)
            if isinstance(found, str):
                dropped[found] += 1
                continue
            busy.update(found.spans)
            kept.append(found)
        for reason, lost in ((BOTH_SIDES, self._sides), (LAST_MARK, self._lost)):
            gone = lost(kept)
            dropped[reason] += len(gone)
            kept = [item for item in kept if item not in gone]
        return self._grouped(kept, +dropped)

    def _applied(self, kept: Sequence[Kept]) -> str:
        """The body with every kept edit made."""
        return edited_body(self.body, [_old_new(item) for item in kept]) if kept else self.body

    def _sides(self, kept: Sequence[Kept]) -> list[Kept]:
        """The kept edits that take out the last mark of a disputed or contradicted claim the
        body cites now, once every kept edit is made."""
        rules = fix_rules(self.context, self.plan, self.body)
        lost = (set(uncited_required(self._applied(kept), rules))
                - set(uncited_required(self.body, rules)))
        return [item for item in kept if lost & _taken(item)]

    def _lost(self, kept: Sequence[Kept]) -> list[Kept]:
        """The kept edits whose kind is no left-out reason that take out the LAST mark of a
        main claim on the page, once every kept edit is made."""
        still = set(cited_ids(self._applied(kept)))
        return [item for item in kept if item.edit["kind"] not in REASONS
                and any(sid in self.context.main_ids and sid not in still
                        for sid in _taken(item))]

    def _alone(self, edit: Any, busy: Collection[Span]) -> Kept | str:
        """``edit`` kept, or the reason it is dropped (see the module docstring)."""
        body = self.body
        if not isinstance(edit, Mapping) or not all(isinstance(edit.get(k), str) for k in EDIT_KEYS):
            return MALFORMED
        if edit["old"] == edit["new"]:
            return NO_CHANGE
        place = locate(body, edit)
        if place is None:
            return NOT_UNIQUE
        section = _section(body, place)
        if section is None:
            return TWO_SECTIONS
        if any(touches(place.start, place.end, (start, end))
               for _, start, _, end in heading_lines(body)):
            return HEADING
        spans = touched(body, place.start, place.end)
        if all(fingerprint(body[start:end]) in self.seen for start, end in spans):
            return SEEN
        if any(span in busy for span in spans):
            return OVERLAP
        if added(edit["old"], edit["new"]):
            return ADDED
        before, after = _sentences_around(body, place, spans)
        if heading_lines(after):
            return HEADING
        if new_unmarked(before, after):
            return UNMARKED
        if set(odd_words(after)) - set(odd_words(before)):
            return ODD_WORD
        return Kept({key: edit[key] for key in EDIT_KEYS}, place, section, spans)

    def _left_out(self, group: Sequence[Kept], still: Collection[str]) -> list[dict[str, str]]:
        """The main claims the section's edits take the last mark of, each with the reason of
        the first edit that takes it (an edit of another kind takes none: ``_lost``)."""
        found: dict[str, dict[str, str]] = {}
        for item in group:
            kept = set(cited_ids(item.edit["new"]))
            for sid in cited_ids(item.edit["old"]):
                if sid in self.context.main_ids and sid not in kept and sid not in still:
                    found.setdefault(sid, {"claim": sid, "reason": item.edit["kind"],
                                           "why": item.edit["why"]})
        return list(found.values())

    def _grouped(self, kept: Sequence[Kept], dropped: Counter[str]) -> Tightened:
        """One proposal per section with kept edits, checked and warned (module docstring)."""
        applied = self._applied(kept)
        still = set(cited_ids(applied))
        before, after = units(self.body), units(applied)
        proposals, texts, made = [], [], {}
        for number in sorted({item.section for item in kept}):
            group = [item for item in kept if item.section == number]
            old, new = before[number].text, after[number].text
            made[number] = sorted({fingerprint(sentence) for sentence in sentences(new)}
                                  - {fingerprint(sentence) for sentence in sentences(old)})
            proposals.append({
                "section": number, "heading": before[number].heading, "kind": REFINE,
                "why": " ".join(f"({item.edit['kind']}) {item.edit['why']}" for item in group),
                "edits": [_old_new(item) for item in group], "joins": [], "points": [],
                "left_out": self._left_out(group, still)})
            texts.append({"old": old, "new": new})
        for proposal, text in zip(proposals, texts):
            others = [other for other in proposals if other is not proposal]
            proposal["problem"] = refine_checked(self.parts, proposal, others, self.context,
                                                 self.plan).problem
            proposal["warnings"] = section_warnings(text, applied, proposal["left_out"])
        return Tightened(proposals, len(kept), dropped, made,
                         {"now": prose_words(self.body), "after": prose_words(applied)})


def _old_new(item: Kept) -> dict[str, str]:
    return {"old": item.edit["old"], "new": item.edit["new"]}


def _taken(item: Kept) -> set[str]:
    """The claims whose marks the edit's old text holds and its new text does not."""
    return set(cited_ids(item.edit["old"])) - set(cited_ids(item.edit["new"]))


def _section(body: str, place: Located) -> int | None:
    """The number of the section (``refine.units``) that holds ``place``, its heading line
    counted in it (``None``: it reaches into two)."""
    tops = [section for section in outline(body) if section.level == TOP]
    bounds = [(0, tops[0].start if tops else len(body))]
    bounds += [(section.start, section.end) for section in tops]
    return next((number for number, (start, end) in enumerate(bounds)
                 if start <= place.start and place.end <= end), None)


def _sentences_around(body: str, place: Located, spans: Sequence[Span]) -> tuple[str, str]:
    """The text of the sentences ``place`` touches (with the edit's own text), before and
    after the edit."""
    start = min([place.start, *(left for left, _ in spans)])
    end = max([place.end, *(right for _, right in spans)])
    shift = len(place.new) - (place.end - place.start)
    return body[start:end], spliced(body, [place])[start:end + shift]
