"""Whether a step-8 run writes at all (``unchanged``), and that it never overwrites a page
another writer stored while it ran (task 98).

A run reads the pages when it starts and may wait long for the model; meanwhile the owner may
accept a fix or move a section in the review site. Under the pages' locks, right before the run
writes (``utils.reconcile.write_reconciled``'s ``settle``), ``changed_since`` finds every page
whose stored item or effective text (the owner's edited copy when there is one) is no longer
what the run started from, and ``with_current`` puts those pages back into the run's payload as
they are stored now (item, state and input fingerprint): the run stores nothing of its own for
them, and drops their asks, so they stay due and the next run asks them again.
"""

from __future__ import annotations

import copy
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Any

from step_8_write_pages.inputs import input_fingerprint
from utils.json_io import read_json_if_present
from utils.paths import Artifact

# What a run compares with the stored file to find that nothing changed.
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


def unchanged(payload: Mapping[str, Any], before: Mapping[str, Any], original: Path,
               inputs: Collection[Path]) -> bool:
    """Same pages and per-page state as before, and the output is not older than its inputs."""
    old_meta = before.get("metadata") or {}
    newest_input = max(path.stat().st_mtime_ns for path in inputs)
    return (original.is_file() and original.stat().st_mtime_ns >= newest_input
            and payload["pages"] == before.get("pages")
            and all(payload["metadata"][key] == old_meta.get(key) for key in COMPARED_METADATA))
