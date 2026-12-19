"""The warnings of an owner's edit of a page as the owner reads them (task 127b,
``page_engine.fixes.owner_edit``): step 8's problems (``page_engine.model.checks``) are written
for the model; ``owner_warning`` says each in plain English, with the sections of the page it
names (``where``: the headings it stands under, ``[]`` for the opening). ``title_warning`` is
the Editor's own: a new heading line of level 1 (``#``, the level of the page's title, which the
site shows above the text).
"""

from __future__ import annotations

import re
from typing import Any

from page_engine.model.checks import CITATION
from page_engine.model.sections import outline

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


def title_warning(before: str, after: str) -> dict[str, Any] | None:
    """The warning of the heading lines of level 1 ``after`` holds and ``before`` did not
    (``None``: none)."""
    held = set(_TITLE_LINE.findall(before))
    titles = [line for line in _TITLE_LINE.finditer(after) if line.group(0) not in held]
    if not titles:
        return None
    return {"text": TITLE_WARNING, "where": [where_at(after, line.start()) for line in titles]}
