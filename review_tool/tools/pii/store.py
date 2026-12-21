"""The PII review store: claims whose contact details step 3 scrubbed, and the owner's decisions.

The store reads the claims artifact (C3): the edited file when it exists, else the original,
plus the original on its own (it keeps every claim's scrubbed text and ``_redactions``, which
a decision never touches, so a decision can be undone). It writes only the edited file; the
first decision creates it from what was loaded. Use it through a ``StoreHandle``: reads via
``handle.get()``, ``decide`` / ``undo`` inside ``handle.mutate()``.

Review fields of a claim:
- pending: ``_redactions`` = ``[{type, value}]``, one per ``REDACTION_MARK`` in ``claim_text``,
  in text order.
- reviewed: ``_redactions`` is gone, ``_pii_review`` is ``accepted`` (every mark stays),
  ``restored`` (every value is back in the text) or ``partial`` (some are), and
  ``_pii_reviewed_at`` is when (ISO-8601 UTC). A step-3 re-run that re-extracts the claim
  brings ``_redactions`` back, which makes it pending again.

The queue is every review item in sections, the way the owner works through them: to decide
(pending), removal kept (accepted), restored (restored or partial); by claim id within each.
A view of the queue may hold only some claims (``only``: claim ids, e.g. the claims of the last
update, ``claims_of``); a claim outside it has no place there (``position`` None).

The store also writes the owner's corrections of a claim's wording (any claim, from the Plan
tool's claim dialog; ``step_3_extract.corrections``), after a backup of the edited file.
A privacy decision on a corrected claim (by hand or by the repair) is not undone here (that
would put back the original text under the correction): the correction is undone first. A
claim the repair rewrote with a contact detail is pending here like an extracted one; once
decided, its marks are the repair's (``_correction.scrub``), not the original file's.
"""

from __future__ import annotations

import time
from collections import Counter
from copy import deepcopy
from pathlib import Path
from typing import Any, Literal

from review_tool.fs import iso_utc
from step_3_extract import corrections
from step_3_extract.scrub import REDACTION_MARK, restore_scrubbed_text
from update_run.last_update import LatestUpdate
from utils.json_io import read_json_file, write_json_file
from utils.reconcile import backup_file

Decision = Literal["accept", "restore"]

PENDING = "pending"
ACCEPTED = "accepted"
RESTORED = "restored"
PARTIAL = "partial"
REVIEWED = (ACCEPTED, RESTORED, PARTIAL)
# The queue's sections, in order: each status's place.
SECTION_OF = {PENDING: 0, ACCEPTED: 1, RESTORED: 2, PARTIAL: 2}
EDITED_BY = "pii_reviewer"
CORRECTED_BY = "claim_correction"


class ClaimNotFound(LookupError):
    """The claim id is not a PII review item of the claims file (any more)."""


class ReviewConflict(ValueError):
    """The requested change does not fit the claim's current state."""


def review_status(claim: dict[str, Any]) -> str | None:
    """``pending``, one of ``REVIEWED``, or ``None`` for a claim that never had PII."""
    if claim.get("_redactions"):
        return PENDING
    status = claim.get("_pii_review")
    return status if status in REVIEWED else None


def _read_claims_file(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    payload = read_json_file(path)
    if not isinstance(payload, dict) or not isinstance(payload.get("claims"), list):
        raise ValueError(f"{path} is not a claims file: expected an object with a 'claims' list")
    return payload


def _segments(text: str, redaction_count: int) -> list[dict[str, Any]]:
    """The text split at its marks: ``{"text": ...}`` pieces and ``{"mark": i}`` (``i`` is the
    redaction the mark stands for, ``None`` for a mark without one)."""
    parts = text.split(REDACTION_MARK)
    segments: list[dict[str, Any]] = [{"text": parts[0]}] if parts[0] else []
    for index, part in enumerate(parts[1:]):
        segments.append({"mark": index if index < redaction_count else None})
        if part:
            segments.append({"text": part})
    return segments


class PiiReviewStore:
    """Every claim of the claims artifact, indexed for the review queue."""

    def __init__(self, original_path: Path, edited_path: Path) -> None:
        original = _read_claims_file(original_path)
        edited = _read_claims_file(edited_path)
        if original is None and edited is None:
            raise FileNotFoundError(
                f"{original_path} does not exist yet: run step 3 "
                "(python -m step_3_extract.run) first"
            )
        self._edited_path = edited_path
        self._source_path = edited_path if edited is not None else original_path
        # Without an edited file the payload starts as a copy of the original: the original's
        # claims must stay as on disk (``undo`` reads them back).
        self._payload: dict[str, Any] = edited if edited is not None else deepcopy(original)
        self._claims = {claim["claim_id"]: claim for claim in self._payload["claims"]}
        self._originals = (
            {claim["claim_id"]: claim for claim in original["claims"]} if original else {}
        )

    # ------------------------------------------------------------------ reading

    def summary(self) -> dict[str, Any]:
        """Counters of the review and which file the tool reads."""
        statuses = Counter(review_status(claim) for claim in self._claims.values())
        by_type = Counter(
            item["type"]
            for claim in self._claims.values()
            for item in claim.get("_redactions") or []
        )
        return {
            "file": self._source_path.name,
            "edited_exists": self._source_path == self._edited_path,
            "claims_count": len(self._claims),
            "review": {
                PENDING: statuses[PENDING],
                **{status: statuses[status] for status in REVIEWED},
                "total": sum(statuses[status] for status in (PENDING, *REVIEWED)),
            },
            "pending_by_type": dict(sorted(by_type.items())),
        }

    def claims_of(self, update: LatestUpdate) -> frozenset[str]:
        """The review items that rest on a message ``update`` brought (claim ids)."""
        return frozenset(claim["claim_id"] for claim in self._queue()
                         if update.brought(claim.get("supporting_message_ids") or []))

    def page(self, offset: int, limit: int, only: frozenset[str] | None = None) -> dict[str, Any]:
        """One page of the queue (of the claims ``only`` names, when given) as list rows."""
        queue = self._queue(only)
        rows = [self._row(claim) for claim in queue[offset : offset + limit]]
        return {"items": rows, "total": len(queue), "offset": offset, "limit": limit}

    def detail(self, claim_id: str, only: frozenset[str] | None = None) -> dict[str, Any]:
        """The claim with everything the decision needs, and its place in the queue (of the
        claims ``only`` names, when given)."""
        claim = self._review_item(claim_id)
        return {"claim": self._detail(claim), "queue": self._neighbours(claim_id, only)}

    # ----------------------------------------------------------------- changing

    def decide(
        self,
        claim_id: str,
        decision: Decision,
        restore: list[int] | None = None,
        only: frozenset[str] | None = None,
    ) -> dict[str, Any]:
        """Record a decision on a pending claim and save; return it and where to go next.

        ``accept`` keeps every mark. ``restore`` puts the values back: all of them, or only
        the marks numbered (from 0) in ``restore``. ``next_id`` is the next claim still to
        decide after this one, else the first one still to decide, else this claim (among
        the claims ``only`` names, when given).
        """
        claim = self._review_item(claim_id)
        redactions = claim.get("_redactions") or []
        if not redactions:
            raise ReviewConflict(
                f"Claim {claim_id} has already been reviewed. To change the decision, undo it first."
            )
        chosen = self._restore_choice(claim, redactions, decision, restore)
        if chosen:
            claim["claim_text"] = restore_scrubbed_text(claim["claim_text"], redactions, chosen)
        claim["_pii_review"] = (
            ACCEPTED if not chosen else RESTORED if len(chosen) == len(redactions) else PARTIAL
        )
        claim["_pii_reviewed_at"] = iso_utc(time.time())
        del claim["_redactions"]
        self._save()
        return {
            "claim": self._detail(claim),
            "next_id": self._next_pending(claim_id, only),
            "summary": self.summary(),
        }

    def undo(self, claim_id: str) -> dict[str, Any]:
        """Make a reviewed claim pending again, with the original file's text and redactions."""
        claim = self._review_item(claim_id)
        if review_status(claim) not in REVIEWED:
            raise ReviewConflict(f"Claim {claim_id} has not been reviewed yet; there is no decision to undo.")
        if claim.get(corrections.CORRECTION):
            raise ReviewConflict(
                f"The text of claim {claim_id} was corrected by hand or by the repair (in the "
                "Plan tool). Undo the correction there first, then undo the privacy decision."
            )
        original = self._originals.get(claim_id)
        if not original or not original.get("_redactions"):
            raise ReviewConflict(
                f"Cannot undo: in the original file, claim {claim_id} has no removed details "
                "(step 3 may have run again and changed it)."
            )
        claim["claim_text"] = original["claim_text"]
        claim["_redactions"] = [dict(item) for item in original["_redactions"]]
        claim.pop("_pii_review", None)
        claim.pop("_pii_reviewed_at", None)
        self._save()
        return {"claim": self._detail(claim), "summary": self.summary()}

    def correct(self, claim_id: str, text: str, names: list[str]) -> dict[str, Any]:
        """Correct any claim's text and entity names (``corrections.correct``) and save."""
        claim = self._claim(claim_id)
        corrections.correct(claim, text, names, iso_utc(time.time()))
        self._save(CORRECTED_BY, backup=True)
        return corrections.correction_view(claim)

    def restore(self, claim_id: str) -> dict[str, Any]:
        """Bring back a claim the repair dropped (final: no later repair touches it), and save."""
        claim = self._claim(claim_id)
        corrections.restore(claim, iso_utc(time.time()))
        self._save(CORRECTED_BY, backup=True)
        return corrections.correction_view(claim)

    def undo_correction(self, claim_id: str) -> dict[str, Any]:
        """Put back the wording a claim had before its first correction (by hand or by the
        repair; undoing a repair's rewrite is final), and save."""
        claim = self._claim(claim_id)
        corrections.undo(claim, iso_utc(time.time()))
        self._save(CORRECTED_BY, backup=True)
        return corrections.correction_view(claim)

    # ---------------------------------------------------------------- internals

    def _claim(self, claim_id: str) -> dict[str, Any]:
        claim = self._claims.get(claim_id)
        if claim is None:
            raise ClaimNotFound(f"There is no claim {claim_id} in the claims file (any more).")
        return claim

    def _review_item(self, claim_id: str) -> dict[str, Any]:
        claim = self._claims.get(claim_id)
        if claim is None or review_status(claim) is None:
            raise ClaimNotFound(
                f"Claim {claim_id} is not among the claims for privacy review "
                "(step 3 may have run again and removed it)."
            )
        return claim

    @staticmethod
    def _restore_choice(
        claim: dict[str, Any],
        redactions: list[dict[str, str]],
        decision: Decision,
        restore: list[int] | None,
    ) -> frozenset[int]:
        if decision == "accept":
            return frozenset()
        if claim["claim_text"].count(REDACTION_MARK) != len(redactions):
            raise ReviewConflict(
                f"In the text of {claim['claim_id']}, the number of {REDACTION_MARK} marks does not "
                "match the number of removed details, so there is no way to know where each "
                "detail goes back. Accept the removal or fix the text by hand."
            )
        chosen = frozenset(range(len(redactions)) if restore is None else restore)
        if not chosen or not chosen <= set(range(len(redactions))):
            raise ReviewConflict(
                f"Invalid choice of details to restore: {sorted(chosen)} "
                f"(the claim has {len(redactions)} details, numbered from 0)."
            )
        return chosen

    def _queue(self, only: frozenset[str] | None = None) -> list[dict[str, Any]]:
        items = [claim for claim in self._claims.values() if review_status(claim) is not None
                 and (only is None or claim["claim_id"] in only)]
        return sorted(items, key=lambda claim: (SECTION_OF[review_status(claim)], claim["claim_id"]))

    def _neighbours(self, claim_id: str, only: frozenset[str] | None = None) -> dict[str, Any]:
        ids = [claim["claim_id"] for claim in self._queue(only)]
        if claim_id not in ids:  # not in this view of the queue
            return {"position": None, "total": len(ids), "prev_id": None, "next_id": None}
        index = ids.index(claim_id)
        return {
            "position": index,
            "total": len(ids),
            "prev_id": ids[index - 1] if index > 0 else None,
            "next_id": ids[index + 1] if index + 1 < len(ids) else None,
        }

    def _next_pending(self, claim_id: str, only: frozenset[str] | None = None) -> str:
        pending = sorted(
            other for other, claim in self._claims.items()
            if review_status(claim) == PENDING and (only is None or other in only)
        )
        after = [other for other in pending if other > claim_id]
        return (after or pending or [claim_id])[0]

    def _scrubbed(self, claim: dict[str, Any]) -> dict[str, Any]:
        """Where a reviewed claim's marks came from: the repair's rewrite when its scrub
        removed details (``_correction.scrub``), else the original file's claim."""
        scrub = (claim.get(corrections.CORRECTION) or {}).get("scrub")
        if scrub:
            return {"claim_text": scrub["text"], "_redactions": scrub["redactions"]}
        return self._originals.get(claim["claim_id"]) or {}

    def _redactions_of(self, claim: dict[str, Any]) -> list[dict[str, str]]:
        """Pending: the claim's own redactions. Reviewed: what its scrub removed."""
        if claim.get("_redactions"):
            return claim["_redactions"]
        return self._scrubbed(claim).get("_redactions") or []

    def _row(self, claim: dict[str, Any]) -> dict[str, Any]:
        return {
            "claim_id": claim["claim_id"],
            "text": claim.get("claim_text", ""),
            "status": review_status(claim),
            "redaction_counts": dict(
                sorted(Counter(item["type"] for item in self._redactions_of(claim)).items())
            ),
        }

    def _detail(self, claim: dict[str, Any]) -> dict[str, Any]:
        status = review_status(claim)
        text = claim.get("claim_text", "")
        redactions = self._redactions_of(claim)
        original = self._originals.get(claim["claim_id"]) or {}
        # The scrubbed text the marks belong to: the claim's own while pending, the
        # scrub's once reviewed (by then the edited text may hold restored values).
        scrubbed = text if status == PENDING else self._scrubbed(claim).get("claim_text", "")
        return {
            **self._row(claim),
            "thread_id": claim.get("thread_id"),
            "first_date": claim.get("first_date"),
            "last_date": claim.get("last_date"),
            "entities": claim.get("entities") or [],
            "supporting_message_ids": claim.get("supporting_message_ids") or [],
            "opposing_message_ids": claim.get("opposing_message_ids") or [],
            "redactions": [
                {**item, "in_text": status != PENDING and item["value"] in text}
                for item in redactions
            ],
            "segments": _segments(scrubbed, len(redactions)) if redactions else [],
            "marks_match": scrubbed.count(REDACTION_MARK) == len(redactions),
            "reviewed_at": claim.get("_pii_reviewed_at"),
            "can_undo": status in REVIEWED and bool(original.get("_redactions"))
            and not claim.get(corrections.CORRECTION),
        }

    def _save(self, edited_by: str = EDITED_BY, *, backup: bool = False) -> None:
        if backup:
            backup_file(self._edited_path)
        metadata = self._payload.setdefault("metadata", {})
        metadata["edited_by"] = edited_by
        metadata["edited_at"] = iso_utc(time.time())
        metadata["pii_review"] = self.summary()["review"]
        write_json_file(self._payload, self._edited_path)
        self._source_path = self._edited_path
