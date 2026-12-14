"""What supports a claim, as the Withheld page shows it on each claim card (task 111; the
owner's request of 2026-12-14: "On the withheld tab main panel, I want to see the supports").

From step 3's private audit (who backed or disputed the claim: ``{person, date, via,
message_id}`` events, ``via`` ``message`` for a writer, ``reaction`` for a reactor) and the
conversations (``review_tool.tools.threads``, the Conversations tab's own message records,
``ThreadViews.message``), per claim:

- ``supporting`` / ``opposing``: the messages the supporters' (opposers') events name, once each,
  in chat order: ``{id, datetime, sender, content, quote, seq, thread_id, stated, reactions}``.
  ``stated``: an author of that side wrote it (the claim rests on what they said);
  ``reactions``: ``[{emoji, count, counted}]`` (no reactor is named), ``counted`` ``support`` /
  ``oppose`` when the audit counted that emoji's reactors on this message for that side, else
  ``null``.
- ``line``: how the card's numbers are made, by step 5's own rule (``claim_records.latest_sides``:
  a person counts once, on the side of their latest event, the opposing side on the same date),
  so ``supporters`` always equals the record's ``supporter_count`` and ``opposers`` its
  ``opposer_count``: ``{supporters, wrote, reacted: [{emoji, people}], opposers,
  opposers_wrote, opposers_reacted: [{emoji, people}]}``; a person who wrote and reacted counts
  as a writer; a reactor whose message is in no conversation reacted with ``emoji`` ``""``.
- ``missing``: the ids of the messages the events name that no conversation holds now (the
  split changed after step 3), with ``thread_id`` the conversation of the first message shown.

``around(claim, views, context)``: the claim's conversation from ``context`` messages before
its first supporting (or opposing) message to ``context`` after its last, each message with
``side`` (``support``, ``oppose`` or ``null``). Senders are shown as the Conversations tab shows
them and nothing more: no phone number, no other field of the audit, no reactor's name.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

from review_tool.tools.threads.views import ThreadViews
from step_5_same_complaint.claim_records import audit_events, latest_sides
from utils.threads_io import person_key

SIDES = (("supporters", "support"), ("opposers", "oppose"))
SHOWN_KEYS = ("id", "datetime", "sender", "content", "quote", "seq", "thread_id")


def _reacted_with(message: Mapping[str, Any] | None, person: str) -> list[str]:
    """The emojis ``person`` reacted with on ``message`` (none when it is not known)."""

    return [reaction.get("emoji") or "" for reaction in (message or {}).get("reactions") or []
            if person in {person_key(sender) for sender in reaction.get("senders") or []}]


class ClaimSupports:
    """The supports of one claim (see the module docstring) from its audit record and the
    conversations' views (``None``: no conversations to show, so every message is missing)."""

    def __init__(self, audit_record: Mapping[str, Any], views: ThreadViews | None) -> None:
        self.record = audit_record
        self.views = views
        self.messages: Mapping[str, dict[str, Any]] = views.chat.messages if views else {}
        self.events = {side: list(audit_record.get(key) or []) for key, side in SIDES}

    def _counted(self, message_id: str) -> dict[str, str]:
        """``emoji -> side`` of the reactions the audit counted on ``message_id``."""

        message = self.messages.get(message_id)
        counted: dict[str, str] = {}
        for side, events in self.events.items():
            for event in events:
                if event.get("via") == "reaction" and event.get("message_id") == message_id:
                    for emoji in _reacted_with(message, str(event.get("person") or "")):
                        counted.setdefault(emoji, side)
        return counted

    def _messages(self, side: str) -> list[dict[str, Any]]:
        """The shown messages one side's events name, in chat order."""

        stated = {event["message_id"] for event in self.events[side] if event.get("via") == "message"}
        ids = {str(event.get("message_id")) for event in self.events[side]}
        if self.views is None:
            return []
        chat = self.views.chat
        held = sorted((i for i in ids if i in self.messages), key=chat.seq.__getitem__)
        shown = []
        for message_id in held:
            full = self.views.message(self.messages[message_id])
            counted = self._counted(message_id)
            reactions = [{"emoji": reaction.get("emoji") or "",
                          "count": len([s for s in reaction.get("senders") or [] if s]),
                          "counted": counted.get(reaction.get("emoji") or "")}
                         for reaction in full.get("reactions") or []]
            shown.append({**{key: full.get(key) for key in SHOWN_KEYS},
                          "stated": message_id in stated, "reactions": reactions})
        return shown

    def _people(self, side: str, people: Iterable[str]) -> tuple[int, list[dict[str, Any]]]:
        """How many of ``people`` wrote a message of ``side`` and, of the others, how many reacted
        with each emoji (the first emoji each reacted with)."""

        wrote, reacted = 0, Counter[str]()
        for person in people:
            own = [event for event in self.events[side] if event.get("person") == person]
            if any(event.get("via") == "message" for event in own):
                wrote += 1
                continue
            emojis = [emoji for event in own
                      for emoji in _reacted_with(self.messages.get(str(event.get("message_id"))),
                                                 person)]
            reacted[emojis[0] if emojis else ""] += 1
        return wrote, [{"emoji": emoji, "people": count} for emoji, count in reacted.most_common()]

    def line(self) -> dict[str, Any]:
        """How the card's numbers are made (see the module docstring)."""

        sides = latest_sides(audit_events(self.record))
        supporters = [person for person, opposer in sides.items() if not opposer]
        opposers = [person for person, opposer in sides.items() if opposer]
        wrote, reacted = self._people("support", supporters)
        opposers_wrote, opposers_reacted = self._people("oppose", opposers)
        return {"supporters": len(supporters), "wrote": wrote, "reacted": reacted,
                "opposers": len(opposers), "opposers_wrote": opposers_wrote,
                "opposers_reacted": opposers_reacted}

    def view(self, short_id: str) -> dict[str, Any]:
        named = {str(event.get("message_id")) for events in self.events.values()
                 for event in events}
        supporting, opposing = self._messages("support"), self._messages("oppose")
        first = (supporting or opposing or [{}])[0]
        return {"short_id": short_id, "thread_id": first.get("thread_id"),
                "line": self.line(), "supporting": supporting, "opposing": opposing,
                "missing": sorted(i for i in named if i not in self.messages)}

    def around(self, context: int) -> dict[str, Any]:
        """The stretch of the claim's conversation around its messages (see the module
        docstring); an empty stretch when none of them is in a conversation."""

        sides = {str(event.get("message_id")): side for side in ("oppose", "support")
                 for event in self.events[side]}
        held = [i for i in sides if i in self.messages]
        if self.views is None or not held:
            return {"thread_id": None, "messages": [], "before": 0, "after": 0}
        chat = self.views.chat
        first = min(held, key=chat.seq.__getitem__)
        thread = self.views.thread(chat.thread_of[first])
        ids = [message["id"] for message in thread["messages"]]
        places = [ids.index(i) for i in held if chat.thread_of.get(i) == thread["thread_id"]]
        start, end = max(min(places) - context, 0), min(max(places) + context, len(ids) - 1)
        messages = []
        for message in thread["messages"][start:end + 1]:
            full = self.views.message(message)
            messages.append({**{key: full.get(key) for key in SHOWN_KEYS},
                             "reactions": [{"emoji": r.get("emoji") or "",
                                            "count": len([s for s in r.get("senders") or [] if s])}
                                           for r in full.get("reactions") or []],
                             "side": sides.get(message["id"])})
        return {"thread_id": thread["thread_id"], "messages": messages,
                "before": start, "after": len(ids) - 1 - end}
