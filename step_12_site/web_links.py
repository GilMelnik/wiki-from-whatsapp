"""The web and e-mail addresses in a wiki page's text, as links the reader can follow.

The pages name sites and people to write to as plain text (``https://www.gov.il/he/…``,
``www.example.com``, ``gov.il``, ``name@example.org``): the writer of step 8 copies an address
as the group's members wrote it. Step 12 writes each one into ``docs/`` as a markdown link whose
text is the address as written: ``[gov.il](<https://gov.il>){dir=ltr}``. The stored pages, the
markdown twins for AI agents and the MCP index keep the plain text.

What counts as an address (``with_web_links``):

- an address that says so itself: ``http://`` or ``https://`` and what follows up to white
  space, or ``www.`` and what follows (opened with ``https://``);
- an e-mail address (opened with ``mailto:``);
- a site's bare name: words of Latin letters, digits and hyphens joined by dots that end in one
  of ``site.web_links.domain_endings`` (``gov.il``, ``my-example.com/podcast``; opened with
  ``https://``). The list keeps a dotted name that is no site (an Instagram handle such as
  ``some.shop``) plain text.

Sentence punctuation after an address is not part of it (a full stop, a comma, a closing
bracket that no bracket inside the address opens). Nothing is written inside code, inside a
link or an image the text already has, inside an HTML tag, or in a heading (a heading's text is
the key of its stored anchor, ``step_12_site.heading_anchors``, and the table of contents shows
it). The link carries ``dir=ltr``: an address is read left to right, and without it the browser
moves an address's last slash or bracket to its other end inside a Hebrew sentence.
"""

from __future__ import annotations

import re

from utils.config import section
from utils.markdown import heading_scan
from utils.wiki_links import code_ranges

# What an address cannot hold: white space, the brackets markdown and HTML give a meaning, a
# backtick, and the marks that set the direction of text.
_CHAR = r"[^\s<>\[\]`\u200e\u200f\u202a-\u202e\u2066-\u2069]"
_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
_ENDINGS = "|".join(map(re.escape, section("site")["web_links"]["domain_endings"]))
_ADDRESS = re.compile(
    r"(?<![A-Za-z0-9@/._%+])(?<![A-Za-z0-9]-)(?:"
    rf"(?P<mail>[A-Za-z0-9][A-Za-z0-9._%+-]*@(?:{_LABEL}\.)+[A-Za-z]{{2,}})"
    rf"|(?P<full>https?://{_CHAR}+)"
    rf"|(?P<www>www\.{_CHAR}+)"
    rf"|(?P<bare>(?:{_LABEL}\.)+(?:{_ENDINGS})(?![A-Za-z0-9-]|\.[A-Za-z0-9])(?:/{_CHAR}*)?)"
    r")", re.IGNORECASE)
_PREFIXES = {"mail": "mailto:", "full": "", "www": "https://", "bare": "https://"}
_AFTER = ".,;:!?*…\"'״׳"
# A markdown link or image (its text and its target; a footnote mark is neither), an HTML
# element ``a`` with its text, any other HTML tag (an autolink ``<https://…>`` among them).
_TAKEN = re.compile(
    r"!?\[(?!\^)(?:[^\[\]\n]|\[[^\[\]\n]*\])*\]\((?:<[^<>\n]*>|[^()\s]*(?:\([^()\s]*\)[^()\s]*)*)"
    r"(?:[ \t]+\"[^\"\n]*\")?\)"
    r"|<a\b[^<>\n]*>[^\n]*?</a>"
    r"|<[A-Za-z/!][^<>\n]*>")
_MARKDOWN_SPECIAL = re.compile(r"([\\`*_])")


def _taken(body: str) -> list[tuple[int, int]]:
    """The spans of ``body`` no link is written into (see the module docstring)."""
    spans = code_ranges(body) + [match.span() for match in _TAKEN.finditer(body)]
    lines = body.split("\n")
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line) + 1)
    spans += [(starts[number], starts[number + 1]) for number, _, _ in heading_scan(lines)]
    return spans


def _address_end(found: str) -> int:
    """Where the address ends in ``found``: before the sentence punctuation that closes it."""
    end = len(found)
    while end and (found[end - 1] in _AFTER
                   or (found[end - 1] == ")" and found.count("(", 0, end) < found.count(")", 0, end))):
        end -= 1
    return end


def with_web_links(body: str) -> str:
    """``body`` with every web address and e-mail address outside the spans of ``_taken`` as a
    markdown link: the address as written for its text, its ``_PREFIXES`` entry before it for
    its target, and ``dir=ltr``."""
    taken = _taken(body)

    def link(match: re.Match[str]) -> str:
        found = match.group(0)
        end = _address_end(found)
        if not end or any(start <= match.start() < stop for start, stop in taken):
            return found
        address = found[:end]
        text = _MARKDOWN_SPECIAL.sub(r"\\\1", address)
        return f"[{text}](<{_PREFIXES[match.lastgroup]}{address}>){{dir=ltr}}{found[end:]}"

    return _ADDRESS.sub(link, body)
