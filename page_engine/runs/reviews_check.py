"""Check a reviews file against the fixes file and the pages (read only).

``check`` finds every problem of a reviews file (``page_engine.fixes.reviews_file``): its shape;
every page and proposal exists and is still proposed; ``of`` matches the proposal as the model
wrote it; and every suggestion, put in place of the model's fields (``reviews_file.in_version``),
passes the check an accept runs. The file's own ``kind`` says which proposals it reviews and how
a suggestion is checked (``FITS``): none, the fixes (``fix.checked`` on ``fix.base_page``);
``refine``, the refined sections of step 10 (``refine.refine_checked`` on that page, with the
page's other still-proposed refined sections not applied); ``language``, the language edits of
step 11 (``language.LanguageCheck.alone`` on the effective page as it stands, as
``language_store`` checks an accept). ``python -m page_engine.runs.reviews_check FILE`` runs it
for the orchestrator: it logs each problem by id (quoted page text is taken out) and the
counts, and exits 1 on any problem. It lives in the runs layer because it loads the pages
(``PageFiles``); the reading and the shape of the file stay in ``page_engine.fixes``."""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from page_engine.fixes.fix import base_page, checked
from page_engine.fixes.fixes_file import (
    FIXES,
    LANGUAGE,
    PROPOSED,
    REFINE,
    page_proposals,
    side_waiting,
)
from page_engine.fixes.language import page_check
from page_engine.fixes.refine import refine_checked
from page_engine.fixes.reviews_file import (
    fix_of,
    in_version,
    read_reviews,
    reviews_kind,
    shape_problems,
)
from page_engine.model.text import current_text
from page_engine.runs.fix_store import PLURALS
from page_engine.runs.language_store import page_and_context
from page_engine.runs.page_files import PageFiles, Refused, Wiki
from page_engine.runs.planner import Job
from utils.logging_setup import setup_step_logging
from utils.paths import STEP_8

_QUOTED = re.compile(r"«[^»]*»")
# Why a proposal in a reviewer's version cannot be accepted on its page (``""``: it can).
Fits = Callable[[Mapping[str, Any]], str]


def _fix_fits(wiki: Wiki, jobs: Mapping[str, Job], page_id: str) -> Fits | None:
    """A fix checked as its accept checks it (``None``: the page has no text or claims now)."""
    job = jobs.get(page_id)
    if job is None or job.source is None:
        return None
    base = base_page(current_text(job.source), job.context).page
    return lambda fix: checked(base, fix, job.context, wiki.corpus.plan).problem


def _refine_fits(wiki: Wiki, jobs: Mapping[str, Job], page_id: str) -> Fits | None:
    """A refined section checked as its accept checks it, the page's other still-proposed
    refined sections not applied."""
    job = jobs.get(page_id)
    if job is None or job.source is None:
        return None
    base = base_page(current_text(job.source), job.context).page

    def fits(fix: Mapping[str, Any]) -> str:
        others = [other for other in side_waiting(wiki.fixes, page_id, REFINE)
                  if other["id"] != fix["id"]]
        return refine_checked(base, fix, others, job.context, wiki.corpus.plan).problem

    return fits


def _edit_fits(wiki: Wiki, jobs: Mapping[str, Job], page_id: str) -> Fits | None:
    """A language edit checked alone on the effective page as it stands."""
    found = page_and_context(wiki, page_id)
    if found is None:
        return None
    check = page_check(*found, wiki.corpus.plan)
    return lambda edit: check.alone(edit).problem


# How a suggestion is checked, by the kind of proposal the file reviews.
FITS: dict[str, Callable[[Wiki, Mapping[str, Job], str], Fits | None]] = {
    FIXES: _fix_fits, REFINE: _refine_fits, LANGUAGE: _edit_fits}


def check(payload: Any, files: PageFiles) -> list[str]:
    """Every problem of a reviews file (see the module docstring), each starting with the id
    it is about; quoted page text is taken out of why a suggestion does not fit."""
    found = shape_problems(payload)
    if found:
        return found
    kind = reviews_kind(payload)
    wiki = files.load()
    jobs = files.runner(wiki, wiki.corpus)[1]
    for page_id, entries in payload["pages"].items():
        proposals = {fix["id"]: fix for fix in page_proposals(wiki.fixes, page_id, kind)}
        fits = FITS[kind](wiki, jobs, page_id)
        for fix_id, entry in entries.items():
            fix = proposals.get(fix_id)
            if fix is None or fix["status"] != PROPOSED:
                found.append(f"{fix_id}: " + ("no such fix in the fixes file" if fix is None
                                              else f"the fix is {fix['status']}, not proposed"))
                continue
            if entry["of"] != fix_of(fix, kind):
                found.append(f"{fix_id}: its of does not match the fix's edits")
                continue
            for review in entry["reviews"]:
                if review["suggestion"] is None:
                    continue
                if fits is None:
                    found.append(f"{fix_id}: {review['by']}'s suggestion: the page has no text "
                                 "or no claims now")
                    continue
                problem = fits(in_version(fix, review["suggestion"], kind))
                if problem:
                    found.append(f"{fix_id}: {review['by']}'s suggestion does not fit: "
                                 + _QUOTED.sub("«…»", problem))
    return found


def counts(payload: Mapping[str, Any]) -> str:
    """How many pages, fixes, reviews and suggestions a reviews file of the right shape holds."""
    entries = [entry for page in payload["pages"].values() for entry in page.values()]
    reviews = [review for entry in entries for review in entry["reviews"]]
    suggestions = sum(1 for review in reviews if review["suggestion"] is not None)
    named = PLURALS[reviews_kind(payload)]
    return (f"{len(payload['pages'])} pages, {len(entries)} {named}, {len(reviews)} reviews, "
            f"{suggestions} suggestions")


def main() -> None:
    parser = argparse.ArgumentParser(description="Check a reviews file of fixes, refined "
                                                 "sections or language edits (read only; the "
                                                 "file's kind says which).")
    parser.add_argument("file", type=Path, help="the reviews file to check")
    path = parser.parse_args().file
    logger = setup_step_logging(STEP_8)
    try:
        payload = read_reviews(path)
        found = check(payload, PageFiles(logger=logger))
    except (ValueError, Refused) as exc:  # not JSON; no page written yet
        payload, found = None, [f"{path}: {exc.args[0]}"]
    for problem in found:
        logger.error(problem)
    held = counts(payload) if not shape_problems(payload) else "a file of the wrong shape"
    logger.info(f"{path}: {held}; {len(found)} problems")
    sys.exit(1 if found else 0)


if __name__ == "__main__":
    main()
