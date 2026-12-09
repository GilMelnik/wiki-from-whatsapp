"""The process in numbers on the about page (``step_11_site.process_numbers``): every placeholder
counted from synthetic files, the thousands separator, the ratios and their formats, the unknown
placeholder, the strict build that stops on a missing file (or a ratio that cannot be made) and
the lenient preview that leaves the sentence out."""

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
    RATIOS,
    MissingNumber,
    PipelineCounts,
    PipelineFiles,
    ProcessNumbers,
    placeholders,
)
from step_11_site.run import run
from tests.claim_fixtures import claim_record, claim_records, write_claim_inputs
from tests.site_fixtures import (
    ANCHORS_FILE,
    PLAN_CLAIMS,
    PLAN_PROMPT_CLAIMS,
    FakeAnchors,
    make_page,
    make_site_plan,
    make_threads,
    run_site,
    write_count_inputs,
)
from utils.config import section

ABOUT = section("site")["about"]
EDITS = [{"old": "א", "new": "ב", "kind": "word", "why": "w"}] * 2


def _records() -> list[dict[str, Any]]:
    """Four records the rule keeps, and one it withholds (negative, an entity, one supporter)."""
    return [*claim_records(4), claim_record(5, stance="negative", supporter_count=1)]


def _write(path: Path, payload: Any) -> Path:
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _paragraphs(text: str) -> list[str]:
    return [paragraph.strip() for paragraph in text.split("\n\n") if paragraph.strip()]


def _number_paragraphs(about: str) -> list[str]:
    """The paragraphs inside the steps (indented) that the page without numbers lacks: the numbers."""
    plain = set(_paragraphs(about_body()))
    inside = [paragraph.strip() for paragraph in about.split("\n\n") if paragraph.startswith("    ")]
    return [paragraph for paragraph in inside if paragraph not in plain]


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
        "plan_claims": PLAN_CLAIMS,
        "plan_prompt_claims": PLAN_PROMPT_CLAIMS,
        "plan_pages": len(plan["pages"]),
        "plan_labels": len(plan["labels"]),
        "placed_claims": 1,
        "pages": 2,
        "placement_findings": 2,  # the third has a problem
        "moved_units": 1,  # the other move was undone
        "fixes_proposed": 3,  # also the one dropped when its page was asked again
        "fixes_accepted": 1,
        "proofread_changes": 2,
    }


def test_numbers_get_a_thousands_separator(tmp_path: Path) -> None:
    export = [{"id": f"m{n}", "date": "15/01/2023", "time": "09:30", "sender": "s", "text": "x"} for n in range(1234)]
    files = PipelineFiles(export=_write(tmp_path / "export.json", export))
    numbers = ProcessNumbers(files, strict=True).with_counts(entity_tags=1000000)
    assert numbers.sentence("{messages} הודעות, {entity_tags} תגיות.") == "1,234 הודעות, 1,000,000 תגיות."


def test_ratios_are_averages_with_one_decimal_and_percents_with_one_below_ten() -> None:
    numbers = ProcessNumbers(PipelineFiles(), strict=True).with_counts(
        messages=12_200, conversations=1000, kept_conversations=780, claims=4992, withheld_claims=140,
        plan_claims=7802, plan_prompt_claims=6343, placed_claims=4992)
    sentence = ("{messages_per_conversation} {kept_percent}% {claims_per_conversation} {withheld_percent}% "
                "{plan_prompt_percent}% {placed_percent}%")
    assert numbers.sentence(sentence) == "12.2 78% 6.4 2.8% 81% 100%"
    assert set(placeholders(sentence)) == set(RATIOS)


@pytest.mark.parametrize("strict", [True, False])
def test_a_ratio_over_zero_is_missing_and_named(strict: bool, caplog: pytest.LogCaptureFixture) -> None:
    numbers = ProcessNumbers(PipelineFiles(), strict=strict).with_counts(plan_claims=0, plan_prompt_claims=0)
    with caplog.at_level(logging.WARNING, logger="step_11_site.process_numbers"):
        if strict:
            with pytest.raises(MissingNumber, match=r"\{plan_prompt_percent\}.*divides by \{plan_claims\}, which is 0"):
                numbers.sentence("{plan_prompt_percent}%")
        else:
            assert numbers.sentence("{plan_prompt_percent}%") is None
            assert "{plan_prompt_percent}" in caplog.text and "which is 0" in caplog.text


def test_a_ratio_whose_part_is_missing_names_both(tmp_path: Path) -> None:
    files = PipelineFiles(classified=tmp_path / "nowhere" / "classified.json")
    with pytest.raises(MissingNumber, match=r"\{kept_percent\}.*\{kept_conversations\}.*nowhere/classified\.json"):
        ProcessNumbers(files, strict=True).sentence("({kept_percent}%)")


@pytest.mark.parametrize("field, name", [("claim_count", "plan_claims"), ("shown_claim_count", "plan_prompt_claims")])
def test_a_plan_without_its_claim_counts_is_missing_them(tmp_path: Path, field: str, name: str) -> None:
    plan = make_site_plan()
    del plan["metadata"][field]
    files = PipelineFiles(plan=_write(tmp_path / "plan.json", plan))
    with pytest.raises(MissingNumber, match=rf"\{{{name}\}}.*plan\.json has no metadata\.{field}"):
        ProcessNumbers(files, strict=True).sentence(f"{{{name}}}")
    assert ProcessNumbers(files, strict=False).sentence("{plan_prompt_percent}%") is None


@pytest.mark.parametrize("strict", [True, False])
def test_an_unknown_placeholder_is_an_error_that_names_it(strict: bool) -> None:
    with pytest.raises(ValueError, match=r"\{mesages\}"):
        ProcessNumbers(PipelineFiles(), strict=strict).sentence("{mesages} הודעות.")


def test_strict_numbers_name_the_placeholder_and_the_missing_file(tmp_path: Path) -> None:
    files = PipelineFiles(placement=tmp_path / "nowhere" / "placement.json")
    with pytest.raises(MissingNumber, match=r"\{placement_findings\}.*step 9.*nowhere/placement\.json"):
        ProcessNumbers(files, strict=True).sentence("{placement_findings} ממצאים.")
    with pytest.raises(MissingNumber, match=r"\{entity_tags\}.*while step 11 builds"):
        ProcessNumbers(files, strict=True).sentence("{entity_tags} תגיות.")


def test_proofreading_that_never_ran_is_missing_not_zero(tmp_path: Path) -> None:
    files, _ = _files(tmp_path)
    files.proofread.unlink()
    with pytest.raises(MissingNumber, match=r"\{proofread_changes\}.*step 10"):
        ProcessNumbers(files, strict=True).sentence("{proofread_changes} החלפות.")


def test_step_9_with_nothing_moved_counts_no_move(tmp_path: Path) -> None:
    files, _ = _files(tmp_path)
    files.moves.unlink()  # the owner never moved anything: there is no move log
    step_9 = next(step for step in ABOUT["steps"] if "{moved_units}" in step.get("numbers", ""))
    sentence = ProcessNumbers(files, strict=True).sentence(step_9["numbers"])
    assert sentence == step_9["numbers"].format(placement_findings=2, moved_units=0)


def test_lenient_numbers_leave_the_sentence_out_and_log_why(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """The preview with steps 1 to 5 only: their sentences are filled, the later ones left out."""
    files, _ = _files(tmp_path)
    files = dataclasses.replace(files, plan=tmp_path / "no-plan.json", pages=tmp_path / "no-pages.json",
                                assignments=tmp_path / "no-assignments.json",
                                placement=tmp_path / "no-placement.json")
    numbers = ProcessNumbers(files, strict=False)
    with caplog.at_level(logging.WARNING, logger="step_11_site.process_numbers"):
        body = about_body(numbers)
        assert numbers.sentence("{messages} ו-{plan_pages}") is None
    filled = {"messages": "2", "conversations": "2", "messages_per_conversation": "1.0", "kept_conversations": "1",
              "kept_percent": "50", "claims": "5", "claims_per_conversation": "5.0", "withheld_claims": "1",
              "withheld_percent": "20", "entities": "2"}
    assert _number_paragraphs(body) == [step["numbers"].format(**filled) for step in ABOUT["steps"][:5]]
    for name in ("plan_claims", "plan_prompt_percent", "plan_pages", "plan_labels", "placed_claims", "placed_percent",
                 "pages", "placement_findings", "entity_tags"):
        assert any(f"{{{name}}}" in record.getMessage() for record in caplog.records), name


def test_every_numbers_sentence_of_config_uses_known_placeholders() -> None:
    known = ProcessNumbers(PipelineFiles(), strict=True).known()
    assert known == {*PipelineCounts(PipelineFiles()).counters(), *BUILD_COUNTS, *RATIOS}
    assert all({ratio.numerator, ratio.denominator} <= known - set(RATIOS) for ratio in RATIOS.values())
    used = [name for step in ABOUT["steps"] if "numbers" in step for name in placeholders(step["numbers"])]
    assert used and set(used) <= known
    # every count the owner asked for is on the page; the fixes' counts (task 98) wait for the
    # owner's wording of their sentence
    assert known - {"fixes_proposed", "fixes_accepted"} <= set(used)


def test_the_build_fills_every_sentence_and_stops_on_a_missing_file(tmp_path: Path) -> None:
    plan = make_site_plan()
    pages = {"agencies": make_page(plan, "agencies", "טקסט.\n")}
    (tmp_path / "ok").mkdir()
    run_site(tmp_path / "ok", plan, pages)
    about = (tmp_path / "ok" / "docs" / "about.md").read_text(encoding="utf-8")
    twin = next((tmp_path / "ok" / "docs").rglob("about/index.md")).read_text(encoding="utf-8")
    lines = _number_paragraphs(about)
    assert len(lines) == sum(len(_paragraphs(step["numbers"])) for step in ABOUT["steps"])
    assert not any("{" in line for line in lines)
    assert lines == _number_paragraphs(twin)  # the markdown twin carries the same numbers

    broken = tmp_path / "broken"
    files = write_count_inputs(broken / "counted")
    files.placement.unlink()
    with pytest.raises(MissingNumber, match=r"\{placement_findings\}.*placement\.json"):
        _run_site_with(broken, plan, pages, files)
    assert not (broken / "docs").exists() and not (broken / "mkdocs.yml").exists()


def _run_site_with(root: Path, plan: dict[str, Any], pages: dict[str, Any], files: PipelineFiles) -> None:
    """``run_site`` with the count inputs ``files`` instead of fresh ones."""
    threads = _write(root / "threads.json", make_threads("2023-01-15T09:30:00", "2023-02-01T10:00:00"))
    run(plan_path=_write(root / "plan.json", plan), pages_path=_write(root / "pages.json", {"pages": pages, "metadata": {}}),
        sources=write_claim_inputs(claim_records(4), root), threads_path=threads, docs_dir=root / "docs",
        mkdocs_path=root / "mkdocs.yml", decisions_path=root / "decisions.json", numbers_files=files,
        anchors_path=root / ANCHORS_FILE, llm=FakeAnchors())
