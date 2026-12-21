"""How a step-8 or step-9 run stores what it did (``store_run``): whether it writes the pages
at all (``unchanged``), its asks into the fixes file BEFORE its pages, and never over a page
another writer stored while it ran (task 98).

The fixes file's lock is taken first, then the pages' (as ``fix_store`` and ``section_store``
take them, in path order), and the asks are written inside the pages' locks before the pages
are: a run that dies between the two writes has recorded its asks but not code's own changes
to the pages, so the next run finds those pages asked (waiting, and code's changes stored then)
or asks them the same request again (answered from the LLM disk cache), never a new one. An
accept cannot land between the two writes.

A run reads the pages when it starts and may wait long for the model; meanwhile the owner may
accept a fix or move a section in the review site. Under the pages' locks, right before the run
writes (``utils.reconcile.write_reconciled``'s ``settle``), ``changed_since`` finds every page
whose stored item or effective text (the owner's edited copy when there is one) is no longer
what the run started from, and ``with_current`` puts those pages back into the run's payload as
they are stored now (item, state and input fingerprint): the run stores nothing of its own for
them, and drops their asks, so they stay due and the next run asks them again.

A page the owner's edited copy keeps gets its front matter refreshed from the run's item, but
its ``summary`` and ``entities`` made from its own body when that is not the item's
(``page_engine.model.front_matter.BodyKeys``, the merge's ``on_kept``): language edits are
stored in the edited copy only, so step 8's body may be older.
"""

from __future__ import annotations

import copy
import logging
from collections.abc import Callable, Collection, Mapping
from pathlib import Path
from typing import Any

from page_engine.fixes.fixes_file import read_fixes, record_run, write_fixes
from page_engine.model.front_matter import BodyKeys
from page_engine.model.inputs import Corpus, input_fingerprint
from utils.file_lock import file_lock
from utils.json_io import read_json_if_present
from utils.paths import Artifact
from utils.reconcile import ReconcileReport, unchanged, write_reconciled

# The fields of a C9 item step 8 always owns (refreshed on a kept manual edit; its summary and
# entities are then made again from the kept body, ``BodyKeys.kept``).
REFRESH_KEYS = ("front_matter", "input_fingerprint")
Asks = Mapping[str, tuple[Mapping[str, Any], Any, Any]]

# What a run compares with the stored file (besides its pages) to find that nothing changed.
COMPARED_METADATA = ("inputs", "pages", "withheld")


def changed_since(start: Mapping[str, Any], start_effective: Mapping[str, Any],
                  artifact: Artifact) -> tuple[set[str], dict[str, Any]]:
    """The pages whose stored item or effective text changed since the run read ``start``
    (step 8's own file) and ``start_effective`` (the effective pages), and step 8's file as it
    is now."""
    now = read_json_if_present(artifact.original) or {}
    edited = read_json_if_present(artifact.edited)
    now_effective = (edited or now).get("pages") or {}
    old_pages, now_pages = start.get("pages") or {}, now.get("pages") or {}
    ids = {*old_pages, *now_pages, *start_effective, *now_effective}
    return {page_id for page_id in ids
            if old_pages.get(page_id) != now_pages.get(page_id)
            or start_effective.get(page_id) != now_effective.get(page_id)}, now


def with_current(payload: Mapping[str, Any], changed: Collection[str],
                 now: Mapping[str, Any]) -> dict[str, Any]:
    """``payload`` with each page of ``changed`` as ``now`` (step 8's file) stores it."""
    fresh = copy.deepcopy(dict(payload))
    pages, metadata = fresh["pages"], fresh["metadata"]
    now_pages, now_states = now.get("pages") or {}, (now.get("metadata") or {}).get("pages") or {}
    for page_id in changed:
        item, state = now_pages.get(page_id), now_states.get(page_id)
        if item is None or state is None:
            pages.pop(page_id, None)
            metadata["pages"].pop(page_id, None)
            metadata["inputs"].pop(page_id, None)
            continue
        pages[page_id] = item
        metadata["pages"][page_id] = state
        metadata["inputs"][page_id] = input_fingerprint(state)
    return fresh


class StoredRun:
    """What ``store_run`` did: whether it wrote the pages, its reconcile report and the pages
    another writer changed while the run went on (the run stored nothing of its own for
    them)."""

    def __init__(self) -> None:
        self.written = False
        self.report: ReconcileReport | None = None
        self.changed: set[str] = set()


def store_run(artifact: Artifact, payload: dict[str, Any], *, previous: Mapping[str, Any],
              effective: Mapping[str, Any], inputs: Collection[Path], rebuild: bool,
              fixes_path: Path, asks: Callable[[set[str]], Asks],
              rewritten: Callable[[set[str]], Mapping[str, Collection[int]]],
              corpus: Corpus, logger: logging.Logger) -> StoredRun:
    """Store a run (see the module docstring): ``payload`` (step 8's file), and the asks and
    the pages written in full that ``asks(changed)`` / ``rewritten(changed)`` give for the
    pages that did not change meanwhile; ``corpus``: the run's (the pages' contexts, for the
    entities)."""
    done = StoredRun()

    def record(changed: set[str]) -> None:
        done.changed.update(changed)
        fixes = read_fixes(fixes_path)
        if record_run(fixes, asks(changed), rewritten(changed)):
            write_fixes(fixes_path, fixes)

    def settle(fresh: dict[str, Any]) -> dict[str, Any]:
        found, now = changed_since(previous, effective, artifact)
        record(found)
        return with_current(fresh, found, now)

    with file_lock(fixes_path):
        if not rebuild and unchanged(payload, previous, artifact.original, inputs, ("pages",),
                                     COMPARED_METADATA):
            record(changed_since(previous, effective, artifact)[0])
            return done
        if rebuild:
            record(set())
        done.report = write_reconciled(artifact, payload, items_key="pages", id_key=None,
                                       refresh_keys=REFRESH_KEYS, rebuild=rebuild,
                                       settle=None if rebuild else settle,
                                       on_kept=BodyKeys(corpus).kept)
        done.written = True
    if done.changed:
        logger.warning(f"Pages changed while the run went on (an accept or a move in the review "
                       f"site): {sorted(done.changed)}; the run stored nothing of its own for "
                       "them and they stay due")
    return done
