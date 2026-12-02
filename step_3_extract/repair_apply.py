"""Apply the claim repair's stored answers to ``claims_edited.json`` (``--apply``; free, repeatable).

The answers (``CLAIM_REPAIR_PATH``, written by ``step_3_extract.repair``) are
``{conversations: {thread_id: {messages, answered_at, claims: {claim_id: answer}}}, metadata}``;
an answer is ``{sent, verdict, faults, text, entities, note}`` or ``{sent, problem}`` (``sent``:
the fingerprint of the claim's id, text and names as the model read them).

Per answered claim, in this order:

- gone from the claims file, or an answer with a ``problem``: nothing;
- undone or restored by the owner (``_repair_undone``): nothing, ever (final);
- ``keep``: nothing;
- ``rewrite`` already applied (the claim is the repair's rewrite with exactly this wording):
  nothing; ``drop`` of a claim already dropped: nothing;
- the owner's hand work (``blocker``: a hand correction, contact details waiting on the Privacy
  page, a dropped claim for a rewrite) or, for a drop only, a claim placed by hand
  (``manual: true`` in step 7's edited file, read as a plain file): skipped and counted;
- the claim changed since it was sent (``sent`` is not its fingerprint now): skipped, ``stale``;
- else ``rewrite``: ``corrections.repair`` (wording, names, ``_correction`` with ``by: repair``;
  step 3's scrub on the new text); ``drop``: ``corrections.drop``.

Only ``claims_edited.json`` is written (created from ``claims.json`` on the first change), after a
safe copy (``utils.reconcile.backup_file``), under the lock of both claims files (taken in the
order step 3 and the review tool take them), and only when something changed.

``applied`` (in the answers file's metadata, rewritten when it changes) is read from the claims
as they are after the apply, so a repeat gives the same: how many claims the repair rewrote and
dropped, how many of the rewrites gained or lost a name, the names no claim carries any more
(``names_gone``: step 4 removes their entities, with the owner's edits on them) and the short
ids of the claims placed by hand that the repair rewrote (``hand_placed_rewritten``: the owner
wants them placed again; this step never writes step 7's file).
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Mapping
from contextlib import ExitStack
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from step_3_extract import corrections
from step_3_extract.repair_prompt import DROP, REWRITE
from step_3_extract.short_ids import file_short_ids
from utils.file_lock import file_lock
from utils.json_io import read_json_if_present, write_json_file
from utils.paths import (
    ASSIGNMENTS,
    CHAT_ANDROID_PATH,
    CLAIM_REPAIR_PATH,
    CLAIMS,
    TAGGED_MEMBERS_PATH,
    Artifact,
    resolve_entities_path,
)
from utils.reconcile import backup_file, fingerprint, guarded_write
from utils.timestamps import utc_now

EDITED_BY = "claim_repair"


@dataclass(frozen=True)
class RepairFiles:
    """The files the repair reads and writes. ``threads`` / ``entities`` left ``None`` resolve
    to the edited file when present, else the original; ``export`` ``None``: the threads carry
    quotes, reactions and tags inline."""

    claims: Artifact = CLAIMS
    answers: Path = CLAIM_REPAIR_PATH
    assignments: Path = ASSIGNMENTS.edited
    threads: Path | None = None
    entities: Path | None = None
    export: Path | None = CHAT_ANDROID_PATH
    tagged: Path = TAGGED_MEMBERS_PATH


def blocker(claim: Mapping[str, Any]) -> str | None:
    """Why the repair may not change ``claim`` (the owner's hand work, or a drop), or ``None``."""

    if claim.get(corrections.REPAIR_UNDONE):
        return "undone_by_owner"
    if corrections.hand_corrected(dict(claim)):
        return "hand_correction"
    if claim.get(corrections.REDACTIONS):
        return "privacy_pending"
    if claim.get(corrections.DROPPED):
        return "dropped"
    return None


def sent_fingerprint(claim: Mapping[str, Any]) -> str:
    """What the model read of a claim: its id, text and names."""

    return fingerprint({"claim_id": claim["claim_id"], "text": claim.get("claim_text") or "",
                        "entities": list(claim.get("entities") or [])})


def load_answers(path: Path) -> dict[str, Any]:
    """The stored answers (an empty file's shape when there is none)."""

    payload = read_json_if_present(path)
    if payload is None:
        return {"conversations": {}, "metadata": {}}
    if not isinstance(payload, dict) or not isinstance(payload.get("conversations"), dict):
        raise ValueError(f"{path} is not the repair's answers file: expected "
                         '{"conversations": {thread_id: {...}}, "metadata": {...}}')
    return payload


def write_answers(path: Path, payload: dict[str, Any]) -> None:
    guarded_write(path, payload, backup=False)


def claims_payload(artifact: Artifact) -> dict[str, Any]:
    """The claims as the next step reads them: the edited file, else a copy of the original."""

    edited = read_json_if_present(artifact.edited)
    if edited is not None:
        return edited
    original = read_json_if_present(artifact.original)
    if original is None:
        raise FileNotFoundError(f"{artifact.original} does not exist yet: run step 3 "
                                "(python -m step_3_extract.run) first")
    return deepcopy(original)


def placed_by_hand(assignments: Path) -> frozenset[str]:
    """The short ids step 7's edited file marks ``manual`` (none without the file)."""

    payload = read_json_if_present(assignments) or {}
    records = payload.get("assignments") or {}
    return frozenset(sid for sid, record in records.items() if record.get("manual"))


def deleted_claims(entities: Path | None) -> set[str]:
    payload = read_json_if_present(entities or resolve_entities_path()) or {}
    return set(payload.get("deleted_claims") or [])


class RepairApply:
    """One apply of the stored answers (see the module docstring)."""

    def __init__(self, files: RepairFiles, logger: logging.Logger) -> None:
        self.files = files
        self.logger = logger
        self.counts: Counter[str] = Counter()
        self.skipped: Counter[str] = Counter()

    def run(self) -> dict[str, Any]:
        artifact = self.files.claims
        with ExitStack() as stack:
            for path in (artifact.original, artifact.edited):
                stack.enter_context(file_lock(path))
            payload = claims_payload(artifact)
            claims = {c["claim_id"]: c for c in payload.get("claims") or []}
            short = file_short_ids(payload.get("claims") or [], deleted_claims(self.files.entities))
            pinned = placed_by_hand(self.files.assignments)
            pinned_claims = {cid for cid, sid in short.items() if sid in pinned}
            answers = load_answers(self.files.answers)
            at = utc_now()
            for entry in answers["conversations"].values():
                for claim_id, answer in entry.get("claims", {}).items():
                    self._apply(claims.get(claim_id), answer, claim_id in pinned_claims, at)
            changed = self.counts["rewritten"] + self.counts["dropped"] > 0
            backup = None
            if changed:
                backup = backup_file(artifact.edited)
                metadata = payload.setdefault("metadata", {})
                metadata["edited_by"], metadata["edited_at"] = EDITED_BY, at
                write_json_file(payload, artifact.edited)
        applied = summary(claims, short, pinned)
        if answers.get("metadata", {}).get("applied") != applied:
            answers.setdefault("metadata", {})["applied"] = applied
            write_answers(self.files.answers, answers)
        result = {"changed": dict(self.counts), "skipped_for_hand_work": dict(self.skipped),
                  "applied": applied, "written": changed,
                  "backup": str(backup) if backup else None}
        self.logger.info(
            f"Repair apply: {self.counts['rewritten']} claims rewritten and "
            f"{self.counts['dropped']} dropped now ({self.counts['unchanged']} already so, "
            f"{self.counts['stale']} changed since they were sent, {self.counts['problem']} "
            f"answers with a problem); skipped for the owner's hand work: {dict(self.skipped)}; "
            f"in all {applied['rewritten']} rewritten ({applied['gained_a_name']} gained a name, "
            f"{applied['lost_a_name']} lost one, {len(applied['names_gone'])} names no claim "
            f"carries any more), {applied['dropped']} dropped, "
            f"{len(applied['hand_placed_rewritten'])} placed by hand and rewritten"
        )
        return result

    def _apply(self, claim: dict[str, Any] | None, answer: Mapping[str, Any], pinned: bool,
               at: str) -> None:
        if claim is None:
            self.counts["gone"] += 1
            return
        if "problem" in answer:
            self.counts["problem"] += 1
            return
        verdict = answer["verdict"]
        if claim.get(corrections.REPAIR_UNDONE):
            self.skipped["undone_by_owner"] += verdict != "keep"
            return
        if verdict == REWRITE:
            self._rewrite(claim, answer, pinned, at)
        elif verdict == DROP:
            self._drop(claim, answer, pinned, at)

    def _may_change(self, claim: dict[str, Any], answer: Mapping[str, Any], reason: str | None
                    ) -> bool:
        if reason is not None:
            self.skipped[reason] += 1
            return False
        if answer["sent"] != sent_fingerprint(claim):
            self.counts["stale"] += 1
            return False
        return True

    def _rewrite(self, claim: dict[str, Any], answer: Mapping[str, Any], pinned: bool,
                 at: str) -> None:
        if corrections.by_repair(claim):
            text, names, _ = corrections.repaired_wording(claim, answer["text"], answer["entities"])
            if (text, names) == (claim.get("claim_text"), list(claim.get("entities") or [])):
                self.counts["unchanged"] += 1
                return
        if not self._may_change(claim, answer, blocker(claim)):
            return
        changed = corrections.repair(claim, answer["text"], answer["entities"], at,
                                     answer["faults"], answer["note"])
        self.counts["rewritten" if changed else "unchanged"] += 1
        self.counts["hand_placed_rewritten"] += changed and pinned

    def _drop(self, claim: dict[str, Any], answer: Mapping[str, Any], pinned: bool,
              at: str) -> None:
        if claim.get(corrections.DROPPED):
            self.counts["unchanged"] += 1
            return
        if not self._may_change(claim, answer, blocker(claim) or ("placed_by_hand" if pinned else None)):
            return
        corrections.drop(claim, at, answer["faults"], answer["note"])
        self.counts["dropped"] += 1


def summary(claims: Mapping[str, Mapping[str, Any]], short: Mapping[str, str],
            pinned: frozenset[str]) -> dict[str, Any]:
    """What the repair has done to the claims as they are now (see the module docstring)."""

    rewritten = [c for c in claims.values() if corrections.by_repair(dict(c))]
    carried = {name for c in claims.values() for name in c.get("entities") or []}
    lost = {c["claim_id"]: set(c["_correction"]["entities_before"]) - set(c.get("entities") or [])
            for c in rewritten}
    gained = [c for c in rewritten
              if set(c.get("entities") or []) - set(c["_correction"]["entities_before"])]
    return {
        "rewritten": len(rewritten),
        "dropped": sum(1 for c in claims.values() if c.get(corrections.DROPPED)),
        "gained_a_name": len(gained),
        "lost_a_name": sum(1 for names in lost.values() if names),
        "names_gone": sorted({name for names in lost.values() for name in names} - carried),
        "hand_placed_rewritten": sorted(short[c["claim_id"]] for c in rewritten
                                        if short.get(c["claim_id"]) in pinned),
    }
