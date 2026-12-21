"""One claim in its conversation: what the Plan tool's "Conversation" dialog shows (read only).

``ClaimConversation(store, threads).answer(short_id)`` for one claim record (C6):

- ``claim``: the record's text, stance, dates and counts, the entity names as step 3 wrote them
  (``entities``, C3) and as step 4 filed them (``entity_names``), the ids of the messages it
  rests on (``supporting_message_ids``) and of those that oppose it (``opposing_message_ids``),
  ``claim_id`` / ``thread_id`` (they only open the conversation on this site), the
  ``correction`` (``_correction``: by hand or by the claim repair; ``None`` when the wording is
  step 3's), ``dropped`` (``_dropped``: the claim repair dropped it; such a claim is no claim
  record, it is found by its short id in the claims file and shown on no page) and
  ``privacy_pending`` (contact details still wait for a decision on the Privacy page: the claim
  cannot be corrected yet);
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
- ``excerpt``: how the dialog opens a long conversation (``plan.review.conversation``);
- ``next_run``: for a corrected claim, what the next runs do with it, worked out from the
  files (``None`` for a claim not corrected): ``assignment`` = ``asked`` (step 7 asks it in
  full: its text is not the one it last read), ``unchanged`` (only the names changed: step 7
  asks an older claim again only when its text changed, so it stays where it is; both by
  ``step_7_assign.fingerprints.input_fingerprint``), ``pinned`` (placed by hand: it stays)
  or ``no_assignments``; ``names_changed`` (its
  names differ from step 3's), ``entities_pending`` (step 4 has not read its wording yet),
  ``lonely_entities`` (the names of entities no other claim is filed under: step 4 removes
  them, with the owner's edits on them, when the new names leave them) and ``same_complaint``
  (for a negative claim: the names of its entities whose list the same-complaint check has no
  answer for, so nothing of that list is released until the check runs).

The claims file is read through the store (``PlanStore.raw_claims``) and the conversations
through the Conversations tool's own store, both only when a dialog asks. The Claims tool
(``review_tool.tools.claims``) serves the same answer and finds its search's rows through
``found`` (a claim the repair dropped too) and ``row``.
"""

from __future__ import annotations

from collections import Counter
from functools import cached_property
from typing import Any

from review_tool.stores import StoreHandle
from step_3_extract.corrections import CORRECTION, DROPPED
from review_tool.tools.plan.assignment_views import REVIEW_CONFIG
from review_tool.tools.plan.repaired import dropped_claims
from review_tool.tools.plan.store import ItemNotFound, PlanStore
from review_tool.tools.plan.views import claim_summary
from review_tool.tools.threads.operations import UnknownItem
from review_tool.tools.threads.store import OldFormat, ThreadsStore
from review_tool.tools.threads.views import ThreadViews
from step_4_entities.run import claim_fingerprint
from step_5_same_complaint.release import WAITING, Check
from step_5_same_complaint.withhold import WITHHOLD_CONFIG
from step_7_assign.fingerprints import input_fingerprint
from utils.json_io import read_json_if_present
from utils.paths import resolve_entities_path

EXCERPT = REVIEW_CONFIG["conversation"]
# The record fields the dialog shows besides the list row's (never ``by_month`` or people).
CLAIM_FIELDS = ("short_id", "claim_id", "thread_id", "claim_text", "stance", "first_date",
                "last_date", "supporter_count", "opposer_count", "entity_names")
WITHHOLD_STANCE = WITHHOLD_CONFIG["stance"]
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

    @cached_property
    def dropped(self) -> dict[str, dict[str, Any]]:
        """The claims the repair dropped, by short id (read once, on first use)."""

        return dropped_claims(self.store)

    def found(self, short_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        """The claim's record and its row as the claim lists show it (``ItemNotFound`` for an
        unknown short id). A claim the repair dropped is no record: it is shown from the
        claims file, on no page (``repair_dropped``)."""

        record = (self.store.claims or {}).get(short_id)
        if record is not None:
            return record, self.row(short_id)
        dropped = self.dropped.get(short_id)
        if dropped is None:
            raise ItemNotFound(f"There is no claim {short_id} (any more).")
        record = {**{key: dropped.get(key) for key in CLAIM_FIELDS}, "short_id": short_id,
                  "entity_names": [], "entity_ids": []}
        return record, {**claim_summary(record), "record": False, "repair_dropped": True}

    def answer(self, short_id: str) -> dict[str, Any]:
        records = self.store.claims or {}
        record, row = self.found(short_id)
        raw = self.store.raw_claims.get(record["claim_id"], {})
        claim = {
            **{key: record[key] for key in CLAIM_FIELDS},
            "entities": list(raw.get("entities") or []),
            "supporting_message_ids": _message_ids(raw, "supporting_message_ids"),
            "opposing_message_ids": _message_ids(raw, "opposing_message_ids"),
            "correction": raw.get(CORRECTION),
            "dropped": raw.get(DROPPED),
            "privacy_pending": bool(raw.get("_redactions")),
        }
        conversation, problem, elsewhere = self._conversation(claim)
        siblings = [self.row(other) for other, sibling in records.items()
                    if sibling["thread_id"] == record["thread_id"] and other != short_id]
        corrected = claim["correction"] and not claim["dropped"]
        return {"claim": claim, "row": row, "conversation": conversation,
                "problem": problem, "elsewhere": elsewhere, "siblings": siblings,
                "excerpt": EXCERPT,
                "next_run": self._next_run(record, raw) if corrected else None}

    def row(self, short_id: str) -> dict[str, Any]:
        """A claim record as the claim lists show it (without step 7's file only the claim)."""

        if self.view is not None:
            return self.view.row(short_id)
        return {**claim_summary(self.store.claims[short_id]), "record": False,
                "corrected": short_id in self.store.corrected,
                "repaired": short_id in self.store.repaired}

    # --- what the next runs do with a corrected claim ------------------------------

    def _next_run(self, record: dict[str, Any], raw: dict[str, Any]) -> dict[str, Any]:
        names_changed = list(raw.get("entities") or []) != raw[CORRECTION]["entities_before"]
        filed = Counter(e for other in self.store.claims.values() for e in other["entity_ids"])
        entities = zip(record["entity_ids"], record["entity_names"])
        return {
            "assignment": self._assignment(record),
            "names_changed": names_changed,
            "entities_pending": self._entities_pending(raw),
            "lonely_entities": [name for entity_id, name in entities
                                if names_changed and filed[entity_id] == 1],
            "same_complaint": self._waiting_lists(record),
        }

    def _assignment(self, record: dict[str, Any]) -> str:
        if self.view is None:
            return "no_assignments"
        stored = self.store.assignments.records.get(record["short_id"])
        if stored is not None and stored.get("manual"):
            return "pinned"
        metadata = self.store.assignments.data["metadata"]
        inputs, texts = metadata.get("inputs") or {}, metadata.get("texts") or {}
        read = inputs.get(record["short_id"])
        same = read == input_fingerprint(record, inputs, texts)
        return "unchanged" if stored is not None and same else "asked"

    def _entities_pending(self, raw: dict[str, Any]) -> bool:
        entities = read_json_if_present(self.store.sources.entities or resolve_entities_path()) or {}
        inputs = (entities.get("metadata") or {}).get("inputs") or {}
        return inputs.get(raw["claim_id"]) != claim_fingerprint(raw)

    def _waiting_lists(self, record: dict[str, Any]) -> list[str]:
        if record["stance"] != WITHHOLD_STANCE or not record["entity_ids"]:
            return []
        states = Check.load(list(self.store.claims.values()), self.store.sources).states
        return [name for entity_id, name in zip(record["entity_ids"], record["entity_names"])
                if states.get(entity_id) == WAITING]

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
