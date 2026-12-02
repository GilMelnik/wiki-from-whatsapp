"""Correcting a claim's wording by hand: its text and the entity names it gives (C3).

The owner corrects a claim from the Plan tool's claim dialog when step 3 wrote it poorly (it
does not say what its conversation was about) or wrongly (it names another body than the
message does). The Privacy tool's store writes it (``PiiReviewStore.correct`` / ``undo_correction``):
the claims file has one writer, and only the edited file (``claims_edited.json``) changes.

A corrected claim gets ``claim_text`` and ``entities`` (one name per entry, trimmed, empty and
repeated names dropped) and the review field ``_correction``:
``{"at": ISO-8601 UTC, "text_before": str, "entities_before": [str]}``: what step 3 wrote, as the
owner had it before any correction (a second correction keeps it). ``claim_id`` never changes
(C3: it is built from the text as extracted), so every reference to the claim stays. Undo puts
both values back and removes the field; a correction back to exactly those values is the same
as an undo.

Refused (``CorrectionRefused``, English): an empty text, a correction that changes nothing, and
a claim with contact details still waiting for a decision on the Privacy page (``_redactions``).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

CORRECTION = "_correction"


class CorrectionRefused(ValueError):
    """A correction (or undo) that cannot be made; ``args[0]`` is English for the owner."""


def clean_names(names: Iterable[str]) -> list[str]:
    """The entity names as step 3 lists them: trimmed, without empty or repeated ones."""

    return list(dict.fromkeys(name.strip() for name in names if name.strip()))


def correct(claim: dict[str, Any], text: str, names: Iterable[str], at: str) -> None:
    """Give ``claim`` the corrected ``text`` and entity ``names`` (in place); ``at`` is when."""

    text, entities = text.strip(), clean_names(names)
    if not text:
        raise CorrectionRefused("The claim's text cannot be empty.")
    if claim.get("_redactions"):
        raise CorrectionRefused(
            "This claim still has contact details waiting for a decision on the Privacy page. "
            "Decide there first, then correct the claim."
        )
    if text == claim.get("claim_text") and entities == list(claim.get("entities") or []):
        raise CorrectionRefused("Nothing to save: the text and the names are the same as now.")
    before = claim.get(CORRECTION) or {
        "text_before": claim.get("claim_text") or "",
        "entities_before": list(claim.get("entities") or []),
    }
    claim["claim_text"], claim["entities"] = text, entities
    if (text, entities) == (before["text_before"], before["entities_before"]):
        claim.pop(CORRECTION, None)
        return
    claim[CORRECTION] = {"at": at, "text_before": before["text_before"],
                         "entities_before": list(before["entities_before"])}


def undo(claim: dict[str, Any]) -> None:
    """Put back the text and names the claim had before its first correction (in place)."""

    correction = claim.get(CORRECTION)
    if not correction:
        raise CorrectionRefused("The claim's text was not corrected, so there is nothing to undo.")
    claim["claim_text"] = correction["text_before"]
    claim["entities"] = list(correction["entities_before"])
    del claim[CORRECTION]


def correction_view(claim: dict[str, Any]) -> dict[str, Any]:
    """What the dialog needs after a save: the claim's wording now and its correction."""

    return {"claim_id": claim["claim_id"], "claim_text": claim.get("claim_text") or "",
            "entities": list(claim.get("entities") or []), "correction": claim.get(CORRECTION)}
