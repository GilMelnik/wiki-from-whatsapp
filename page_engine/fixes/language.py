"""A LANGUAGE EDIT: one replacement ``{old, new, kind, why}`` the Hebrew language editor (step
11, ``step_11_proofread.proofreader``) proposes, and the rules it is kept or refused by: at the
run that proposes it, and again when the owner accepts it (``page_engine.runs.
language_store``), so the package holds them (task 106).

An edit is checked against the page's body (no footnote definitions) as it stands; it is
refused, with its reason, when one of these fails (the reasons are the keys of a run's
``dropped``):

- ``malformed``: ``old`` and ``new`` are text (and ``kind``, ``why``);
- ``no_change``: ``old != new``;
- ``not_unique``: ``old`` occurs exactly once in the body as it stands;
- ``fixed_changed``: reference marks ``[^…]``, link targets (``[[target|`` / ``[[target]]``)
  and digit runs are the same multiset in ``old`` and ``new``, and in the whole body before
  and after (an ``old`` that cuts a link or a mark in two cannot change it either);
- ``number_changed`` (the owner, 2026-12-12: the words around numbers and dates may change,
  they may not): the month names (``pages.hebrew_months``) and the VALUES of the numbers
  written as words (``proofread.number_words``: a form may change, "שלוש" to "שלושה", or say
  the same number another way, "שבועיים" to "שני שבועות") are the same multiset in ``old`` and
  ``new`` and in the body before and after. A word counts with or without its one-letter
  prefixes (``proofread.number_prefixes`` and their combinations); a word that is also
  something else counts as its number, which is the safe side;
- ``overlap``: it does not touch the text of an edit kept before it (a run's edits only);
- ``frozen``: it does not touch a sentence that was proofread before (``AnswerRules.frozen``:
  those sentences stay byte-identical, so text the editor already read does not drift), and
  every such sentence is still a sentence afterwards;
- ``new_problems``: made ALONE on the page as it stands, it brings no new problem to the
  checks that accepted the page (``checks.new_problems``: a problem whose list only shrank is
  not new).

An edit that keeps the numbers and month names but changes their ORDER is not refused: it may
be a harmless change of word order, or it may tie a number to the wrong thing, which only a
reader can tell. It carries a ``warning`` (``number_warning``: the numbers in their old and new
order) and is decided one by one, never by a bulk accept ("Accept all mistakes").

A run keeps the edits of the answer that pass, in the model's order, one after another on the
body (``kept_edits``, ``page_engine.model.edits.RunningBody``: a kept edit never touches the
text of one kept before it), each also checked alone on the page as it is. The sentences a
kept edit touches are PENDING; every other sentence of the body has been read
(``read_sentences``). ``pending`` finds, on the body as it stands now, the sentences that still
proposed edits touch (their ``old`` found once there).
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from page_engine.model.checks import (
    SENTENCES,
    AnswerRules,
    new_problems,
    problems,
    rules_for,
    sentence_spans,
    sentences,
    strip_definitions,
)
from page_engine.model.edits import Located, RunningBody, locate, spliced, touches
from page_engine.model.inputs import PAGES_CONFIG, PageContext
from utils.config import section
from utils.reconcile import fingerprint

PROOFREAD_CONFIG = section("proofread")
# The two groups the owner decides the edits in (task 107): MISTAKES, the kinds listed in
# ``proofread.mistake_kinds``, accepted in bulk after a skim; REWORDINGS, every other kind
# (also one this code does not know), decided one by one or rejected in bulk.
MISTAKE, REWORDING = "mistake", "rewording"
GROUPS = (MISTAKE, REWORDING)
MALFORMED, NO_CHANGE, NOT_UNIQUE = "malformed", "no_change", "not_unique"
FIXED_CHANGED, NUMBER_CHANGED, OVERLAP = "fixed_changed", "number_changed", "overlap"
FROZEN, NEW_PROBLEMS = "frozen", "new_problems"
EDIT_KEYS = ("old", "new", "kind", "why")
_FIXED = re.compile(r"\[\^[^\]]+\]|\[\[[^|\]]+(?:\||\]\])|\d+")
_WORD = re.compile(r"[א-ת]+")
Span = tuple[int, int]

# Why an edit cannot be accepted, in English (the Proofreading tab shows it).
REASON_TEXTS = {
    MALFORMED: "It is not a whole edit (its old and new text, kind and reason).",
    NO_CHANGE: "It changes nothing.",
    NOT_UNIQUE: "Its text is not on the page exactly once as the page stands now.",
    FIXED_CHANGED: "It would change a reference mark, a link target or a number in digits.",
    NUMBER_CHANGED: "It would change a number written as a word or a month name.",
    OVERLAP: "It touches the text of an edit made before it.",
    FROZEN: "It touches a sentence that has been proofread since.",
    NEW_PROBLEMS: "It brings new problems to step 8's checks: ",
}


def _number_values() -> dict[str, str]:
    """Each number word and month name with its value (a word listed twice keeps the first)."""
    values: dict[str, str] = {}
    for value, words in PROOFREAD_CONFIG["number_words"].items():
        for word in words:
            values.setdefault(word, value)
    for index, month in enumerate(PAGES_CONFIG["hebrew_months"], start=1):
        values.setdefault(month, f"month {index}")
    return values


_VALUES = _number_values()
_PREFIXES = frozenset(PROOFREAD_CONFIG["number_prefixes"])
_MISTAKE_KINDS = frozenset(PROOFREAD_CONFIG["mistake_kinds"])


def edit_group(edit: Mapping[str, Any]) -> str:
    """The group of a language edit by its ``kind``: ``MISTAKE`` or ``REWORDING`` (the one
    place that decides it; the review site is sent the group with each edit)."""
    return MISTAKE if edit.get("kind") in _MISTAKE_KINDS else REWORDING


@dataclass(frozen=True)
class Number:
    """A number in a text: its ``value`` (digits as written, a month, a number word's value)
    and the text that shows it."""

    value: str
    shown: str

    @property
    def digits(self) -> bool:
        return self.shown.isdigit()


def _word_value(word: str) -> str | None:
    """The value of a number word or month name, with or without its prefixes."""
    for start in range(len(word)):
        if start and word[start - 1] not in _PREFIXES:
            return None
        if word[start:] in _VALUES:
            return _VALUES[word[start:]]
    return None


def numbers(text: str) -> list[Number]:
    """The numbers of ``text`` in its order: digit runs (not those of a reference mark or a
    link target), month names and number words."""
    found = [(match.start(), Number(match.group(0), match.group(0)))
             for match in _FIXED.finditer(text) if match.group(0).isdigit()]
    for match in _WORD.finditer(text):
        value = _word_value(match.group(0))
        if value is not None:
            found.append((match.start(), Number(value, match.group(0))))
    return [number for _, number in sorted(found, key=lambda item: item[0])]


def _word_numbers(text: str) -> Counter[str]:
    return Counter(number.value for number in numbers(text) if not number.digits)


def _fixed(text: str) -> Counter[str]:
    return Counter(_FIXED.findall(text))


def number_warning(old: str, new: str) -> dict[str, list[str]] | None:
    """The numbers of ``old`` and ``new`` in their order (``{old, new}``, as written) when the
    same numbers stand in another order in ``new``, else ``None``."""
    before, after = numbers(old), numbers(new)
    if [number.value for number in before] == [number.value for number in after]:
        return None
    return {"old": [number.shown for number in before], "new": [number.shown for number in after]}


def _frozen(body: str, frozen: frozenset[str]) -> tuple[list[Span], Counter[str]]:
    """The spans of ``body``'s kept sentences, and how often each kept sentence occurs."""
    spans = [(start, end) for start, end in sentence_spans(body) if body[start:end] in frozen]
    return spans, Counter(body[start:end] for start, end in spans)


def placed(running: RunningBody, edit: Any, frozen: frozenset[str]) -> Located | str:
    """``edit`` located in the body as it stands, or why it cannot be made there (the reasons
    of the module docstring but ``new_problems``)."""
    if not isinstance(edit, Mapping) or not all(isinstance(edit.get(k), str) for k in EDIT_KEYS):
        return MALFORMED
    if edit["old"] == edit["new"]:
        return NO_CHANGE
    place = running.locate(edit)
    if place is None:
        return NOT_UNIQUE
    body = running.body
    after = spliced(body, [place])
    if _fixed(edit["old"]) != _fixed(edit["new"]) or _fixed(body) != _fixed(after):
        return FIXED_CHANGED
    if (_word_numbers(edit["old"]) != _word_numbers(edit["new"])
            or _word_numbers(body) != _word_numbers(after)):
        return NUMBER_CHANGED
    if running.touches_applied(place):
        return OVERLAP
    spans, kept = _frozen(body, frozen)
    if (any(touches(place.start, place.end, span) for span in spans)
            or _frozen(after, frozen)[1] != kept):
        return FROZEN
    return place


@dataclass(frozen=True)
class Alone:
    """An edit checked alone on a page: where it stands (``None``: it cannot be made), why it
    cannot be accepted (``reason``, ``""``: it can) and the new problems it brings."""

    place: Located | None
    reason: str = ""
    problems: list[str] = field(default_factory=list)

    @property
    def problem(self) -> str:
        """Why it cannot be accepted, in English (``""``: it can)."""
        if not self.reason:
            return ""
        return REASON_TEXTS[self.reason] + (" / ".join(self.problems) if self.problems else "")


class LanguageCheck:
    """The page an edit is checked on alone: its text as the checks read it (``answer``:
    ``body``, ``points``, ``left_out``) and the rules that accepted it (``rules.frozen``: its
    proofread sentences, never edited)."""

    def __init__(self, answer: Mapping[str, Any], rules: AnswerRules) -> None:
        self.answer = answer
        self.rules = rules
        self.before = problems(answer, rules)

    @property
    def body(self) -> str:
        return self.answer["body"]

    def alone(self, edit: Any) -> Alone:
        """``edit`` made alone on the page (see the module docstring)."""
        place = placed(RunningBody(self.body), edit, self.rules.frozen)
        if isinstance(place, str):
            return Alone(None, place)
        after = {**self.answer, "body": spliced(self.body, [place])}
        found = new_problems(self.before, problems(after, self.rules))
        return Alone(place, NEW_PROBLEMS if found else "", found)


def page_check(page: Mapping[str, Any], context: PageContext,
               plan: Mapping[str, Any]) -> LanguageCheck:
    """The check of a stored page as it stands: its body (no footnote definitions), points and
    left-out list, held to the rules of its claims now with its proofread sentences (its
    ``language_edits.sentences``) frozen."""
    body = strip_definitions(page["body_md"])
    read = set((page.get("language_edits") or {}).get(SENTENCES) or ())
    frozen = [sentence for sentence in sentences(body) if fingerprint(sentence) in read]
    rules = rules_for(context.page_id, context.records, plan, required=context.required_ids(),
                      frozen=frozen, withheld=context.withheld)
    return LanguageCheck({"body": body, "points": page.get("points") or [],
                          "left_out": page.get("left_out") or []}, rules)


def touched(body: str, start: int, end: int) -> list[Span]:
    """The spans of ``body``'s sentences that the text ``[start, end)`` touches (an empty
    one, where a deletion was made: the sentence it stands in or at the edge of)."""
    spans = sentence_spans(body)
    if start < end:
        return [span for span in spans if touches(start, end, span)]
    return [span for span in spans if span[0] <= start <= span[1]]


def sentence_prints(body: str, spans: Iterable[Span]) -> list[str]:
    """The fingerprints of the sentences at ``spans``, sorted, each once."""
    return sorted({fingerprint(body[start:end]) for start, end in spans})


@dataclass(frozen=True)
class Kept:
    """An edit a run keeps: its fields, where it stands on the page as it is, and its
    ``warning`` (``number_warning``)."""

    edit: dict[str, str]
    place: Located
    warning: dict[str, list[str]] | None


def kept_edits(check: LanguageCheck, edits: Sequence[Any]) -> tuple[list[Kept], Counter[str]]:
    """The edits of an answer a run keeps and those it drops, counted by reason (see the
    module docstring)."""
    running = RunningBody(check.body)
    kept: list[Kept] = []
    dropped: Counter[str] = Counter()
    for edit in edits:
        place = placed(running, edit, check.rules.frozen)
        alone = check.alone(edit) if not isinstance(place, str) else None
        if isinstance(place, str) or alone.reason:
            dropped[place if isinstance(place, str) else alone.reason] += 1
            continue
        running.apply(place)
        fields = {key: edit[key] for key in EDIT_KEYS}
        kept.append(Kept(fields, alone.place, number_warning(edit["old"], edit["new"])))
    return kept, dropped


def read_sentences(body: str, places: Iterable[Located]) -> list[str]:
    """The fingerprints of the sentences of ``body`` that none of ``places`` touches."""
    hit = {span for place in places for span in touched(body, place.start, place.end)}
    return sentence_prints(body, [span for span in sentence_spans(body) if span not in hit])


def pending(body: str, edits: Iterable[Mapping[str, Any]]) -> set[Span]:
    """The spans of ``body``'s sentences that ``edits`` touch, each where its ``old`` is found
    once in ``body`` (an edit not found touches none)."""
    found = (locate(body, edit) for edit in edits)
    return {span for place in found if place is not None
            for span in touched(body, place.start, place.end)}
