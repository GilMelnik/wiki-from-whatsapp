"""What the last update of the chat brought: the one source every review tab's filter
"Changed by the last update" reads (the web app never repeats the rule).

An update is identified by the chat, never by a clock: by the date of the newest message it
brought (``chat_until``, shown as "The update of the chat until 11 Dec 2026"). The update
driver keeps the update in ``update_run/state.json`` (``update_run.state.UpdateState``:
``update.new_messages`` names its ``<stamp>_new_messages.json``, ``{"new": [message],
"changed": [message], "missing_ids", "metadata"}``). The messages of the last update are the
``new`` and ``changed`` ones of that file; their ids are the ids the claims carry
(``supporting_message_ids``) and the conversations hold.

The rule every tab applies: a thing is "from the last update" when it rests on a message the
last update brought. The state keeps the update after it is complete, until the next one
begins, so the filters keep showing it until then; while an update runs they show the one in
progress. With no update recorded (no state, or a state from before the first update) the
filters show nothing. The previous chat's last date is not kept by the state, so it is not
given.

The filter is an extra: a state or a messages file that is missing or cannot be read never
raises out of here (that would take every tab down). The tabs then filter nothing, and
``problem`` says plainly what is wrong (logged once per problem as a warning).
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from update_run.exports import message_time
from update_run.state import UpdateState
from utils.json_io import read_json_file
from utils.paths import UPDATE_STATE_PATH

logger = logging.getLogger(__name__)
# The problems already logged (each tab's handle reads the source; one warning is enough).
_WARNED: set[str] = set()


@dataclass(frozen=True)
class LatestUpdate:
    """The last update: ``chat_until`` (``YYYY-MM-DD``, None when no update is recorded), the
    ids of the messages it brought and, when they cannot be read, the ``problem`` (English, for
    the line under the filter; None normally)."""

    chat_until: str | None = None
    message_ids: frozenset[str] = frozenset()
    problem: str | None = None

    def brought(self, message_ids: Iterable[Any]) -> int:
        """How many of ``message_ids`` the last update brought."""

        return sum(1 for message_id in message_ids if str(message_id) in self.message_ids)

    def summary(self) -> dict[str, str | None] | None:
        """What a tab's summary says of it: ``{"chat_until", "problem"}``, or None with no
        update and no problem."""

        if not self.chat_until and not self.problem:
            return None
        return {"chat_until": self.chat_until, "problem": self.problem}


def _unread(problem: str) -> LatestUpdate:
    """No update to filter by, with ``problem`` (logged once)."""

    if problem not in _WARNED:
        _WARNED.add(problem)
        logger.warning(f"Changed by the last update: {problem}; the review tabs filter nothing")
    return LatestUpdate(problem=problem)


def latest_update(state_path: Path = UPDATE_STATE_PATH) -> LatestUpdate:
    """The last update the driver's state at ``state_path`` records (see the module docstring);
    a state or messages file that is missing or unreadable gives no update with its
    ``problem``, never an exception."""

    try:
        update = UpdateState.load(state_path).update or {}
    except (OSError, ValueError) as exc:
        return _unread(f"The update's state cannot be read: {state_path.name} ({exc})")
    if not update.get("new_messages"):
        return LatestUpdate()
    path = Path(update["new_messages"])
    if not path.is_file():
        return _unread(f"The last update's list of messages is missing: {path.name}")
    try:
        payload = read_json_file(path)
        messages = [*(payload.get("new") or []), *(payload.get("changed") or [])]
        if not messages:
            return LatestUpdate()
        # The newest message of the chat is the newest the update brought (only changed ones
        # when it brought no new message).
        newest = max(message_time(message) for message in payload.get("new") or messages)
        return LatestUpdate(newest.date().isoformat(),
                            frozenset(str(message["id"]) for message in messages))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return _unread(f"The last update's list of messages cannot be read: {path.name} ({exc})")
