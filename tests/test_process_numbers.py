"""The process in numbers on the about page (``step_11_site.process_numbers``): every placeholder
counted from synthetic files, the thousands separator, the unknown placeholder, the strict build
that stops on a missing file and the lenient preview that leaves the sentence out."""

from __future__ import annotations

import dataclasses
import json
import logging
from pathlib import Path
from typing import Any

import pytest

from step_11_site.info_pages import about_body
from step_11_site.process_numbers import (
    BUILD_COUNTS,
    MissingNumber,
    PipelineCounts,
    PipelineFiles,
    ProcessNumbers,
    placeholders,
)
from step_11_site.run import run
from tests.claim_fixtures import claim_record, claim_records, write_claim_inputs
from tests.site_fixtures import ANCHORS_FILE, FakeAnchors, make_page, make_site_plan, make_threads, run_site, write_count_inputs
from utils.config import section

ABOUT = section("site")["about"]
EDITS = [{"old": "א", "new": "ב", "kind": "word", "why": "w"}] * 2


def _records() -> list[dict[str, Any]]:
    """Four records the rule keeps, and one it withholds (negative, an entity, one supporter)."""
    return [*claim_records(4), claim_record(5, stance="negative", supporter_count=1)]


def _write(path: Path, payload: Any) -> Path:
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _number_lines(about: str) -> list[str]:
    """The indented lines of an about page that the page without numbers lacks: the numbers."""
    plain = set(about_body().splitlines())
    return [line for line in about.splitlines() if line.startswith("    ") and line not in plain]


def _files(tmp_path: Path) -> tuple[PipelineFiles, dict[str, Any]]:
    """Every file a count reads, under ``tmp_path``; also the plan and pages written."""
    plan = make_site_plan()
    pages = {"agencies": make_page(plan, "agencies", "טקסט.\n"), "clinics": make_page(plan, "clinics", "טקסט.\n")}
    pages["clinics"]["language_edits"] = {"model": "m", "applied": EDITS, "dropped": {}, "sentences": []}
    files = dataclasses.replace(
        write_count_inputs(tmp_path / "counted"),
        threads=_write(tmp_path / "threads.json", make_threads("2023-01-15T09:30:00", "2023-02-01T10:00:00", "2023-03-01T10:00:00")),
        sources=write_claim_inputs(_records(), tmp_path),
        plan=_write(tmp_path / "plan.json", plan),
        pages=_write(tmp_path / "pages.json", {"pages": pages, "metadata": {}}),
    )
    return files, plan


def test_every_placeholder_is_counted_from_its_file(tmp_path: Path) -> None:
    files, plan = _files(tmp_path)
    counts = PipelineCounts(files).counters()
    entities = {entity for record in _records() for entity in record["entity_ids"]}
    assert {name: count() for name, count in counts.items()} == {
        "messages": 2,  # three in the export, one without text
        "conversations": 2,
        "kept_conversations": 1,
        "claims": 5,
        "entities": len(entities),
        "withheld_claims": 1,
        "plan_pages": len(plan["pages"]),
        "plan_labels": len(plan["labels"]),
        "placed_claims": 1,
        "pages": 2,
        "review_suggestions": 3,
        "accepted_suggestions": 2,  # one accepted, one applied
        "proofread_changes": 2,
    }


def test_numbers_get_a_thousands_separator(tmp_path: Path) -> None:
    export = [{"id": f"m{n}", "date": "15/01/2023", "time": "09:30", "sender": "s", "text": "x"} for n in range(1234)]
    files = PipelineFiles(export=_write(tmp_path / "export.json", export))
    numbers = ProcessNumbers(files, strict=True).with_counts(entity_tags=1000000)
    assert numbers.sentence("{messages} הודעות, {entity_tags} תגיות.") == "1,234 הודעות, 1,000,000 תגיות."


@pytest.mark.parametrize("strict", [True, False])
def test_an_unknown_placeholder_is_an_error_that_names_it(strict: bool) -> None:
    with pytest.raises(ValueError, match=r"\{mesages\}"):
        ProcessNumbers(PipelineFiles(), strict=strict).sentence("{mesages} הודעות.")


def test_strict_numbers_name_the_placeholder_and_the_missing_file(tmp_path: Path) -> None:
    files = PipelineFiles(suggestions=tmp_path / "nowhere" / "suggestions.json")
    with pytest.raises(MissingNumber, match=r"\{review_suggestions\}.*nowhere/suggestions\.json"):
        ProcessNumbers(files, strict=True).sentence("{review_suggestions} הצעות.")
    with pytest.raises(MissingNumber, match=r"\{entity_tags\}.*while step 11 builds"):
        ProcessNumbers(files, strict=True).sentence("{entity_tags} תגיות.")


def test_proofreading_that_never_ran_is_missing_not_zero(tmp_path: Path) -> None:
    files, _ = _files(tmp_path)
    files.proofread.unlink()
    with pytest.raises(MissingNumber, match=r"\{proofread_changes\}.*step 10"):
        ProcessNumbers(files, strict=True).sentence("{proofread_changes} החלפות.")


def test_lenient_numbers_leave_the_sentence_out_and_log_why(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """The preview with steps 1 to 5 only: their sentences are filled, the later ones left out."""
    files, _ = _files(tmp_path)
    files = dataclasses.replace(files, plan=tmp_path / "no-plan.json", pages=tmp_path / "no-pages.json",
                                assignments=tmp_path / "no-assignments.json",
                                suggestions=tmp_path / "no-suggestions.json")
    numbers = ProcessNumbers(files, strict=False)
    with caplog.at_level(logging.WARNING, logger="step_11_site.process_numbers"):
        body = about_body(numbers)
        assert numbers.sentence("{messages} ו-{plan_pages}") is None
    filled = {"messages": "2", "conversations": "2", "kept_conversations": "1", "claims": "5",
              "withheld_claims": "1", "entities": "2"}
    assert _number_lines(body) == [f"    {step['numbers'].format(**filled)}" for step in ABOUT["steps"][:5]]
    for name in ("plan_pages", "plan_labels", "placed_claims", "pages", "review_suggestions", "entity_tags"):
        assert any(f"{{{name}}}" in record.getMessage() for record in caplog.records), name


def test_every_numbers_sentence_of_config_uses_known_placeholders() -> None:
    known = {*PipelineCounts(PipelineFiles()).counters(), *BUILD_COUNTS}
    used = [name for step in ABOUT["steps"] if "numbers" in step for name in placeholders(step["numbers"])]
    assert used and set(used) <= known
    assert known <= set(used)  # every count the owner asked for is on the page


def test_the_build_fills_every_sentence_and_stops_on_a_missing_file(tmp_path: Path) -> None:
    plan = make_site_plan()
    pages = {"agencies": make_page(plan, "agencies", "טקסט.\n")}
    (tmp_path / "ok").mkdir()
    run_site(tmp_path / "ok", plan, pages)
    about = (tmp_path / "ok" / "docs" / "about.md").read_text(encoding="utf-8")
    twin = next((tmp_path / "ok" / "docs").rglob("about/index.md")).read_text(encoding="utf-8")
    lines = _number_lines(about)
    assert len(lines) == len(ABOUT["steps"]) and not any("{" in line for line in lines)
    assert lines == _number_lines(twin)  # the markdown twin carries the same numbers

    broken = tmp_path / "broken"
    files = write_count_inputs(broken / "counted")
    files.suggestions.unlink()
    with pytest.raises(MissingNumber, match=r"\{review_suggestions\}.*suggestions\.json"):
        _run_site_with(broken, plan, pages, files)
    assert not (broken / "docs").exists() and not (broken / "mkdocs.yml").exists()


def _run_site_with(root: Path, plan: dict[str, Any], pages: dict[str, Any], files: PipelineFiles) -> None:
    """``run_site`` with the count inputs ``files`` instead of fresh ones."""
    threads = _write(root / "threads.json", make_threads("2023-01-15T09:30:00", "2023-02-01T10:00:00"))
    run(plan_path=_write(root / "plan.json", plan), pages_path=_write(root / "pages.json", {"pages": pages, "metadata": {}}),
        sources=write_claim_inputs(claim_records(4), root), threads_path=threads, docs_dir=root / "docs",
        mkdocs_path=root / "mkdocs.yml", decisions_path=root / "decisions.json", numbers_files=files,
        anchors_path=root / ANCHORS_FILE, llm=FakeAnchors())
