"""A refining answer turned into PROPOSALS, one per section the model changed (task 120).

Each proposal has a fix's fields (``page_engine.fixes.refine``; stored by ``fixes_file.
record_side``): ``section`` (its number), ``heading`` (its ``##`` heading's text, ``""`` for the
opening), ``kind`` ``refine``, ``why`` (the model's note), ``edits`` (one: the section's text as it
stands → the new text; none for a section the page does not have), ``joins`` and ``points``
(empty), ``left_out`` (the entries of the model's page-wide list for the main claims whose marks
stand in the section: ``{claim, reason, why}``), ``problem`` (why it cannot be accepted on the
page as it stands, ``""``: it can; ``refine.refine_checked`` with the page's other proposals not
applied) and ``warnings``: short English lines for the owner, when

- a contact detail (a phone number, an e-mail or a web address) or a link target stands in the
  section now and nowhere on the page once every proposal of the page is applied;
- the new text has sentences without a reference mark that the section does not have now,
  word for word (``new_unmarked``: a sentence that ends with a link, a pointer, and one that
  ends with a colon, which opens a list, aside; a dot, question or exclamation mark inside an
  e-mail or web address ends no sentence here, ``unmarked``); the line quotes the first words
  of each (``refine.quoted_words``);
- the new text is longer than the section now (in words);
- the model leaves out a claim of the section with no reason text;
- a main claim with a mark in the section now has no mark once every proposal is applied and
  is not in the model's list.

A section the answer gives unchanged is no proposal (counted ``unchanged``); what of the answer
cannot be used (an entry with no number, a section twice, a left-out entry of a claim that is
not a main claim of the page or whose mark stands in no changed section) is listed in ``odd``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from page_engine.fixes.fix import PageParts
from page_engine.fixes.fixes_file import REFINE
from page_engine.fixes.refine import Unit, link_targets, refine_checked, units
from page_engine.model.checks import CITATION, cited_ids, prose_words, sentences
from page_engine.model.inputs import PageContext
from page_engine.model.points import REASONS
from step_10_refine.refiner import REFINE_CONFIG
from utils.wiki_links import find_wiki_links

_CONTACT = re.compile(r"https?://\S+|www\.\S+|[\w.+-]+@[\w-]+\.[\w.-]+|\+?\d[\d \-()]{7,}\d")
_PHONE_DIGITS = 9
_TRAILING = ".,:;)"
# What may follow a pointer's link at the end of its sentence: punctuation and closing brackets.
_AFTER_POINTER = ".,:;!?)]}»\"' \t"
# A sentence's end mark inside an address (followed by a letter or digit) and its stand-in while
# the text is cut into sentences (``unmarked``).
_INNER_END = re.compile(r"[.!?](?=\w)")
_HIDE = str.maketrans(".!?", "\x01\x02\x03")
_SHOW = str.maketrans("\x01\x02\x03", ".!?")


def contacts(text: str) -> set[str]:
    """The web and e-mail addresses and phone numbers (nine digits or more) of ``text``."""
    found = {match.rstrip(_TRAILING) for match in _CONTACT.findall(CITATION.sub(" ", text))}
    return {item for item in found
            if not item[:1].isdigit() and not item.startswith("+")
            or sum(char.isdigit() for char in item) >= _PHONE_DIGITS}


def unmarked(text: str) -> list[str]:
    """The sentences of ``text`` (headings aside) that carry no reference mark, cut as
    ``checks.sentences`` cuts them except that an end mark inside an e-mail or web address
    (``_CONTACT``) ends no sentence; each as it is written."""
    hidden = _CONTACT.sub(lambda match: _INNER_END.sub(
        lambda end: end.group(0).translate(_HIDE), match.group(0)), text)
    return [sentence.translate(_SHOW) for sentence in sentences(hidden)
            if not sentence.startswith("#") and not CITATION.search(sentence)]


def pointer(sentence: str) -> bool:
    """Whether ``sentence`` ends with a wiki link (punctuation and closing brackets after it
    aside): it sends the reader to another page."""
    links = find_wiki_links(sentence)
    return bool(links) and not sentence[links[-1].end:].strip(_AFTER_POINTER)


def new_unmarked(old: str, new: str) -> list[str]:
    """The sentences of ``new`` without a reference mark (``unmarked``) that are not, word
    for word, a sentence without one of ``old``, a pointer (``pointer``) and a sentence that
    ends with a colon (it opens a list) aside. A sentence with a link elsewhere is named."""
    kept = set(unmarked(old))
    return [sentence for sentence in unmarked(new)
            if sentence not in kept and not pointer(sentence) and not sentence.endswith(":")]


def first_words(sentence: str) -> str:
    """The sentence's first ``refine.quoted_words`` words in «», with "…" when it has more."""
    words = sentence.split()
    size = REFINE_CONFIG["quoted_words"]
    return f"«{' '.join(words[:size])}{' …' if len(words) > size else ''}»"


@dataclass
class Refined:
    """A page's proposals, the sections given unchanged and what could not be used."""

    proposals: list[dict[str, Any]] = field(default_factory=list)
    unchanged: int = 0
    odd: list[str] = field(default_factory=list)


def _proposal(unit: Unit | None, number: int, note: str, body: str) -> dict[str, Any]:
    return {"section": number, "heading": unit.heading if unit else "", "kind": REFINE,
            "why": note, "edits": [{"old": unit.text, "new": body}] if unit else [],
            "joins": [], "points": [], "left_out": [], "warnings": [],
            "problem": "" if unit else f"The answer names section {number}, which the page "
                                       "does not have."}


def _left_out(raw: Sequence[Any], context: PageContext, odd: list[str]) -> dict[str, dict]:
    """The model's left-out entries of the page's main claims, by claim."""
    mains, found = set(context.main_ids), {}
    for entry in raw:
        if not isinstance(entry, dict) or entry.get("reason") not in REASONS:
            odd.append(f"a left-out entry that is not {{claim, reason, why}}: {str(entry)[:80]}")
            continue
        claim = str(entry.get("claim") or "")
        if claim not in mains:
            odd.append(f"{claim} is listed as left out but is no main claim of the page")
            continue
        found[claim] = {"claim": claim, "reason": entry["reason"],
                        "why": str(entry.get("why") or "")}
    return found


def section_warnings(proposal: Mapping[str, Any], applied: str, listed: Mapping[str, Any],
                     main_ids: Sequence[str]) -> list[str]:
    """The warnings of the module docstring for a proposal with ONE edit, the section as it
    stands → its new text (``applied``: the page with every proposal applied; ``listed``: the
    claims left out, by claim). Step 11's tightening edits use it too."""
    [edit] = proposal["edits"]
    old, new = edit["old"], edit["new"]
    found = []
    lost = sorted((contacts(old) | link_targets(old)) - (contacts(applied) | link_targets(applied)))
    if lost:
        found.append("It takes out what no other place of the page holds once every refined "
                     "section is applied: " + ", ".join(f"«{item}»" for item in lost) + ".")
    bare = new_unmarked(old, new)
    if bare:
        found.append("These sentences are new and carry no reference mark: "
                     + "; ".join(first_words(sentence) for sentence in bare) + ".")
    if prose_words(new) > prose_words(old):
        found.append(f"It is longer than the section now ({prose_words(new)} words; "
                     f"{prose_words(old)} now).")
    found += [f"The model leaves out {entry['claim']} with no reason text."
              for entry in proposal["left_out"] if not entry["why"].strip()]
    still = set(cited_ids(applied))
    found += [f"{sid} has no mark once every refined section is applied, and the model does not "
              "leave it out." for sid in cited_ids(old)
              if sid in main_ids and sid not in still and sid not in listed]
    return found


def refined(answer: Mapping[str, Any], page: PageParts, context: PageContext,
            plan: Mapping[str, Any]) -> Refined:
    """The proposals of a usable answer (``refiner.usable``) for ``page`` (see the module
    docstring)."""
    parts = units(page.body)
    by_number = {unit.number: unit for unit in parts}
    result, seen = Refined(), set()
    for entry in answer["sections"]:
        number = entry.get("section") if isinstance(entry, dict) else None
        if not isinstance(number, int) or isinstance(number, bool):
            result.odd.append(f"an entry with no section number: {str(entry)[:80]}")
            continue
        if number in seen:
            result.odd.append(f"section {number} is given twice; the first is kept")
            continue
        seen.add(number)
        unit = by_number.get(number)
        body = str(entry.get("body") or "").strip("\n")
        if unit is not None and body == unit.text:
            result.unchanged += 1
            continue
        result.proposals.append(_proposal(unit, number, str(entry.get("note") or ""), body))
    listed = _left_out(answer["left_out"], context, result.odd)
    changed = [proposal for proposal in result.proposals if proposal["edits"]]
    for proposal in changed:
        held = set(cited_ids(proposal["edits"][0]["old"]))
        proposal["left_out"] = [entry for claim, entry in listed.items() if claim in held]
    placed = {entry["claim"] for proposal in changed for entry in proposal["left_out"]}
    result.odd += [f"{claim} is listed as left out, but its mark stands in no changed section"
                   for claim in listed if claim not in placed]
    news = {proposal["section"]: proposal["edits"][0]["new"] for proposal in changed}
    applied = "\n\n".join(news.get(unit.number, unit.text) for unit in parts)
    for proposal in changed:
        others = [other for other in result.proposals if other is not proposal]
        proposal["problem"] = refine_checked(page, proposal, others, context, plan).problem
        proposal["warnings"] = section_warnings(proposal, applied, listed, context.main_ids)
    return result
