"""What the same-complaint check released at the end of each run, update by update, and what
the last update changed in that (the Withheld tab's "Changed by the last update").

``same_complaint_changes.json`` (``SAME_COMPLAINT_CHANGES_PATH``) lives beside the check's
answers; nothing about it is written into them or into the owner's marks. Shape (the shared
``step_4_entities.changes.ChangeRecord``; one run per run of the check that wrote nothing
or something, ``--only`` slices included)::

    {"runs": [{"at": "<utc time of the run, information only>",
               "chat_until": "<YYYY-MM-DD: the date of the chat's latest message>",
               "released": [short_id],     # the check releases them
               "withheld": [short_id]}]}   # the rule withholds them and the check does not

``check_state`` computes what a run stores, from plain data (the claim records, their backers
and the check's answers), WITHOUT the owner's marks: a "keep withheld" or a hand release is
the owner's decision, not a change the update brought. Each run of the check appends the
state at its END; ``--estimate`` writes nothing, ``--rebuild`` only appends (the record of
before is kept). The state before an update is the last run of an older ``chat_until``
(``ChangeRecord.last_run_before``): a slice and the full run of one update never touch it.
Comparing the old answers with the new records instead would be wrong: a list whose
fingerprint changed counts as waiting, so everything it had released would look withheld.

``update_reasons`` says, per claim the rule withholds, why the last update changed it:
``new`` (it rests on a message the last update brought), ``released`` (an older claim that was
withheld before and the check releases now), ``withheld_again`` (an older claim the check
released before and that is withheld now: its group was dropped when its list was asked
again) or ``withheld`` (an older claim that was neither withheld nor released before, i.e.
published, and is withheld now). Without a run before the update only ``new`` is known.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from step_5_same_complaint.claim_records import Record
from step_5_same_complaint.release import Check, Marks
from step_4_entities.changes import ChangeRecord
from utils.config import section
from utils.paths import SAME_COMPLAINT_CHANGES_PATH

CHANGES_CONFIG = section("same_complaint")["update_changes"]
# What a run stores.
RELEASED = "released"
WITHHELD = "withheld"
# Why the last update changed a claim (``update_reasons``).
NEW = "new"
RELEASED_BY_UPDATE = "released"
WITHHELD_AGAIN = "withheld_again"
WITHHELD_BY_UPDATE = "withheld"


def check_state(records: Sequence[Record], backers: Mapping[str, frozenset[str]],
                answers: Mapping[str, Any]) -> dict[str, list[str]]:
    """What a run stores: ``{"released": [short_id], "withheld": [short_id]}`` (sorted), the
    claims the check releases and the ones the rule withholds that it does not release, from
    the claim records, their backers (``claim_backers``) and the check's answers, without the
    owner's marks."""

    check = Check(records, backers, answers, Marks())
    return {RELEASED: sorted(check.released), WITHHELD: sorted(check.withheld)}


class CheckRecord(ChangeRecord):
    """``same_complaint_changes.json``: the state at the end of the check's last runs."""

    def __init__(self, path: Path = SAME_COMPLAINT_CHANGES_PATH) -> None:
        super().__init__(path, CHANGES_CONFIG["keep_updates"], (RELEASED, WITHHELD))


def update_reasons(new: Collection[str], before: Mapping[str, Any] | None,
                   now: Mapping[str, Sequence[str]]) -> dict[str, str]:
    """``short_id -> why the last update changed it`` (see the module docstring) for the
    claims the rule withholds now: ``new`` for the short ids in ``new``; for an older claim, the
    change from ``before`` (the last run before the update, None when there is none) to ``now``
    (``check_state`` today)."""

    caught = {*now[RELEASED], *now[WITHHELD]}
    reasons = {short_id: NEW for short_id in new if short_id in caught}
    if before is None:
        return reasons
    was_released, was_withheld = set(before[RELEASED]), set(before[WITHHELD])
    for short_id in now[RELEASED]:
        if short_id in was_withheld:
            reasons.setdefault(short_id, RELEASED_BY_UPDATE)
    for short_id in now[WITHHELD]:
        if short_id in was_released:
            reasons.setdefault(short_id, WITHHELD_AGAIN)
        elif short_id not in was_withheld:
            reasons.setdefault(short_id, WITHHELD_BY_UPDATE)
    return reasons
