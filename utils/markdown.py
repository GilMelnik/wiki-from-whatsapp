"""The markdown structure several steps read in a page body: ATX headings outside fenced code,
the lines that open (or close) a fence, and the marker of a list item.

The copies this replaces did not all agree, and each caller keeps its own answer (block ids,
unit references and heading anchors are stored and must not move):

- a fence line: ``FENCE_OPEN`` (up to three spaces before ``` or ~~~) for step 8's sections
  and blocks and for the wiki links; ``FENCE_OPEN_UNINDENTED`` (``` or ~~~ at the very start of
  the line) for step 11's heading anchors. ``heading_scan`` toggles on every fence line; the
  wiki links close a fence only with a run of the same character at least as long
  (``utils.wiki_links``).
- headings: ``heading_scan`` gives every level from 1 to 6; step 8's sections keep levels 2
  to 6 (``#`` is the page title, never a section).
- a list item: ``LIST_MARKER`` (``-``, ``*``, ``+`` or up to nine digits and ``.`` or ``)``,
  then spaces or tabs) is the pattern TEXT each caller builds its own regex around: with or
  without leading white space, with or without the text after it. Step 9's placement check
  keeps its own looser pattern (``step_9_review.outline``): it shapes that step's prompts.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator

# Group 1: the run of backticks or tildes. Match with ``re.match`` (at the line's start).
FENCE_OPEN = re.compile(r" {0,3}(`{3,}|~{3,})")
FENCE_OPEN_UNINDENTED = re.compile(r"(`{3,}|~{3,})")
# An ATX heading line (without its line break): group 1 the ``#``s, group 2 the text.
ATX_HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$")
# The marker of a heading or of a list item before the text, as pattern text.
HEADING_MARKER = r"#{1,6}[ \t]+"
LIST_MARKER = r"(?:[-*+]|\d{1,9}[.)])[ \t]+"


def heading_scan(lines: Iterable[str], fence: re.Pattern[str] = FENCE_OPEN
                 ) -> Iterator[tuple[int, int, str]]:
    """``(line number, level, text)`` of every ATX heading among ``lines`` outside fenced code:
    a line ``fence`` matches opens or closes a fence and is never a heading. A line may end
    with its ``\\n`` (it is not part of the heading)."""
    fenced = False
    for number, line in enumerate(lines):
        if fence.match(line):
            fenced = not fenced
        elif not fenced and (match := ATX_HEADING.match(line.rstrip("\n"))):
            yield number, len(match.group(1)), match.group(2)
