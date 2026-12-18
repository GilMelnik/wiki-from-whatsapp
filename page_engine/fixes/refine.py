"""A REFINED SECTION: one section of a written page as step 10 shortened it (task 120), a
proposal the owner accepts or rejects as a fix (``page_engine.fixes.fix``), never applied by the
run (``step_10_refine``).

The page is read as numbered SECTIONS (``units``): section 0 is the text before the first
``##`` heading (the opening paragraph), then one per ``##`` heading, its text without the
heading line. A refined section is stored as a fix (``fixes_file``: ``kind`` ``refine``) with
``joins`` and ``points`` empty, in one of two forms: since task 125 its edits are the kept
tightening edits of the section (``step_10_refine.tighten``) and ``left_out`` the main claims
they take the last mark of, worked out by code; a section stored by the older form has ONE edit,
the section's text as it stood → its new text, and ``left_out`` the model's entries for the
main claims whose marks stood in it (``{claim, reason, why}``). Both are checked, shown and
decided alike.

``refine_checked`` is the check of an accept, of the run and of a reviewer's version:

- what the instructions forbid (``forbidden``): a heading line of level 1 or 2 in a new text; a
  reference mark, link target, number, date, word in Latin letters, phone number, e-mail or web
  address that the page does not hold now (``new_tokens``; a part of a date or a dotted number
  the page holds counts as held);
- the edit fits the page as it stands (``fix.edited_body``);
- THE CLAIMS LEFT OUT, resolved on the page as it stands (``resolved``): a main claim that
  loses its LAST mark with this section must have an entry in the section's ``left_out`` (it is
  then left out with that reason, as an accepted fix leaves it out); one with no entry makes the
  section unacceptable for now, and the problem names it and, when another still-proposed
  refined section of the page carries its mark in its new text, says to accept that section
  first. A claim that keeps a mark elsewhere is not left out, whatever the list says;
- step 8's own checks before and after (``fix.checked``), all but the cap on how many
  statements may tell one point (``points.told_cap``): the instructions ask for short
  sentences, so a long sentence rightly split in two tells its point twice.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from page_engine.fixes.fix import Checked, FixMisfit, PageParts, checked, edited_body
from page_engine.model.checks import CITATION, cited_ids
from page_engine.model.inputs import PageContext
from page_engine.model.sections import TOP, outline
from utils.wiki_links import find_wiki_links, replace_wiki_links

_TOKEN = re.compile(r"https?://\S+|[\w.+-]+@[\w.-]+|[A-Za-z][A-Za-z0-9'’&.-]*|\d[\d,.:/-]*\d|\d")
_DATE_PARTS = re.compile(r"[./:-]")
_HEADING = re.compile(r"^##?[ \t]", re.MULTILINE)
_TRAILING = ".,:;"


@dataclass(frozen=True)
class Unit:
    """One numbered section of a body: ``heading`` is its ``##`` heading's text (``""`` for
    section 0), ``text`` its own text without the heading line, blank lines around it left
    out."""

    number: int
    heading: str
    text: str


def units(body: str) -> list[Unit]:
    """The body's numbered sections (see the module docstring)."""
    tops = [section for section in outline(body) if section.level == TOP]
    found = [Unit(0, "", body[:tops[0].start if tops else len(body)].strip("\n"))]
    found += [Unit(number, section.heading, body[section.text_start:section.end].strip("\n"))
              for number, section in enumerate(tops, start=1)]
    return found


def link_targets(text: str) -> set[str]:
    """The targets of the text's wiki links (``label:<id>`` for a label)."""
    return {f"label:{link.target}" if link.kind == "label" else link.target
            for link in find_wiki_links(text)}


def tokens(text: str) -> set[str]:
    """The numbers, dates, words in Latin letters, e-mail and web addresses of ``text`` (its
    marks and links aside), and its link targets."""
    plain = replace_wiki_links(CITATION.sub(" ", text), lambda link: " ")
    return {token.rstrip(_TRAILING) for token in _TOKEN.findall(plain)} | link_targets(text)


def new_tokens(new: str, page: str) -> list[str]:
    """The tokens of ``new`` (``tokens``) that ``page`` does not hold, a part of one of its
    dates or dotted numbers counting as held."""
    held = tokens(page)
    held |= {part for token in held if token[:1].isdigit() for part in _DATE_PARTS.split(token)}
    return sorted(tokens(new) - held)


def new_text(proposal: Mapping[str, Any]) -> str:
    """The new texts of a proposal's edits, one after the other."""
    return "\n\n".join(edit["new"] for edit in proposal["edits"])


def forbidden(page: str, proposal: Mapping[str, Any]) -> list[str]:
    """What the instructions forbid in the proposal's new text (see the module docstring)."""
    found = []
    new = new_text(proposal)
    if _HEADING.search(new):
        found.append("Its text holds a heading line of level 1 or 2.")
    marks = [sid for sid in cited_ids(new) if sid not in set(cited_ids(page))]
    if marks:
        found.append(f"It cites claims the page does not cite now: {', '.join(marks)}.")
    added = [token for token in new_tokens(new, page) if token not in marks]
    if added:
        found.append("It brings what the page does not hold now (a number, a date, a name in "
                     "Latin letters, an address or a link target): "
                     + ", ".join(f"«{token}»" for token in added) + ".")
    return found


@dataclass(frozen=True)
class Resolved:
    """The claims a refined section leaves out on the page as it stands (``left_out``:
    ``{claim, reason}``) and those that lose their last mark with no entry (``missing``)."""

    left_out: list[dict[str, str]]
    missing: list[str]


def resolved(before: str, after: str, proposal: Mapping[str, Any],
             main_ids: Collection[str]) -> Resolved:
    """The left-out resolution of the module docstring: ``before`` and ``after`` are the body
    without and with the section."""
    still = set(cited_ids(after))
    lost = [sid for sid in cited_ids(before) if sid in main_ids and sid not in still]
    listed = {entry["claim"]: entry for entry in proposal["left_out"]}
    pointed = ({sid for point in proposal["points"] for sid in point["claims"]}
               | {join["claim"] for join in proposal["joins"]})
    return Resolved([{"claim": sid, "reason": listed[sid]["reason"]} for sid in lost
                     if sid in listed],
                    [sid for sid in lost if sid not in listed and sid not in pointed])


def _missing_problem(missing: Sequence[str], others: Sequence[Mapping[str, Any]]) -> str:
    named = []
    for sid in missing:
        holders = [other["section"] for other in others if sid in cited_ids(new_text(other))]
        named.append(sid + (f" (its mark stands in the new text of section {holders[0]}: "
                            f"accept section {holders[0]} first)" if holders else ""))
    return ("It takes out the last mark of claims it does not leave out: "
            + ", ".join(named) + ".")


def refine_checked(page: PageParts, proposal: Mapping[str, Any],
                   others: Sequence[Mapping[str, Any]], context: PageContext,
                   plan: Mapping[str, Any]) -> Checked:
    """``proposal`` (a refined section, or a reviewer's version of one) applied to ``page`` and
    checked (see the module docstring); ``others``: the page's other still-proposed refined
    sections, not applied. The ``after`` of the result holds the claims left out as resolved."""
    if not proposal["edits"]:
        return Checked(None, "It changes no text of the page.")
    found = forbidden(page.body, proposal)
    if found:
        return Checked(None, " ".join(found))
    try:
        after = edited_body(page.body, proposal["edits"])
    except FixMisfit as exc:
        return Checked(None, f"It does not fit the page as it is now: {exc.args[0]}.")
    resolution = resolved(page.body, after, proposal, context.main_ids)
    if resolution.missing:
        return Checked(None, _missing_problem(resolution.missing, others))
    return checked(page, {**proposal, "left_out": resolution.left_out}, context, plan,
                   cap_told=False)
