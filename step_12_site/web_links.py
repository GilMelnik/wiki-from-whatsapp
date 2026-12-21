"""The web and e-mail addresses in a wiki page's text, as links the reader can follow.

The pages name sites and people to write to as plain text (``https://www.gov.il/he/…``,
``www.example.com``, ``gov.il``, ``name@example.org``): the writer of step 8 copies an address
as the group's members wrote it. Step 12 writes each one into ``docs/`` as a markdown link whose
text is the address as written: ``[gov.il](<https://www.gov.il>){dir=ltr}``. The stored pages,
the markdown twins for AI agents and the MCP index keep the plain text.

What counts as an address (``find_addresses``), in any text, whatever a later update brings:

- an address that says so itself: ``http://`` or ``https://`` and what follows up to white
  space, or ``www.`` and what follows (opened with ``https://``);
- an e-mail address (opened with ``mailto:``);
- a site's bare name: words of Latin letters, digits and hyphens joined by dots that end in one
  of ``site.web_links.domain_endings`` (``gov.il``, ``my-example.com/podcast``; opened with
  ``https://``). The list keeps a dotted name that is no site (an Instagram handle such as
  ``some.babyshop``) plain text; ``unlinked_names`` gives every dotted name the list left out,
  and the build warns about each, so an ending the list does not know yet is never missed in
  silence.

Sentence punctuation after an address is not part of it (a full stop, a comma, a closing
bracket that no bracket inside the address opens). Nothing is found inside code, inside a
link or an image the text already has (a wiki link among them), inside an HTML tag, or in a
heading (a heading's text is the key of its stored anchor, ``step_12_site.heading_anchors``,
and the table of contents shows it).

Which address becomes a link (``with_web_links``): an e-mail address always; a web address
only when the link check (``step_12_site.link_check``) has opened it, and then with the target
the check found to open (``gov.il`` answers only as ``www.gov.il``). An address that was never
checked, that does not open, or that leads to another site than the one written stays plain
text. The link carries ``dir=ltr``: an address is read left to right, and without it the
browser moves an address's last slash or bracket to its other end inside a Hebrew sentence.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from utils.config import section
from utils.markdown import heading_scan
from utils.wiki_links import code_ranges, find_wiki_links

MAIL = "mail"
BARE = "bare"
# What an address cannot hold: white space, the brackets markdown and HTML give a meaning, a
# backtick, and the marks that set the direction of text.
_CHAR = r"[^\s<>\[\]`\u200e\u200f\u202a-\u202e\u2066-\u2069]"
_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
_START = r"(?<![A-Za-z0-9@/._%+])(?<![A-Za-z0-9]-)"
_ENDINGS = "|".join(map(re.escape, section("site")["web_links"]["domain_endings"]))
_ADDRESS = re.compile(
    rf"{_START}(?:"
    rf"(?P<{MAIL}>[A-Za-z0-9][A-Za-z0-9._%+-]*@(?:{_LABEL}\.)+[A-Za-z]{{2,}})"
    rf"|(?P<full>https?://{_CHAR}+)"
    rf"|(?P<www>www\.{_CHAR}+)"
    rf"|(?P<{BARE}>(?:{_LABEL}\.)+(?:{_ENDINGS})(?![A-Za-z0-9-]|\.[A-Za-z0-9])(?:/{_CHAR}*)?)"
    r")", re.IGNORECASE)
_DOTTED_NAME = re.compile(rf"{_START}(?:{_LABEL}\.)+[A-Za-z]{{2,}}(?![A-Za-z0-9-])")
_PREFIXES = {MAIL: "mailto:", "full": "", "www": "https://", BARE: "https://"}
_AFTER = ".,;:!?*…\"'״׳"
# A markdown link or image (its text and its target; a footnote mark is neither), an HTML
# element ``a`` with its text, any other HTML tag (an autolink ``<https://…>`` among them).
_TAKEN = re.compile(
    r"!?\[(?!\^)(?:[^\[\]\n]|\[[^\[\]\n]*\])*\]\((?:<[^<>\n]*>|[^()\s]*(?:\([^()\s]*\)[^()\s]*)*)"
    r"(?:[ \t]+\"[^\"\n]*\")?\)"
    r"|<a\b[^<>\n]*>[^\n]*?</a>"
    r"|<[A-Za-z/!][^<>\n]*>")
_MARKDOWN_SPECIAL = re.compile(r"([\\`*_])")


@dataclass(frozen=True)
class Address:
    """An address in a page's text: as written, its kind (``mail``, ``full``, ``www`` or
    ``bare``) and where it stands in the text."""

    text: str
    kind: str
    start: int

    @property
    def end(self) -> int:
        return self.start + len(self.text)

    @property
    def target(self) -> str:
        """What a link of the address as written opens."""
        return _PREFIXES[self.kind] + self.text


def _taken(body: str) -> list[tuple[int, int]]:
    """The spans of ``body`` no address is looked for in (see the module docstring)."""
    spans = code_ranges(body) + [match.span() for match in _TAKEN.finditer(body)]
    spans += [(link.start, link.end) for link in find_wiki_links(body)]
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


def find_addresses(body: str) -> list[Address]:
    """Every web address and e-mail address of ``body`` outside the spans of ``_taken``, in
    the order of the text."""
    taken = _taken(body)
    found = []
    for match in _ADDRESS.finditer(body):
        end = _address_end(match.group(0))
        if end and not any(start <= match.start() < stop for start, stop in taken):
            found.append(Address(match.group(0)[:end], match.lastgroup, match.start()))
    return found


def unlinked_names(body: str) -> list[str]:
    """The dotted names of Latin letters in ``body`` that ``find_addresses`` left out: they
    look like a site's name but end in no ending of ``site.web_links.domain_endings``."""
    covered = _taken(body) + [(address.start, address.end) for address in find_addresses(body)]
    return [match.group(0) for match in _DOTTED_NAME.finditer(body)
            if not any(start <= match.start() < stop for start, stop in covered)]


def with_web_links(body: str, opens: Mapping[str, str]) -> str:
    """``body`` with its addresses as markdown links (the address as written for the text,
    ``dir=ltr``): every e-mail address, and every web address whose target is a key of
    ``opens`` (``{target of the address as written: the target that opens}``, from the link
    check); any other web address stays plain text."""
    parts = []
    last = 0
    for address in find_addresses(body):
        target = address.target if address.kind == MAIL else opens.get(address.target)
        if target is None:
            continue
        text = _MARKDOWN_SPECIAL.sub(r"\\\1", address.text)
        parts += [body[last:address.start], f"[{text}](<{target}>){{dir=ltr}}"]
        last = address.end
    return "".join([*parts, body[last:]])
