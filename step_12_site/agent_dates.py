"""The month-and-year tags of what AI agents read of a wiki page.

Under each wiki page the site shows its references, one definition line per cited claim
(``step_12_site.references``): ``[^g-1a2b3c4d]: ‏g-1a2b3c4d · מאי 2024 · 7 משתתפים בשיחה``,
its parts joined by ``site.references.separator`` after the right-to-left ``start_mark``, the
date part one Hebrew month with its year or a range of two (``date_range``). The agents' copies
of the page (the MCP index's ``text`` and the markdown twin, ``agent_hook``) show no reference
id: each run of marks becomes ONE tag, the month of its claims (``[5/2024]``, ``tag``) or the
span from the earliest month to the latest (``[5/2024–2/2026]``, ``span_tag``). This module
reads the date part of a definition and makes the tag of a run; the hook finds the runs.

A part of a definition is its date when the whole part (white space aside) is one month name
of ``months`` with a four-digit year (not one that opens with a zero), or two of them in the
form of ``date_range``; the first such part counts. A definition with none gives no date.

The hook imports this module, so it imports nothing from this project either (standard
library only); its settings come with the hook's (``extra.agent_markdown.dates``, written by
step 12 from config.json, ``agent_pages.agent_settings``).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, fields
from functools import cached_property
from typing import Any

Month = tuple[int, int]  # (year, month number)
_SPACE = re.escape(" ")


@dataclass(frozen=True)
class DateTags:
    """How the references write a date (``months``, ``start_mark``, ``separator``,
    ``date_range``) and how an agent's copy writes a tag (``tag``, ``span_tag``)."""

    months: Sequence[str]
    start_mark: str
    separator: str
    date_range: str
    tag: str
    span_tag: str

    @classmethod
    def of(cls, settings: Mapping[str, Any]) -> DateTags:
        return cls(**{field.name: settings[field.name] for field in fields(cls)})

    @cached_property
    def _patterns(self) -> tuple[re.Pattern[str], re.Pattern[str]]:
        """One month with its year; a range of two in the form of ``date_range`` (any white
        space where it has a space)."""
        month = rf"((?:{'|'.join(map(re.escape, self.months))})\s+[1-9]\d{{3}})"
        between = re.escape(self.date_range).replace(_SPACE, r"\s*")
        return re.compile(month), re.compile(between.replace(re.escape("{first}"), month).replace(re.escape("{last}"), month))

    def _month(self, text: str) -> Month:
        name, year = text.split()
        return int(year), self.months.index(name) + 1

    def months_of(self, reference: str) -> tuple[Month, ...]:
        """The month of a definition's text, or the first and last of its range; ``()`` when
        none of its parts is a date."""
        one, between = self._patterns
        for part in reference.replace(self.start_mark, "").split(self.separator):
            match = one.fullmatch(part.strip()) or between.fullmatch(part.strip())
            if match:
                return tuple(self._month(text) for text in match.groups())
        return ()

    def run_tag(self, months: Iterable[Month]) -> str | None:
        """The tag of a run of marks whose claims have ``months``: their one month, or the span
        from the earliest to the latest; ``None`` without months."""
        found = sorted(months)
        if not found:
            return None
        (first_year, first_month), (last_year, last_month) = found[0], found[-1]
        if found[0] == found[-1]:
            return self.tag.format(month=first_month, year=first_year)
        return self.span_tag.format(first_month=first_month, first_year=first_year,
                                    last_month=last_month, last_year=last_year)
