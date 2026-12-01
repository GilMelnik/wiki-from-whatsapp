"""One claim in its conversation: what the Plan tool's "Conversation" dialog shows (read only).

``ClaimConversation(store, threads).answer(short_id)`` for one claim record (C6):

- ``claim``: the record's text, stance, dates and counts, the entity names as step 3 wrote them
  (``entities``, C3) and as step 4 filed them (``entity_names``), the ids of the messages it
  rests on (``supporting_message_ids``) and of those that oppose it (``opposing_message_ids``),
  ``claim_id`` / ``thread_id`` (they only open the conversation on this site);
- ``row``: where the claim is now, as the claim lists show it (``AssignmentView.row``);
  without step 7's file only the claim, with ``record: false``;
- ``conversation``: the conversation step 3 wrote the claim from, as the Conversations tool
  shows it (the ``current`` block of its thread view: every message in order with time,
  sender, quote, reactions, ``seq`` and ``reply_to``); ``None`` with ``problem`` (English)
  when it cannot be shown;
- ``elsewhere``: messages the claim rests on or that oppose it which the conversation no
  longer holds (the split was changed after step 3 ran): ``{id, thread_id}``, ``thread_id``
  ``None`` when the message is in no conversation;
- ``siblings``: the other claims step 3 wrote from the same conversation, in the claims file's
  order, as list rows (their text and where they are now);
- ``excerpt``: how the dialog opens a long conversation (``plan.review.conversation``).

The claims file is read through the store (``PlanStore.raw_claims``) and the conversations
through the Conversations tool's own store, both only when a dialog asks.
"""

from __future__ import annotations

from typing import Any

from review_tool.stores import StoreHandle
from review_tool.tools.plan.assignment_views import REVIEW_CONFIG
from review_tool.tools.plan.store import ItemNotFound, PlanStore
from review_tool.tools.plan.views import claim_summary
from review_tool.tools.threads.operations import UnknownItem
from review_tool.tools.threads.store import OldFormat, ThreadsStore
from review_tool.tools.threads.views import ThreadViews

EXCERPT = REVIEW_CONFIG["conversation"]
# The record fields the dialog shows besides the list row's (never ``by_month`` or people).
CLAIM_FIELDS = ("short_id", "claim_id", "thread_id", "claim_text", "stance", "first_date",
                "last_date", "supporter_count", "opposer_count", "entity_names")
NO_THREADS = ("There is no conversations file yet (step 1 has not run), so the conversation "
              "cannot be shown.")


def _message_ids(claim: dict[str, Any], key: str) -> list[str]:
    return [str(message_id) for message_id in claim.get(key) or []]


class ClaimConversation:
    """The dialog's answers over one load of the plan store and the conversations."""

    def __init__(self, store: PlanStore, threads: StoreHandle[ThreadsStore]) -> None:
        self.store = store
        self.threads = threads
        self.view = store.view if store.assignments.usable else None

    def answer(self, short_id: str) -> dict[str, Any]:
        records = self.store.claims or {}
        record = records.get(short_id)
        if record is None:
            raise ItemNotFound(f"There is no claim {short_id} (any more).")
        raw = self.store.raw_claims.get(record["claim_id"], {})
        claim = {
            **{key: record[key] for key in CLAIM_FIELDS},
            "entities": list(raw.get("entities") or []),
            "supporting_message_ids": _message_ids(raw, "supporting_message_ids"),
            "opposing_message_ids": _message_ids(raw, "opposing_message_ids"),
        }
        conversation, problem, elsewhere = self._conversation(claim)
        siblings = [self._row(other) for other, sibling in records.items()
                    if sibling["thread_id"] == record["thread_id"] and other != short_id]
        return {"claim": claim, "row": self._row(short_id), "conversation": conversation,
                "problem": problem, "elsewhere": elsewhere, "siblings": siblings,
                "excerpt": EXCERPT}

    def _row(self, short_id: str) -> dict[str, Any]:
        if self.view is not None:
            return self.view.row(short_id)
        return {**claim_summary(self.store.claims[short_id]), "record": False}

    def _conversation(self, claim: dict[str, Any]
                      ) -> tuple[dict[str, Any] | None, str | None, list[dict[str, Any]]]:
        """The claim's conversation block (or why there is none) and the claim's messages that
        are not in it."""

        thread_id = claim["thread_id"]
        try:
            views = self.threads.get().views
            blocks = views.thread_view(thread_id, (), (), None)["blocks"]
        except FileNotFoundError:
            return None, NO_THREADS, []
        except OldFormat as exc:
            return None, exc.args[0], []
        except UnknownItem:
            problem = (f"The conversation {thread_id} is no longer in the conversations file: "
                       "the split was changed after step 3 wrote this claim (step 3's next run "
                       "reads the changed conversations again).")
            return None, problem, self._elsewhere(views, claim, set())
        block = next(block for block in blocks if block["role"] == "current")
        held = {message["id"] for message in block["messages"]}
        return block, None, self._elsewhere(views, claim, held)

    @staticmethod
    def _elsewhere(views: ThreadViews, claim: dict[str, Any], held: set[str]
                   ) -> list[dict[str, Any]]:
        ids = [*claim["supporting_message_ids"], *claim["opposing_message_ids"]]
        return [{"id": message_id, "thread_id": views.chat.thread_of.get(message_id)}
                for message_id in dict.fromkeys(ids) if message_id not in held]
