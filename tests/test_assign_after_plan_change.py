"""What a page change makes step 7 ask again (``assign.after_plan_change``): in mode
"unplaced" only the claims on no page, nothing screened, every placed record kept as it was;
in mode "all" also the claims a change may move, and every other claim screened. The
command-line option overrides the config value for one run, and the estimate counts what each
mode sends. Synthetic plan and claims, fake classifier; nothing is called."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from step_6_plan import operations
from step_6_plan.coverage import NONE
from step_7_assign import run as run_module
from step_7_assign.rules import ASSIGN_CONFIG
from tests.assign_fixtures import FakeClassifier, Workspace, by_topic, topic, wide_plan
from tests.plan_fixtures import FakeLLM, short_id_of

UNPLACED_CLAIMS = [3, 7, 11]  # topic 3: the classifier finds no page for it


def nowhere_for_3(state: str, options: Any) -> dict[str, float]:
    """Topic 3 fits no page (unless a "tax" page exists); claim 0 also leans to "costs"."""

    if topic(state) == 3:
        return {o: (0.9 if o == ("tax" if "tax" in options else NONE) else 0.0) for o in options}
    if "number 0 " in state:
        return {o: {"agencies": 0.7, "costs": 0.2, NONE: 0.1}.get(o, 0.0) for o in options}
    return by_topic(state, options)


def numbers(states: list[str]) -> list[int]:
    return sorted(int(state.split("number ")[1].split(" ")[0]) for state in states)


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    """Claims of topic 3 on no page (already shown to the proposer), claim 0 on "agencies"
    with some probability for "costs"."""

    workspace = Workspace(tmp_path)
    workspace.run(FakeClassifier(page=nowhere_for_3), FakeLLM([{"proposals": []}]))
    record = workspace.edited()["assignments"][short_id_of(0)]
    assert record["pages"] == ["agencies"] and "costs" in record["p"]
    return workspace


def _dumped(assignments: dict[str, Any], short_id: str) -> str:
    return json.dumps(assignments[short_id], ensure_ascii=False)


def test_after_a_rescope_only_the_claims_on_no_page_are_asked(ws: Workspace) -> None:
    before = ws.edited()["assignments"]
    ws.write_plan(operations.edit(ws.plan(), "costs", {"scope": "רק עלויות."}).plan)
    clf = FakeClassifier(page=nowhere_for_3, screen=lambda state, page_id: 0.9)
    result = ws.run(clf)
    assert numbers(clf.asked("page")) == UNPLACED_CLAIMS
    assert clf.asked("screen") == [] and len(clf.items) == 3
    assert result["after_plan_change"] == "unplaced" and result["page_only"] == 3
    after = ws.edited()
    assert after["metadata"]["run"]["after_plan_change"] == "unplaced"
    assert after["metadata"]["params"]["after_plan_change"] == "unplaced"
    placed = [sid for sid, record in before.items() if record["pages"]]
    assert len(placed) == 9  # among them the costs claims and claim 0, leaning to costs
    assert all(_dumped(after["assignments"], sid) == _dumped(before, sid) for sid in placed)
    assert ws.run(FakeClassifier())["written"] is False


def test_mode_all_still_asks_what_a_rescope_may_move(ws: Workspace) -> None:
    ws.write_plan(operations.edit(ws.plan(), "costs", {"scope": "רק עלויות."}).plan)
    clf = FakeClassifier(page=nowhere_for_3)
    result = ws.run(clf, after_plan_change="all")
    assert numbers(clf.asked("page")) == [0, 1, 3, 5, 7, 9, 11]
    assert len(clf.asked("screen")) == 12 - 7
    assert result["after_plan_change"] == "all"


def test_after_a_deleted_page_its_claims_are_asked(ws: Workspace) -> None:
    payload = ws.edited()
    payload["assignments"][short_id_of(1)].update(pages=["clinics"], manual=True)
    payload["assignments"][short_id_of(5)].update(pages=["costs", "clinics"], manual=True)
    ws.write_edited(payload)
    ws.write_plan(operations.delete(ws.plan(), "clinics").plan)
    clf = FakeClassifier(page=nowhere_for_3)
    result = ws.run(clf, FakeLLM([{"proposals": []}]))
    # the clinics claims (topic 2), the unplaced ones, the pinned one left without a page
    assert numbers(clf.asked("page")) == [1, 2, 3, 6, 7, 10, 11]
    assert clf.asked("screen") == []
    assignments = ws.edited()["assignments"]
    assert "manual" not in assignments[short_id_of(1)]
    assert assignments[short_id_of(5)]["pages"] == ["costs"] and assignments[short_id_of(5)]["manual"]
    assert result["cleared_manual"] == {short_id_of(1): ["clinics"], short_id_of(5): ["clinics"]}


def test_after_a_new_page_only_the_claims_on_no_page_are_asked(ws: Workspace) -> None:
    before = ws.edited()["assignments"]
    ws.write_plan(operations.add_page(ws.plan(), "tax", parent_id="choosing", title_he="מס",
                                      description="מס", scope="מיסים.").plan)
    clf = FakeClassifier(page=nowhere_for_3, screen=lambda state, page_id: 0.9)
    result = ws.run(clf)
    assert result["plan_changes"]["created_pages"] == ["tax"]
    assert numbers(clf.asked("page")) == UNPLACED_CLAIMS and clf.asked("screen") == []
    after = ws.edited()["assignments"]
    assert all(after[short_id_of(n)]["pages"] == ["tax"] for n in UNPLACED_CLAIMS)
    assert all(after[sid] == record for sid, record in before.items() if record["pages"])


def test_the_command_line_option_overrides_the_config_value(
        ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []
    monkeypatch.setattr(run_module, "run", lambda **kwargs: seen.append(kwargs))
    run_module.main(["--after-plan-change", "all"])
    run_module.main([])
    assert [kwargs["after_plan_change"] for kwargs in seen] == ["all", "unplaced"]
    with pytest.raises(SystemExit):
        run_module.main(["--after-plan-change", "some"])
    monkeypatch.undo()

    monkeypatch.setitem(ASSIGN_CONFIG, "after_plan_change", "all")
    ws.write_plan(operations.edit(ws.plan(), "costs", {"scope": "רק עלויות."}).plan)
    clf = FakeClassifier(page=nowhere_for_3)
    assert ws.run(clf, after_plan_change="unplaced")["after_plan_change"] == "unplaced"
    assert numbers(clf.asked("page")) == UNPLACED_CLAIMS and clf.asked("screen") == []


def test_an_unknown_mode_is_refused(ws: Workspace) -> None:
    with pytest.raises(ValueError, match="takes one of"):
        ws.run(after_plan_change="some")


@pytest.mark.parametrize("mode", ["unplaced", "all"])
def test_the_estimate_counts_what_each_mode_sends(tmp_path: Path, mode: str,
                                                  caplog: pytest.LogCaptureFixture) -> None:
    ws = Workspace(tmp_path)
    ws.write_plan(wide_plan())  # more pages than the shortlist: a request two per placed claim
    ws.run(FakeClassifier(page=nowhere_for_3), FakeLLM([{"proposals": []}]))
    ws.write_plan(operations.edit(ws.plan(), "costs", {"scope": "רק עלויות."}).plan)
    with caplog.at_level("INFO"):
        result = ws.run(FakeClassifier(page=nowhere_for_3), estimate=True, after_plan_change=mode)
    line = next(r.message for r in caplog.records if r.message.startswith("Assignment estimate"))
    page_asked = 3 if mode == "unplaced" else 7
    screened = 0 if mode == "unplaced" else 12 - 7
    assert (result["claims_asked"], result["claims_page_asked"], result["claims_screened"]) == (
        0, page_asked, screened)
    assert result["classifier_screen_requests"] == screened
    assert result["classifier_second_requests"] == page_asked
    assert result["classifier_requests"] == 2 * page_asked + screened
    assert result["upper_bound_requests"] == 2 * screened
    assert result["proposal_candidates_max"] == (0 if mode == "unplaced" else 9)
    assert f"mode '{mode}'" in line
    assert f"{page_asked} asked their page again, {screened} screened" in line
    assert ("upper bound, if the screen let every screened claim in" in line) == (mode == "all")

    # the exact part is what the run sends when the screen lets no claim in, the bound the rest
    for screen, sent in ((0.0, result["classifier_requests"]),
                         (0.9, result["classifier_requests"] + result["upper_bound_requests"])):
        clf = FakeClassifier(page=nowhere_for_3, screen=lambda state, page_id, p=screen: p)
        ws.run(clf, after_plan_change=mode)
        assert len(clf.items) == sent
        ws.write_plan(operations.edit(ws.plan(), "costs", {"scope": f"שוב {screen}."}).plan)
