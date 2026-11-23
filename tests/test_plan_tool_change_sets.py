"""The plan tool's "Proposed changes": a set of plan operations previewed as the difference it
makes to the plan now, applied as one change (undo takes it all back), skipped and reopened;
no file, a malformed file, a set that no longer fits, the reference check and the validation
command (synthetic C7 plans only)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from review_tool.tools.plan import change_sets
from review_tool.tools.plan.references import broken_references, matches, quoted_spans
from review_tool.tools.plan.tool import PlanTool
from step_6_plan import operations as ops
from step_6_plan.operation_requests import quote
from tests.plan_fixtures import make_plan
from tests.review_tool_support import BASE_URL, build_app
from tests.test_plan_tool import SHORT_LOCK_TIMEOUT, PlanSetup
from utils.json_io import write_json_file
from utils.paths import Artifact

SPLIT = {"op": "split", "page_id": "costs", "new_page_id": "costs-travel", "title_he": "עלויות נסיעה",
         "description": "טיסות ומלונות", "scope": "טיסות, מלונות ושהייה בחו״ל.",
         "original_scope": "עלויות ההליך עצמו, בלי נסיעות."}
BIG = [
    {"op": "edit", "item_id": "agencies", "changes": {"scope": "סוכנויות בארה״ב ובחו״ל, בלי עלויות."}},
    {"op": "edit", "item_id": "clinics", "changes": {"description": "מרפאות תמ״ל"}},
    SPLIT,
    {"op": "move", "item_id": "medical", "parent_id": "before", "position": 0},
    {"op": "merge", "survivor_id": "clinics", "merged_ids": ["hospital"]},
]


class SetsSetup(PlanSetup):
    """The plan tool on a synthetic plan, with its change-set file under ``root``."""

    def __init__(self, root: Path) -> None:
        self.sets_path = root / "plan_change_sets.json"
        super().__init__(root)

    def new_client(self) -> TestClient:
        tool = PlanTool(self.graph, coverage_path=self.coverage, audit_path=self.sources.audit,
                        contradictions_path=self.sources.contradictions,
                        decisions_path=self.root / "entity_tag_decisions.json",
                        change_sets_path=self.sets_path, lock_timeout=SHORT_LOCK_TIMEOUT)
        return TestClient(build_app(self.root, specs=(tool.spec,), graph=self.graph),
                          base_url=BASE_URL)

    def write_sets(self, *sets: dict[str, Any]) -> None:
        write_json_file({"change_sets": list(sets)}, self.sets_path)

    def statuses(self) -> dict[str, str]:
        data = json.loads(self.sets_path.read_text(encoding="utf-8"))
        return {raw["id"]: raw.get("status", "pending") for raw in data["change_sets"]}

    def plan_bytes(self) -> bytes:
        return (self.edited if self.edited.is_file() else self.original).read_bytes()


def change_set(set_id: str, operations: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    return {"id": set_id, "title": f"Change {set_id}", "why": "Because.", "operations": operations,
            "status": "pending", **extra}


@pytest.fixture
def setup(tmp_path: Path) -> SetsSetup:
    return SetsSetup(tmp_path)


def cards(detail: dict[str, Any], kind: str = "pages") -> dict[str, dict[str, Any]]:
    return {card["id"]: card for card in detail["diff"][kind]}


# ------------------------------------------------------------------ preview and apply


def test_a_set_of_several_operations_previews_the_whole_difference(setup: SetsSetup) -> None:
    setup.write_sets(change_set("cs-01", BIG))
    listing = setup.get("/change-sets")
    assert listing["pending"] == 1 and listing["problem"] is None and listing["exists"] is True
    assert [(i["id"], i["status"], i["title"]) for i in listing["items"]] == [
        ("cs-01", "pending", "Change cs-01")]
    detail = setup.get("/change-sets/cs-01")
    assert detail["fits"] is True and detail["problems"] == [] and len(detail["steps"]) == 5
    assert [item["id"] for item in detail["touched"]] == ["agencies", "clinics", "costs", "medical", "hospital"]
    assert detail["steps"][2] == f"Split {quote('עלויות נסיעה')} off {quote('כותרת costs')}"
    assert detail["edit"] == {"created": ["costs-travel"], "removed_pages": ["hospital"],
                              "removed_labels": [], "redirects": {"hospital": "clinics"},
                              "reassign": ["agencies", "clinics", "costs"]}
    pages = cards(detail)
    # Main first (new, changed, removed; each in the menu's order), then agencies, only edited.
    assert list(pages) == ["costs-travel", "clinics", "costs", "hospital", "agencies"]
    assert pages["agencies"]["role"] == "pointing" and pages["clinics"]["role"] == "main"
    assert pages["agencies"]["changed"] == ["scope"] and pages["agencies"]["status"] == "changed"
    assert pages["agencies"]["after"]["scope"] == "סוכנויות בארה״ב ובחו״ל, בלי עלויות."
    assert pages["costs"]["before"]["scope"] == "מה שייך לעמוד costs ומה לא."
    assert pages["costs"]["after"]["scope"] == SPLIT["original_scope"]
    assert pages["costs-travel"]["status"] == "new" and pages["costs-travel"]["before"] is None
    assert pages["costs-travel"]["place_after"] == ["לפני", "בחירה"]
    assert pages["clinics"]["changed"] == ["description", "aliases"]  # moved only with its category
    assert pages["clinics"]["place_before"] == ["במהלך", "רפואי"]
    assert pages["clinics"]["place_after"] == ["לפני", "רפואי"]
    assert pages["clinics"]["after"]["aliases"]["he"] == ["כינוי clinics", "כותרת hospital", "כינוי hospital"]
    assert pages["hospital"]["status"] == "removed" and pages["hospital"]["redirect"] == "clinics"
    medical = cards(detail, "categories")["medical"]
    assert medical["changed"] == ["place"] and medical["stage"] is False
    assert (medical["place_before"], medical["place_after"]) == ("במהלך", "לפני")
    after = {row["id"]: row for row in detail["diff"]["menu"]["after"]}
    before = {row["id"]: row for row in detail["diff"]["menu"]["before"]}
    assert after["medical"]["moved"] == {"from": "במהלך", "to": "לפני"} and after["medical"]["stage"] == "before"
    assert after["costs-travel"]["status"] == "new" and before["hospital"]["status"] == "removed"
    assert after["choosing"]["reordered"] is False  # medical is new there; choosing kept its order
    assert setup.get("/plan")["edited_exists"] is False  # a preview saves nothing


def test_a_reordered_item_is_marked_in_the_menu(setup: SetsSetup) -> None:
    setup.write_sets(change_set("cs-01", [{"op": "move", "item_id": "costs", "parent_id": "choosing",
                                           "position": 0}]))
    detail = setup.get("/change-sets/cs-01")
    marked = [row["id"] for row in detail["diff"]["menu"]["after"] if row["reordered"]]
    assert len(marked) == 1 and marked[0] in ("agencies", "costs")
    assert detail["diff"]["pages"] == [] and detail["steps"] == [f"Reordered {quote('כותרת costs')}"]


def test_applying_is_one_change_that_undo_takes_back_byte_for_byte(setup: SetsSetup) -> None:
    setup.apply({"op": "rename", "item_id": "costs", "title_he": "עלויות"})  # an earlier change
    setup.write_sets(change_set("cs-01", BIG))
    before = setup.plan_bytes()
    preview = setup.get("/change-sets/cs-01")
    answer = setup.post("/change-sets/cs-01/apply")
    assert answer["label"] == f"Applied the proposed change cs-01 {quote('Change cs-01')}"
    assert answer["focus"] == "costs-travel" and answer["edit"] == preview["edit"]
    assert answer["overview"]["undo"]["change_set"] == "cs-01"
    saved = setup.saved()
    assert "hospital" not in saved["pages"] and saved["pages"]["costs-travel"]["path"] == ["before", "choosing"]
    assert [node["id"] for node in saved["tree"][0]["children"]] == ["medical", "choosing"]
    assert setup.statuses() == {"cs-01": "applied"}
    item = setup.get("/change-sets")["items"][0]
    assert item["status"] == "applied" and item["applied_at"]
    applied = setup.get("/change-sets/cs-01")
    assert applied["fits"] is None and applied["diff"] is None and len(applied["steps"]) == 5  # not run again
    assert [item["id"] for item in applied["touched"]] == [
        "agencies", "clinics", "costs", "costs-travel", "medical"]  # hospital is gone
    setup.post("/change-sets/cs-01/apply", status=409)

    undone = setup.post("/undo")
    assert undone["label"] == answer["label"]
    assert setup.plan_bytes() == before
    assert setup.statuses() == {"cs-01": "pending"}
    assert "applied_at" not in json.loads(setup.sets_path.read_text(encoding="utf-8"))["change_sets"][0]
    assert undone["overview"]["undo"]["label"].startswith("Renamed")  # the earlier change is next


def test_a_set_that_breaks_a_rule_in_its_third_operation_changes_nothing(setup: SetsSetup) -> None:
    broken = [BIG[0], BIG[1], {**SPLIT, "new_page_id": "agencies"}, BIG[3]]
    setup.write_sets(change_set("cs-02", broken))
    detail = setup.get("/change-sets/cs-02")
    assert detail["fits"] is False and detail["diff"] is None and len(detail["steps"]) == 3
    assert detail["problems"][0].startswith("Step 3 of 4 (Split")
    assert "'agencies'" in detail["problems"][0]
    refused = setup.post("/change-sets/cs-02/apply", status=409)["detail"]
    assert refused.startswith(f"The proposed change {quote('Change cs-02')} was not applied; nothing changed:")
    assert not setup.edited.exists() and setup.statuses() == {"cs-02": "pending"}
    assert setup.get("/plan")["undo"] is None


def test_a_text_edited_since_the_set_was_written_blocks_it_with_the_reason(setup: SetsSetup) -> None:
    written = "מה שייך לעמוד costs ומה לא."
    setup.write_sets(change_set("cs-03", [SPLIT], expects={"pages": {"costs": {"scope": written}}}))
    assert setup.get("/change-sets/cs-03")["fits"] is True
    setup.apply({"op": "edit", "item_id": "costs", "changes": {"scope": "נוסח אחר של העמוד."}})
    detail = setup.get("/change-sets/cs-03")
    assert detail["fits"] is False and detail["diff"] is not None  # still shown, not appliable
    assert detail["mismatches"] == [{"kind": "page", "id": "costs", "title_he": "כותרת costs",
                                     "field": "scope", "expected": written, "now": "נוסח אחר של העמוד."}]
    assert "is no longer the text this change was written against" in detail["problems"][0]
    plan_now = setup.saved()
    setup.post("/change-sets/cs-03/apply", status=409)
    assert setup.saved() == plan_now and setup.statuses() == {"cs-03": "pending"}

    setup.write_sets(change_set("cs-04", [SPLIT], expects={"categories": {"gone": {"title_he": "x"}}}))
    assert setup.get("/change-sets/cs-04")["problems"] == [
        "The category gone that this change was written for is no longer in the plan."]


def test_skip_and_reopen(setup: SetsSetup) -> None:
    setup.write_sets(change_set("cs-01", [SPLIT]), change_set("cs-02", [BIG[0]]))
    skipped = setup.post("/change-sets/cs-01/skip")
    assert skipped["label"] == f"Skipped the proposed change cs-01 {quote('Change cs-01')}"
    assert skipped["listing"]["pending"] == 1
    assert setup.statuses() == {"cs-01": "skipped", "cs-02": "pending"}
    assert setup.get("/change-sets/cs-01")["fits"] is True  # still shown as it would apply
    setup.post("/change-sets/cs-01/apply", status=409)
    setup.post("/change-sets/cs-01/skip", status=409)
    setup.post("/change-sets/cs-02/reopen", status=409)
    setup.post("/change-sets/cs-01/reopen")
    assert setup.statuses() == {"cs-01": "pending", "cs-02": "pending"}
    setup.post("/change-sets/cs-03/skip", status=404)


# ------------------------------------------------------------------ no file, bad file


def test_without_a_file_there_is_nothing_to_show(setup: SetsSetup) -> None:
    listing = setup.get("/change-sets")
    assert listing == {"file": str(setup.sets_path), "exists": False, "problem": None, "pending": 0,
                       "items": []}
    setup.get("/change-sets/cs-01", status=404)
    setup.post("/change-sets/cs-01/apply", status=404)


def test_a_malformed_file_is_named_and_the_rest_of_the_tool_works(setup: SetsSetup) -> None:
    setup.sets_path.write_text("{not json", encoding="utf-8")
    listing = setup.get("/change-sets")
    assert listing["problem"].startswith("The proposed changes cannot be read:") and listing["items"] == []
    assert "plan_change_sets.json" in setup.get("/change-sets/cs-01", status=409)["detail"]
    assert setup.get("/plan")["errors"] == []
    setup.apply({"op": "rename", "item_id": "costs", "title_he": "עלויות"})

    setup.write_sets(change_set("cs-01", [SPLIT]), change_set("cs-01", [SPLIT]))
    assert "the id cs-01 is used more than once" in setup.get("/change-sets")["problem"]
    typo = {**SPLIT, "orginal_scope": "x"}
    setup.write_sets(change_set("cs-01", [typo]), change_set("cs-02", [{"op": "fly"}]),
                     change_set("cs-03", [SPLIT]))
    items = setup.get("/change-sets")["items"]
    assert "operation 1 (split) has no field 'orginal_scope'" in items[0]["problem"]
    assert items[1]["problem"].startswith("The set is not written correctly: operations.0")
    assert items[2]["problem"] is None
    assert setup.get("/change-sets/cs-01")["problems"] == [items[0]["problem"]]
    assert "not written correctly" in setup.post("/change-sets/cs-01/apply", status=409)["detail"]


# ------------------------------------------------------------------ references


def test_quoted_spans_keep_gershayim_inside_words() -> None:
    text = 'עלויות בחו״ל (ראו ״צפון קפריסין״ ו״תמ״ל בארה״ב״). גם ארה"ב ו"מקסיקו: מחירים".'
    assert quoted_spans(text) == ["צפון קפריסין", "תמ״ל בארה״ב", "מקסיקו: מחירים"]
    assert matches("צפון קפריסין", "צפון קפריסין: סוכנויות") and matches('ארה"ב', "ארה״ב")
    assert not matches("צפון", "צפוני קפריסין")


def reference_plan() -> dict[str, Any]:
    plan = make_plan()
    plan = ops.rename(plan, "hospital", "לידה בארה״ב: בית חולים").plan
    plan = ops.rename(plan, "clinics", "מרפאות חו״ל").plan
    scope = "סוכנויות (ראו ״לידה בארה״ב״ ו״מרפאות חו״ל״), לא ״נושא שאין לו עמוד״."
    return ops.edit(plan, "agencies", {"scope": scope}).plan


def test_a_reference_that_resolved_before_and_not_after_is_listed() -> None:
    before = reference_plan()
    after = ops.rename(before, "hospital", "לידה").plan
    assert broken_references(before, after) == [{
        "page_id": "agencies", "page_title": "כותרת agencies", "field": "scope",
        "reference": "לידה בארה״ב",
        "matched_before": [{"id": "hospital", "title_he": "לידה בארה״ב: בית חולים"}],
    }]
    merged = ops.merge(before, "agencies", ["clinics"]).plan
    assert [ref["reference"] for ref in broken_references(before, merged)] == ["מרפאות חו״ל"]
    assert broken_references(before, ops.rename(before, "costs", "עלויות").plan) == []


def test_the_view_lists_the_reference_a_set_breaks(setup: SetsSetup) -> None:
    write_json_file(reference_plan(), setup.original)
    setup.write_sets(change_set("cs-01", [{"op": "rename", "item_id": "hospital", "title_he": "לידה"}]))
    detail = setup.get("/change-sets/cs-01")
    assert [(ref["page_id"], ref["reference"]) for ref in detail["references"]] == [
        ("agencies", "לידה בארה״ב")]
    pages = cards(detail)
    assert pages["hospital"]["changed"] == ["title_he"] and pages["hospital"]["role"] == "main"
    menu = {row["id"]: row for row in detail["diff"]["menu"]["after"]}
    assert menu["hospital"]["renamed"] == {"from": "לידה בארה״ב: בית חולים", "to": "לידה"}


def test_a_page_whose_scope_points_to_the_changed_page_is_a_pointing_card(setup: SetsSetup) -> None:
    write_json_file(reference_plan(), setup.original)
    fixed = "סוכנויות (ראו ״לידה״ ו״מרפאות חו״ל״), לא ״נושא שאין לו עמוד״."
    setup.write_sets(change_set("cs-01", [
        {"op": "rename", "item_id": "hospital", "title_he": "לידה"},
        {"op": "edit", "item_id": "agencies", "changes": {"scope": fixed}},
    ]))
    detail = setup.get("/change-sets/cs-01")
    assert detail["references"] == []
    assert {card["id"]: card["role"] for card in detail["diff"]["pages"]} == {
        "agencies": "pointing", "hospital": "main"}


def test_only_the_pages_a_structural_operation_names_are_main(setup: SetsSetup) -> None:
    """Rename a page, split a new page off it into another category, move the new page and
    edit three other pages whose texts quoted the old title: the renamed and the new page are
    main (new first), the three edited ones point, whatever their new texts quote."""

    plan = make_plan()
    for page_id in ("agencies", "clinics", "hospital"):
        plan = ops.edit(plan, page_id, {"scope": f"עמוד {page_id} (ראו ״כותרת costs״)."}).plan
    write_json_file(plan, setup.original)
    setup.write_sets(change_set("cs-02", [
        {"op": "rename", "item_id": "costs", "title_he": "עלויות ההליך"},
        {**SPLIT, "parent_id": "medical",
         "scope": "טיסות (ראו ״כותרת agencies״ ו״כותרת clinics״ ו״כותרת hospital״)."},
        {"op": "move", "item_id": "costs-travel", "parent_id": "medical", "position": 0},
        {"op": "edit", "item_id": "agencies", "changes": {"scope": "עמוד agencies (ראו ״עלויות ההליך״)."}},
        {"op": "edit", "item_id": "clinics", "changes": {"scope": "עמוד clinics, בלי עלויות."}},
        {"op": "edit", "item_id": "hospital", "changes": {"scope": "עמוד hospital (ראו ״עלויות נסיעה״)."}},
    ]))
    pages = setup.get("/change-sets/cs-02")["diff"]["pages"]
    assert [(card["id"], card["status"], card["role"]) for card in pages] == [
        ("costs-travel", "new", "main"), ("costs", "changed", "main"),
        ("agencies", "changed", "pointing"), ("clinics", "changed", "pointing"),
        ("hospital", "changed", "pointing")]


# ------------------------------------------------------------------ validation command


def test_the_validation_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                caplog: pytest.LogCaptureFixture) -> None:
    plan = Artifact(tmp_path / "plan.json", tmp_path / "plan_edited.json")
    write_json_file(reference_plan(), plan.original)
    monkeypatch.setattr(change_sets, "PLAN", plan)
    path = tmp_path / "sets.json"
    caplog.set_level(logging.INFO)
    assert change_sets.main([str(path)]) == 1  # no file

    rename = {"op": "rename", "item_id": "hospital", "title_he": "לידה"}
    after_split = {"op": "edit", "item_id": "costs-travel", "changes": {"scope": "רק טיסות."}}
    write_json_file({"change_sets": [change_set("cs-01", [rename]), change_set("cs-02", [SPLIT]),
                                     change_set("cs-03", [after_split])]}, path)
    caplog.clear()
    assert change_sets.main([str(path)]) == 1  # cs-03 needs the page cs-02 makes
    text = caplog.text
    assert "cs-01 [pending] 'Change cs-01': fits." in text and "hospital (changed, main)" in text
    assert "quotes 'לידה בארה״ב', which named hospital before this change" in text
    assert "cs-03 [pending] 'Change cs-03': does NOT fit the plan" in text
    assert "Pending sets that do not fit the plan: cs-03" in text
    assert change_sets.main([str(path), "--in-order"]) == 0

    write_json_file({"change_sets": [change_set("cs-01", [rename], status="applied"),
                                     change_set("cs-02", [{"op": "fly"}], status="skipped")]}, path)
    assert change_sets.main([str(path)]) == 0
    path.write_text("[]", encoding="utf-8")
    assert change_sets.main([str(path)]) == 1
