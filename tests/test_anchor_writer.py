"""The model call that writes the anchors of new headings (``step_11_site.anchor_writer``): the
prompt as the owner worded it, the request of a page, the checks on every answer, the second
round and the stop after two failures, the batch and the plain routes."""

from __future__ import annotations

import logging
from typing import Any

import pytest

from step_11_site.anchor_writer import NO_ANSWER, SCHEMA, SYSTEM, AnchorWriter, problems, user_message
from step_11_site.heading_anchors import ANCHORS_CONFIG, AnchorAsk, Heading, MissingAnchor
from tests.site_fixtures import FakeAnchors, asked_headings, auto_anchors

LOGGER = logging.getLogger("test_anchor_writer")
ASK = AnchorAsk("guides/egg-donor", "תרומת ביצית", ("taken-one", "retired-one"),
                (Heading(2, "Choosing"), Heading(3, "Costs", "Choosing"), Heading(4, "Fees", "Costs")))


def _answer(*anchors: str) -> dict[str, Any]:
    return {"anchors": [{"number": number, "anchor": anchor} for number, anchor in enumerate(anchors, 1)]}


def test_the_prompt_is_the_owners_wording() -> None:
    assert SYSTEM == (
        "You write short English anchors for the section headings of a Hebrew wiki about surrogacy, written "
        "for Israeli gay couples and gay men. An anchor is the part of a link after \"#\": someone who sees "
        "only the link should understand which section it opens. For each heading write an anchor of two to "
        "five plain English words that say what the section is about: lowercase, joined by hyphens, only the "
        f"letters a-z, digits and hyphens, at most {ANCHORS_CONFIG['max_chars']} characters. Translate the "
        "meaning; do not transliterate Hebrew. Write the name of a company, an organisation, a city or a "
        "country in its usual English spelling. Every anchor must differ from the other anchors you write "
        "for the page and from the anchors listed as taken. Return only the JSON object.")
    assert SCHEMA["properties"]["anchors"]["items"]["properties"] == {"number": {"type": "integer"},
                                                                      "anchor": {"type": "string"}}


def test_the_request_names_the_page_the_taken_anchors_and_the_numbered_headings() -> None:
    assert user_message(ASK) == (
        "Page id: guides/egg-donor\nPage title: תרומת ביצית\n\n"
        "Anchors already taken on this page: taken-one, retired-one\n\n"
        "Headings that need an anchor, in page order:\n"
        "1. h2: Choosing\n"
        "2. h3: Costs\n   the heading above it: Choosing\n"
        "3. h4: Fees\n   the heading above it: Costs")
    assert "taken on this page: none" in user_message(AnchorAsk("p", "t", (), (Heading(2, "A"),)))
    assert asked_headings(user_message(ASK)) == ["Choosing", "Costs", "Fees"]


@pytest.mark.parametrize("answer, found", [
    (_answer("choosing-a-donor", "donor-costs", "agency-fees"), []),
    (None, [NO_ANSWER]),
    ({"other": []}, ['the answer has no "anchors" list']),
    (_answer("Choosing", "donor_costs", "agency--fees"), [
        "heading 1: 'Choosing' is not lowercase words of a-z and digits joined by single hyphens",
        "heading 2: 'donor_costs' is not lowercase words of a-z and digits joined by single hyphens",
        "heading 3: 'agency--fees' is not lowercase words of a-z and digits joined by single hyphens"]),
    (_answer("a" * (ANCHORS_CONFIG["max_chars"] + 1), "donor-costs", "agency-fees"),
     [f"heading 1: {'a' * (ANCHORS_CONFIG['max_chars'] + 1)!r} is longer than {ANCHORS_CONFIG['max_chars']} characters"]),
    (_answer("same-anchor", "same-anchor", "retired-one"), [
        "heading 1: 'same-anchor' is given to more than one heading",
        "heading 2: 'same-anchor' is given to more than one heading",
        "heading 3: 'retired-one' is taken on this page"]),
    (_answer("choosing-a-donor", "donor-costs"), ["heading 3 got no anchor"]),
    ({"anchors": [*_answer("a-a", "b-b", "c-c")["anchors"], {"number": 4, "anchor": "d-d"},
                  {"number": 1, "anchor": "e-e"}, {"number": "2"}]},
     ["there is no heading 4", "heading 1 got more than one anchor",
      '{"number": "2"} is not a heading number with an anchor']),
])
def test_every_answer_is_checked(answer: Any, found: list[str]) -> None:
    assert problems(answer, ASK) == found


def test_a_page_with_a_broken_answer_is_asked_once_more_with_what_was_wrong() -> None:
    def respond(user: str) -> dict[str, Any]:
        broken = user.startswith("Page id: guides/egg-donor") and "previous answer" not in user
        return _answer("choosing-a-donor", "Costs") if broken else auto_anchors(user)

    model = FakeAnchors(respond)
    other = AnchorAsk("other", "t", (), (Heading(2, "Other"),))
    written = AnchorWriter(model, LOGGER, batch=True).write([ASK, other])
    assert [len(batch) for batch in model.batches] == [2, 1]  # round 2: the broken page only
    retry = model.users[-1]
    assert retry.startswith(user_message(ASK)) and '"anchor": "Costs"' in retry
    assert "- heading 2: 'Costs' is not lowercase words" in retry and "- heading 3 got no anchor" in retry
    assert written["guides/egg-donor"] == [item["anchor"] for item in auto_anchors(retry)["anchors"]]
    assert written["other"] == [item["anchor"] for item in auto_anchors(model.users[1])["anchors"]]


def test_a_page_that_fails_twice_stops_the_build_naming_the_page_and_its_headings() -> None:
    model = FakeAnchors(lambda user: _answer("bad anchor", "b-b", "c-c"))
    with pytest.raises(MissingAnchor, match=r"page 'guides/egg-donor' \(headings h2 'Choosing', h3 'Costs', "
                                            r"h4 'Fees'\): heading 1: 'bad anchor' is not"):
        AnchorWriter(model, LOGGER, batch=True).write([ASK])
    assert len(model.batches) == 2


def test_a_missing_answer_gets_a_second_round_without_a_previous_answer() -> None:
    answers = iter([None, _answer("a-a", "b-b", "c-c")])
    model = FakeAnchors(lambda user: next(answers))
    assert AnchorWriter(model, LOGGER, batch=False).write([ASK]) == {"guides/egg-donor": ["a-a", "b-b", "c-c"]}
    assert model.batches == [] and len(model.calls) == 2
    assert "<previous_answer>" not in model.users[1] and NO_ANSWER in model.users[1]


def test_a_batch_that_does_not_finish_stops_the_build() -> None:
    class Broken(FakeAnchors):
        def complete_batch_json(self, requests: Any, *, resumable: bool = False) -> dict[str, Any]:
            raise RuntimeError("connection dropped")

    with pytest.raises(RuntimeError, match=r"round 1: the batch of 1 requests .* did not finish"):
        AnchorWriter(Broken(), LOGGER, batch=True).write([ASK])


def test_the_log_says_how_many_pages_and_headings_are_asked(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger=LOGGER.name):
        AnchorWriter(FakeAnchors(), LOGGER, batch=True).write([ASK, AnchorAsk("p", "t", (), (Heading(2, "A"),))])
    assert "Heading anchors, round 1: 4 headings on 2 pages, through the batch API (fake-anchors)" in caplog.text
