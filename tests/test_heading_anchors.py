"""The stored English anchors of the section headings (``step_11_site.heading_anchors``): the
rules that keep an anchor (unchanged heading, heading reworded in place), the new headings
asked from the model, the retired anchors never given again, no call when nothing is new, the
stored file, and a build that stops rather than publish a heading without an anchor."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from step_11_site.heading_anchors import (
    AnchorAsk,
    Heading,
    HeadingAnchors,
    MissingAnchor,
    PageAnchors,
    StoredHeading,
    load_records,
    place,
    read_page,
)
from step_11_site import run as site_run
from tests.claim_fixtures import claim_records, write_claim_inputs
from tests.site_fixtures import (
    ANCHORS_FILE,
    FakeAnchors,
    asked_headings,
    auto_anchors,
    make_page,
    make_site_plan,
    run_site,
    write_count_inputs,
)
from utils.paths import DOCS_DIR, MKDOCS_PATH

H = Heading


def _stored(*headings: tuple[int, str, str], retired: tuple[str, ...] = ()) -> PageAnchors:
    return PageAnchors(tuple(StoredHeading(*heading) for heading in headings), retired)


STORED = _stored((2, "A", "a-anchor"), (2, "B", "b-anchor"), (3, "C", "c-anchor"))


@pytest.mark.parametrize("headings, anchors, retired", [
    # unchanged texts keep their anchors, also when a section is added before them
    ([H(2, "A"), H(2, "B"), H(3, "C")], ["a-anchor", "b-anchor", "c-anchor"], []),
    ([H(2, "N"), H(2, "A"), H(2, "B"), H(3, "C")], [None, "a-anchor", "b-anchor", "c-anchor"], []),
    # moved around: the text decides
    ([H(3, "C"), H(2, "A"), H(2, "B")], ["c-anchor", "a-anchor", "b-anchor"], []),
    # as many headings, some reworded: a reworded heading keeps the anchor of its position
    ([H(2, "A"), H(2, "B, reworded"), H(3, "C")], ["a-anchor", "b-anchor", "c-anchor"], []),
    ([H(2, "A2"), H(2, "B"), H(3, "C2")], ["a-anchor", "b-anchor", "c-anchor"], []),
    # ... not when its level changed, nor when every text changed
    ([H(2, "A"), H(3, "B, reworded"), H(3, "C")], ["a-anchor", None, "c-anchor"], ["b-anchor"]),
    ([H(2, "X"), H(2, "Y"), H(3, "Z")], [None, None, None], ["a-anchor", "b-anchor", "c-anchor"]),
    # a different number of headings: a changed text is a new heading, the old anchor retires
    ([H(2, "A"), H(2, "B, reworded")], ["a-anchor", None], ["b-anchor", "c-anchor"]),
    ([H(2, "A")], ["a-anchor"], ["b-anchor", "c-anchor"]),
    ([], [], ["a-anchor", "b-anchor", "c-anchor"]),
])
def test_the_rules_that_place_the_stored_anchors(headings: list[Heading], anchors: list[str | None],
                                                 retired: list[str]) -> None:
    assert place(headings, STORED) == (anchors, retired)


def test_repeated_texts_take_the_stored_anchors_in_order_and_retired_ones_stay_retired() -> None:
    stored = _stored((2, "X", "x-one"), (2, "X", "x-two"), retired=("old",))
    assert place([H(2, "X"), H(2, "X")], stored) == (["x-one", "x-two"], ["old"])
    assert place([H(2, "X")], stored) == (["x-one"], ["old", "x-two"])


def test_a_docs_page_is_read_and_written_with_its_anchors() -> None:
    text = ("---\ntitle: T\n---\n\nlead\n\n## A ##\n\n```\n## not a heading\n```\n\n### B\n\n"
            "##### E\n\n#### D\n\n## F\n")
    page = read_page("labels/x.md", text)
    assert (page.key, page.title) == ("labels/x", "T")
    assert page.headings == (H(2, "A"), H(3, "B", "A"), H(4, "D", "B"), H(2, "F"))
    assert page.text(["a", "b", "d", "f"]) == text.replace("## A ##", "## A {#a}").replace(
        "### B\n", "### B {#b}\n").replace("#### D", "#### D {#d}").replace("## F\n", "## F {#f}\n")


def _page(*headings: str) -> str:
    return "---\ntitle: כותרת\n---\n\n" + "".join(f"{heading}\n\ntext.\n\n" for heading in headings)


def test_only_new_headings_are_asked_with_every_taken_anchor(tmp_path: Path) -> None:
    path = tmp_path / ANCHORS_FILE
    anchors = HeadingAnchors(path, {"p.md": _page("## A", "### B")})
    assert anchors.asks == [AnchorAsk("p", "כותרת", (), (H(2, "A"), H(3, "B", "A")))]
    records = anchors.records({"p": ["a-anchor", "b-anchor"]})
    assert anchors.save(records, "m") is True
    later = HeadingAnchors(path, {"p.md": _page("## A", "## N", "## Q")})
    assert later.asks == [AnchorAsk("p", "כותרת", ("a-anchor", "b-anchor"), (H(2, "N"), H(2, "Q")))]


def test_the_file_keeps_pages_the_build_does_not_write_and_is_written_only_on_a_change(tmp_path: Path) -> None:
    path = tmp_path / ANCHORS_FILE
    first = HeadingAnchors(path, {"p.md": _page("## A"), "q.md": _page("## B")})
    first.save(first.records({"p": ["a-anchor"], "q": ["b-anchor"]}), "model-x")
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["pages"] == {"p": {"headings": [{"level": 2, "text": "A", "anchor": "a-anchor"}], "retired": []},
                              "q": {"headings": [{"level": 2, "text": "B", "anchor": "b-anchor"}], "retired": []}}
    assert {"stage", "model", "config", "git_commit", "updated_at"} <= saved["metadata"].keys()
    assert saved["metadata"]["model"] == "model-x"
    again = HeadingAnchors(path, {"p.md": _page("## A")})
    assert again.asks == [] and again.save(again.records({}), "model-x") is False
    gone = HeadingAnchors(path, {"p.md": _page("lead only")})
    assert gone.save(gone.records({}), "model-x") is True
    assert load_records(path) == {"p": _stored(retired=("a-anchor",)), "q": _stored((2, "B", "b-anchor"))}


def test_a_heading_left_without_an_anchor_stops_the_build(tmp_path: Path) -> None:
    anchors = HeadingAnchors(tmp_path / ANCHORS_FILE, {"p.md": _page("## A", "## B")})
    with pytest.raises(MissingAnchor, match=r"page 'p': the h2 heading 'B' has no stored anchor"):
        anchors.records({"p": ["a-anchor"]})


@pytest.mark.parametrize("entry, problem", [
    ({"headings": [{"level": 2, "text": "A", "anchor": "Not Latin"}], "retired": []}, "is not an anchor"),
    ({"headings": [{"level": 2, "text": "A", "anchor": "a"}], "retired": ["a"]}, "used more than once"),
    ({"headings": [{"level": 2, "text": "A"}], "retired": []}, "is not a heading"),
    ({"headings": []}, "needs a 'headings' list and a 'retired' list"),
])
def test_a_broken_stored_file_stops_the_build(tmp_path: Path, entry: dict[str, Any], problem: str) -> None:
    path = tmp_path / ANCHORS_FILE
    path.write_text(json.dumps({"pages": {"p": entry}, "metadata": {}}), encoding="utf-8")
    with pytest.raises(ValueError, match=problem):
        HeadingAnchors(path, {"p.md": _page("## A")})


# ------------------------------------------------------------------ the build


def _pages(plan: dict[str, Any], body: str) -> dict[str, Any]:
    return {"agencies": make_page(plan, "agencies", body), "clinics": make_page(plan, "clinics", "## אחד\n\nטקסט.\n")}


def _agencies(tmp_path: Path) -> list[dict[str, Any]]:
    return json.loads((tmp_path / ANCHORS_FILE).read_text(encoding="utf-8"))["pages"]["agencies"]["headings"]


def test_a_build_asks_once_in_one_batch_and_a_build_with_nothing_new_makes_no_call(tmp_path: Path) -> None:
    plan = make_site_plan()
    model = FakeAnchors()
    run_site(tmp_path, plan, _pages(plan, "## אחד\n\nטקסט.\n\n## שניים\n\nטקסט.\n"), llm=model)
    assert len(model.batches) == 1 and "heading_anchors:agencies" in model.batches[0] and model.calls == []
    anchors = [heading["anchor"] for heading in _agencies(tmp_path)]
    docs = (tmp_path / "docs" / "agencies.md").read_text(encoding="utf-8")
    assert f"## אחד {{#{anchors[0]}}}" in docs and f"## שניים {{#{anchors[1]}}}" in docs
    stored = (tmp_path / ANCHORS_FILE).read_bytes()
    unchanged = FakeAnchors()
    result = run_site(tmp_path, plan, _pages(plan, "## אחד\n\nטקסט.\n\n## שניים\n\nטקסט.\n"), llm=unchanged)
    assert unchanged.batches == [] and unchanged.calls == [] and result["written"] == []
    assert (tmp_path / ANCHORS_FILE).read_bytes() == stored


def test_no_client_is_built_when_no_heading_is_new(tmp_path: Path) -> None:
    plan = make_site_plan()
    run_site(tmp_path, plan, _pages(plan, "## אחד\n\nטקסט.\n"))
    # llm=None: the stage's real client would be built (and the network guard would fail the test)
    result = site_run.run(plan_path=tmp_path / "plan.json", pages_path=tmp_path / "wiki_pages.json",
                          threads_path=tmp_path / "threads.json",
                          sources=write_claim_inputs(claim_records(4), tmp_path),
                          docs_dir=tmp_path / "docs", mkdocs_path=tmp_path / "mkdocs.yml",
                          decisions_path=tmp_path / "entity_tag_decisions.json",
                          numbers_files=write_count_inputs(tmp_path / "counted"), anchors_path=tmp_path / ANCHORS_FILE, llm=None)
    assert result["written"] == []


def test_reworded_new_and_removed_headings_across_builds(tmp_path: Path) -> None:
    plan = make_site_plan()
    run_site(tmp_path, plan, _pages(plan, "## אחד\n\nא.\n\n## שניים\n\nב.\n\n## שלושה\n\nג.\n"))
    one, two, three = (heading["anchor"] for heading in _agencies(tmp_path))
    reworded = FakeAnchors()
    run_site(tmp_path, plan, _pages(plan, "## אחד\n\nא.\n\n## שניים, בניסוח אחר\n\nב.\n\n## שלושה\n\nג.\n"), llm=reworded)
    assert reworded.batches == [] and [h["anchor"] for h in _agencies(tmp_path)] == [one, two, three]
    added = FakeAnchors()
    run_site(tmp_path, plan, _pages(plan, "## חדש\n\nד.\n\n## אחד\n\nא.\n\n## שלושה\n\nג.\n"), llm=added)
    assert added.batches == [["heading_anchors:agencies"]]
    assert asked_headings(added.users[0]) == ["חדש"]
    assert f"Anchors already taken on this page: {one}, {three}, {two}" in added.users[0]
    saved = json.loads((tmp_path / ANCHORS_FILE).read_text(encoding="utf-8"))["pages"]["agencies"]
    assert [h["anchor"] for h in saved["headings"]][1:] == [one, three] and saved["retired"] == [two]


def test_a_retired_anchor_is_never_given_to_another_section(tmp_path: Path) -> None:
    plan = make_site_plan()
    run_site(tmp_path, plan, _pages(plan, "## אחד\n\nא.\n\n## שניים\n\nב.\n"))
    run_site(tmp_path, plan, _pages(plan, "## אחד\n\nא.\n"))
    old = json.loads((tmp_path / ANCHORS_FILE).read_text(encoding="utf-8"))["pages"]["agencies"]["retired"][0]

    def reuse(user: str) -> dict[str, Any]:
        return {"anchors": [{"number": 1, "anchor": old}]} if "previous answer" not in user else auto_anchors(user)

    model = FakeAnchors(reuse)
    run_site(tmp_path, plan, _pages(plan, "## אחד\n\nא.\n\n## אחר במקום\n\nב.\n"), llm=model)
    assert len(model.batches) == 2  # refused, asked again
    assert f"heading 1: {old!r} is taken on this page" in model.users[-1]
    assert old not in [h["anchor"] for h in _agencies(tmp_path)]


def test_two_failed_rounds_stop_the_build_and_nothing_is_written(tmp_path: Path) -> None:
    plan = make_site_plan()
    model = FakeAnchors(lambda user: {"anchors": [{"number": n, "anchor": "Bad Anchor"}
                                                  for n in range(1, len(asked_headings(user)) + 1)]})
    with pytest.raises(MissingAnchor, match=r"page 'agencies' \(headings h2 'אחד'\)"):
        run_site(tmp_path, plan, _pages(plan, "## אחד\n\nא.\n"), llm=model)
    assert len(model.batches) == 2
    assert not (tmp_path / "docs").exists() and not (tmp_path / ANCHORS_FILE).exists()


def test_sync_asks_page_by_page(tmp_path: Path) -> None:
    plan = make_site_plan()
    model = FakeAnchors(batch=False)
    run_site(tmp_path, plan, _pages(plan, "## אחד\n\nא.\n"), llm=model)
    assert model.batches == [] and "heading_anchors:agencies" in model.calls
    (tmp_path / "again").mkdir()
    batch_model = FakeAnchors()
    run_site(tmp_path / "again", plan, _pages(plan, "## אחד\n\nא.\n"), llm=batch_model)
    assert batch_model.batches and batch_model.calls == []


def test_sync_on_the_command_line(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []
    monkeypatch.setattr(site_run, "run", lambda **kwargs: seen.append(kwargs))
    monkeypatch.setattr(site_run, "setup_step_logging", lambda step: None)
    site_run.main(["--sync"])
    site_run.main([])
    assert [kwargs["use_batch"] for kwargs in seen] == [False, True]
    assert seen[0]["docs_dir"] == DOCS_DIR and seen[0]["mkdocs_path"] == MKDOCS_PATH
