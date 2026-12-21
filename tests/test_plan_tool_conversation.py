"""The Plan tool's claim dialog: one claim in its conversation (read only, synthetic data).

The claims, plan and assignments are those of ``test_plan_tool_assignments`` (step 7 run with
a fake classifier: claim 0 on agencies, claim 3 on no page, claim 5 on costs and agencies).
Here claims 0, 3 and 5 come from one made-up conversation of 30 messages; claim 0 rests on two
of its messages, one message opposes it, and one message it rests on now sits in another
conversation. Nothing here comes from real data.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from review_tool.tools.plan.conversation import EXCERPT, NO_THREADS
from step_1_threads_split.splitter import thread_record
from tests.plan_fixtures import short_id_of
from tests.test_plan_tool_assignments import AssignSetup
from utils.config import section
from utils.json_io import write_json_file

THREAD = "t-SECRET0"
OTHER_THREAD = "t-SECRET-elsewhere"
SENDERS = ("Avi", "Ben", "Gal")
# Claim number -> (the messages it rests on, the messages that oppose it).
EVIDENCE = {0: (["m12", "m14", "m40"], ["m20"]), 3: (["m02"], []), 5: (["m25"], [])}


def message(number: int) -> dict[str, Any]:
    hour, minute = divmod(number, 60)
    return {"id": f"m{number:02d}", "datetime": f"2024-03-01T{10 + hour:02d}:{minute:02d}:00",
            "sender": SENDERS[number % 3], "content": f"Made-up message number {number}."}


def threads_payload(*, with_thread: bool = True) -> dict[str, Any]:
    threads = [thread_record(THREAD, [message(n) for n in range(30)])] if with_thread else []
    threads.append(thread_record(OTHER_THREAD, [message(40)]))
    return {"threads": threads, "metadata": {"format": section("threads")["format"]}}


class ConversationSetup(AssignSetup):
    """Claims 0, 3 and 5 written from one conversation, with their evidence."""

    def __init__(self, root: Path, *, with_assignments: bool = True) -> None:
        super().__init__(root, with_assignments=with_assignments)
        path = self.sources.claims
        payload = json.loads(path.read_text(encoding="utf-8"))
        for number, claim in enumerate(payload["claims"]):
            supporting, opposing = EVIDENCE.get(number, ([], []))
            if number in EVIDENCE:
                claim["thread_id"] = THREAD
            claim.update(supporting_message_ids=supporting, opposing_message_ids=opposing)
        write_json_file(payload, path)
        self.threads = self.graph.node("threads").original

    def write_threads(self, **options: bool) -> None:
        write_json_file(threads_payload(**options), self.threads)

    def dialog(self, number: int, status: int = 200) -> dict[str, Any]:
        return self.get(f"/claims/{short_id_of(number)}/conversation", status)


@pytest.fixture
def setup(tmp_path: Path) -> ConversationSetup:
    made = ConversationSetup(tmp_path)
    made.write_threads()
    return made


def test_the_claim_its_conversation_and_where_its_siblings_went(setup: ConversationSetup) -> None:
    answer = setup.dialog(0)
    claim = answer["claim"]
    assert claim["short_id"] == short_id_of(0) and claim["thread_id"] == THREAD
    assert claim["claim_text"] == "Synthetic claim number 0 about topic 0."
    assert claim["supporting_message_ids"] == ["m12", "m14", "m40"]
    assert claim["opposing_message_ids"] == ["m20"]
    assert claim["entities"] == [] and claim["entity_names"] == []
    assert answer["row"]["pages"] == ["agencies"] and answer["row"]["manual"] is False
    conversation = answer["conversation"]
    assert answer["problem"] is None and conversation["thread_id"] == THREAD
    assert conversation["role"] == "current" and conversation["size"] == 30
    assert [m["id"] for m in conversation["messages"]] == [f"m{n:02d}" for n in range(30)]
    first = conversation["messages"][0]
    assert (first["sender"], first["datetime"]) == ("Avi", "2024-03-01T10:00:00")
    assert answer["elsewhere"] == [{"id": "m40", "thread_id": OTHER_THREAD}]
    siblings = {row["short_id"]: row for row in answer["siblings"]}
    assert list(siblings) == [short_id_of(3), short_id_of(5)]
    assert siblings[short_id_of(3)]["pages"] == []
    assert siblings[short_id_of(5)]["pages"] == ["costs", "agencies"]
    assert answer["excerpt"] == EXCERPT == {"long_messages": 20, "around_messages": 3}


def test_a_claim_alone_in_its_conversation_has_no_siblings(setup: ConversationSetup) -> None:
    answer = setup.dialog(1)
    assert answer["siblings"] == [] and answer["claim"]["supporting_message_ids"] == []
    # Its conversation is not in the made-up file.
    assert answer["conversation"] is None and "no longer in the conversations file" in answer["problem"]


def test_a_conversation_cut_anew_shows_where_the_messages_are_now(setup: ConversationSetup) -> None:
    setup.write_threads(with_thread=False)
    answer = setup.dialog(0)
    assert answer["conversation"] is None
    assert f"The conversation {THREAD} is no longer in the conversations file" in answer["problem"]
    assert answer["elsewhere"] == [
        {"id": "m12", "thread_id": None}, {"id": "m14", "thread_id": None},
        {"id": "m40", "thread_id": OTHER_THREAD}, {"id": "m20", "thread_id": None},
    ]
    assert [row["short_id"] for row in answer["siblings"]] == [short_id_of(3), short_id_of(5)]


def test_without_conversations_file_the_claim_still_shows(setup: ConversationSetup) -> None:
    setup.threads.unlink()
    answer = setup.dialog(0)
    assert (answer["conversation"], answer["problem"], answer["elsewhere"]) == (None, NO_THREADS, [])
    assert answer["claim"]["claim_text"] == "Synthetic claim number 0 about topic 0."


def test_before_the_assignment_step_the_rows_say_not_assigned(tmp_path: Path) -> None:
    setup = ConversationSetup(tmp_path, with_assignments=False)
    setup.write_threads()
    answer = setup.dialog(0)
    assert answer["row"]["record"] is False and "pages" not in answer["row"]
    assert [row["record"] for row in answer["siblings"]] == [False, False]
    assert answer["conversation"]["size"] == 30


def test_an_unknown_claim_is_404(setup: ConversationSetup) -> None:
    assert "There is no claim g-00000000" in setup.get("/claims/g-00000000/conversation", 404)["detail"]


def test_the_lists_do_not_read_the_conversations(setup: ConversationSetup) -> None:
    setup.threads.write_text("not json", encoding="utf-8")
    assert setup.get("/assignments/claims", scope="page", id="agencies")["total"] > 0
    assert setup.get("/plan")["assignments"]["exists"] is True
