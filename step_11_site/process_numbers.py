"""The process in numbers: the counts that fill the ``numbers`` sentences of the about page.

A step of ``site.about.steps`` may carry a ``numbers`` sentence with named placeholders, e.g.
``"{messages} הודעות חולקו ל-{conversations} שיחות."``; ``info_pages.about_body`` renders it as
a line of its own under the step. The numbers are never typed: each one is counted from the
pipeline's own files when the site is built (the edited file where a step has one), with the
steps' own readers. Counts only: nothing else of the data reaches the page.

- ``messages``: the messages with content in the chat export (``CHAT_ANDROID_PATH``, read by
  step 1's ``load_export_messages``); ``conversations``: the conversations of step 1;
- ``kept_conversations``: the conversations step 2 kept (``knowledge_thread_ids``);
- ``claims``: the claim records (C6, ``load_claim_records``: the claims of step 3 without those
  deleted in step 4's review); ``entities``: the entities of step 4;
- ``withheld_claims``: the claims withheld from the wiki now (``withheld_ids``);
- ``plan_pages`` / ``plan_labels``: the pages and labels of the plan (step 6);
- ``placed_claims``: the claims step 7 put on at least one page;
- ``pages``: the pages written by step 8;
- ``review_suggestions`` / ``accepted_suggestions``: the suggestions of step 9, and those the
  owner accepted (accepted or applied);
- ``proofread_changes``: the replacements step 10 applied, summed over the pages' last pass
  (``language_edits.applied``); the pass's record must exist, else proofreading never ran;
- ``entity_tags``: the tag pages of named things; not in a file: step 11 counts them while it
  builds (``ProcessNumbers.with_counts``).

``ProcessNumbers(strict=True)`` (step 11's build) raises ``MissingNumber`` naming the
placeholder and the file it could not read, so a real build never publishes a sentence with a
hole. ``strict=False`` (the preview, ``python -m step_11_site.info_pages --out FILE``) leaves such
a sentence out and logs why. An unknown placeholder is an error in both.
"""

from __future__ import annotations

import copy
import logging
import string
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from step_1_threads_split.run import load_export_messages
from step_3_extract.run import knowledge_thread_ids
from step_5_same_complaint.claim_records import ClaimSources, Record, load_claim_records
from step_5_same_complaint.release import withheld_ids
from step_9_review.proposals import ACCEPTED, APPLIED
from utils.config import section
from utils.json_io import read_json_file
from utils.paths import (
    ASSIGNMENTS,
    CHAT_ANDROID_PATH,
    PROOFREAD_RECORD,
    SUGGESTIONS,
    resolve,
    resolve_classified_path,
    resolve_entities_path,
    resolve_plan_path,
    resolve_threads_path,
    resolve_wiki_pages_path,
)

logger = logging.getLogger(__name__)
NUMBER_FORMAT = section("site")["about"]["number_format"]
# Counted by step 11 while it builds the site, never read from a file.
BUILD_COUNTS = ("entity_tags",)


class MissingNumber(RuntimeError):
    """A placeholder of the about page that cannot be counted (its file is missing)."""


@dataclass(frozen=True)
class PipelineFiles:
    """The files the numbers are counted from; ``None`` means the step's effective file (the
    edited copy when present), resolved when the count is made."""

    export: Path = CHAT_ANDROID_PATH
    threads: Path | None = None
    classified: Path | None = None
    sources: ClaimSources = ClaimSources()
    plan: Path | None = None
    assignments: Path | None = None
    pages: Path | None = None
    suggestions: Path | None = None
    proofread: Path = PROOFREAD_RECORD


class PipelineCounts:
    """One count per placeholder, from its file; a missing file raises ``FileNotFoundError``."""

    def __init__(self, files: PipelineFiles) -> None:
        self.files = files
        self._records: list[Record] | None = None

    def _claim_records(self) -> list[Record]:
        if self._records is None:
            self._records = load_claim_records(self.files.sources)
        return self._records

    def _plan(self) -> dict[str, Any]:
        return read_json_file(self.files.plan or resolve_plan_path())

    def _pages(self) -> dict[str, Any]:
        return read_json_file(self.files.pages or resolve_wiki_pages_path())["pages"]

    def _suggestions(self) -> list[dict[str, Any]]:
        return read_json_file(self.files.suggestions or resolve(SUGGESTIONS))["suggestions"]

    def messages(self) -> int:
        return len(load_export_messages(self.files.export))

    def conversations(self) -> int:
        return len(read_json_file(self.files.threads or resolve_threads_path())["threads"])

    def kept_conversations(self) -> int:
        return len(knowledge_thread_ids(read_json_file(self.files.classified or resolve_classified_path())))

    def claims(self) -> int:
        return len(self._claim_records())

    def entities(self) -> int:
        return len(read_json_file(self.files.sources.entities or resolve_entities_path())["entities"])

    def withheld_claims(self) -> int:
        return len(withheld_ids(self._claim_records(), self.files.sources))

    def plan_pages(self) -> int:
        return len(self._plan()["pages"])

    def plan_labels(self) -> int:
        return len(self._plan()["labels"])

    def placed_claims(self) -> int:
        assignments = read_json_file(self.files.assignments or resolve(ASSIGNMENTS))["assignments"]
        return sum(1 for record in assignments.values() if record["pages"])

    def pages(self) -> int:
        return len(self._pages())

    def review_suggestions(self) -> int:
        return len(self._suggestions())

    def accepted_suggestions(self) -> int:
        return sum(1 for suggestion in self._suggestions() if suggestion["status"] in (ACCEPTED, APPLIED))

    def proofread_changes(self) -> int:
        if not self.files.proofread.is_file():
            raise FileNotFoundError(f"the record of step 10 is missing: {self.files.proofread} "
                                    "(python -m step_10_proofread.run has not run)")
        return sum(len((page.get("language_edits") or {}).get("applied") or [])
                   for page in self._pages().values())

    def counters(self) -> dict[str, Callable[[], int]]:
        """``{placeholder: count}`` for every placeholder read from a file."""
        return {
            "messages": self.messages,
            "conversations": self.conversations,
            "kept_conversations": self.kept_conversations,
            "claims": self.claims,
            "entities": self.entities,
            "withheld_claims": self.withheld_claims,
            "plan_pages": self.plan_pages,
            "plan_labels": self.plan_labels,
            "placed_claims": self.placed_claims,
            "pages": self.pages,
            "review_suggestions": self.review_suggestions,
            "accepted_suggestions": self.accepted_suggestions,
            "proofread_changes": self.proofread_changes,
        }


def placeholders(sentence: str) -> list[str]:
    """The placeholder names of ``sentence``, in order."""
    return [field for _, field, _, _ in string.Formatter().parse(sentence) if field is not None]


class ProcessNumbers:
    """Fills the ``numbers`` sentences (see the module docstring); each count is made once."""

    def __init__(self, files: PipelineFiles, *, strict: bool) -> None:
        self.strict = strict
        self._counters = PipelineCounts(files).counters()
        self._values: dict[str, int] = {}
        self._missing: dict[str, str] = {}

    def with_counts(self, **known: int) -> ProcessNumbers:
        """These numbers plus counts step 11 made itself (``entity_tags``); the counts made so
        far are shared, ``self`` is left as it is."""
        numbers = copy.copy(self)
        numbers._values = {**self._values, **known}
        numbers._missing = {name: why for name, why in self._missing.items() if name not in known}
        return numbers

    def _count(self, name: str) -> None:
        """Count ``name`` into ``_values``, or note in ``_missing`` why it cannot be counted (and
        log it, once, when the numbers are lenient)."""
        reason = "it is counted only while step 11 builds the site"
        if name not in BUILD_COUNTS:
            try:
                self._values[name] = self._counters[name]()
                return
            except FileNotFoundError as error:
                reason = str(error)
        self._missing[name] = f"the about page's number {{{name}}} cannot be counted: {reason}"
        if not self.strict:
            logger.warning(self._missing[name])

    def _value(self, name: str) -> int | None:
        """The count of ``name``; when it cannot be made, ``MissingNumber`` (strict) or ``None``."""
        if name not in self._values and name not in self._counters and name not in BUILD_COUNTS:
            known = sorted([*self._counters, *BUILD_COUNTS])
            raise ValueError(f"the about page uses the unknown number {{{name}}}; the known ones are {known}")
        if name not in self._values and name not in self._missing:
            self._count(name)
        if name in self._missing and self.strict:
            raise MissingNumber(self._missing[name])
        return self._values.get(name)

    def sentence(self, template: str) -> str | None:
        """``template`` with every placeholder filled (thousands separated), or ``None`` when a
        number is missing and the numbers are lenient."""
        values = {name: self._value(name) for name in placeholders(template)}
        if any(value is None for value in values.values()):
            return None
        return template.format(**{name: NUMBER_FORMAT.format(value) for name, value in values.items()})
