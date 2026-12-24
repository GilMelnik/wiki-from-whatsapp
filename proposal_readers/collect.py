"""``collect``: the readers' verdicts of a round under the owner's rule (``proposal_readers.rule``).

Writes ``outcome.json`` (``{item id: {verdicts, notes, suggestions, status}}``, of the items all
the readers judged) and, for each status the orchestrator reads himself (``Kind.own_statuses``),
the files ``mine/M<nn>.md`` or ``wait/W<nn>.md``, ``readers.own_chunk`` items a file: each item as
the kind shows it, then what every reader who does not call it sound said and would write. His
answers go beside them in ``M<nn>.json`` and ``W<nn>.json`` (``rule.own_answers``); an item he
answered is not written again, and an answered file stays as it is. Reads only the round's folder.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from page_engine.fixes.reviews_file import FAULT, SOUND
from proposal_readers.answers import valid_reviews
from proposal_readers.kind import Kind
from proposal_readers.panel import READERS_CONFIG
from proposal_readers.round import Round
from proposal_readers.rule import OWN_FILES, outcome_of
from utils.json_io import write_json_file


def _own_block(kind: Kind, item_id: str, item: Mapping[str, Any], entry: Mapping[str, Any]
               ) -> list[str]:
    """One item as the orchestrator reads it."""
    lines = kind.shown(item_id, item)
    for name, verdict in entry["verdicts"].items():
        if verdict != SOUND:
            lines.append(f"{name} says {verdict.upper()}: {entry['notes'].get(name, '')}")
            if name in entry["suggestions"]:
                lines.append(f"{name} would write: {entry['suggestions'][name]}")
    return [*lines, ""]


def _own_files(kind: Kind, stage: Round, status: str, outcome: Mapping[str, Mapping[str, Any]]
               ) -> tuple[int, int]:
    """Write the orchestrator's files of the items with ``status`` that he has not answered yet;
    returns how many they are and how many he answered before."""
    name, letter = OWN_FILES[status]
    folder = stage.folder / name
    folder.mkdir(exist_ok=True)
    done = sorted(folder.glob(f"{letter}*.json"))
    judged = {item_id for path in done for item_id in stage.read(path)}
    for stale in folder.glob(f"{letter}*.md"):
        if stale.with_suffix(".json") not in done:
            stale.unlink()
    left = [item_id for item_id, entry in outcome.items()
            if entry["status"] == status and item_id not in judged]
    first = 1 + max((int(path.stem[1:]) for path in done), default=0)
    chunk = READERS_CONFIG["own_chunk"]
    for number, start in enumerate(range(0, len(left), chunk), first):
        lines = [line for item_id in left[start:start + chunk]
                 for line in _own_block(kind, item_id, stage.items[item_id], outcome[item_id])]
        (folder / f"{letter}{number:02d}.md").write_text("\n".join(lines), encoding="utf-8")
    return len(left), len(judged)


def _log_counts(outcome: Mapping[str, Mapping[str, Any]], found: Mapping[str, Mapping[str, Any]],
                missing: Sequence[str], logger: logging.Logger) -> None:
    statuses = Counter(entry["status"] for entry in outcome.values())
    by_reader = Counter((name, review["verdict"]) for reviews in found.values()
                        for name, review in reviews.items())
    faults = Counter(list(entry["verdicts"].values()).count(FAULT) for entry in outcome.values())
    logger.info(f"{len(outcome)} of {len(found)} items have every reader's verdict: "
                f"{dict(statuses)}; {sum(1 for entry in outcome.values() if entry['suggestions'])} "
                "carry a reader's own version; items by their number of fault verdicts: "
                f"{dict(sorted(faults.items()))}")
    logger.info(f"by reader: {dict(sorted(by_reader.items()))}")
    if missing:
        logger.warning(f"{len(missing)} reviews are missing or not valid (run read): {missing}")


def collect(kind: Kind, stage: Round, logger: logging.Logger) -> None:
    """See the module docstring."""
    found: dict[str, dict[str, dict[str, Any]]] = {item_id: {} for item_id in stage.items}
    missing = []
    for group in stage.groups:
        for reader in stage.panel:
            reviews = valid_reviews(kind, stage, group, reader)
            if reviews is None:
                missing.append(stage.review_path(group["name"], reader).name)
                continue
            for item_id, review in reviews.items():
                found[item_id][reader.name] = review
    outcome = {item_id: outcome_of(reviews) for item_id, reviews in found.items()
               if len(reviews) == len(stage.panel)}
    write_json_file(outcome, stage.outcome_path)
    _log_counts(outcome, found, missing, logger)
    for status in kind.own_statuses:
        left, judged = _own_files(kind, stage, status, outcome)
        logger.info(f"for the orchestrator, {status}: {left} items not yet answered (answered: "
                    f"{judged}), in {OWN_FILES[status][0]}/")
