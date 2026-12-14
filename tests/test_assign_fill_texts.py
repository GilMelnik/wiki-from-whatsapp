"""The one-time fill of step 7's ``metadata.texts`` (``step_7_assign.fill_texts``): what it
can prove, what it writes and what it leaves. Made-up claims and plan only."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest

from step_5_same_complaint.claim_records import ClaimSources
from step_7_assign.fill_texts import LEFT, NAMES, SAME, Fill, fill_texts, main
from step_7_assign.run import run
from tests.assign_fixtures import (
    FakeClassifier,
    Workspace,
    asked_numbers,
    drop_texts,
    reworded,
    with_new_name,
)
from tests.claim_fixtures import claim_records, clear_claim_inputs, write_claim_inputs
from tests.plan_fixtures import FakeLLM, make_plan, short_id_of
from utils.json_io import write_json_file
from utils.paths import ASSIGNMENTS, BACKUPS_DIR
from utils.reconcile import fingerprint

LOGGER = logging.getLogger(__name__)


def read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    """Step 7 ran on 12 claims and wrote no texts (a file of before it); today claims 3 and 4
    have a new name, claim 5 is reworded and claim 12 is new. Claim 0 was placed by hand in
    the edited file."""

    workspace = Workspace(tmp_path)
    workspace.run()
    edited = workspace.edited()
    edited["assignments"][short_id_of(0)].update(pages=["costs"], manual=True)
    workspace.write_edited(edited)
    drop_texts(workspace.artifact.original, workspace.artifact.edited)
    workspace.write_claims(reworded(with_new_name(claim_records(13), 3, 4), 5))
    return workspace


@pytest.fixture
def before(tmp_path: Path) -> ClaimSources:
    """A safe copy of the claim files of when step 7 ran."""

    return write_claim_inputs(claim_records(), tmp_path / "before")


def fill(ws: Workspace, before: ClaimSources, *, write: bool) -> dict[str, Fill]:
    return fill_texts(before, write=write, logger=LOGGER, sources=ws.sources,
                      artifact=ws.artifact)


def test_kinds_same_names_and_left(ws: Workspace, before: ClaimSources) -> None:
    fills = fill(ws, before, write=False)
    assert list(fills) == ["assignments_edited.json", "assignments.json"]
    for result in fills.values():
        assert result.kinds[NAMES] == [short_id_of(3), short_id_of(4)]
        assert result.kinds[LEFT] == [short_id_of(5)]
        assert result.kinds[SAME] == [short_id_of(n) for n in (0, 1, 2, 6, 7, 8, 9, 10, 11)]
        claims = {c["short_id"]: c for c in ws.claims()}
        assert result.texts == {sid: fingerprint(claims[sid]["claim_text"])
                                for sid in claims if sid not in (short_id_of(5), short_id_of(12))}


def test_without_the_files_of_before_a_name_change_is_left(ws: Workspace) -> None:
    result = fill(ws, ws.sources, write=False)["assignments_edited.json"]
    assert result.kinds[NAMES] == []
    assert result.kinds[LEFT] == [short_id_of(3), short_id_of(4), short_id_of(5)]


def test_a_dry_run_writes_nothing(ws: Workspace, before: ClaimSources) -> None:
    files = (ws.artifact.edited, ws.artifact.original)
    stored = [path.read_bytes() for path in files]
    fill(ws, before, write=False)
    assert [path.read_bytes() for path in files] == stored


def test_write_changes_only_the_texts_of_both_files_and_a_second_run_nothing(
        ws: Workspace, before: ClaimSources) -> None:
    files = (ws.artifact.edited, ws.artifact.original)
    stored = [read(path) for path in files]
    fill(ws, before, write=True)
    for path, old in zip(files, stored):
        new = read(path)
        keys = list(new["metadata"])
        assert keys.index("texts") == keys.index("inputs") + 1
        texts = new["metadata"].pop("texts")
        assert new == old and len(texts) == 11
        assert path.read_text(encoding="utf-8").startswith('{\n  "assignments"')
        assert any(BACKUPS_DIR.glob(f"{path.stem}_*{path.suffix}"))
    written = [path.read_bytes() for path in files]
    fill(ws, before, write=True)
    assert [path.read_bytes() for path in files] == written
    assert read(ws.artifact.edited)["assignments"][short_id_of(0)]["manual"] is True


def test_after_the_fill_a_run_asks_only_the_new_and_the_reworded_claims(
        ws: Workspace, before: ClaimSources) -> None:
    fill(ws, before, write=True)
    clf = FakeClassifier()
    result = ws.run(clf)
    assert asked_numbers(clf) == [5, 12] and result["names_changed"] == 2


def test_the_command_reports_and_writes_only_with_write(tmp_path: Path,
                                                        caplog: pytest.LogCaptureFixture) -> None:
    sources = write_claim_inputs(claim_records())
    plan_path = tmp_path / "plan.json"
    write_json_file(make_plan(), plan_path)
    try:
        run(sources=sources, plan_path=plan_path, classifier=FakeClassifier(), llm=FakeLLM([]))
        drop_texts(ASSIGNMENTS.original, ASSIGNMENTS.edited)
        copy = write_claim_inputs(claim_records(), tmp_path / "before")
        write_claim_inputs(with_new_name(claim_records(), 4))
        args = ["--before-claims", str(copy.claims), "--before-entities", str(copy.entities)]
        with caplog.at_level(logging.INFO):
            main(args)
        assert "texts" not in read(ASSIGNMENTS.edited)["metadata"]
        assert (f"assignments_edited.json: same: 11 claim(s); names: 1 claim(s) "
                f"['{short_id_of(4)}']; left: 0 claim(s) []") in caplog.text
        main([*args, "--write"])
        assert len(read(ASSIGNMENTS.edited)["metadata"]["texts"]) == 12
        assert len(read(ASSIGNMENTS.original)["metadata"]["texts"]) == 12
    finally:
        clear_claim_inputs()
        for path in (ASSIGNMENTS.original, ASSIGNMENTS.edited):
            path.unlink(missing_ok=True)
