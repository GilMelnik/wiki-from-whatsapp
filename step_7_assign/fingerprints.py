"""What step 7 remembers of each claim it read, and the one rule that says whether a re-run asks
a stored claim again (the owner's rule for an update: an older claim is asked again only when
its text changed; a change of its entity names alone leaves it where it is).

The assignments' ``metadata`` keeps two fingerprints per claim, keyed by short id:

- ``texts``: ``text_fingerprint``, the claim's text;
- ``inputs``: ``state_fingerprint``, what the classifier read (text and entity names,
  ``step_6_plan.coverage.claim_state``) when the claim was last new or its text last changed.

``input_fingerprint`` gives the fingerprint a run compares with the stored ``inputs`` entry:
the stored one itself while the text is the one stored in ``texts`` (so the claim is not asked
again), else the state of today. A file written before ``texts`` existed has no entry, so its
claims are compared by their state as before. The run (``step_7_assign.run``) and the Plan
tool's "what the next run does" (``review_tool.tools.plan.conversation``) both use it.
"""

from __future__ import annotations

from collections.abc import Mapping

from step_5_same_complaint.claim_records import Record
from step_6_plan.coverage import claim_state
from utils.reconcile import fingerprint


def text_fingerprint(claim: Record) -> str:
    """The fingerprint of the claim's text alone (``metadata.texts``)."""

    return fingerprint(claim["claim_text"])


def state_fingerprint(claim: Record) -> str:
    """The fingerprint of what the classifier reads of the claim: its text and entity names."""

    return fingerprint(claim_state(claim))


def input_fingerprint(claim: Record, inputs: Mapping[str, str], texts: Mapping[str, str]) -> str:
    """The fingerprint step 7 holds for ``claim`` given the stored ``metadata.inputs`` and
    ``metadata.texts``: the stored ``inputs`` entry when there is one and the stored ``texts``
    entry is the fingerprint of the claim's text today (only its entity names may have
    changed: the claim stays where it is), else ``state_fingerprint`` of today. A claim is
    asked again in full when this differs from its stored ``inputs`` entry."""

    short_id = claim["short_id"]
    stored = inputs.get(short_id)
    if stored is not None and texts.get(short_id) == text_fingerprint(claim):
        return stored
    return state_fingerprint(claim)
