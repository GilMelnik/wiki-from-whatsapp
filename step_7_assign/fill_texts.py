"""One-time fill of ``metadata.texts`` in assignments files written before step 7 kept it
(``step_7_assign.fingerprints``), so that the next run leaves older claims whose entity names
alone changed where they are.
``python -m step_7_assign.fill_texts --before-claims PATH --before-entities PATH
[--before-audit PATH] [--write]``.

For every current claim with a stored ``inputs`` entry and no ``texts`` entry,
``filled_texts`` writes ``texts[short_id]`` (the fingerprint of today's text) only when it can
prove the text is the one step 7 read:

- ``same``: the claim's state today (text and entity names) is the one stored in ``inputs``;
- ``names``: the claim record rebuilt from the files of before (the claims and entities files as
  they were when step 7 last ran, built as the step builds them) has the state stored in
  ``inputs``, and its text is today's (only the names changed since);
- ``left``: neither; no entry is written, so the next run asks the claim in full, as before.

The log gives the count of each kind and the short ids of ``names`` and ``left`` (never a text
or a name), for each of ``assignments_edited.json`` (what the run reads) and
``assignments.json``. Without ``--write`` nothing is written. ``--write`` writes
``metadata.texts`` (right after ``inputs``) into each file whose texts it changes, under the
file's lock and after a timestamped backup (``utils.reconcile.backup_file``); nothing else in
either file changes. A second run finds nothing to fill and writes nothing. The audit gives
only people counts, never text or names: ``--before-audit`` defaults to today's.
"""

from __future__ import annotations

import argparse
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from step_5_same_complaint.claim_records import ClaimSources, Record, load_claim_records
from step_7_assign.fingerprints import state_fingerprint, text_fingerprint
from utils.file_lock import file_lock
from utils.json_io import read_json_file, write_json_file
from utils.logging_setup import git_commit, setup_step_logging
from utils.paths import ASSIGNMENTS, AUDIT_PATH, STEP_7, Artifact
from utils.reconcile import backup_file

# How ``filled_texts`` treated a claim with an ``inputs`` entry and no ``texts`` entry.
SAME = "same"
NAMES = "names"
LEFT = "left"
KINDS = (SAME, NAMES, LEFT)


@dataclass
class Fill:
    """``texts`` after the fill (in the order of ``inputs``) and, per kind, the short ids."""

    texts: dict[str, str]
    kinds: dict[str, list[str]] = field(default_factory=lambda: {kind: [] for kind in KINDS})


def filled_texts(metadata: Mapping[str, Any], claims: Sequence[Record],
                 before: Sequence[Record]) -> Fill:
    """``metadata.texts`` filled (see the module docstring) from the stored ``metadata``,
    today's claim records ``claims`` and the records rebuilt from the files of before."""

    inputs: Mapping[str, str] = metadata.get("inputs") or {}
    stored: Mapping[str, str] = metadata.get("texts") or {}
    today = {claim["short_id"]: claim for claim in claims}
    earlier = {claim["short_id"]: claim for claim in before}
    fill = Fill({})
    new: dict[str, str] = {}
    for short_id, read in inputs.items():
        claim = today.get(short_id)
        if claim is None or short_id in stored:
            continue
        old = earlier.get(short_id)
        if state_fingerprint(claim) == read:
            kind = SAME
        elif (old is not None and state_fingerprint(old) == read
              and old["claim_text"] == claim["claim_text"]):
            kind = NAMES
        else:
            kind = LEFT
        fill.kinds[kind].append(short_id)
        if kind != LEFT:
            new[short_id] = text_fingerprint(claim)
    fill.texts = {short_id: stored[short_id] if short_id in stored else new[short_id]
                  for short_id in inputs if short_id in stored or short_id in new}
    fill.texts.update({short_id: fp for short_id, fp in stored.items() if short_id not in fill.texts})
    return fill


def with_texts(payload: Mapping[str, Any], texts: dict[str, str]) -> dict[str, Any]:
    """``payload`` with ``metadata.texts`` set to ``texts``, right after ``inputs`` (or where
    it already was); every other key as it is, in its order."""

    old = payload["metadata"]
    if "texts" in old:
        return {**payload, "metadata": {**old, "texts": texts}}
    metadata: dict[str, Any] = {}
    for key, value in old.items():
        metadata[key] = value
        if key == "inputs":
            metadata["texts"] = texts
    return {**payload, "metadata": metadata}


def fill_file(path: Path, claims: Sequence[Record], before: Sequence[Record], *, write: bool,
              logger: logging.Logger) -> Fill:
    """Fill the texts of one assignments file (read and written under its lock); log the
    kinds and what was written."""

    with file_lock(path):
        payload = read_json_file(path)
        metadata = payload.get("metadata") or {}
        fill = filled_texts(metadata, claims, before)
        counts = "; ".join(f"{kind}: {len(fill.kinds[kind])} claim(s)"
                           f"{'' if kind == SAME else f' {fill.kinds[kind]}'}" for kind in KINDS)
        logger.info(f"{path.name}: {counts}")
        if fill.texts == (metadata.get("texts") or {}):
            logger.info(f"{path.name}: nothing to fill; nothing written")
        elif not write:
            logger.info(f"{path.name}: nothing written (run with --write to write the texts)")
        else:
            backup = backup_file(path)
            write_json_file(with_texts(payload, fill.texts), path)
            logger.info(f"{path.name}: metadata.texts written ({len(fill.texts)} entries; "
                        f"backup {backup})")
    return fill


def fill_texts(before: ClaimSources, *, write: bool, logger: logging.Logger,
               sources: ClaimSources = ClaimSources(), artifact: Artifact = ASSIGNMENTS
               ) -> dict[str, Fill]:
    """Fill the texts of the edited and the original assignments file (those that exist) with
    today's claim records of ``sources`` and those of the files of ``before``; returns the
    fill per file name. Raises ``FileNotFoundError`` when neither file exists."""

    paths = [path for path in (artifact.edited, artifact.original) if path.is_file()]
    if not paths:
        raise FileNotFoundError(f"no assignments file to fill ({artifact.edited} or "
                                f"{artifact.original}); step 7 has not run")
    claims, earlier = load_claim_records(sources), load_claim_records(before)
    return {path.name: fill_file(path, claims, earlier, write=write, logger=logger)
            for path in paths}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Fill metadata.texts of step 7's assignments files written before it "
                    "existed, from safe copies of the claims and entities files of when step 7 "
                    "last ran.")
    parser.add_argument("--before-claims", type=Path, required=True,
                        help="the safe copy of the claims file of when step 7 last ran")
    parser.add_argument("--before-entities", type=Path, required=True,
                        help="the safe copy of the entities file of when step 7 last ran")
    parser.add_argument("--before-audit", type=Path, default=AUDIT_PATH,
                        help="the private audit to build the records of before with (only "
                             "people counts come from it; default: today's)")
    parser.add_argument("--write", action="store_true",
                        help="write the texts (default: only log what would be filled)")
    args = parser.parse_args(argv)
    logger = setup_step_logging(STEP_7)
    logger.info(f"Fill of metadata.texts (commit {git_commit()}; {vars(args)})")
    before = ClaimSources(claims=args.before_claims, entities=args.before_entities,
                          audit=args.before_audit)
    fill_texts(before, write=args.write, logger=logger)


if __name__ == "__main__":
    main()
