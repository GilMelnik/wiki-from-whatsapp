"""The supports of each claim on the Withheld page (task 111): the messages that support or
dispute a claim, their reactions with the counted ones marked, the line that makes up the card's
numbers, the chat around, a message no conversation holds, and the payload of a big entity.
Made-up conversations, people and claims; no model."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from step_1_threads_split.splitter import thread_record
from step_5_same_complaint.claim_records import load_claim_records
from tests.test_withheld_tool import Setup
from utils.config import section
from utils.json_io import read_json_file, write_json_file

CONTEXT = section("review")["withheld"]["context_messages"]


def message(n: int, sender: str, text: str, minute: int | None = None,
            reactions: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    minute = n if minute is None else minute
    out: dict[str, Any] = {"id": f"m{n}", "datetime": f"2024-03-01T10:{minute:02d}:00",
                           "sender": sender, "content": text}
    if reactions:
        out["reactions"] = reactions
    return out


def chat(count: int = 12) -> list[dict[str, Any]]:
    """A made-up conversation: m2 holds the complaint (Ben), reacted 👍 by Dan and Gal and 😮 by
    Eli; m6 is Gal disputing it; m8 is Hila's own complaint."""
    texts = {2: "הסוכנות לא החזירה את הפיקדון", 6: "לא נכון, לנו החזירו", 8: "גם לנו לא החזירו"}
    senders = {2: "Ben", 6: "Gal", 8: "Hila"}
    reactions = {2: [{"emoji": "👍", "senders": ["Dan", "Gal"]}, {"emoji": "😮", "senders": ["Eli"]}]}
    return [message(n, senders.get(n, "Avi"), texts.get(n, f"הודעה {n}"), reactions=reactions.get(n))
            for n in range(1, count + 1)]


def event(person: str, message_id: str, via: str = "message", date: str = "2024-03-01") -> dict:
    return {"person": person, "date": date, "via": via, "message_id": message_id}


class Supported(Setup):
    """The Withheld page's synthetic claims, with a conversation and an audit of our own: "a"
    rests on m2 (Ben wrote it, Dan and Gal reacted 👍; Gal later disputed it in m6), "b" on m8
    (Hila), "c" on a message no conversation holds."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        threads = [thread_record("t-1", chat())]
        write_json_file({"threads": threads, "metadata": {"format": section("threads")["format"]}},
                        root / "threads.json")
        claim_id = {r["short_id"]: r["claim_id"] for r in load_claim_records(self.sources)}
        audit = read_json_file(self.sources.audit)
        events = {
            "a": ([event("Ben", "m2"), event("Dan", "m2", "reaction"),
                   event("Gal", "m2", "reaction")], [event("Gal", "m6", date="2024-03-02")]),
            "b": ([event("Hila", "m8")], []),
            "c": ([event("Ido", "m-gone")], []),
        }
        for entry in audit["audit"]:
            for key, (supporters, opposers) in events.items():
                if entry["claim_id"] == claim_id[self.ids[key]]:
                    entry["supporters"], entry["opposers"] = supporters, opposers
        write_json_file(audit, self.sources.audit)

    def supports(self, *keys: str) -> dict[str, Any]:
        found = self.get("/supports", ids=[self.ids[key] for key in keys])
        return {key: found[self.ids[key]] for key in keys if self.ids[key] in found}


@pytest.fixture
def page(tmp_path: Path) -> Supported:
    return Supported(tmp_path)


def test_a_writer_and_reactors_and_the_one_who_changed_their_mind(page: Supported) -> None:
    a = page.supports("a")["a"]
    (m2,) = a["supporting"]
    assert (m2["id"], m2["sender"], m2["stated"]) == ("m2", "Ben", True)
    assert m2["content"] == "הסוכנות לא החזירה את הפיקדון"
    assert m2["reactions"] == [{"emoji": "👍", "count": 2, "counted": "support"},
                               {"emoji": "😮", "count": 1, "counted": None}]
    (m6,) = a["opposing"]
    assert (m6["id"], m6["sender"], m6["stated"]) == ("m6", "Gal", True)
    # Gal reacted 👍 first and disputed it later: an opposer, as the card counts
    assert a["line"] == {"supporters": 2, "wrote": 1, "reacted": [{"emoji": "👍", "people": 1}],
                         "opposers": 1, "opposers_wrote": 1, "opposers_reacted": []}
    assert a["missing"] == [] and a["thread_id"] == "t-1"


def test_the_line_agrees_with_the_card_on_every_claim(page: Supported) -> None:
    items = page.get("/withheld")["items"]
    found = page.get("/supports", ids=[row["short_id"] for row in items])
    assert set(found) == {row["short_id"] for row in items}
    for row in items:
        assert found[row["short_id"]]["line"]["supporters"] == row["supporter_count"]


def test_a_message_no_conversation_holds_is_said_plainly(page: Supported) -> None:
    c = page.supports("c")["c"]
    assert c["supporting"] == [] and c["missing"] == ["m-gone"]
    assert c["line"]["supporters"] == 1 and c["line"]["wrote"] == 1


def test_no_reactor_is_named_and_no_audit_field_leaves(page: Supported) -> None:
    served = json.dumps(page.supports("a", "b"), ensure_ascii=False)
    for private in ("Dan", "Eli", "senders", "person", "via", "phone"):
        assert private not in served


def test_the_chat_around_is_a_stretch_of_the_conversation_with_marks(page: Supported) -> None:
    around = page.get(f"/claims/{page.ids['a']}/around")
    ids = [m["id"] for m in around["messages"]]
    first, last = 2 - CONTEXT, 6 + CONTEXT
    assert ids == [f"m{n}" for n in range(max(first, 1), last + 1)]
    sides = {m["id"]: m["side"] for m in around["messages"]}
    assert sides["m2"] == "support" and sides["m6"] == "oppose" and sides["m4"] is None
    assert around["before"] == max(first - 1, 0) and around["after"] == 12 - last
    assert page.get(f"/claims/{page.ids['c']}/around")["messages"] == []
    assert page.client.get("/api/withheld/claims/g-00000000/around").status_code == 404


def test_the_summary_gives_the_cards_their_numbers(page: Supported) -> None:
    config = page.get("/summary")["config"]
    assert set(config) == {"supports_shown", "chat_cut"}


def test_the_supports_of_a_big_entity_stay_small(tmp_path: Path) -> None:
    """170 complaints about one entity, each by its own member, in one long conversation: the
    supports of all of them carry their own messages only, never the whole conversation."""
    more = {f"x{n}": (["e0001"], [100 + n]) for n in range(170)}
    page = Setup(tmp_path, more=more)
    records = {r["short_id"]: r for r in load_claim_records(page.sources)}
    messages = [message(n, f"Member {n}", f"תלונה מומצאת מספר {n} " * 4, minute=n % 60)
                for n in range(1, 2 * len(records) + 1)]
    write_json_file({"threads": [thread_record("t-big", messages)],
                     "metadata": {"format": section("threads")["format"]}}, tmp_path / "threads.json")
    audit = read_json_file(page.sources.audit)
    order = {r["claim_id"]: k for k, r in enumerate(records.values())}
    for entry in audit["audit"]:
        n = 2 * order[entry["claim_id"]] + 1
        entry["supporters"], entry["opposers"] = [event(f"Member {n}", f"m{n}")], []
    write_json_file(audit, page.sources.audit)
    response = page.client.get("/api/withheld/supports", params={"ids": list(records)})
    assert response.status_code == 200
    found = response.json()
    assert len(found) == len(records)
    assert sum(len(s["supporting"]) for s in found.values()) == len(records)
    size = len(response.content)
    assert size < 120_000, size  # about 400 bytes a claim
