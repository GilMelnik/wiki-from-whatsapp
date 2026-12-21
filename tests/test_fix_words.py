"""The model's proposed change drawn as ONE text with its changes in it, word by word
(``review_tool.tools.outline.fix_highlights.marked_edit``, task 118): the cases that matter, the
page before and after read back from many made-up edits, no mark inside a word, an inline unit
or a line's markers, a few words changed in a long paragraph marked alone, a language edit
drawn no coarser than before, and a reviewer's version equal to the model's drawn as the
model's own. Made-up Hebrew pages; no model."""

from __future__ import annotations

import random
import re

import pytest

from page_engine.model.edits import locate, spliced, touching
from review_tool.tools.outline.fix_highlights import drawable, fix_passages, marked_edit
from review_tool.tools.outline.highlights import (
    ADDED,
    CLOSE,
    LINE_LEAD,
    OPEN,
    REMOVED,
    edited,
    plain,
)
from review_tool.tools.outline.version_highlights import version_passages
from review_tool.tools.outline.words import ABSORBED, PREFIXES

LONG = ("המרפאה בעיר הגדולה מקבלת זוגות מכל הארץ כבר כמה שנים.[^g-00000001] התור לפגישה "
        "הראשונה ארוך מאוד ולפעמים מגיע לשלושה חודשים. כדאי להתקשר מוקדם בבוקר כי הקווים "
        "עמוסים אחר כך. הצוות סבלני ומסביר כל שלב בתהליך בפירוט רב.[^g-00000002] המחיר כולל "
        "את כל הבדיקות הבסיסיות אבל לא את הבדיקות הגנטיות.")
PAGE = ("פתיח של הדף על הדרך הארוכה. משפט שני בפתיח.\n\n"
        "## סעיף [[costs|עלויות]] ראשון\n\n"
        f"{LONG}\n\n"
        "פסקה שנייה עם **מילה מודגשת** בתוכה. משפט עם [קישור](https://example.org) באמצע.[^g-00000003]"
        " משפט שלישי *נטוי* וקצר.\n\n"
        "### תת סעיף\n\n"
        "- פריט ראשון ברשימה\n- פריט שני ברשימה עם מקור.[^g-00000004]\n- פריט שלישי ואחרון\n\n"
        "> ציטוט קצר מהקבוצה על התורים.\n\n"
        "## סעיף שני\n\n"
        "פסקה ראשונה בסעיף השני. משפט נוסף על הליווי.[^g-00000005]\n\n"
        "פסקה אחרונה של הדף. היא מסכמת את הכול. ועוד משפט אחד בסוף.\n")
WORDS = ["חדש", "אחר", "של", "על", "המרפאה", "התור", "הליווי", "**מודגש**", "[^g-00000006]"]
_SENTENCE = re.compile(r"\S.*?\.(?:\[\^[^\]\s]+\])?(?=\s|$)")
_UNIT = re.compile(r"\[\^[^\]\s]+\]|\[\[[^\]\n]*\]\]|\[[^\]\n]+\]\([^)\s]+\)|\*\*.+?\*\*"
                   r"|\*[^*\n]+\*|[\w\u0591-\u05C7]+(?:['\"\u05F3\u05F4-][\w\u0591-\u05C7]+)*")


def _edits(pairs: list[tuple[str, str]]) -> list[dict[str, str]]:
    return [{"old": old, "new": new} for old, new in pairs]


def _marked(body: str, pairs: list[tuple[str, str]]) -> str:
    """The whole page with a fix of the edits drawn on it (every edit drawn)."""
    drawing = drawable(body, _edits(pairs))
    assert drawing.undrawn == []
    return edited(body, 0, len(body), [(group.first, group.last, group.marked)
                                        for group in drawing.groups])[0]


def _shown(text: str) -> str:
    """Marks written ``-[…]`` and ``+[…]``."""
    return text.replace(f"{OPEN}{REMOVED}", "-[").replace(f"{OPEN}{ADDED}", "+[").replace(CLOSE, "]")


def _drawn(pairs: list[tuple[str, str]], body: str = PAGE) -> str:
    """The lines a fix changes, shown, the fix checked first (``_check``)."""
    marked = _check(body, pairs)
    return "\n".join(_shown(line) for line in marked.split("\n") if OPEN in line)


def _bare(text: str) -> str:
    """A text with its blank lines aside (runs of them as one), as ``plain`` reads it."""
    return re.sub(r"\n{3,}", "\n\n", text).strip("\n")


def _check(body: str, pairs: list[tuple[str, str]]) -> str:
    """The marked page, checked: it reads back as the page and as the fix leaves it, and no
    mark cuts a unit or a line's markers."""
    marked = _marked(body, pairs)
    after = spliced(body, [locate(body, edit) for edit in _edits(pairs)])
    assert _bare(plain(marked, ADDED)) == _bare(body)
    assert _bare(plain(marked, REMOVED)) == _bare(after)
    for line in marked.split("\n"):
        assert line.startswith(LINE_LEAD.match(plain(line)).group()), line
        for drop in (ADDED, REMOVED):
            _check_cuts(line, drop)
    return marked


def _check_cuts(line: str, drop: str) -> None:
    """The line as one text reads it (``drop``: the other's kind): no mark starts or ends inside
    a word or an inline unit, but after the Hebrew prefix letters a word gains or loses."""
    text, cuts, inside, index = [], set(), [], 0
    while index < len(line):
        if line[index] == OPEN:
            cuts.add(len(text))
            inside.append(line[index + 1])
            index += 2
            continue
        if line[index] == CLOSE:
            cuts.add(len(text))
            inside.pop()
        elif drop not in inside:
            text.append(line[index])
        index += 1
    read = "".join(text)
    for unit in _UNIT.finditer(read):
        for cut in cuts:
            if unit.start() < cut < unit.end():
                gained = read[unit.start():cut]
                assert all(letter in PREFIXES for letter in gained), (line, unit.group())


# --------------------------------------------------------------------------- the cases


def test_a_few_words_of_a_long_paragraph_mark_only_those_words() -> None:
    new = LONG.replace("ארוך מאוד", "ארוך מדי").replace("סבלני", "אדיב").replace("הבסיסיות",
                                                                                "הרגילות")
    assert _drawn([(LONG, new)]) == LONG.replace("מאוד", "-[מאוד]+[מדי]").replace(
        "סבלני", "-[סבלני]+[אדיב]").replace("הבסיסיות", "-[הבסיסיות]+[הרגילות]")


def test_two_sentences_deleted_and_two_merged_in_a_section() -> None:
    section = ("## סעיף שני\n\nפסקה ראשונה בסעיף השני. משפט נוסף על הליווי.[^g-00000005]\n\n"
               "פסקה אחרונה של הדף. היא מסכמת את הכול. ועוד משפט אחד בסוף.")
    shorter = ("## סעיף שני\n\nפסקה ראשונה בסעיף השני ומשפט נוסף על הליווי.[^g-00000005]\n\n"
               "פסקה אחרונה של הדף.")
    assert _drawn([(section, shorter)]) == (
        "פסקה ראשונה בסעיף השני-[. משפט]+[ ומשפט] נוסף על הליווי.[^g-00000005]\n"
        "פסקה אחרונה של הדף.-[ היא מסכמת את הכול. ועוד משפט אחד בסוף.]")


def test_a_paragraph_deleted_and_one_added_go_and_come_whole() -> None:
    first = "פסקה ראשונה בסעיף השני. משפט נוסף על הליווי.[^g-00000005]"
    assert _drawn([(f"{first}\n\n", "")]) == f"-[{first}]"
    assert _drawn([(first, f"{first}\n\nפסקה חדשה לגמרי.")]) == "+[פסקה חדשה לגמרי.]"


def test_a_heading_reworded_and_a_heading_whose_level_changes() -> None:
    assert _drawn([("## סעיף שני", "## סעיף שני ואחרון")]) == "## סעיף שני+[ ואחרון]"
    # every word of it changed (each gains a prefix): no shared word stays, so it goes whole
    assert _drawn([("## סעיף שני", "## הסעיף השני")]) == "## -[סעיף שני]+[הסעיף השני]"
    assert _drawn([("### תת סעיף", "## תת סעיף")]) == "### -[תת סעיף]\n## +[תת סעיף]"
    # a line that becomes a list item is drawn as whole lines, its markers outside
    assert _drawn([("ציטוט קצר", "ציטוט ארוך")]) == "> ציטוט -[קצר]+[ארוך] מהקבוצה על התורים."
    assert _drawn([("> ציטוט קצר", "- ציטוט קצר")]) == (
        "> -[ציטוט קצר מהקבוצה על התורים.]\n- +[ציטוט קצר מהקבוצה על התורים.]")


def test_list_items_reworded_added_and_taken_out() -> None:
    items = "- פריט ראשון ברשימה\n- פריט שני ברשימה עם מקור.[^g-00000004]\n- פריט שלישי ואחרון"
    new = "- פריט ראשון ברשימה הארוכה\n- פריט שלישי ואחרון\n- פריט רביעי"
    assert _drawn([(items, new)]) == ("- פריט ראשון ברשימה+[ הארוכה]\n"
                                      "- -[פריט שני ברשימה עם מקור.[^g-00000004]]\n- +[פריט רביעי]")


def test_a_reference_mark_moved_and_a_word_that_gains_a_prefix() -> None:
    old = "פסקה ראשונה בסעיף השני. משפט נוסף על הליווי.[^g-00000005]"
    new = "פסקה ראשונה בסעיף השני.[^g-00000005] משפט נוסף על הליווי."
    assert _drawn([(old, new)]) == ("פסקה ראשונה בסעיף השני.+[[^g-00000005]] משפט נוסף על "
                                    "הליווי.-[[^g-00000005]]")
    assert _drawn([("על התורים", "על תורים")]) == "> ציטוט קצר מהקבוצה על -[ה]תורים."


def test_a_stretch_with_no_long_shared_run_goes_whole_then_comes_whole() -> None:
    # no run of more than ABSORBED words in common: what goes is one run, what comes is one
    assert _drawn([("היא מסכמת את הכול.", "זה הסוף של העמוד הזה.")]) == (
        "פסקה אחרונה של הדף. -[היא מסכמת את הכול]+[זה הסוף של העמוד הזה]. ועוד משפט אחד בסוף.")
    # two changes one word apart are one change
    assert _drawn([("פריט שלישי ואחרון", "פריט רביעי ואחרון מאוד")]) == (
        "- פריט -[שלישי ואחרון]+[רביעי ואחרון מאוד]")


OPENING = "A claim is minor when the page would lose nothing without what it says ("


def test_a_long_run_that_stays_is_plain_once_however_different_the_rest_is() -> None:
    """The owner's sentence (2026-12-16): all that goes between two runs that stay is one struck
    run, all that comes one green run; "an" and "figure" recur alone and go with the change; the
    run of more than ABSORBED words that stays is plain, once."""
    old = (f"{OPENING}a passing detail, an in-between figure, a question nobody answered, a story "
           "without a lesson, a small thing a reader would manage without).")
    new = (f"{OPENING}an older figure, who said what to whom, a question nobody answered, a story "
           "without a lesson), `local` when all it gives is a detail tied to one spot in one town.")
    assert _drawn([(old, new)], f"{old}\n") == (
        f"{OPENING}-[a passing detail, an in-between figure]+[an older figure, who said what to "
        "whom], a question nobody answered, a story without a lesson-[, a small thing a reader "
        "would manage without)]+[), `local` when all it gives is a detail tied to one spot in "
        "one town].")


def test_a_word_that_recurs_alone_goes_with_the_change() -> None:
    old, new = "and then one figure, in a few words", "and then one number, in few words"
    assert _drawn([(old, new)], f"{old}\n") == "and then one -[figure, in a]+[number, in] few words"


def test_a_run_of_absorbed_words_between_two_changes_goes_with_them_and_one_more_stays() -> None:
    assert ABSORBED == 2
    old, new = "start alpha beta keep this gamma delta end", "start one two keep this three four end"
    assert _drawn([(old, new)], f"{old}\n") == (
        "start -[alpha beta keep this gamma delta]+[one two keep this three four] end")
    old, new = ("start alpha beta keep this here gamma delta end",
                "start one two keep this here three four end")
    assert _drawn([(old, new)], f"{old}\n") == (
        "start -[alpha beta]+[one two] keep this here -[gamma delta]+[three four] end")


def test_a_sentence_deleted_inside_a_line_keeps_the_line_whole() -> None:
    assert _drawn([("משפט שני בפתיח.", "")]) == "פתיח של הדף על הדרך הארוכה. -[משפט שני בפתיח.]"


def test_a_sentence_that_moves_shows_where_it_leaves_and_where_it_comes() -> None:
    old = "פסקה אחרונה של הדף. היא מסכמת את הכול. ועוד משפט אחד בסוף."
    new = "היא מסכמת את הכול. פסקה אחרונה של הדף. ועוד משפט אחד בסוף."
    assert _drawn([(old, new)]) == ("+[היא מסכמת את הכול. ]פסקה אחרונה של הדף"
                                    "-[. היא מסכמת את הכול]. ועוד משפט אחד בסוף.")


# --------------------------------------------------------------------------- made-up edits


def _blocks_of(body: str) -> list[str]:
    return body.split("\n\n")


def _words_of(text: str) -> list[str]:
    """A text's words, an inline unit (with its spaces) one word: joined by spaces, the text."""
    return re.findall(r"\*\*.+?\*\*|\[[^\]]+\]\([^)]+\)|\[\[[^\]]+\]\]|\S+", text)


def _reworded(rng: random.Random, sentence: str) -> str:
    words = _words_of(sentence)
    for _ in range(rng.randint(1, 3)):
        words[rng.randrange(len(words))] = rng.choice(WORDS)
    return " ".join(words)


def _paragraph_change(rng: random.Random, paragraph: str) -> str:
    """One made-up change of a paragraph: words changed, a sentence deleted, two merged, a
    sentence moved, a reference mark moved, a sentence added."""
    sentences = _SENTENCE.findall(paragraph) or [paragraph]
    at = rng.randrange(len(sentences))
    roll = rng.randrange(6)
    if roll == 0 or len(sentences) < 2:
        sentences[at] = _reworded(rng, sentences[at])
    elif roll == 1:
        del sentences[at]
    elif roll == 2:
        at = min(at, len(sentences) - 2)
        first = re.sub(r"\.(\[\^[^\]]+\])?$", r"\1", sentences[at])
        sentences[at:at + 2] = [f"{first} ו{sentences[at + 1]}"]
    elif roll == 3:
        moved = sentences.pop(at)
        sentences.insert(rng.randrange(len(sentences) + 1), moved)
    elif roll == 4:
        mark = re.search(r"\[\^[^\]]+\]$", sentences[at])
        if mark:
            sentences[at] = sentences[at][:mark.start()]
            other = rng.randrange(len(sentences))
            sentences[other] += mark.group()
    else:
        sentences.insert(at, " ".join(rng.choices(WORDS, k=5)) + ".")
    return " ".join(sentences)


def _section_change(rng: random.Random, section: str) -> str:
    """A section shortened and reworded: some of its blocks changed, deleted, added, merged."""
    blocks = _blocks_of(section)
    for _ in range(rng.randint(1, 4)):
        at = rng.randrange(1, len(blocks)) if len(blocks) > 1 else 0
        block = blocks[at]
        roll = rng.randrange(6)
        if block.startswith("#"):
            blocks[at] = block + " " + rng.choice(WORDS[:7]) if roll < 3 else _reworded(rng, block)
        elif block.startswith("- "):
            items = block.split("\n")
            item = rng.randrange(len(items))
            if roll < 2 and len(items) > 1:
                del items[item]
            elif roll < 4:
                items.insert(item, "- " + " ".join(rng.choices(WORDS[:7], k=3)))
            else:
                items[item] = _reworded(rng, items[item])
            blocks[at] = "\n".join(items)
        elif roll == 0 and len(blocks) > 2:
            del blocks[at]
        elif roll == 1:
            blocks.insert(at, " ".join(rng.choices(WORDS, k=6)) + ".")
        elif roll == 2 and at + 1 < len(blocks) and blocks[at + 1][:1] not in "#->":
            blocks[at:at + 2] = [f"{block} {blocks[at + 1]}"]
        else:
            lead = LINE_LEAD.match(block).end()
            blocks[at] = block[:lead] + _paragraph_change(rng, block[lead:])
    return "\n\n".join(blocks)


def _random_fix(rng: random.Random) -> list[tuple[str, str]]:
    """A made-up fix: one section rewritten whole (as the step that shortens a section does),
    or a few edits of sentences and paragraphs, none touching another."""
    sections = re.split(r"\n\n(?=## )", PAGE.strip("\n"))
    if rng.random() < 0.4:
        section = rng.choice(sections)
        return [(section, _section_change(rng, section))]
    edits = []
    for block in rng.sample([block for block in _blocks_of(PAGE.strip("\n"))
                             if not block.startswith("#")], rng.randint(1, 3)):
        lead = LINE_LEAD.match(block).end()
        if rng.random() < 0.5 and "\n" not in block:
            edits.append((block[lead:], _paragraph_change(rng, block[lead:])))
        else:
            sentence = rng.choice(_SENTENCE.findall(block[lead:]) or [block[lead:]])
            edits.append((sentence, _reworded(rng, sentence)))
    found = [locate(PAGE, edit) for edit in _edits(edits)]
    return [edit for edit, place, touched in zip(edits, found, touching(found))
            if place is not None and not touched]


def _changed_at_all(pairs: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return [(old, new) for old, new in pairs if old != new]


@pytest.mark.parametrize("seed", range(400))
def test_the_page_before_and_after_read_back_from_a_fix_s_drawing(seed: int) -> None:
    pairs = _changed_at_all(_random_fix(random.Random(seed)))
    if pairs:
        _check(PAGE, pairs)


@pytest.mark.parametrize("seed", range(100))
def test_a_version_equal_to_the_model_s_is_drawn_as_the_model_s_own(seed: int) -> None:
    edits = _edits(_changed_at_all(_random_fix(random.Random(seed))))
    own = fix_passages(PAGE, edits, lambda link: link.text)
    assert version_passages(PAGE, edits, edits, lambda link: link.text) == {
        **own, "against_model": True}


@pytest.mark.parametrize("seed", range(100))
def test_words_changed_far_apart_in_a_long_paragraph_are_marked_alone(seed: int) -> None:
    rng = random.Random(seed)
    words = LONG.split(" ")
    plain_words = [at for at, word in enumerate(words) if re.fullmatch(r"[\u05D0-\u05EA]+", word)]
    chosen: list[int] = []
    for at in rng.sample(plain_words, len(plain_words)):
        if len(chosen) < 3 and all(abs(at - other) > ABSORBED + 1 for other in chosen):
            chosen.append(at)
    new = [f"{word}ים" if at in chosen else word for at, word in enumerate(words)]
    drawn = _drawn([(LONG, " ".join(new))])
    assert drawn == " ".join(f"-[{word}]+[{word}ים]" if at in chosen else word
                             for at, word in enumerate(words))


def _old_marked_size(old: str, new: str) -> tuple[int, bool]:
    """How many characters the drawing before task 118 marked for an edit within a line (the
    start and the end the two share, cut back to a space, plain; all between marked), and
    whether it cut a unit."""
    def shared(first: str, second: str) -> int:
        size = 0
        while size < min(len(first), len(second)) and first[size] == second[size]:
            size += 1
        if size in (len(first), len(second)):
            return size
        while size and not first[size - 1].isspace():
            size -= 1
        return size

    head = shared(old, new)
    tail = shared(old[head:][::-1], new[head:][::-1])
    cuts = {head, len(old) - tail}
    split = any(unit.start() < cut < unit.end() for text in (old, new)
                for unit in re.finditer(f"{_UNIT.pattern}|\\s+", text) for cut in cuts)
    return len(old) + len(new) - 2 * (head + tail), split


@pytest.mark.parametrize("seed", range(300))
def test_a_language_edit_is_drawn_no_coarser_than_before(seed: int) -> None:
    """A language edit (a few words of a sentence, Proofreading) marks no more than the drawing
    before task 118 did, unless that one cut a word."""
    rng = random.Random(seed)
    sentence = rng.choice(_SENTENCE.findall(PAGE))
    words = _words_of(sentence)
    at = rng.randrange(len(words))
    roll = rng.randrange(4)
    if roll == 0:
        words[at] = rng.choice(WORDS[:7])
    elif roll == 1:
        words[at] = rng.choice(sorted(PREFIXES)) + words[at]
    elif roll == 2:
        words.insert(at, rng.choice(WORDS[:7]))
    else:
        words[at] += ","
    new = " ".join(words)
    if new == sentence or locate(PAGE, {"old": sentence, "new": new}) is None:
        return
    marked = marked_edit(sentence, new, False)
    size = sum(len(change) for change in re.findall(f"{OPEN}.([^{CLOSE}]*){CLOSE}", marked))
    before, split = _old_marked_size(sentence, new)
    assert size <= before or split, _shown(marked)
    _check(PAGE, [(sentence, new)])
