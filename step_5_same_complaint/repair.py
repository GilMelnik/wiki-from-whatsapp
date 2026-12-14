"""Hand repair of the same-complaint answers after a run that took the answers of lists asked
again whole: give every answer the list it is about (``claims``) and put the earlier groups back.
``python -m step_5_same_complaint.repair --before-answers PATH --before-claims PATH
--before-entities PATH --before-audit PATH [--write]``.

Before the owner's rule (``step_5_same_complaint.release.merged_groups``) a list asked again took
the model's new answer whole, and an answer did not store its list. From safe copies of the
answers, claims, entities and audit files of before such a run, ``repaired_entries`` makes of
today's answers what a run under the rule would have stored (plain data, no file):

- ``claims``: an answer about today's list (its fingerprint matches the list's) gains them, the
  short ids of the list in its order. An answer that already has them, or that is not about
  today's list (the list waits for the check), is left as it is.
- ``merged``: the safe copy holds an answer about the entity for another list, and that answer
  fits the entity's list rebuilt from the safe copies (same fingerprint): today's groups become
  ``merged_groups(earlier groups, earlier list, today's groups, today's list)``.
- ``restored``: the same, but today's answer is unusable (``problem``): the earlier answer is put
  back with its list, as a run does now (the list waits and is asked again by the next run).
- ``whole``: the safe copy's answer does not fit the list rebuilt from the safe copies (wrong
  copies, or that answer was itself stale): today's answer gains ``claims`` and keeps its groups.

The log tells which entities took each way and which claims the check releases, or no longer
releases, after the repair (worked out without the owner's marks, as
``step_5_same_complaint.changes.check_state``). Without ``--write`` nothing is written.
``--write`` replaces the answers file (``guarded_write``, with a backup; its metadata gains
``repair``) and appends the state at its end to step 5's record of runs as a run of the check
does, so the next update compares with the repaired state. Run it on a private copy of the data
first (``WIKI_DATA_DIR``).
"""

from __future__ import annotations

import argparse
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from step_4_entities.changes import chat_until_of
from step_5_same_complaint.changes import CheckRecord, check_state
from step_5_same_complaint.claim_records import ClaimSources, Record, claim_backers, load_claim_records
from step_5_same_complaint.release import (
    Check,
    Marks,
    entity_lists,
    list_fingerprint,
    load_answers,
    load_marks,
    merged_groups,
)
from utils.json_io import read_json_file
from utils.logging_setup import git_commit, setup_step_logging
from utils.paths import SAME_COMPLAINT_CHANGES_PATH, STEP_5, resolve_threads_path
from utils.reconcile import guarded_write
from utils.timestamps import utc_now

# How ``repaired_entries`` treated an answer.
CLAIMS = "claims"
MERGED = "merged"
RESTORED = "restored"
WHOLE = "whole"
LEFT = "left"
KINDS = (CLAIMS, MERGED, RESTORED, WHOLE, LEFT)


@dataclass
class Repair:
    """The answers after the repair and, per kind (``KINDS``), the entities treated that way."""

    entries: dict[str, Any]
    kinds: dict[str, list[str]] = field(default_factory=lambda: {kind: [] for kind in KINDS})


def _ids(claims: Sequence[Record]) -> list[str]:
    return [claim["short_id"] for claim in claims]


def repaired_entries(entries: Mapping[str, Any], lists: Mapping[str, Sequence[Record]],
                     before: Mapping[str, Any], before_lists: Mapping[str, Sequence[Record]]
                     ) -> Repair:
    """Today's answers ``entries`` repaired (see the module docstring), with today's entity
    lists ``lists`` (``entity_lists``), the answers of the safe copy ``before`` and the entity
    lists rebuilt from the safe copies ``before_lists``."""

    repair = Repair(dict(entries))
    for entity_id, entry in entries.items():
        claims = lists.get(entity_id)
        if "claims" in entry or claims is None or entry.get("fingerprint") != list_fingerprint(claims):
            repair.kinds[LEFT].append(entity_id)
            continue
        earlier, earlier_list = before.get(entity_id), before_lists.get(entity_id)
        if earlier is None or earlier.get("fingerprint") == entry["fingerprint"]:
            kind, fixed = CLAIMS, {**entry, "claims": _ids(claims)}
        elif earlier_list is None or list_fingerprint(earlier_list) != earlier.get("fingerprint"):
            kind, fixed = WHOLE, {**entry, "claims": _ids(claims)}
        elif entry.get("problem"):
            kind, fixed = RESTORED, {**earlier, "claims": _ids(earlier_list)}
        else:
            groups = merged_groups([] if earlier.get("problem") else earlier["groups"],
                                   _ids(earlier_list), entry["groups"], _ids(claims))
            kind, fixed = MERGED, {**entry, "claims": _ids(claims), "groups": groups}
        repair.kinds[kind].append(entity_id)
        repair.entries[entity_id] = fixed
    return repair


def repair_answers(before: ClaimSources, *, write: bool, logger: logging.Logger,
                   sources: ClaimSources = ClaimSources(), threads_path: Path | None = None,
                   changes_path: Path = SAME_COMPLAINT_CHANGES_PATH) -> Repair:
    """Repair the answers of ``sources`` with the safe copies ``before`` (its claims, entities,
    audit and ``same_complaint`` name them); log what changes; write it only when ``write``."""

    records = load_claim_records(sources)
    entries = load_answers(sources.same_complaint)
    repair = repaired_entries(entries, entity_lists(records), load_answers(before.same_complaint),
                              entity_lists(load_claim_records(before)))
    for kind in KINDS:
        ids = repair.kinds[kind]
        logger.info(f"{kind}: {len(ids)} answer(s){'' if kind == CLAIMS else f': {ids}'}")
    if repair.kinds[WHOLE]:
        logger.warning(f"{len(repair.kinds[WHOLE])} answer(s) of the safe copy do not fit the "
                       f"lists rebuilt from the safe copies: today's groups kept whole for "
                       f"{repair.kinds[WHOLE]}")
    backers = claim_backers(records, sources.audit)
    released = {name: set(Check(records, backers, answers, Marks()).released)
                for name, answers in (("now", entries), ("after", repair.entries))}
    logger.info(f"Released by the check after the repair and not now: "
                f"{sorted(released['after'] - released['now'])}; released now and not after "
                f"the repair: {sorted(released['now'] - released['after'])}")
    if not write:
        logger.info("Nothing written (run with --write to write the repair)")
        return repair
    metadata = {**read_json_file(sources.same_complaint).get("metadata", {}),
                "repair": {"at": utc_now(), "git_commit": git_commit(),
                           "before_answers": str(before.same_complaint)}}
    ordered = {entity_id: repair.entries[entity_id] for entity_id in sorted(repair.entries)}
    backup = guarded_write(sources.same_complaint, {"entities": ordered, "metadata": metadata},
                           backup=True)
    logger.info(f"Repaired answers written to {sources.same_complaint} (backup: {backup})")
    chat_until = chat_until_of(threads_path or resolve_threads_path(), "step 5")
    state = check_state(records, backers, repair.entries, load_marks(sources.same_complaint_vetoes))
    if CheckRecord(changes_path).append(state, chat_until):
        logger.info(f"The state after the repair (chat until {chat_until}) recorded in "
                    f"{changes_path}")
    return repair


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Give every same-complaint answer its list and put back the earlier groups "
                    "of the lists a run took whole, from safe copies of the files of before.")
    for name, what in (("answers", "same_complaint.json"), ("claims", "claims file"),
                       ("entities", "entities file"), ("audit", "private audit")):
        parser.add_argument(f"--before-{name}", type=Path, required=True,
                            help=f"the safe copy of the {what} of before the run")
    parser.add_argument("--write", action="store_true",
                        help="write the repaired answers (default: only log what would change)")
    args = parser.parse_args(argv)
    logger = setup_step_logging(STEP_5)
    logger.info(f"Same-complaint repair (commit {git_commit()}; {vars(args)})")
    before = ClaimSources(claims=args.before_claims, entities=args.before_entities,
                          audit=args.before_audit, same_complaint=args.before_answers)
    repair_answers(before, write=args.write, logger=logger)


if __name__ == "__main__":
    main()
