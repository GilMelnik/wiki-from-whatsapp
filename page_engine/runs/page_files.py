"""The files the written pages live in, read as one snapshot and written back together.

``PageFiles`` names the files (defaults: the pipeline's; the tests and the review site pass
their own): step 8's pages file and the owner's edited copy, the assignments, the claim
sources and the plan, the moves log and the fixes file. ``load`` reads them as they are now
(``Wiki``; ``Refused`` when no page is written yet) and ``runner`` gives the run over a snapshot
and what it would do per page (``page_engine.runs.page_run.PageRun``,
``page_engine.runs.planner.Job``), with the write stage's model step 8 runs with, so the state
it computes for a page is the one step 8's next run computes (any other model makes every page
look as if its writer changed: due for a full write, asked about nothing). The section mover
(``step_9_review.section_move``), the fix store (``page_engine.runs.fix_store``) and step 9's
embedding of the moves (``step_9_review.embed``) work on these files.

``write_pages`` stores C9 items and their ``metadata.pages`` states: it backs up each file it
changes (``utils.reconcile.backup_file``), writes the files given before (``Write``), then the
pages' edited copy when the owner has one (three-way merged as step 8 merges its own output
into it, ``utils.reconcile.merge_edited`` with step 8's refresh keys, so the stored pages take
the new text and every other page keeps the owner's version, its summary and entities made
from its own body), then step 8's own pages file (``pages_payloads``); when a write fails the
files already written are put back. It returns the backups and each written file's path and
sha1, which an undo needs: ``changed_since`` says which of them changed since, and
``restore_written`` puts them back.
"""

from __future__ import annotations

import copy
import logging
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from page_engine.fixes.fixes_file import read_fixes
from page_engine.model.front_matter import BodyKeys
from page_engine.model.inputs import WRITE_CONFIG, Corpus, input_fingerprint
from page_engine.runs.page_run import PageRun
from page_engine.runs.planner import Job
from page_engine.runs.run_guard import REFRESH_KEYS
from step_5_same_complaint.claim_records import ClaimSources
from utils.config import LLM_CONFIG
from utils.json_io import read_json_if_present, write_json_file
from utils.paths import (
    ASSIGNMENTS,
    PAGE_FIXES_PATH,
    SECTION_MOVES_PATH,
    WIKI_PAGES,
    Artifact,
    resolve,
)
from utils.reconcile import (
    backup_file,
    file_sha1,
    load_previous,
    merge_edited,
    restore_backup,
)


class Refused(Exception):
    """The work cannot be done now; ``args[0]`` says why in English. Nothing was written."""


@dataclass(frozen=True)
class Wiki:
    """The files as one snapshot: the corpus (claim records, effective plan and assignments),
    step 8's own pages file, the owner's edited copy (``None``: none), the effective
    assignments payload, the fixes file and the moves of the moves log."""

    corpus: Corpus
    previous: dict[str, Any]
    edited: dict[str, Any] | None
    assignments: dict[str, Any]
    fixes: dict[str, Any] = field(default_factory=dict)
    moves: list[dict[str, Any]] = field(default_factory=list)

    @property
    def effective(self) -> dict[str, Any]:
        return dict(((self.edited or self.previous).get("pages")) or {})

    def page(self, page_id: str) -> dict[str, Any] | None:
        """The effective page (the owner's edit when there is one)."""
        return self.effective.get(page_id) or (self.previous.get("pages") or {}).get(page_id)


class PageFiles:
    """The pipeline's files (defaults) or the given ones; ``model``: the write stage's model
    step 8 runs with (default: the configured one)."""

    def __init__(self, *, pages: Artifact = WIKI_PAGES, assignments: Artifact = ASSIGNMENTS,
                 sources: ClaimSources = ClaimSources(), plan_path: Path | None = None,
                 model: str | None = None, logger: logging.Logger | None = None,
                 moves: Path = SECTION_MOVES_PATH, fixes: Path = PAGE_FIXES_PATH) -> None:
        self.pages = pages
        self.assignments = assignments
        self.moves = moves
        self.fixes = fixes
        self.sources = sources
        self.plan_path = plan_path
        self.logger = logger or logging.getLogger(__name__)
        # the write stage's model: who step 8's next run says writes the pages
        self.model = model or LLM_CONFIG["stages"][WRITE_CONFIG["stage"]]["model"]

    def load(self) -> Wiki:
        """The files as they are now."""
        assignments_path = resolve(self.assignments)
        corpus = Corpus.load(self.sources, self.plan_path, assignments_path)
        previous = load_previous(self.pages)
        if not previous.get("pages"):
            raise Refused("No page is written yet: run step 8 first.")
        return Wiki(corpus, previous, read_json_if_present(self.pages.edited),
                    read_json_if_present(assignments_path) or {}, read_fixes(self.fixes),
                    (read_json_if_present(self.moves) or {}).get("moves") or [])

    def runner(self, wiki: Wiki, corpus: Corpus, only: Collection[str] | None = None
               ) -> tuple[PageRun, dict[str, Job]]:
        """Step 8's run over ``corpus`` and the stored pages, and what it would do per page;
        ``only``: plan these pages only (step 9: the pages a move touched)."""
        run = PageRun(corpus, wiki.previous, wiki.effective, model=self.model, rebuild=False,
                      only=only, logger=self.logger, fixes=wiki.fixes, moves=wiki.moves)
        return run, {job.page_id: job for job in run.plan()}


def pages_payloads(wiki: Wiki, items: Mapping[str, dict[str, Any]],
                   states: Mapping[str, dict[str, Any]]
                   ) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Step 8's pages file and the owner's edited copy (``None``: none) once the C9 ``items``
    and their ``metadata.pages`` ``states`` (by page id) are stored (a page the edited copy
    keeps takes its summary and entities from its own body: ``front_matter.BodyKeys``)."""
    original = copy.deepcopy(wiki.previous)
    metadata = original.setdefault("metadata", {})
    for page_id, item in items.items():
        original["pages"][page_id] = item
        metadata.setdefault("pages", {})[page_id] = states[page_id]
        metadata.setdefault("inputs", {})[page_id] = input_fingerprint(states[page_id])
    if wiki.edited is None:
        return original, None
    merged = merge_edited(wiki.previous["pages"], wiki.edited.get("pages") or {},
                          original["pages"], refresh_keys=REFRESH_KEYS,
                          on_kept=BodyKeys(wiki.corpus).kept)
    return original, {**original, "pages": merged.items}


Write = tuple[str, Path, dict[str, Any]]


def write_pages(wiki: Wiki, pages: Artifact, items: Mapping[str, dict[str, Any]],
                states: Mapping[str, dict[str, Any]], before: Sequence[Write] = ()
                ) -> tuple[dict[str, Path | None], dict[str, dict[str, str | None]]]:
    """Back up and write the files ``before`` (``(name, path, payload)``), then the pages'
    edited copy (when there is one) and step 8's own pages file with ``items`` and ``states``
    stored (``pages_payloads``); on a failed write the ones written are put back. Returns the
    backups and each written file's path and sha1 (``None`` for the pages' edited copy when
    there is none: an undo needs it still missing)."""
    original, edited = pages_payloads(wiki, items, states)
    writes = [*before, *([("pages_edited", pages.edited, edited)] if edited is not None else []),
              ("pages", pages.original, original)]
    backups = {name: backup_file(path) for name, path, _ in writes}
    done: list[tuple[str, Path]] = []
    try:
        for name, path, payload in writes:
            write_json_file(payload, path)
            done.append((name, path))
    except OSError:
        for name, path in done:
            restore_backup(path, backups[name])
        raise
    written: dict[str, dict[str, str | None]] = {
        name: {"path": str(path), "sha1": file_sha1(path)} for name, path in done}
    if edited is None:
        written["pages_edited"] = {"path": str(pages.edited), "sha1": None}
    return backups, written


def changed_since(entry: Mapping[str, Any]) -> str | None:
    """Which file an undo of ``entry`` (a record with ``written`` and ``backups``) finds
    changed since it was written, in words (``None``: none)."""
    for name, file in entry["written"].items():
        path = Path(file["path"])
        now = file_sha1(path) if path.is_file() else None
        if now != file["sha1"]:
            return (f"The file {path.name} ({name}) "
                    + ("was made" if file["sha1"] is None else "changed"))
    return None


def restore_written(entry: Mapping[str, Any]) -> None:
    """Put back every file ``entry`` wrote from its backup (a file it made is removed)."""
    for name, file in entry["written"].items():
        if file["sha1"] is not None:
            backup = entry["backups"][name]
            restore_backup(Path(file["path"]), Path(backup) if backup else None)
