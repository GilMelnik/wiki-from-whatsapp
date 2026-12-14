"""The PII review tool: endpoints, persistence to the edited file, reloads, locks (synthetic C3)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from review_tool.artifacts import GRAPH
from review_tool.tools.pii.tool import PiiTool
from review_tool.toolset import TOOL_SPECS
from step_3_extract.scrub import REDACTION_MARK, scrub_claims
from tests.review_tool_support import BASE_URL, build_app, build_graph, locked_elsewhere
from utils.json_io import write_json_file

SHORT_LOCK_TIMEOUT = 0.2
PHONE_EMAIL = "t-B1-00000002"  # phone first, then email: two marks of different kinds
PHONE = "t-A1-00000001"
EMAIL = "t-C1-00000003"
CLEAN = "t-A1-00000004"  # no PII: never a review item


def c3_claim(claim_id: str, text: str, *, first: str, supporters: int, **extra: Any) -> dict:
    return {
        "claim_id": claim_id,
        "thread_id": claim_id.rsplit("-", 1)[0],
        "claim_text": text,
        "entities": ["Alpha"],
        "stance": "factual",
        "supporting_message_ids": ["A1", "A2"],
        "opposing_message_ids": ["A3"],
        "first_date": first,
        "last_date": "2024-06-01",
        "supporter_count": supporters,
        "opposer_count": 1,
        "reaction_summary": [],
        **extra,
    }


def claims_payload() -> dict[str, Any]:
    claims = [
        c3_claim(PHONE, "סוכנות Alpha זמינה ב-050-1234567.", first="2024-03-01", supporters=2),
        c3_claim(
            PHONE_EMAIL,
            "חייגו 03-1234567 או כתבו אל info@alpha.example.",
            first="2024-01-01",
            supporters=5,
        ),
        c3_claim(EMAIL, "פרטים בכתובת desk@beta.example.", first="2024-02-01", supporters=1),
        c3_claim(CLEAN, "עורך דין מומלץ.", first="2024-01-15", supporters=9),
    ]
    scrub_claims(claims)
    return {"claims": claims, "metadata": {"claims_count": len(claims)}}


class PiiSetup:
    def __init__(self, root: Path, *, with_claims: bool = True) -> None:
        self.root = root
        self.graph = build_graph(root, optional_reads=True)
        node = self.graph.node("claims")
        self.original, self.edited = node.original, node.edited
        if with_claims:
            write_json_file(claims_payload(), self.original)
        self.client = self.new_client()

    def new_client(self) -> TestClient:
        """A fresh tool (new store handle) on the same files, as after a server restart."""
        tool = PiiTool(self.graph, update_state=self.root / "update_state.json",
                       lock_timeout=SHORT_LOCK_TIMEOUT)
        app = build_app(self.original.parent, specs=(tool.spec,), graph=self.graph)
        return TestClient(app, base_url=BASE_URL)

    def get(self, path: str, **params: Any) -> Any:
        response = self.client.get(f"/api/pii{path}", params=params)
        assert response.status_code == 200, response.text
        return response.json()

    def post(self, path: str, body: dict[str, Any] | None = None, status: int = 200) -> Any:
        response = self.client.post(f"/api/pii{path}", json=body)
        assert response.status_code == status, response.text
        return response.json()

    def edited_claims(self) -> dict[str, dict[str, Any]]:
        payload = json.loads(self.edited.read_text(encoding="utf-8"))
        return {claim["claim_id"]: claim for claim in payload["claims"]}


@pytest.fixture
def pii(tmp_path: Path) -> PiiSetup:
    return PiiSetup(tmp_path)


def ids(page: dict[str, Any]) -> list[str]:
    return [item["claim_id"] for item in page["items"]]


# ------------------------------------------------------------- registration


def test_tool_is_hosted_by_the_server() -> None:
    spec = next(spec for spec in TOOL_SPECS if spec.name == "pii")
    assert spec.reads == ("claims",) and spec.writes == ("claims",)
    assert GRAPH.node("claims").step == "step_3_extract"


def test_missing_claims_file_still_registers_and_is_reported(tmp_path: Path) -> None:
    pii = PiiSetup(tmp_path, with_claims=False)
    tools = pii.client.get("/api/tools").json()
    assert tools == [
        {
            "name": "pii",
            "title": "Privacy",
            "reads": ["claims"],
            "writes": ["claims"],
            "missing": ["claims"],
        }
    ]
    for path in ("/api/pii/summary", "/api/pii/claims?limit=10", f"/api/pii/claims/{PHONE}"):
        response = pii.client.get(path)
        assert response.status_code == 409 and "step_3_extract.run" in response.json()["detail"]
    write_json_file(claims_payload(), pii.original)  # step 3 ran: no restart needed
    assert pii.get("/summary")["review"]["pending"] == 3


# ------------------------------------------------------------------ reading


def test_summary_counts_the_review(pii: PiiSetup) -> None:
    assert pii.get("/summary") == {
        "file": "claims.json",
        "edited_exists": False,
        "claims_count": 4,
        "review": {"pending": 3, "accepted": 0, "restored": 0, "partial": 0, "total": 3},
        "pending_by_type": {"email": 2, "phone": 2},
        "last_update": None,
        "updated": 0,
    }


def test_list_is_in_sections_and_paged(pii: PiiSetup) -> None:
    page = pii.get("/claims", limit=2)
    assert ids(page) == [PHONE, PHONE_EMAIL] and page["total"] == 3 and page["offset"] == 0
    assert ids(pii.get("/claims", limit=2, offset=2)) == [EMAIL]
    pii.post(f"/claims/{PHONE}/decision", {"decision": "restore"})
    pii.post(f"/claims/{PHONE_EMAIL}/decision", {"decision": "accept"})
    # To decide first, then the removals kept, then the restored ones.
    rows = pii.get("/claims", limit=10)["items"]
    assert [(row["claim_id"], row["status"]) for row in rows] == [
        (EMAIL, "pending"), (PHONE_EMAIL, "accepted"), (PHONE, "restored")
    ]
    assert rows[1] == {
        "claim_id": PHONE_EMAIL,
        "text": f"חייגו {REDACTION_MARK} או כתבו אל {REDACTION_MARK}.",
        "status": "accepted",
        "redaction_counts": {"email": 1, "phone": 1},
        "update": [],
    }
    assert pii.client.get("/api/pii/claims", params={"limit": 0}).status_code == 422


def test_detail_pairs_each_mark_with_its_value(pii: PiiSetup) -> None:
    detail = pii.get(f"/claims/{PHONE_EMAIL}")
    claim = detail["claim"]
    assert [item["type"] for item in claim["redactions"]] == ["phone", "email"]
    assert claim["segments"] == [
        {"text": "חייגו "},
        {"mark": 0},
        {"text": " או כתבו אל "},
        {"mark": 1},
        {"text": "."},
    ]
    assert claim["marks_match"] is True and claim["can_undo"] is False
    assert claim["entities"] == ["Alpha"] and claim["first_date"] == "2024-01-01"
    assert detail["queue"] == {"position": 1, "total": 3, "prev_id": PHONE, "next_id": EMAIL}
    # Without the chat export and the entities there is nothing to show around it.
    assert claim["messages"] == [] and claim["context"] == {"chat": False, "entities": False}
    assert [item["owners"] for item in claim["redactions"]] == [[], []]


def test_detail_shows_the_messages_a_detail_came_from_and_whose_contact_it_is(
    pii: PiiSetup,
) -> None:
    export = [
        {"id": "A1", "date": "01/03/2024", "time": "10:00", "sender": {"user_name": "Dana"},
         "text": "Call them on 03 123 4567"},
        {"id": "A2", "date": "01/03/2024", "time": "10:05", "sender": {"user_name": "Noa"},
         "text": "Thanks! Or mail INFO@alpha.example"},
        {"id": "A3", "date": "01/03/2024", "time": "10:07", "sender": {"user_name": "Lior"},
         "text": "I would not"},
    ]
    pii.root.joinpath("export.json").write_text(json.dumps(export), encoding="utf-8")
    entities = {"entities": [
        {"entity_id": "e0001", "canonical_name": "Alpha", "contacts": {"phone": ["+972-3-1234567"]},
         "contacts_uncertain": {"email": ["info@alpha.example"]}},
        {"entity_id": "e0002", "canonical_name": "Beta", "contacts_rejected": {"phone": ["031234567"]}},
    ]}
    write_json_file(entities, pii.root / "entities.json")
    claim = pii.get(f"/claims/{PHONE_EMAIL}")["claim"]
    assert claim["context"] == {"chat": True, "entities": True}
    shown = [(m["id"], m["sender"], m["side"], m["holds"]) for m in claim["messages"]]
    assert shown == [("A1", "Dana", "supporting", [0]), ("A2", "Noa", "supporting", [1]),
                     ("A3", "Lior", "opposing", [])]
    assert claim["messages"][0]["datetime"] == "2024-03-01T10:00:00"
    phone, email = claim["redactions"]
    assert [(o["entity_id"], o["how"]) for o in phone["owners"]] == [("e0001", "contact"), ("e0002", "rejected")]
    assert email["owners"] == [{"entity_id": "e0001", "canonical_name": "Alpha", "how": "uncertain"}]


@pytest.mark.parametrize("claim_id", ["t-Z9-ffffffff", CLEAN])
def test_unknown_or_clean_claim_is_404(pii: PiiSetup, claim_id: str) -> None:
    assert pii.client.get(f"/api/pii/claims/{claim_id}").status_code == 404
    pii.post(f"/claims/{claim_id}/decision", {"decision": "accept"}, status=404)
    pii.post(f"/claims/{claim_id}/undo", status=404)


# ---------------------------------------------------------------- decisions


def test_accept_is_saved_to_the_edited_file_only_and_survives_a_restart(pii: PiiSetup) -> None:
    original_bytes = pii.original.read_bytes()
    result = pii.post(f"/claims/{PHONE}/decision", {"decision": "accept"})
    assert result["claim"]["status"] == "accepted" and result["next_id"] == PHONE_EMAIL
    assert result["summary"]["review"]["accepted"] == 1 and result["summary"]["edited_exists"]
    assert pii.original.read_bytes() == original_bytes
    saved = pii.edited_claims()
    assert saved[PHONE]["_pii_review"] == "accepted" and "_redactions" not in saved[PHONE]
    assert REDACTION_MARK in saved[PHONE]["claim_text"] and saved[PHONE]["_pii_reviewed_at"]
    assert saved[CLEAN] == claims_payload()["claims"][3]  # untouched claims stay as they were
    metadata = json.loads(pii.edited.read_text(encoding="utf-8"))["metadata"]
    assert metadata["edited_by"] == "pii_reviewer" and metadata["pii_review"]["pending"] == 2

    pii.client = pii.new_client()
    assert pii.get("/summary")["file"] == "claims_edited.json"
    reviewed = pii.get(f"/claims/{PHONE}")["claim"]
    assert reviewed["status"] == "accepted" and reviewed["can_undo"] is True
    assert reviewed["redactions"] == [
        {"type": "phone", "value": "050-1234567", "in_text": False, "owners": []}
    ]
    assert ids(pii.get("/claims", limit=10)) == [PHONE_EMAIL, EMAIL, PHONE]


def test_restore_puts_every_value_back_in_its_own_place(pii: PiiSetup) -> None:
    result = pii.post(f"/claims/{PHONE_EMAIL}/decision", {"decision": "restore"})
    text = "חייגו 03-1234567 או כתבו אל info@alpha.example."
    assert result["claim"]["status"] == "restored" and result["claim"]["text"] == text
    assert pii.edited_claims()[PHONE_EMAIL]["claim_text"] == text
    assert all(item["in_text"] for item in result["claim"]["redactions"])


def test_restore_some_values_is_a_partial_decision(pii: PiiSetup) -> None:
    result = pii.post(f"/claims/{PHONE_EMAIL}/decision", {"decision": "restore", "restore": [1]})
    assert result["claim"]["status"] == "partial"
    assert pii.edited_claims()[PHONE_EMAIL]["claim_text"] == (
        f"חייגו {REDACTION_MARK} או כתבו אל info@alpha.example."
    )
    assert pii.get("/summary")["review"]["partial"] == 1


def test_decisions_that_do_not_fit_are_409(pii: PiiSetup) -> None:
    for bad in ([], [2], [-1]):
        pii.post(f"/claims/{PHONE_EMAIL}/decision", {"decision": "restore", "restore": bad}, 409)
    pii.post(f"/claims/{PHONE}/undo", status=409)  # nothing decided yet
    pii.post(f"/claims/{PHONE}/decision", {"decision": "accept"})
    detail = pii.post(f"/claims/{PHONE}/decision", {"decision": "restore"}, status=409)["detail"]
    assert "undo it first" in detail
    pii.post(f"/claims/{EMAIL}/decision", {"decision": "maybe"}, status=422)


def test_restore_is_refused_when_marks_and_redactions_disagree(pii: PiiSetup) -> None:
    payload = claims_payload()
    payload["claims"][0]["claim_text"] += f" {REDACTION_MARK}"  # a mark with no value
    write_json_file(payload, pii.original)
    assert pii.get(f"/claims/{PHONE}")["claim"]["marks_match"] is False
    pii.post(f"/claims/{PHONE}/decision", {"decision": "restore"}, status=409)
    pii.post(f"/claims/{PHONE}/decision", {"decision": "accept"})


def test_undo_makes_the_claim_pending_again(pii: PiiSetup) -> None:
    pii.post(f"/claims/{PHONE_EMAIL}/decision", {"decision": "restore"})
    result = pii.post(f"/claims/{PHONE_EMAIL}/undo")
    assert result["claim"]["status"] == "pending" and result["summary"]["review"]["pending"] == 3
    saved = pii.edited_claims()[PHONE_EMAIL]
    assert saved == claims_payload()["claims"][1]


def test_next_claim_is_the_next_one_still_to_decide(pii: PiiSetup) -> None:
    assert pii.post(f"/claims/{PHONE_EMAIL}/decision", {"decision": "accept"})["next_id"] == EMAIL
    # The last one to decide in id order: back to the first one left.
    assert pii.post(f"/claims/{EMAIL}/decision", {"decision": "accept"})["next_id"] == PHONE
    # Nothing left to decide: the decided claim stays shown.
    assert pii.post(f"/claims/{PHONE}/decision", {"decision": "accept"})["next_id"] == PHONE


# ------------------------------------------------- files changing underneath


def test_a_step_rerun_is_picked_up_before_the_next_decision(pii: PiiSetup) -> None:
    pii.post(f"/claims/{PHONE}/decision", {"decision": "accept"})
    rerun = json.loads(pii.edited.read_text(encoding="utf-8"))  # step 3 rewrites both files
    rerun["claims"] = [c for c in rerun["claims"] if c["claim_id"] != EMAIL]
    rerun["claims"].append(c3_claim("t-D1-00000005", "new", first="2024-07-01", supporters=1))
    rerun["claims"][-1]["_redactions"] = [{"type": "phone", "value": "*5400"}]
    rerun["claims"][-1]["claim_text"] = f"מוקד {REDACTION_MARK}"
    write_json_file(rerun, pii.original)
    write_json_file(rerun, pii.edited)

    pii.post(f"/claims/{EMAIL}/decision", {"decision": "accept"}, status=404)
    assert pii.get("/summary")["review"] == {
        "pending": 2, "accepted": 1, "restored": 0, "partial": 0, "total": 3
    }
    pii.post("/claims/t-D1-00000005/decision", {"decision": "restore"})
    saved = pii.edited_claims()
    assert EMAIL not in saved and saved["t-D1-00000005"]["claim_text"] == "מוקד *5400"
    assert saved[PHONE]["_pii_review"] == "accepted"


def test_a_locked_claims_file_is_423_and_reads_still_work(pii: PiiSetup) -> None:
    with locked_elsewhere(pii.original):
        response = pii.client.post(f"/api/pii/claims/{PHONE}/decision", json={"decision": "accept"})
        detail = response.json()["detail"]
        assert response.status_code == 423 and "being written by another process" in detail
        assert pii.get("/summary")["review"]["pending"] == 3
    assert not pii.edited.exists()
    pii.post(f"/claims/{PHONE}/decision", {"decision": "accept"})
