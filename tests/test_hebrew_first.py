"""The rule "Hebrew first" (``step_6_plan.hebrew_first``): what fails, what must never be a false
alarm, the plan's validation and the site's warning. Every text here is made up."""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

import pytest

from step_6_plan import operations as ops
from step_6_plan.hebrew_first import HEADING, LIST_ITEM, SENTENCE, fails, latin_first
from step_6_plan.model import PlanError, sync_pages, validation_errors
from step_12_site.info_pages import HOME_FILE, SOURCES, OwnSources
from step_12_site.run import latin_first_texts
from tests.pages_fixtures import IDS
from tests.plan_fixtures import make_plan
from tests.site_fixtures import make_page, make_site_plan, run_site
from utils.config import PROJECT_ROOT

MARK = f"[^{IDS[0]}]"


@pytest.mark.parametrize(("text", "failed"), [
    ("בדיקת NIPT מזהה בעיות", False),          # Hebrew first
    ("Wise גובה עמלה קטנה", True),             # Latin first, with Hebrew
    ("RSV", False),                            # Latin only: a name
    ("Wise Bank Ltd", False),
    ("2023 הייתה שנה טובה", False),            # a digit, then Hebrew
    ("3 weeks לפני הטיסה", True),              # a digit, then Latin, then Hebrew
    ("[[wise|Wise]] גובה עמלה", True),         # a link: judged by its text
    ("[[wise|ווייז]] גובה עמלה", False),
    ("[[label:usa|ארה\"ב]] Wise", False),
    ("[Wise](https://wise.example.com) גובה", True),
    ("[ווייז](https://wise.example.com) Wise", False),
    ("**Wise** גובה עמלה", True),              # bold at the start
    ("«Wise» גובה עמלה", True),
    (f"{MARK} גובה עמלה", False),               # a footnote mark is not text
    ("", False),
])
def test_a_unit_fails_when_it_holds_hebrew_and_opens_with_a_latin_letter(text: str,
                                                                         failed: bool) -> None:
    assert fails(text) is failed


def _found(body: str) -> list[tuple[str, str]]:
    return [(unit.kind, unit.text) for unit in latin_first(body)]


def test_headings_list_items_quotes_and_paragraph_starts_are_units() -> None:
    body = ("## Wise גובה עמלה\n\n### RSV\n\n#### Wise חדש\n\n###### בדיקת NIPT\n\n"
            "- Wise גובה\n- בדיקת NIPT\n  - Wise בפנים\n1. Wise ממוספר\n\n"
            "> Wise בציטוט\n> - Wise פריט בציטוט\n\nWise פותח פסקה.\n")
    assert _found(body) == [(HEADING, "Wise גובה עמלה"), (HEADING, "Wise חדש"),
                            (LIST_ITEM, "Wise גובה"), (LIST_ITEM, "Wise בפנים"),
                            (LIST_ITEM, "Wise ממוספר"), (SENTENCE, "Wise בציטוט"),
                            (LIST_ITEM, "Wise פריט בציטוט"), (SENTENCE, "Wise פותח פסקה.")]


@pytest.mark.parametrize("line", [
    "כתבו לכתובת name@clinic.example.com ונחזור אליכם.",
    "הפרטים באתר www.site.example.co.il והם מעודכנים.",
    "האתר site.example.com עובד טוב.",
    "השגרירות של ה-U.S. Embassy ממליצה לבוא מוקדם.",
    "בפגישה הם אמרו a.m. Monday שזה מתאים.",
    "ביקרנו אצל Dr. Smith שהסביר הכול.",
    "הוא הסביר בעזרת J. Smith שזה בסדר.",
    "המחיר עלה ב-2.5 אחוזים.",
    f"המרפאה של John Smith.{MARK} הבדיקה חזרה תקינה.",
    "הם אמרו: Wise עובד טוב.",
    "יש שתי אפשרויות; Wise היא אחת מהן.",
    "יש שתי אפשרויות - Wise היא אחת מהן.",
    "זה עבד. 2023 הייתה שנה טובה.",
])
def test_no_false_alarm_inside_a_hebrew_sentence(line: str) -> None:
    assert _found(f"פתיח.\n\n{line}\n- פריט: {line}\n") == []


@pytest.mark.parametrize("line", [
    "משפט בעברית. Wise גובה עמלה.",
    f"משפט בעברית.{MARK} Wise גובה עמלה.",
    f"משפט בעברית.\"{MARK} Wise גובה עמלה.",
    "האם זה עובד? Wise גובה עמלה.",
])
def test_a_sentence_that_opens_with_a_latin_name_is_caught(line: str) -> None:
    assert _found(f"{line}\n") == [(SENTENCE, "Wise גובה עמלה.")]
    assert _found(f"- {line}\n") == [(SENTENCE, "Wise גובה עמלה.")]


def test_a_paragraph_that_opens_with_a_latin_name_is_caught() -> None:
    assert _found("פתיח.\n\nWise גובה עמלה. וזה בסדר.\n") == [(SENTENCE, "Wise גובה עמלה.")]


# ------------------------------------------------------------------ the plan


def test_a_hebrew_title_or_description_that_opens_with_latin_is_a_plan_error() -> None:
    plan = make_plan()
    assert validation_errors(plan) == []
    plan["pages"]["costs"]["title_he"] = "Wise גובה עמלה"
    plan["labels"]["usa"]["description"] = "IVF בארצות הברית"
    errors = validation_errors(sync_pages(plan))
    assert "page 'costs': the Hebrew title opens with a word in Latin letters; put a Hebrew word " \
           "before it (a title that is only a name in Latin letters is fine)" in errors
    assert "label 'usa': the description opens with a word in Latin letters; put a Hebrew word " \
           "before it" in errors
    assert not any("scope" in error or "alias" in error for error in errors)


def test_a_title_that_is_only_a_latin_name_passes_and_an_edit_is_refused() -> None:
    plan = ops.rename(make_plan(), "costs", "NIPT").plan
    assert validation_errors(plan) == []
    with pytest.raises(PlanError, match="category 'medical': the description opens"):
        ops.edit(plan, "medical", {"description": "Wise ותשלומים"})
    ops.edit(plan, "medical", {"description": "תשלומים דרך Wise"})


# ------------------------------------------------------------------ the site's own pages


def test_the_site_warns_about_its_own_pages_and_builds(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """The home page's source opens with a word in Latin letters (an owner's edit taken in from
    the repository, say): a warning, never a refusal."""
    plan = make_site_plan()
    pages = {"agencies": make_page(plan, "agencies", "Wise פותח עמוד של ויקי.\n")}
    own = OwnSources(tmp_path / "repo")
    for source in SOURCES.values():
        (own.root / source).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PROJECT_ROOT / source, own.root / source)
    own.path(HOME_FILE).write_text("Wise ויקי מ-{first} עד {last}.\n", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        result = run_site(tmp_path, plan, pages, own=own)
    assert result["published"] == 1
    home = [text for text in result["latin_first"] if text.startswith("index.md: ")]
    assert home and home[0].startswith("index.md: sentence «Wise ויקי מ-")
    assert not any(text.startswith("agencies.md") for text in result["latin_first"])
    assert any("Latin letters" in record.message and "index.md" in record.message
               for record in caplog.records)


def test_the_site_report_reads_titles_descriptions_and_the_body() -> None:
    files = {"a.md": "---\ntitle: Wise גובה\ndescription: תיאור\n---\n\n## RSV\n\n- Wise פריט\n"}
    assert latin_first_texts(files, ["a.md"]) == ["a.md: title «Wise גובה»",
                                                  "a.md: list item «Wise פריט»"]
