"""``utils.markdown``: the heading scan, the fence lines and the list marker the steps share, and
each caller's own answer where the copies it replaced differed (synthetic text only)."""

from __future__ import annotations

import re

from step_6_plan.hebrew_first import latin_first
from step_8_write_pages.checks import _list_spans
from step_8_write_pages.paragraphs import blocks_in
from step_8_write_pages.sections import heading_lines
from step_9_review.outline import first_sentence
from step_11_site.heading_anchors import _scan
from utils.markdown import FENCE_OPEN, FENCE_OPEN_UNINDENTED, LIST_MARKER, heading_scan
from utils.wiki_links import find_wiki_links

INDENTED_FENCE = "## before\n   ```\n## inside\n   ```\n## after\n"
MIXED_FENCE = "~~~\n## one\n```\n[[a]]\n## two\n~~~\n[[b]]\n"


def test_heading_scan_gives_every_level_outside_fences() -> None:
    lines = ["# Title\n", "## Two ##\n", "```\n", "## code\n", "```\n", "####### seven\n",
             "###  Three  #  \n", "#nospace\n"]
    assert list(heading_scan(lines)) == [(0, 1, "Title"), (1, 2, "Two"), (6, 3, "Three")]


def test_a_fence_line_may_be_indented_up_to_three_spaces_or_not_at_all() -> None:
    assert FENCE_OPEN.match("   ```py") and not FENCE_OPEN.match("    ```")
    assert FENCE_OPEN.match("~~~~").group(1) == "~~~~"
    assert FENCE_OPEN_UNINDENTED.match("```") and not FENCE_OPEN_UNINDENTED.match(" ```")


def test_step_8_reads_an_indented_fence_and_step_11_does_not() -> None:
    assert [heading for _, _, heading, _ in heading_lines(INDENTED_FENCE)] == ["before", "after"]
    assert [heading.text for _, heading in _scan(INDENTED_FENCE.split("\n"))] == [
        "before", "inside", "after"]
    blocks = blocks_in(INDENTED_FENCE, 0, len(INDENTED_FENCE))
    assert len(blocks) == 1  # the fenced lines hold the block together


def test_step_8_sections_skip_the_title_and_step_11_keeps_its_levels() -> None:
    body = "# Title\n## Two\n#### Four\n"
    assert [(level, heading) for level, _, heading, _ in heading_lines(body)] == [
        (2, "Two"), (4, "Four")]
    assert [(heading.level, heading.parent) for _, heading in _scan(body.split("\n"))] == [
        (2, "Title"), (4, "Two")]


def test_the_scan_toggles_on_any_fence_line_the_wiki_links_close_on_the_same_run() -> None:
    assert [heading for _, _, heading, _ in heading_lines(MIXED_FENCE)] == ["two"]
    assert [link.target for link in find_wiki_links(MIXED_FENCE)] == ["b"]


def test_the_list_marker_and_step_9s_own_pattern() -> None:
    marker = re.compile(LIST_MARKER)
    assert all(marker.match(text) for text in ("- a", "* a", "+ a", "123456789. a", "1) a"))
    assert not any(marker.match(text) for text in ("-a", "1234567890. a", "1.a"))
    assert _list_spans("Lead.\n\n+ one\n+ two\n\nAfter.\n") == [(7, 19)]
    assert [unit.kind for unit in latin_first("+ Clinic בישראל עם רופאים טובים.\n")] == ["list item"]
    # Step 9's prompts: "+" is no list item there and the digits are not capped.
    assert first_sentence("+ one.\n+ two.") == "+ one."  # a sentence, not two items
    assert first_sentence("1234567890. one\n2. two") == "one (+1 more list items)"
