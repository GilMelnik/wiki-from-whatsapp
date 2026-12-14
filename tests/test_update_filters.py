""""Changed by the last update" in the Claims, Privacy and Conversations tabs: the claims and
the conversations that rest on, or hold, a message the last update brought. Synthetic claims,
conversations and update (``tests.last_update_support``)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.last_update_support import write_update
from tests.plan_fixtures import short_id_of
from tests.test_claims_tool import ClaimsSetup, found
from tests.test_pii_tool import EMAIL, PHONE, PHONE_EMAIL, PiiSetup, claims_payload, ids
from tests.threads_tool_support import ThreadsSetup
from utils.json_io import write_json_file

NOW = "2026-12-11"


# ------------------------------------------------------------------ Claims


@pytest.fixture
def claims(tmp_path: Path) -> ClaimsSetup:
    made = ClaimsSetup(tmp_path)
    made.write_threads()
    return made


def test_claims_of_the_last_update_are_listed_and_badged(claims: ClaimsSetup) -> None:
    assert claims.claims("/summary") == {"last_update": None}
    assert claims.search("", updated=True)["items"] == []
    write_update(claims.root / "update_state.json", "20261212-1000", ["m25", "m40"], NOW)
    assert claims.claims("/summary") == {"last_update": {"chat_until": NOW, "problem": None}}
    answer = claims.search("", updated=True)
    assert found(answer) == [short_id_of(0), short_id_of(5)] and answer["total"] == 2
    assert all(row["update"] == ["new"] for row in answer["items"])
    assert found(claims.search("topic 1", updated=True)) == [short_id_of(5)]
    # every list shows the badge, the filter or not; a search by ids is never narrowed
    rows = {row["short_id"]: row["update"] for row in claims.search("synthetic")["items"]}
    assert rows[short_id_of(5)] == ["new"] and rows[short_id_of(3)] == []
    by_id = claims.search(short_id_of(3), updated=True)
    assert found(by_id) == [short_id_of(3)] and by_id["items"][0]["update"] == []


# ------------------------------------------------------------------ Privacy


@pytest.fixture
def pii(tmp_path: Path) -> PiiSetup:
    payload = claims_payload()
    for claim in payload["claims"]:
        if claim["claim_id"] in (PHONE_EMAIL, EMAIL):
            claim["supporting_message_ids"] = ["N1"]
    setup = PiiSetup(tmp_path, with_claims=False)
    write_json_file(payload, setup.original)
    write_update(tmp_path / "update_state.json", "20261212-1000", ["N1"], NOW)
    return setup


def test_privacy_filter_keeps_the_queue_of_the_last_update(pii: PiiSetup) -> None:
    summary = pii.get("/summary")
    assert summary["last_update"] == {"chat_until": NOW, "problem": None} and summary["updated"] == 2
    page = pii.get("/claims", limit=10, updated=True)
    assert ids(page) == [PHONE_EMAIL, EMAIL] and page["total"] == 2
    assert {row["claim_id"]: row["update"] for row in pii.get("/claims", limit=10)["items"]} == {
        PHONE: [], PHONE_EMAIL: ["new"], EMAIL: ["new"]}
    queue = pii.get(f"/claims/{EMAIL}", updated=True)["queue"]
    assert (queue["position"], queue["prev_id"], queue["total"]) == (1, PHONE_EMAIL, 2)
    # a claim of no update has no place in that queue
    assert pii.get(f"/claims/{PHONE}", updated=True)["queue"]["position"] is None
    # deciding goes on to the next claim of the last update still to decide
    answer = pii.post(f"/claims/{PHONE_EMAIL}/decision", {"decision": "accept", "updated": True})
    assert answer["next_id"] == EMAIL and answer["claim"]["update"] == ["new"]
    answer = pii.post(f"/claims/{EMAIL}/decision", {"decision": "accept", "updated": True})
    assert answer["next_id"] == EMAIL  # none left of the update; the queue as a whole still has one


# ------------------------------------------------------------------ Conversations


@pytest.fixture
def threads(tmp_path: Path) -> ThreadsSetup:
    setup = ThreadsSetup(tmp_path)
    write_update(tmp_path / "update_state.json", "20261212-1000", ["a3", "c1"], NOW)
    return setup


def test_conversations_of_the_last_update_new_or_grown(threads: ThreadsSetup) -> None:
    summary = threads.get("/summary")
    assert summary["last_update"] == {"chat_until": NOW, "problem": None} and summary["updated"] == 2
    rows = {row["thread_id"]: (row["update"], row["update_count"])
            for row in threads.get("/threads")["items"]}
    assert rows == {"t-a1": (["new_messages"], 1), "t-b1": ([], 0), "t-c1": (["new"], 1)}
    listed = threads.get("/threads", updated=True)
    assert [row["thread_id"] for row in listed["items"]] == ["t-a1", "t-c1"]
    kept = threads.get("/threads", updated=True, keep=["t-b1"])["items"]
    assert [row["thread_id"] for row in kept] == ["t-a1", "t-b1", "t-c1"]


def test_an_open_conversation_marks_the_messages_of_the_last_update(threads: ThreadsSetup) -> None:
    (block,) = [b for b in threads.get("/view", thread="t-a1")["blocks"] if b["thread_id"] == "t-a1"]
    assert {m["id"]: m.get("in_last_update", False) for m in block["messages"]} == {
        "a1": False, "a2": False, "a3": True}


def test_without_an_update_no_conversation_is_listed_or_marked(tmp_path: Path) -> None:
    setup = ThreadsSetup(tmp_path)
    assert setup.get("/summary")["last_update"] is None
    assert setup.get("/threads", updated=True)["items"] == []
    view = setup.get("/view", thread="t-a1")
    assert not any("in_last_update" in m for b in view["blocks"] for m in b["messages"])


def test_a_missing_messages_file_keeps_the_tab_working_and_says_why(threads: ThreadsSetup) -> None:
    (threads.root / "20261212-1000_new_messages.json").unlink()
    summary = threads.get("/summary")
    assert summary["last_update"] == {
        "chat_until": None,
        "problem": "The last update's list of messages is missing: 20261212-1000_new_messages.json"}
    assert threads.get("/threads", updated=True)["items"] == []
    assert len(threads.get("/threads")["items"]) == 3
