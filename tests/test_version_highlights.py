"""A reviewer's version of a fix drawn over the model's (``review_tool.tools.outline.
version_highlights``, task 117): the cases that matter, the three texts read back from many
made-up versions, a version equal to the model's drawn as the model's, the fallbacks, and no
mark inside a line's marker or an inline unit. Made-up Hebrew pages; no model."""

from __future__ import annotations

import random
import re
from typing import Any

import pytest

from page_engine.model.edits import locate, spliced, touching
from page_engine.model.paragraphs import blocks_in
from review_tool.tools.outline.fix_highlights import fix_passages
from review_tool.tools.outline.highlights import CLOSE, LINE_LEAD, OPEN, edited, plain
from review_tool.tools.outline.version_highlights import (
    READS,
    version_marked,
    version_passages,
)
from review_tool.tools.outline.words import ABSORBED

PAGE = ("פתיח ראשון של הדף על הנושא.\n\n"
        "## סעיף [[costs|עלויות]]\n\n"
        "פסקה ראשונה בסעיף עם כמה מילים.[^g-00000001] משפט שני עם **מילה מודגשת** בתוכו.\n\n"
        "פסקה שנייה בסעיף. משפט שני כאן. משפט שלישי בסוף.\n\n"
        "### תת סעיף\n\n"
        "- פריט אחד ברשימה\n- פריט שני ברשימה\n\n"
        "פסקה בתת הסעיף עם [קישור](https://example.org) באמצע.[^g-00000002]\n\n"
        "## סעיף אחרון\n\n"
        "פסקה אחרונה של הדף.\n")
SECOND = "פסקה שנייה בסעיף. משפט שני כאן. משפט שלישי בסוף."
NEW = "פסקה חדשה של המודל על המרפאה והתור הארוך."
LAST = "פסקה אחרונה של הדף."
TEXTS = {"P": 0, "M": 1, "R": 2}


def _edits(pairs: list[tuple[str, str]]) -> list[dict[str, str]]:
    return [{"old": old, "new": new} for old, new in pairs]


def _made(body: str, edits: list[dict[str, str]]) -> str:
    return spliced(body, [locate(body, edit) for edit in edits])


def _shown(text: str) -> str:
    """Marks written ``X[…]`` with their kind letter."""
    return re.sub(f"{OPEN}(.)", r"\1[", text).replace(CLOSE, "]")


def _regions(model: list[tuple[str, str]], version: list[tuple[str, str]]) -> list[str]:
    """The marked regions of a version over the model's fix, shown, each checked to read
    back, block by block, as the page, the model's page and the version's page."""
    found = version_marked(PAGE, _edits(model), _edits(version))
    assert found is not None and found[1] == []
    _check_reads(found[0], _edits(model), _edits(version))
    return [_shown(marked) for _, _, marked in found[0]]


def _blocks(text: str) -> list[str]:
    return [block.text for block in blocks_in(text, 0, len(text))]


def _check_reads(spans: Any, model: list[dict[str, str]], version: list[dict[str, str]]) -> None:
    marked = edited(PAGE, 0, len(PAGE), spans)[0]
    for name, text in (("P", PAGE), ("M", _made(PAGE, model)), ("R", _made(PAGE, version))):
        assert _blocks(plain(marked, READS[name])) == _blocks(text), name
    _check_units(marked)


_UNIT = re.compile(r"\[\^[^\]\s]+\]|\[\[[^\]\n]*\]\]|\[[^\]\n]+\]\([^)\s]+\)|\*\*.+?\*\*")


def _check_units(marked: str) -> None:
    """No mark inside a line's heading, list or quote marker, or inside an inline unit."""
    for line in marked.split("\n"):
        bare = plain(line)
        lead = LINE_LEAD.match(bare).group()
        assert line.startswith(lead), line
        cuts, at = set(), 0
        for char in re.sub(f"{OPEN}.", OPEN, line):
            if char in (OPEN, CLOSE):
                cuts.add(at)
            else:
                at += 1
        for unit in _UNIT.finditer(bare):
            assert not any(unit.start() < cut < unit.end() for cut in cuts), line


# --------------------------------------------------------------------------- the cases


def test_the_version_changes_one_word_of_the_model_s_new_paragraph() -> None:
    other = NEW.replace("הארוך", "הקצר")
    assert _regions([(SECOND, f"{SECOND}\n\n{NEW}")], [(SECOND, f"{SECOND}\n\n{other}")]) == [
        f"{SECOND}\n\nA[פסקה חדשה של המודל על המרפאה והתור ]O[הארוך]V[הקצר]A[.]"]


def test_the_version_adds_a_sentence_to_the_model_s_paragraph() -> None:
    assert _regions([(SECOND, f"{SECOND}\n\n{NEW}")],
                    [(SECOND, f"{SECOND}\n\n{NEW} ועוד משפט מהקורא.")]) == [
        f"{SECOND}\n\nA[{NEW}]V[ ועוד משפט מהקורא.]"]


TWO = "משפט ראשון של המודל.[^g-00000003] משפט שני של המודל."


def test_the_version_drops_a_sentence_of_the_model_s_paragraph() -> None:
    assert _regions([(SECOND, f"{SECOND}\n\n{TWO}")],
                    [(SECOND, f"{SECOND}\n\nמשפט ראשון של המודל.[^g-00000003]")]) == [
        f"{SECOND}\n\nA[משפט ראשון של המודל.[^g-00000003]]O[ משפט שני של המודל.]"]


def test_the_version_moves_a_reference_mark() -> None:
    moved = "משפט ראשון של המודל. משפט שני של המודל.[^g-00000003]"
    assert _regions([(SECOND, f"{SECOND}\n\n{TWO}")], [(SECOND, f"{SECOND}\n\n{moved}")]) == [
        f"{SECOND}\n\nA[משפט ראשון של המודל.]O[[^g-00000003]]A[ משפט שני של המודל.]"
        "V[[^g-00000003]]"]


def test_the_version_leaves_the_model_s_paragraph_out_and_marks_a_sentence_elsewhere() -> None:
    opening = "פתיח ראשון של הדף על הנושא."
    model, version = [(opening, f"{opening}\n\n{NEW}")], [(LAST, f"{LAST}[^g-00000004]")]
    assert _regions(model, version) == [f"{opening}\n\nO[{NEW}]", f"{LAST}V[[^g-00000004]]"]
    drawn = version_passages(PAGE, _edits(model), _edits(version), lambda link: link.text)
    assert drawn["against_model"] and len(drawn["passages"]) == 2
    assert [passage["where"] for passage in drawn["passages"]] == [[], ["סעיף אחרון"]]


def test_the_model_rewords_a_sentence_and_the_version_rewords_it_otherwise() -> None:
    assert _regions([("משפט שני כאן.", "משפט שני ושונה מאוד כאן.")],
                    [("משפט שני כאן.", "משפט אחר לגמרי שכתב הקורא.")]) == [
        "פסקה שנייה בסעיף. משפט D[שני ]O[ושונה מאוד ]D[כאן]V[אחר לגמרי שכתב הקורא]. "
        "משפט שלישי בסוף."]


def test_the_model_deletes_a_sentence_and_the_version_keeps_it() -> None:
    assert _regions([("משפט שני כאן. ", "")], [("פתיח ראשון", "פתיח ראשי")]) == [
        "פתיח D[ראשון]V[ראשי] של הדף על הנושא.",
        "פסקה שנייה בסעיף. משפט K[שני כאן. משפט ]שלישי בסוף."]


def test_the_version_deletes_a_sentence_the_model_keeps() -> None:
    shorter = SECOND.replace(" משפט שלישי בסוף.", "")
    assert _regions([(SECOND, f"{SECOND}\n\n{NEW}")], [(SECOND, f"{shorter}\n\n{NEW}")]) == [
        f"{shorter}D[ משפט שלישי בסוף.]\n\nA[{NEW}]"]


def test_both_add_a_section_one_word_of_its_heading_differs() -> None:
    def section(word: str) -> str:
        return f"{LAST}\n\n## סעיף חדש של {word}\n\nטקסט הסעיף החדש."

    assert _regions([(LAST, section("המודל"))], [(LAST, section("הקורא"))]) == [
        f"{LAST}\n\n## A[סעיף חדש של ]O[המודל]V[הקורא]\n\nA[טקסט הסעיף החדש.]"]


def test_list_items() -> None:
    assert _regions([("- פריט שני ברשימה", "- פריט שני ברשימה\n- פריט שלישי חדש")],
                    [("- פריט שני ברשימה", "- פריט שני ברשימה\n- פריט רביעי חדש")]) == [
        "- פריט שני ברשימה\n- A[פריט ]O[שלישי]V[רביעי]A[ חדש]"]
    # the model deletes an item, the version rewords it: what it keeps of the page is violet
    assert _regions([("- פריט אחד ברשימה\n", "")], [("- פריט אחד ברשימה", "- פריט ראשון ברשימה")]
                    ) == ["- K[פריט ]R[אחד]V[ראשון]K[ ברשימה]\n- פריט שני ברשימה"]


def test_a_version_that_edits_only_where_the_model_does_not() -> None:
    assert _regions([("משפט שני כאן.", "משפט שני ברור כאן.")], [(LAST, "פסקה אחרונה וחדשה.")]) == [
        "פסקה שנייה בסעיף. משפט שני O[ברור ]כאן. משפט שלישי בסוף.",
        "פסקה אחרונה D[של הדף]V[וחדשה]."]


def test_no_confetti_a_mostly_different_stretch_is_replaced_whole() -> None:
    other = "הקורא כתב כאן טקסט אחר על נושא שונה לגמרי של התורים."
    assert _regions([(SECOND, f"{SECOND}\n\n{NEW}")], [(SECOND, f"{SECOND}\n\n{other}")]) == [
        f"{SECOND}\n\nO[{NEW}]\nV[{other}]"]
    # two changes one word apart are one change
    other = NEW.replace("חדשה", "ישנה").replace("המודל", "הקורא")
    assert _regions([(SECOND, f"{SECOND}\n\n{NEW}")], [(SECOND, f"{SECOND}\n\n{other}")]) == [
        f"{SECOND}\n\nA[פסקה ]O[חדשה של המודל]V[ישנה של הקורא]A[ על המרפאה והתור הארוך.]"]


def test_a_run_of_absorbed_words_between_two_changes_goes_with_them_and_one_more_stays() -> None:
    assert ABSORBED == 2
    model = [(SECOND, f"{SECOND}\n\n{NEW}")]
    # of the model's words, two between the version's two changes go with them, three stay
    other = NEW.replace("חדשה", "ישנה").replace("על", "אצל")
    assert _regions(model, [(SECOND, f"{SECOND}\n\n{other}")]) == [
        f"{SECOND}\n\nA[פסקה ]O[חדשה של המודל על]V[ישנה של המודל אצל]A[ המרפאה והתור הארוך.]"]
    other = NEW.replace("חדשה", "ישנה").replace("המרפאה", "הרופא")
    assert _regions(model, [(SECOND, f"{SECOND}\n\n{other}")]) == [
        f"{SECOND}\n\nA[פסקה ]O[חדשה]V[ישנה]A[ של המודל על ]O[המרפאה]V[הרופא]A[ והתור הארוך.]"]


def test_a_long_run_of_the_page_the_version_keeps_is_kept_however_different_the_rest_is() -> None:
    # the model takes a paragraph's end out; the version writes it otherwise, mostly different,
    # keeping three of its words (kept, once) or two (they go with the change)
    model = [(SECOND, "פסקה שנייה.")]
    version = [(SECOND, "פסקה שנייה הקורא כתב משהו אחר לגמרי על משפט שלישי בסוף.")]
    assert _regions(model, version) == [
        "פסקה שנייהR[ בסעיף. משפט שני כאן.]V[ הקורא כתב משהו אחר לגמרי על]K[ משפט שלישי בסוף]."]
    version = [(SECOND, "פסקה שנייה הקורא כתב משהו אחר לגמרי על משפט שלישי.")]
    assert _regions(model, version) == [
        "פסקה שנייהR[ בסעיף. משפט שני כאן. משפט שלישי בסוף]"
        "V[ הקורא כתב משהו אחר לגמרי על משפט שלישי]."]


# --------------------------------------------------------------------------- the properties


def test_a_version_equal_to_the_model_s_is_drawn_as_the_model_s_own() -> None:
    for model in ([(SECOND, f"{SECOND}\n\n{NEW}")], [("כמה מילים", "מעט מילים"), (LAST, "סוף.")],
                  [("- פריט אחד ברשימה\n", ""), ("משפט שני כאן. ", "")]):
        own = fix_passages(PAGE, _edits(model), lambda link: link.text)
        drawn = version_passages(PAGE, _edits(model), _edits(model), lambda link: link.text)
        assert drawn == {**own, "against_model": True}


def _sentences(text: str) -> list[str]:
    return re.findall(r"\S.*?\.(?:\[\^[^\]\s]+\])?(?=\s|$)", text)


def _units(text: str) -> list[str]:
    """A sentence's words, an inline unit (with its spaces) one word."""
    return re.findall(r"\*\*.+?\*\*|\[[^\]]+\]\([^)]+\)|\[\[[^\]]+\]\]|\S+", text)


def _changes(rng: random.Random) -> list[tuple[str, str]]:
    """Some made-up edits of the page's paragraphs, none touching another."""
    paragraphs = [block for block in _blocks(PAGE) if not block.startswith("#")]
    words = ["חדש", "אחר", "של", "על", "המרפאה", "התור", "[^g-00000005]", "**מודגש**"]
    edits = []
    for paragraph in rng.sample(paragraphs, rng.randint(1, 3)):
        line = rng.choice(paragraph.split("\n"))
        content = line[LINE_LEAD.match(line).end():]
        sentences = _sentences(content) or [content]
        sentence = rng.choice(sentences).strip()
        tokens = _units(sentence)
        choice = rng.randrange(6)
        if choice == 0:
            at = rng.randrange(len(tokens))
            new = " ".join([*tokens[:at], rng.choice(words), *tokens[at + 1:]])
        elif choice == 1:
            new = f"{sentence} {' '.join(rng.choices(words, k=4))}."
        elif choice == 2:
            new = f"{paragraph}\n\n{' '.join(rng.choices(words, k=5))}."
            sentence = paragraph
        elif choice == 3:
            new = "" if len(sentences) > 1 else f"{sentence} {rng.choice(words)}"
        elif choice == 4 and line.startswith("- "):
            new = f"{line}\n- {' '.join(rng.choices(words, k=3))}"
            sentence = line
        else:
            new = " ".join([*tokens[:1], *reversed(tokens[1:])])
        if sentence and new != sentence:
            edits.append((sentence, new))
    found = [locate(PAGE, edit) for edit in _edits(edits)]
    return [edit for edit, place, touched in zip(edits, found, touching(found))
            if place is not None and not touched]


def _version_of(rng: random.Random, model: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """A made-up reviewer's version of the model's edits: some kept, some changed, some left
    out, some added."""
    version = []
    for old, new in model:
        roll = rng.randrange(4)
        if roll == 0:
            version.append((old, new))
        elif roll == 1 and new:
            tokens = _units(new)
            at = rng.randrange(len(tokens))
            version.append((old, " ".join([*tokens[:at], "שונה", *tokens[at + 1:]])))
        elif roll == 2:
            version.append((old, f"{new} ועוד מילה."))
    version += _changes(rng)[:rng.randint(0, 1)]
    found = [locate(PAGE, edit) for edit in _edits(version)]
    return [edit for edit, place, touched in zip(version, found, touching(found))
            if place is not None and not touched and edit[0] != edit[1]]


@pytest.mark.parametrize("seed", range(300))
def test_the_three_texts_read_back_from_a_version_s_drawing(seed: int) -> None:
    rng = random.Random(seed)
    model = _changes(rng)
    version = _version_of(rng, model)
    found = version_marked(PAGE, _edits(model), _edits(version))
    assert found is not None
    spans, undrawn = found
    drawn = [edit for edit in _edits(version)
             if {"old": edit["old"], "new": edit["new"], "found": True} not in undrawn]
    _check_reads(spans, _edits(model), drawn)


# --------------------------------------------------------------------------- the fallbacks


def test_a_model_s_fix_that_cannot_be_drawn_falls_back_to_the_page_alone() -> None:
    model = _edits([("טקסט שאינו בדף", "x"), (SECOND, f"{SECOND}\n\n{NEW}")])
    version = _edits([(SECOND, f"{SECOND}\n\n{NEW}")])
    assert version_marked(PAGE, model, version) is None
    drawn = version_passages(PAGE, model, version, lambda link: link.text)
    assert drawn == {**fix_passages(PAGE, version, lambda link: link.text),
                     "against_model": False}
    assert any(OPEN + "A" in part["text"] for part in drawn["passages"][0]["parts"])


def test_a_version_s_edit_that_cannot_be_drawn_stays_undrawn() -> None:
    model = _edits([(SECOND, f"{SECOND}\n\n{NEW}")])
    version = _edits([("טקסט שאינו בדף", "x"), (SECOND, f"{SECOND}\n\n{NEW} עוד.")])
    drawn = version_passages(PAGE, model, version, lambda link: link.text)
    assert drawn["against_model"]
    assert drawn["undrawn"] == [{"old": "טקסט שאינו בדף", "new": "x", "found": False}]
    assert _shown(drawn["passages"][0]["parts"][1]["text"]) == f"A[{NEW}]V[ עוד.]"
