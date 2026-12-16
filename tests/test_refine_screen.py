"""What the screen of the refined sections reads (task 121): a refined section drawn WHOLE (every
paragraph of the section in one passage, the untouched ones as context), a reviewer's version
of it drawn whole over the model's change, and ``GET /refine/page``'s ``claims`` (the text of
each claim a section leaves out or cites now) and ``ask.proposals``. Synthetic Hebrew; no
model."""

from __future__ import annotations

from pathlib import Path

from page_engine.fixes.refine import units
from review_tool.tools.outline.fix_highlights import fix_passages
from review_tool.tools.outline.highlights import ADDED, CHANGED, CONTEXT, REMOVED, plain
from review_tool.tools.outline.refine import section_drawing
from review_tool.tools.outline.version_highlights import READS
from tests.pages_fixtures import IDS, page_claims
from tests.test_refine_reviews import A, B, C, FIRST, Setup, leaving_c_out, review

PARAGRAPHS = ["פסקה ראשונה שמשתנה בסוף שלה כאן.", "פסקה שנייה שנשארת כמו שהיא.",
              "פסקה שלישית שנשארת גם היא.", "פסקה רביעית שנשארת בלי שינוי.",
              "פסקה חמישית ואחרונה שמתקצרת מאוד בהצעה."]
SECTION = "\n\n".join(PARAGRAPHS)
BODY = f"פתיח קצר של הדף.\n\n## חלק [[costs|ראשון]]\n\n{SECTION}\n\n## חלק שני\n\nעוד טקסט.\n"
SHORTER = SECTION.replace("בסוף שלה כאן", "בסוף").replace("ואחרונה שמתקצרת מאוד בהצעה",
                                                         "שמתקצרת")


def visible(link: object) -> str:
    return "ראשון"


def joined(passage: dict) -> str:
    return "\n\n".join(part["text"] for part in passage["parts"])


def test_a_refined_section_is_drawn_whole() -> None:
    edits = [{"old": SECTION, "new": SHORTER}]
    assert len(fix_passages(BODY, edits, visible)["passages"]) == 2  # a fix's drawing cuts it
    drawn = section_drawing(BODY, edits, None, visible)
    [passage] = drawn["passages"]
    assert drawn["undrawn"] == [] and "against_model" not in drawn
    assert passage["where"] == ["חלק ראשון"]
    assert [part["kind"] for part in passage["parts"]] == [CHANGED, CONTEXT, CHANGED]
    assert passage["parts"][1]["text"] == "\n\n".join(PARAGRAPHS[1:4])
    assert plain(joined(passage), ADDED) == SECTION
    assert plain(joined(passage), REMOVED) == SHORTER


def test_the_opening_and_a_section_that_does_not_change() -> None:
    edits = [{"old": "פתיח קצר של הדף.", "new": "פתיח של הדף."}]
    [passage] = section_drawing(BODY, edits, None, visible)["passages"]
    assert passage["where"] == [] and [part["kind"] for part in passage["parts"]] == [CHANGED]
    same = section_drawing(BODY, [{"old": SECTION, "new": SECTION}], None, visible)
    assert same["passages"] == [] and same["undrawn"] == [
        {"old": SECTION, "new": SECTION, "found": True}]


def test_a_reviewers_version_is_drawn_whole_over_the_models_change() -> None:
    model = [{"old": SECTION, "new": SHORTER}]
    version = [{"old": SECTION, "new": SHORTER.replace("שמתקצרת", "קצרה")}]
    drawn = section_drawing(BODY, version, model, visible)
    [passage] = drawn["passages"]
    assert drawn["against_model"] is True and passage["where"] == ["חלק ראשון"]
    assert [part["kind"] for part in passage["parts"]] == [CHANGED, CONTEXT, CHANGED]
    text = joined(passage)
    assert plain(text, READS["P"]) == SECTION
    assert plain(text, READS["R"]) == version[0]["new"]
    # the model's change cannot be drawn: the version is drawn whole against the page alone
    gone = section_drawing(BODY, version, [{"old": "אין כזה", "new": "x"}], visible)
    assert gone["against_model"] is False and len(gone["passages"]) == 1


def test_a_drawing_that_reaches_outside_the_section_is_drawn_as_a_fix() -> None:
    edits = [{"old": PARAGRAPHS[4], "new": "קצר."}, {"old": "עוד טקסט.", "new": "עוד."}]
    drawn = section_drawing(BODY, edits, None, visible)
    assert drawn["passages"] == fix_passages(BODY, edits, visible)["passages"]


def test_the_page_names_the_claims_and_draws_each_section_whole(tmp_path: Path) -> None:
    setup = Setup(tmp_path)
    setup.write_reviews({FIRST: [review("reader-1", "minor", leaving_c_out(setup))]})
    shown = setup.page()
    texts = {IDS[n]: " ".join(record["claim_text"].split())
             for n, record in enumerate(page_claims())}
    # the claims cited in the two sections (A, B, C), each with its record's text
    assert shown["claims"] == {sid: texts[sid] for sid in (A, B, C)}
    assert shown["ask"]["proposals"] == 2 and shown["ask"]["sections"] == 3
    first = shown["fixes"][0]
    [passage] = first["passages"]
    assert passage["where"] == ["חלק ראשון"]
    assert plain(joined(passage), ADDED) == units(setup.ws.page()["body_md"])[1].text
    [suggestion] = [one["suggestion"] for one in first["reviews"]["shown"]]
    assert suggestion["against_model"] is True and len(suggestion["passages"]) == 1
