"""The Claims tool: claims found by their short ids or their text, each in its conversation
(read only). The claims, plan, assignments and conversation are those of
``test_plan_tool_conversation`` (claims 0, 3 and 5 from one made-up conversation); the tool is
served next to the Plan tool on the same store handles, as the server does. Synthetic data only.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from review_tool.tools.claims.search import short_ids_in
from review_tool.tools.claims.tool import ClaimsTool
from review_tool.tools.plan.tool import PlanTool
from review_tool.tools.threads.gold_windows import GoldWindows
from review_tool.tools.threads.tool import threads_handle
from review_tool.toolset import TOOL_SPECS
from tests.claim_fixtures import claim_record
from tests.plan_fixtures import short_id_of
from tests.review_tool_support import BASE_URL, build_app
from tests.test_plan_tool import SHORT_LOCK_TIMEOUT
from tests.test_plan_tool_conversation import THREAD, ConversationSetup
from tests.test_plan_tool_repaired import repair_file


class ClaimsSetup(ConversationSetup):
    """The Plan and the Claims tools on one plan store and one conversations store."""

    def new_client(self) -> TestClient:
        threads = threads_handle(self.graph, GoldWindows.from_config())
        plan = PlanTool(self.graph, coverage_path=self.coverage, audit_path=self.sources.audit,
                        decisions_path=self.root / "entity_tag_decisions.json",
                        threads=threads, update_state=self.root / "update_state.json",
                        lock_timeout=SHORT_LOCK_TIMEOUT)
        claims = ClaimsTool(plan.store_handle, threads, self.root / "update_state.json")
        app = build_app(self.root, specs=(plan.spec, claims.spec), graph=self.graph)
        return TestClient(app, base_url=BASE_URL)

    def claims(self, path: str, status: int = 200, **params: Any) -> Any:
        response = self.client.get(f"/api/claims{path}", params=params)
        assert response.status_code == status, response.text
        return response.json()

    def search(self, q: str, **params: Any) -> dict[str, Any]:
        return self.claims("/search", q=q, **params)


@pytest.fixture
def setup(tmp_path: Path) -> ClaimsSetup:
    made = ClaimsSetup(tmp_path)
    made.write_threads()
    return made


def found(answer: dict[str, Any]) -> list[str]:
    return [row["short_id"] for row in answer["items"]]


def test_the_tool_is_hosted_last_and_writes_nothing() -> None:
    spec = TOOL_SPECS[-1]
    assert (spec.name, spec.title) == ("claims", "Claims")
    assert spec.reads == ("claims", "entities", "plan", "threads") and spec.writes == ()


def test_short_ids_in_every_accepted_form() -> None:
    first, second = short_id_of(0), short_id_of(5)
    bare = first.removeprefix("g-")
    assert short_ids_in(first) == [first]
    assert short_ids_in(f"  {bare.upper()}\n") == [first]
    assert short_ids_in(f"{first}, {second}\n{first};`{bare}`") == [first, second]
    assert short_ids_in(f"({first}) and {second}") is None  # a word: a text search
    assert short_ids_in("   ") is None and short_ids_in("g-123") is None


def test_one_id_finds_its_claim_with_where_it_is(setup: ClaimsSetup) -> None:
    answer = setup.search(f" {short_id_of(5).removeprefix('g-')} ")
    assert answer["by_id"] is True and answer["missing"] == [] and answer["total"] == 1
    (row,) = answer["items"]
    assert row["short_id"] == short_id_of(5) and row["pages"] == ["costs", "agencies"]
    assert row["claim_text"] == "Synthetic claim number 5 about topic 1."


def test_several_ids_in_their_order_and_the_unknown_ones_listed(setup: ClaimsSetup) -> None:
    answer = setup.search(f"{short_id_of(3)},\ng-00000000 {short_id_of(0)}")
    assert found(answer) == [short_id_of(3), short_id_of(0)]
    assert answer["missing"] == ["g-00000000"] and answer["total"] == 2


def test_a_dropped_claim_is_found_by_its_id_and_opens(setup: ClaimsSetup) -> None:
    repair_file(setup.sources.claims, {}, {claim_record(3)["claim_id"]: ["dated"]})
    (row,) = setup.search(short_id_of(3))["items"]
    assert row["repair_dropped"] is True and row["record"] is False
    assert row["claim_text"] == "Synthetic claim number 3 about topic 3."
    answer = setup.claims(f"/claims/{short_id_of(3)}/conversation")
    assert answer["claim"]["dropped"]["faults"] == ["dated"]
    assert answer["conversation"]["thread_id"] == THREAD
    # Not a claim record any more: the text search leaves it out.
    assert short_id_of(3) not in found(setup.search("topic 3"))


def test_text_searches_the_text_and_the_entity_names_a_page_at_a_time(setup: ClaimsSetup) -> None:
    answer = setup.search("TOPIC 1")
    assert answer["by_id"] is False and answer["missing"] == []
    assert found(answer) == [short_id_of(n) for n in (1, 5, 9)] and answer["total"] == 3
    assert found(setup.search("entity3")) == [short_id_of(n) for n in (3, 7, 11)]
    page = setup.search("synthetic", offset=10, limit=5)
    assert page["total"] == 12 and found(page) == [short_id_of(10), short_id_of(11)]
    assert setup.search("nothing like this")["total"] == 0
    assert setup.search("")["items"] == []


def test_the_conversation_is_the_plan_dialogs_answer(setup: ClaimsSetup) -> None:
    path = f"/claims/{short_id_of(0)}/conversation"
    answer = setup.claims(path)
    assert answer == setup.get(path)
    assert answer["claim"]["supporting_message_ids"] == ["m12", "m14", "m40"]
    assert [row["short_id"] for row in answer["siblings"]] == [short_id_of(3), short_id_of(5)]
    assert "There is no claim g-00000000" in setup.claims("/claims/g-00000000/conversation", 404)["detail"]


def test_without_a_plan_the_tool_answers_409(tmp_path: Path) -> None:
    setup = ClaimsSetup(tmp_path)
    setup.original.unlink()
    response = setup.client.get("/api/claims/search", params={"q": short_id_of(0)})
    assert response.status_code == 409
