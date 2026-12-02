"""Changing a claim's wording after step 3 wrote it: by the owner's hand, or by the repair.

The claims file has one writer in the review tool, the Privacy tool's store
(``PiiReviewStore.correct`` / ``undo_correction`` / ``restore``), and one in the pipeline, the
repair's apply (``step_3_extract.repair_apply``). Only the edited file (``claims_edited.json``)
changes; ``claim_id`` never does (C3: it is built from the text as extracted), so every
reference to the claim stays.

A changed claim gets ``claim_text`` and ``entities`` (one name per entry, trimmed, empty and
repeated names dropped) and the review field ``_correction``:

- ``at`` (ISO-8601 UTC), ``text_before`` and ``entities_before``: what step 3 wrote, as the
  owner had it before any change (a second change keeps it);
- ``by``: ``"owner"`` for a hand correction (older hand corrections have no ``by``),
  ``"repair"`` for the repair's rewrite, which also has ``faults`` (the kinds of
  ``step_3_extract.repair_prompt.FAULTS``) and ``note`` (one English sentence);
- ``after_repair: true`` on a hand correction that replaced a repair's rewrite;
- ``scrub`` only when the repair's new text held a phone number or an e-mail address that the
  claim's text did not already show: step 3's scrub replaced it with a mark and gave the claim
  ``_redactions`` (pending on the Privacy page, as an extracted claim), and ``scrub`` keeps
  ``{text, redactions}`` (the scrubbed text and what it removed, for the Privacy page once
  decided) and ``privacy_before`` (the claim's privacy fields before the repair, put back by an
  undo). A detail the claim's text already showed (step 3 scrubs every detail of an extracted
  claim, so the owner restored it on the Privacy page) stays in the new text as it is.

A repair can also drop a claim: ``_dropped = {"at", "by": "repair", "faults", "note"}``; the
claim stays in the file with its text untouched, and the claim records (C6) leave it out.

Undo (any change) puts the wording and privacy fields back and removes ``_correction``; a
correction back to exactly the wording before is the same as an undo. Undoing a change that
was or replaced a repair's rewrite, and restoring a dropped claim, are final: the claim gets
``_repair_undone = {"at", "undid": "rewrite" | "drop"}`` and no later repair touches it.

Refused (``CorrectionRefused``, English): an empty text, a correction that changes nothing, a
correction of a dropped claim, and a claim with contact details still waiting for a decision on
the Privacy page (``_redactions``).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from step_3_extract.scrub import restore_scrubbed_text, scrub_claims

CORRECTION = "_correction"
DROPPED = "_dropped"
REPAIR_UNDONE = "_repair_undone"
REDACTIONS = "_redactions"
# A claim's fields on the Privacy page: pending details, and the owner's decision.
PRIVACY_FIELDS = (REDACTIONS, "_pii_review", "_pii_reviewed_at")
OWNER = "owner"
REPAIR = "repair"


class CorrectionRefused(ValueError):
    """A correction (or undo) that cannot be made; ``args[0]`` is English for the owner."""


def clean_names(names: Iterable[str]) -> list[str]:
    """The entity names as step 3 lists them: trimmed, without empty or repeated ones."""

    return list(dict.fromkeys(name.strip() for name in names if name.strip()))


def by_repair(claim: dict[str, Any]) -> bool:
    """Whether the claim's wording is the repair's rewrite."""

    return (claim.get(CORRECTION) or {}).get("by") == REPAIR


def hand_corrected(claim: dict[str, Any]) -> bool:
    """Whether the owner corrected the claim's wording by hand."""

    return CORRECTION in claim and not by_repair(claim)


def _before(claim: dict[str, Any]) -> dict[str, Any]:
    """The claim's wording before its first change."""

    return claim.get(CORRECTION) or {"text_before": claim.get("claim_text") or "",
                                      "entities_before": list(claim.get("entities") or [])}


def _put_back(claim: dict[str, Any], correction: dict[str, Any], at: str) -> None:
    """Undo ``correction`` on ``claim`` (in place): wording, privacy fields, finality."""

    claim["claim_text"] = correction["text_before"]
    claim["entities"] = list(correction["entities_before"])
    if "scrub" in correction:
        for key in PRIVACY_FIELDS:
            claim.pop(key, None)
        claim.update(correction["scrub"]["privacy_before"])
    claim.pop(CORRECTION, None)
    if correction.get("by") == REPAIR or correction.get("after_repair"):
        claim[REPAIR_UNDONE] = {"at": at, "undid": "rewrite"}


def correct(claim: dict[str, Any], text: str, names: Iterable[str], at: str) -> None:
    """Give ``claim`` the owner's ``text`` and entity ``names`` (in place); ``at`` is when."""

    text, entities = text.strip(), clean_names(names)
    if not text:
        raise CorrectionRefused("The claim's text cannot be empty.")
    if claim.get(DROPPED):
        raise CorrectionRefused("The repair dropped this claim. Restore it first, then correct it.")
    if claim.get(REDACTIONS):
        raise CorrectionRefused(
            "This claim still has contact details waiting for a decision on the Privacy page. "
            "Decide there first, then correct the claim."
        )
    if text == claim.get("claim_text") and entities == list(claim.get("entities") or []):
        raise CorrectionRefused("Nothing to save: the text and the names are the same as now.")
    before = _before(claim)
    if (text, entities) == (before["text_before"], before["entities_before"]):
        _put_back(claim, before, at)
        return
    after_repair = before.get("by") == REPAIR or bool(before.get("after_repair"))
    claim["claim_text"], claim["entities"] = text, entities
    claim[CORRECTION] = {
        "at": at, "text_before": before["text_before"],
        "entities_before": list(before["entities_before"]), "by": OWNER,
        **({"after_repair": True} if after_repair else {}),
        **({"scrub": before["scrub"]} if "scrub" in before else {}),
    }


def repaired_wording(claim: dict[str, Any], text: str, names: Iterable[str]
                     ) -> tuple[str, list[str], list[dict[str, str]]]:
    """What a repair's rewrite makes of ``claim``: the text after step 3's scrub (contact
    details replaced by marks, the surrogate wording corrected; a detail the claim's text
    already shows is put back), the names as the rewrite gives them (a repair may add, replace
    and remove names) and the details still removed, in text order."""

    probe: dict[str, Any] = {"claim_text": text.strip()}
    scrub_claims([probe])
    removed = list(probe.get(REDACTIONS) or [])
    shown = claim.get("claim_text") or ""
    known = {i for i, item in enumerate(removed) if item["value"] in shown}
    new_text = restore_scrubbed_text(probe["claim_text"], removed, known)
    return new_text, clean_names(names), [item for i, item in enumerate(removed) if i not in known]


def repair(claim: dict[str, Any], text: str, names: Iterable[str], at: str,
           faults: Sequence[str], note: str) -> bool:
    """Give ``claim`` the repair's rewrite (in place); ``False`` when it changes nothing.

    The caller has checked that the repair may touch the claim (no hand correction, nothing
    pending on the Privacy page, not dropped, not undone)."""

    new_text, entities, removed = repaired_wording(claim, text, names)
    if not new_text:
        raise CorrectionRefused("The rewrite's text is empty.")
    if new_text == claim.get("claim_text") and entities == list(claim.get("entities") or []):
        return False
    before = _before(claim)
    scrub = before.get("scrub")
    if removed:
        privacy = (scrub or {}).get("privacy_before") or {
            key: claim[key] for key in PRIVACY_FIELDS if key in claim}
        scrub = {"text": new_text, "redactions": removed, "privacy_before": privacy}
        claim[REDACTIONS] = removed
    claim["claim_text"], claim["entities"] = new_text, entities
    claim[CORRECTION] = {
        "at": at, "text_before": before["text_before"],
        "entities_before": list(before["entities_before"]), "by": REPAIR,
        "faults": list(faults), "note": note, **({"scrub": scrub} if scrub else {}),
    }
    return True


def drop(claim: dict[str, Any], at: str, faults: Sequence[str], note: str) -> None:
    """Mark ``claim`` as dropped by the repair (in place); its text stays as it is."""

    claim[DROPPED] = {"at": at, "by": REPAIR, "faults": list(faults), "note": note}


def undo(claim: dict[str, Any], at: str) -> None:
    """Put back the wording the claim had before its first change (in place)."""

    correction = claim.get(CORRECTION)
    if not correction:
        raise CorrectionRefused("The claim's text was not corrected, so there is nothing to undo.")
    _put_back(claim, correction, at)


def restore(claim: dict[str, Any], at: str) -> None:
    """Bring back a claim the repair dropped (in place); no later repair touches it."""

    if not claim.get(DROPPED):
        raise CorrectionRefused("The claim was not dropped, so there is nothing to restore.")
    del claim[DROPPED]
    claim[REPAIR_UNDONE] = {"at": at, "undid": "drop"}


def correction_view(claim: dict[str, Any]) -> dict[str, Any]:
    """What the dialog needs after a save: the claim's wording now and its correction."""

    return {"claim_id": claim["claim_id"], "claim_text": claim.get("claim_text") or "",
            "entities": list(claim.get("entities") or []), "correction": claim.get(CORRECTION),
            "dropped": claim.get(DROPPED)}
