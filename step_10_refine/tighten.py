"""TIGHTENING EDITS (task 124): the second list of step 11's answer, kept as REFINED SECTIONS.

With ``proofread.tighten.enabled`` the proofreading call also asks for tightening edits
(``step_11_proofread.proofreader.instructions``): replacements ``{old, new, kind, why}`` of the
language edits' form that make the article shorter, less repetitive and more precise. Nothing
is applied. Code judges each edit ALONE, in the model's order, on the body the language edits
are checked on, and drops it, counted under its reason (the keys of ``dropped``; the page is
never failed for it), when

- ``malformed``, ``no_change``, ``not_unique``: as a language edit (``page_engine.fixes.language``);
- ``two_sections``: it does not lie inside one section (``page_engine.fixes.refine.units``: the
  opening, then one per ``##`` with its heading line);
- ``heading``: it touches a heading line, or its new text holds one;
- ``tightened``: every sentence it touches has been through tightening already (``tightened``);
- ``overlap``: it touches a sentence that a kept language edit or an earlier kept tightening
  edit touches;
- ``added``: its new text holds a reference mark, a number, a month name, a word in Latin
  letters, an address or a link target that its old text does not hold (``refine.new_tokens``,
  ``language.numbers``): these may be kept or taken out, never added or changed;
- ``unmarked``: a sentence it writes states something with no reference mark
  (``step_10_refine.proposals.new_unmarked``, on the whole sentences the edit touches, before
  and after it);
- ``odd_word``: it writes a word with letters of two alphabets or a digit inside a Hebrew word
  that the sentences it touches do not hold now (``page_engine.model.odd_words``);
- ``last_mark``: its kind is not a left-out reason (``shorter``) and it takes out the last mark
  of a main claim on the page, once every edit kept by the rules above is made. Only an edit of
  a kind that is a left-out reason (``repeats``, ``trivial``) may leave a claim out. This one is
  worked out after the others, so the sentences it touches still count for ``overlap``.

The kept edits of one section become ONE refined-section proposal in step 10's stored shape
(``step_10_refine.proposals``; stored by ``fixes_file.record_side``, decided by
``page_engine.runs.refine_store``, shown by the Outline's Refining view): ``section``,
``heading``, ``kind`` ``refine``, ``why`` (each edit's kind and reason), ``edits`` (``{old,
new}``, in the model's order), ``joins`` and ``points`` empty, ``left_out``, ``problem`` and
``warnings``. ``left_out`` is worked out by code: a main claim whose mark an edit's old text
holds and its new text does not, and that has no mark on the page once every proposal of the
page is applied, with that edit's kind as its reason and its ``why``; a claim whose mark still stands elsewhere is not left out (``refine_checked``
resolves it on the page as it stands when a section is accepted). ``problem``: ``refine_checked``
on the page after what needs no model (``fix.base_page``), the page's other proposals not
applied; ``warnings``: step 10's (``section_warnings``), for the section before and after. A
section with no kept edit gets no proposal.

THE SENTENCES THAT HAVE BEEN THROUGH TIGHTENING (``tightened``): the page's record
``language_edits.tightened`` (the fingerprints of every sentence no kept tightening edit
touched, written by each run beside the language record's ``sentences``, so every writer that
keeps that record keeps this one), and from the page's tightening proposals (their
``tightened`` key, ``{sentences, made}``): the sentences a still-proposed or rejected one
touches, and the sentences an accepted one wrote.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from page_engine.fixes.fix import PageParts, edited_body
from page_engine.fixes.fixes_file import ACCEPTED, MADE, REFINE, side_proposals
from page_engine.fixes.language import (
    EDIT_KEYS,
    MALFORMED,
    NO_CHANGE,
    NOT_UNIQUE,
    OVERLAP,
    PROOFREAD_CONFIG,
    Span,
    numbers,
    read_sentences,
    sentence_prints,
    touched,
)
from page_engine.fixes.refine import new_tokens, refine_checked, units
from page_engine.model.checks import SENTENCES, cited_ids, prose_words, sentences
from page_engine.model.edits import Located, locate, spliced, touches
from page_engine.model.inputs import PageContext
from page_engine.model.odd_words import odd_words
from page_engine.model.points import REASONS
from page_engine.model.sections import TOP, heading_lines, outline
from step_10_refine.proposals import new_unmarked, section_warnings
from utils.reconcile import fingerprint

TIGHTEN_CONFIG = PROOFREAD_CONFIG["tighten"]
KINDS: Mapping[str, str] = TIGHTEN_CONFIG["kinds"]
# The key of the record (in a page's ``language_edits``) and of a proposal's sentences.
TIGHTENED = "tightened"
HEADING, TWO_SECTIONS, SEEN = "heading", "two_sections", "tightened"
ADDED, UNMARKED, ODD_WORD, LAST_MARK = "added", "unmarked", "odd_word", "last_mark"


def tightened(page: Mapping[str, Any], fixes: Mapping[str, Any], page_id: str) -> frozenset[str]:
    """The fingerprints of the sentences that have been through tightening (see the module
    docstring)."""
    found = set((page.get("language_edits") or {}).get(TIGHTENED) or ())
    for proposal in side_proposals(fixes, page_id, REFINE):
        seen = proposal.get(TIGHTENED)
        if seen is not None:
            found.update(seen[MADE] if proposal["status"] == ACCEPTED else seen[SENTENCES])
    return frozenset(found)


def untightened(page: Mapping[str, Any], fixes: Mapping[str, Any], page_id: str) -> list[str]:
    """The page's sentences that have never been through tightening (heading lines aside: no
    tightening edit may touch one)."""
    done = tightened(page, fixes, page_id)
    return [sentence for sentence in sentences(page["body_md"])
            if not sentence.startswith("#") and fingerprint(sentence) not in done]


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
    """A page's tightening outcome: its proposals, the edits dropped by reason, the
    fingerprints of the sentences no kept edit touches (``read``) and the page's words now and
    once every proposal is applied."""

    proposals: list[dict[str, Any]]
    dropped: Counter[str]
    read: list[str]
    words: dict[str, int]


class Tightening:
    """A page's tightening edits judged and grouped (see the module docstring): ``parts`` is
    the page after what needs no model (``fix.base_page``), which the proposals are checked
    on; ``tightened`` the sentences that have been through tightening."""

    def __init__(self, parts: PageParts, context: PageContext, plan: Mapping[str, Any],
                 seen: Collection[str]) -> None:
        self.parts, self.context, self.plan = parts, context, plan
        self.seen = frozenset(seen)

    def judged(self, body: str, language: Sequence[Located], edits: Sequence[Any]) -> Tightened:
        """The proposals of ``edits`` on ``body``; ``language``: where the kept language edits
        stand on it."""
        busy = {span for place in language for span in touched(body, place.start, place.end)}
        kept: list[Kept] = []
        dropped: Counter[str] = Counter()
        for edit in edits:
            found = self._alone(body, edit, busy)
            if isinstance(found, str):
                dropped[found] += 1
                continue
            busy.update(found.spans)
            kept.append(found)
        lost = self._lost(body, kept)
        dropped[LAST_MARK] += len(lost)
        return self._grouped(body, [item for item in kept if item not in lost], +dropped)

    def _lost(self, body: str, kept: Sequence[Kept]) -> list[Kept]:
        """The kept edits whose kind is no left-out reason that take out the LAST mark of a
        main claim on the page, once every kept edit is made (dropping them only puts marks
        back, so no other edit becomes one)."""
        still = set(cited_ids(edited_body(body, [_old_new(item) for item in kept]))) if kept else set()
        return [item for item in kept if item.edit["kind"] not in REASONS
                and any(sid in self.context.main_ids and sid not in still
                        for sid in set(cited_ids(item.edit["old"]))
                        - set(cited_ids(item.edit["new"])))]

    def _alone(self, body: str, edit: Any, busy: Collection[Span]) -> Kept | str:
        """``edit`` kept, or the reason it is dropped (see the module docstring)."""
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

    def _grouped(self, body: str, kept: Sequence[Kept], dropped: Counter[str]) -> Tightened:
        """One proposal per section with kept edits, checked and warned as step 10's are."""
        applied = edited_body(body, [_old_new(item) for item in kept]) if kept else body
        still = set(cited_ids(applied))
        before, after = units(body), units(applied)
        proposals, texts = [], []
        for number in sorted({item.section for item in kept}):
            group = [item for item in kept if item.section == number]
            old, new = before[number].text, after[number].text
            made = {fingerprint(sentence) for sentence in sentences(new)}
            made -= {fingerprint(sentence) for sentence in sentences(old)}
            proposals.append({
                "section": number, "heading": before[number].heading, "kind": REFINE,
                "why": " ".join(f"({item.edit['kind']}) {item.edit['why']}" for item in group),
                "edits": [_old_new(item) for item in group], "joins": [], "points": [],
                "left_out": self._left_out(group, still),
                TIGHTENED: {SENTENCES: sentence_prints(body, [span for item in group
                                                              for span in item.spans]),
                            MADE: sorted(made)}})
            texts.append({"old": old, "new": new})
        listed = {entry["claim"]: entry for proposal in proposals for entry in proposal["left_out"]}
        for proposal, text in zip(proposals, texts):
            others = [other for other in proposals if other is not proposal]
            proposal["problem"] = refine_checked(self.parts, proposal, others, self.context,
                                                 self.plan).problem
            proposal["warnings"] = section_warnings({**proposal, "edits": [text]}, applied,
                                                    listed, self.context.main_ids)
        return Tightened(proposals, dropped, read_sentences(body, [item.place for item in kept]),
                         {"now": prose_words(body), "after": prose_words(applied)})


def _old_new(item: Kept) -> dict[str, str]:
    return {"old": item.edit["old"], "new": item.edit["new"]}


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
