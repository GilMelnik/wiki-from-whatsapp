"""A synthetic update driver's state for the tests of "Changed by the last update": the state
file (``update_run.state``) and the update's ``<stamp>_new_messages.json``, written the way the
driver writes them. Message ids and texts are made up."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from update_run.state import UpdateState
from utils.json_io import write_json_file


def update_message(message_id: str, day: str) -> dict[str, Any]:
    """A message of an export on ``day`` (``YYYY-MM-DD``), in the export's own date format."""

    year, month, of_month = day.split("-")
    return {"id": message_id, "date": f"{of_month}/{month}/{year}", "time": "21:30",
            "sender": {"user_name": "A", "phone": "0"}, "text": f"text {message_id}",
            "quote": None, "reactions": []}


def write_update(state: Path, stamp: str, new: Sequence[str], day: str, *,
                 changed: Sequence[str] = (), completed: bool = True) -> Path:
    """Record in ``state`` an update ``stamp`` that brought the messages ``new`` (the newest on
    ``day``) and ``changed`` (a day before), as the driver begins one (the one recorded before,
    which must be completed, goes to the history); returns its messages file."""

    messages = state.parent / f"{stamp}_new_messages.json"
    earlier = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
    write_json_file({"metadata": {"warning": "synthetic"},
                     "new": [update_message(m, day) for m in new],
                     "changed": [update_message(m, earlier) for m in changed],
                     "missing_ids": []}, messages)
    record = UpdateState.load(state)
    record.data.setdefault("last_export", "export.json")
    record.begin({"stamp": stamp, "new_messages": str(messages)})
    if completed:
        record.finish()
    record.save()
    return messages
