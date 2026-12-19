"""The differences of two page bodies as the fewest replacements (task 127b,
``page_engine.model.body_diff``): every ``old`` stands once in the body before, every ``new``
once in the body after, the list turns one into the other and, reversed, back. Made-up Hebrew;
no real data."""

from __future__ import annotations

import random
import re
import time
from collections.abc import Callable

import pytest

from page_engine.fixes.fix import edited_body
from page_engine.model.body_diff import applied, replacements, reversed_edits
from page_engine.model.edits import find_once
from tests.editor_support import long_body

MARK = re.compile(r"\[\^[^\]\s]+\]")
LINK = re.compile(r"\[\[[^\]]*\]\]")
A, B, C = "g-aaaa1111", "g-bbbb2222", "g-cccc3333"
BEFORE = (f"פתיח על מרפאות בעיר.[^{A}]\n\n"
          "## בדיקות\n\n"
          f"משפט על בדיקות.[^{B}] ראו גם [[costs|עלויות]] ועוד משפט על בדיקות.[^{C}]\n\n"
          "- פריט אחד על בדיקות\n"
          "- פריט שני על בדיקות\n\n"
          "## תורים\n\n"
          f"משפט על תורים.[^{A}]\n")


def check(before: str, after: str) -> list[dict[str, str]]:
    """The replacements, held to the module's promises."""
    edits = replacements(before, after)
    for edit in edits:
        assert edit["old"] and edit["new"]
        assert find_once(before, edit["old"]) is not None
        assert find_once(after, edit["new"]) is not None
    assert applied(before, edits) == after
    assert edited_body(before, edits) == after  # as a fix's edits apply
    assert applied(after, reversed_edits(edits)) == before
    return edits


def test_the_same_body_has_no_difference() -> None:
    assert replacements(BEFORE, BEFORE) == []


def test_a_word_put_in_is_one_short_replacement() -> None:
    after = BEFORE.replace("פתיח על מרפאות", "פתיח קצר על מרפאות")
    assert check(BEFORE, after) == [{"old": "פתיח על ", "new": "פתיח קצר על "}]


def test_a_heading_changed_and_a_list_item_removed_are_two_replacements() -> None:
    after = BEFORE.replace("## בדיקות\n", "## בדיקות דם\n").replace(
        "- פריט שני על בדיקות\n", "")
    edits = check(BEFORE, after)
    assert len(edits) == 2
    assert "בדיקות דם" in edits[0]["new"] and "פריט שני" in edits[1]["old"]
    assert "פריט שני" not in edits[1]["new"]


def test_a_mark_and_a_link_are_never_cut_in_two() -> None:
    after = BEFORE.replace(f"בדיקות.[^{B}] ראו", "בדיקות. ראו").replace(
        "[[costs|עלויות]]", "[[costs|מחירים]]")
    edits = check(BEFORE, after)
    olds = "".join(edit["old"] for edit in edits)
    assert f"[^{B}]" in olds and "[[costs|עלויות]]" in olds
    for edit in edits:
        assert edit["old"].count("[[") == len(LINK.findall(edit["old"]))
        assert edit["old"].count("[^") == len(MARK.findall(edit["old"]))


def test_a_change_in_text_that_repeats_takes_enough_around_it_to_stand_once() -> None:
    after = BEFORE.replace("ועוד משפט על בדיקות", "ועוד משפט על הבדיקות")
    [edit] = check(BEFORE, after)
    assert BEFORE.count("על בדיקות") > 1 and BEFORE.count(edit["old"]) == 1


def test_a_whole_section_deleted_and_one_typed_from_nothing() -> None:
    start = BEFORE.index("## תורים")
    check(BEFORE, BEFORE[:start].rstrip() + "\n")
    check(BEFORE, BEFORE + "\n## חדש\n\nמשפט חדש לגמרי.\n")
    check("א\n", "ב\n")


@pytest.mark.parametrize("after", [
    BEFORE.replace("משפט", "שורה"),
    BEFORE.replace("\n\n", "\n\n\n", 1),
    "שורה אחת בלבד.\n",
])
def test_any_change_applies_and_reverses(after: str) -> None:
    check(BEFORE, after)


def test_a_deleted_mark_comes_with_a_word_so_that_it_reads_alone() -> None:
    [edit] = check(BEFORE, BEFORE.replace(f"משפט על בדיקות.[^{B}]", "משפט על בדיקות."))
    assert f"[^{B}]" in edit["old"]
    assert all(re.search(r"\w", MARK.sub("", text)) for text in (edit["old"], edit["new"]))


def test_an_empty_body_has_no_replacements() -> None:
    with pytest.raises(ValueError, match="empty body"):
        replacements(BEFORE, "")


VOCABULARY = "אחת שתיים שלוש ארבע חמש שש שבע שמונה תשע עשר מילה דף טקסט שורה".split()


def _one_line(words: int, seed: int) -> str:
    chosen = random.Random(seed)
    return " ".join(chosen.choice(VOCABULARY) for _ in range(words)) + "\n"


@pytest.mark.parametrize("change", [
    lambda body: body.replace("\n\n", "\n\n\n\n"),             # every blank line doubled
    lambda body: _one_line(8000, 1),                           # 8,000 words on one line
    lambda body: body.replace("\n\n", " ", 30),                # 30 paragraphs joined
])
def test_any_change_of_a_long_page_answers_fast(change: Callable[[str], str]) -> None:
    before = long_body()
    after = change(before)
    start = time.perf_counter()
    check(before, after)
    assert time.perf_counter() - start < 1.0


def test_a_long_line_with_a_few_words_changed_answers_fast() -> None:
    before = _one_line(8000, 2)
    words = before.split()
    words[100], words[5000] = "חדשה", "אחרת"
    start = time.perf_counter()
    check(before, " ".join(words) + "\n")
    assert time.perf_counter() - start < 1.0


def _mutated(lines: list[str], chosen: random.Random) -> str:
    """``lines`` with a few changes: characters put in, taken out or replaced, lines moved,
    doubled or deleted, white space at line ends."""
    lines = list(lines)
    for _ in range(chosen.randint(1, 4)):
        kind, at = chosen.randrange(6), chosen.randrange(len(lines))
        if kind == 0 and lines[at]:
            spot = chosen.randrange(len(lines[at]))
            piece = chosen.choice(["א", " ", ".", "\n", f"[^{A}]", "מילה "])
            lines[at] = lines[at][:spot] + chosen.choice(["", piece]) + lines[at][spot + 1:]
        elif kind == 1:
            lines.insert(chosen.randrange(len(lines)), lines.pop(at))
        elif kind == 2:
            lines.insert(at, lines[at])
        elif kind == 3 and len(lines) > 1:
            lines.pop(at)
        elif kind == 4:
            lines[at] = lines[at] + chosen.choice([" ", "  ", "\t"])
        elif kind == 5:
            spot = chosen.randrange(len(lines[at]) + 1)
            lines[at] = lines[at][:spot] + chosen.choice(VOCABULARY) + lines[at][spot:]
    return "\n".join(lines)


def test_random_changes_always_apply_exactly_both_ways() -> None:
    chosen = random.Random(127)
    lines = long_body(2).split("\n")
    tried = 0
    for _ in range(300):
        after = _mutated(lines, chosen)
        before = "\n".join(lines)
        if not after or after == before:
            continue
        check(before, after)
        tried += 1
    assert tried > 250
