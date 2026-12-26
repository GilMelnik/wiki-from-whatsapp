"""``publish``, ``decide`` and ``verify``: a round's reviews on the site, and what the owner's rule
makes of its proposals.

``publish`` shows the owner, under each proposal, what every reader said and wrote; it accepts
nothing and needs no answer of the orchestrator. ``decide`` writes the reviews again with the
orchestrator's and then does what the outcome means for the kind (``Kind.decision``), through the
review site's own store. Both build the round's part of the kind's reviews file, check it with the
site's own checker (``page_engine.runs.reviews_check.check``) and, without ``real``, write
nothing; the entries of other rounds stay. ``verify`` checks a real decision against the pages'
edited file as it was before it.
"""

from __future__ import annotations

import logging
from pathlib import Path

from page_engine.fixes.fixes_file import FIXES
from page_engine.fixes.reviews_file import VERSION, read_reviews
from page_engine.runs.fix_store import FixStore
from page_engine.runs.page_files import PageFiles
from page_engine.runs.reviews_check import check
from proposal_readers.kind import Kind, ReviewPages
from proposal_readers.panel import StageError
from proposal_readers.round import Round
from utils.file_lock import file_lock
from utils.json_io import read_input, write_json_file
from utils.reconcile import backup_file


class RoundDecision:
    """A round of ``kind`` as read, on the pages of ``files``."""

    def __init__(self, kind: Kind, stage: Round, files: PageFiles, logger: logging.Logger) -> None:
        self.kind = kind
        self.stage = stage
        self.files = files
        self.logger = logger
        self.readings = kind.readings(stage)

    def _write_reviews(self, pages: ReviewPages, real: bool) -> None:
        """Check the round's part of the reviews file and, when ``real``, merge it into it."""
        kind = {"kind": self.kind.name} if self.kind.name != FIXES else {}
        problems = check({"version": VERSION, **kind, "pages": pages}, self.files)
        reviews = [review for entries in pages.values() for entry in entries.values()
                   for review in entry["reviews"]]
        self.logger.info(
            f"reviews: {len(pages)} pages, {sum(len(entries) for entries in pages.values())} "
            f"proposals, {len(reviews)} reviews, "
            f"{sum(1 for review in reviews if review['suggestion'] is not None)} versions; problems "
            f"by the site's checker: {len(problems)}")
        if problems:
            raise StageError("the reviews do not pass the site's checker; nothing was written: "
                             f"{[problem.partition(': ')[0] for problem in problems[:6]]}")
        if not real:
            return
        path = self.kind.reviews_path
        path.parent.mkdir(parents=True, exist_ok=True)
        with file_lock(path):
            if self.kind.backs_up_reviews:
                self.logger.info(f"backup of the reviews file: {backup_file(path)}")
            stored = read_reviews(path, self.kind.name)
            for page_id, entries in pages.items():
                stored["pages"].setdefault(page_id, {}).update(entries)
            write_json_file(stored, path)

    def _dry(self, real: bool) -> bool:
        if not real:
            self.logger.info("DRY RUN: nothing written (--real writes)")
        return not real

    def publish(self, real: bool) -> None:
        if self.stage.first is not None:
            raise StageError(f"{self.stage.name} is a second reading of {self.stage.first.name}: "
                             "its verdicts are on the corrected proposals, not on the ones the "
                             "site shows; decide puts them into the orchestrator's review")
        pages = self.kind.published(self.kind.now(self.files), self.readings)
        shown = sum(len(entries) for entries in pages.values())
        self.logger.info(f"{len(self.readings.items)} items in the round, "
                         f"{len(self.readings.outcome)} with every reader's verdict; reviews of "
                         f"{shown} proposals that still wait")
        self._write_reviews(pages, real)
        self._dry(real)

    def decide(self, real: bool) -> None:
        self.readings.require_complete()
        decision = self.kind.decision(self.stage, self.kind.now(self.files), self.readings,
                                      self.logger)
        pages = decision.reviews()
        for line in decision.lines():
            self.logger.info(line)
        self._write_reviews(pages, real)
        if self._dry(real):
            return
        settled = decision.apply(FixStore(self.files, self.kind.proposals))
        self.logger.info(f"REAL: accepted {settled.accepted}, rejected {settled.rejected}; refused "
                         f"by the store and left proposed {len(settled.refused)}: "
                         f"{sorted(settled.refused)}")

    def verify(self, before: Path) -> list[str]:
        """What is wrong after the real decision (``before``: the safe copy of the pages'
        edited file)."""
        pages = read_input(before, "verify", "pages' edited file as it was")["pages"]
        found = self.kind.verify(self.readings, pages, self.files)
        self.logger.info(f"{len(self.readings.items)} items, {len(self.readings.kept)} that pass "
                         f"the rule; problems: {len(found)}")
        for problem in found:
            self.logger.error(problem)
        return found
