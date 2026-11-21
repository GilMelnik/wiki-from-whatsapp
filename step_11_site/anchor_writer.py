"""The model that writes the English anchors of new section headings (``step_11_site.heading_anchors``).

The stage ``site.heading_links.anchors.stage`` (``llm_client.stages``) gets one request per page
that has new headings (``AnchorAsk``): the page's id and Hebrew title, the anchors already
taken on it (kept and retired), and the headings that need one, numbered in page order, each
with its level and, for an h3 or h4, the heading above it. It answers ``{"anchors": [{"number",
"anchor"}]}`` (``SCHEMA``). All the pages of a build go out in ONE resumable batch
(``utils.llm_client.ask.ask_json``; ``batch=False``: one plain call per page); an interrupted
build picks its batch up again, and every answer is in the disk cache.

Code checks every answer (``problems``): one anchor per asked heading and no other, each
matching ``site.heading_links.anchors.pattern``, at most ``max_chars`` characters, different
from the other anchors of the answer and from the taken ones. A page whose answer breaks a rule
(or that got no usable answer) is asked once more, in a second round, with its answer and what
was wrong; a page that fails twice stops the build with ``MissingAnchor``, naming the page and
its headings. Nothing is repaired by guessing. A batch that cannot be sent, polled or fetched
stops the build with ``RuntimeError`` (the next run picks the batch up).
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from step_4_entities.match_judge import CALL_ERRORS
from step_11_site.heading_anchors import ANCHOR, ANCHORS_CONFIG, AnchorAsk, MissingAnchor
from utils.llm_client import BatchRequest, LLMClient
from utils.llm_client.ask import ask_json

MAX_CHARS = ANCHORS_CONFIG["max_chars"]
SYSTEM = (
    "You write short English anchors for the section headings of a Hebrew wiki about surrogacy, "
    "written for Israeli gay couples and gay men. An anchor is the part of a link after \"#\": "
    "someone who sees only the link should understand which section it opens. For each heading "
    "write an anchor of two to five plain English words that say what the section is about: "
    "lowercase, joined by hyphens, only the letters a-z, digits and hyphens, at most {max_chars} "
    "characters. Translate the meaning; do not transliterate Hebrew. Write the name of a company, "
    "an organisation, a city or a country in its usual English spelling. Every anchor must differ "
    "from the other anchors you write for the page and from the anchors listed as taken. Return "
    "only the JSON object."
).format(max_chars=MAX_CHARS)
SCHEMA = {
    "type": "object",
    "properties": {"anchors": {"type": "array", "items": {
        "type": "object",
        "properties": {"number": {"type": "integer"}, "anchor": {"type": "string"}},
        "required": ["number", "anchor"], "additionalProperties": False}}},
    "required": ["anchors"], "additionalProperties": False}
NO_ANSWER = "no usable answer (the call failed, was refused or was cut off; see the LLM log)"


def user_message(ask: AnchorAsk) -> str:
    """The page's id and title, the taken anchors, the numbered headings."""
    lines = [f"Page id: {ask.page}", f"Page title: {ask.title}", "",
             f"Anchors already taken on this page: {', '.join(ask.taken) or 'none'}", "",
             "Headings that need an anchor, in page order:"]
    for number, heading in enumerate(ask.headings, 1):
        lines.append(f"{number}. h{heading.level}: {heading.text}")
        if heading.level > 2 and heading.parent is not None:
            lines.append(f"   the heading above it: {heading.parent}")
    return "\n".join(lines)


def retry_message(user: str, answer: Any, found: Sequence[str]) -> str:
    """The same request again, with the previous answer (if any) and what was wrong with it."""
    previous = "" if answer is None else f"\n\n<previous_answer>\n{json.dumps(answer, ensure_ascii=False)}\n</previous_answer>"
    listed = "\n".join(f"- {problem}" for problem in found)
    return (f"{user}{previous}\n\nYour previous answer broke these rules:\n{listed}\n"
            "Return anchors for all the headings again, with these problems fixed.")


def _anchor_problems(number: int, anchor: str, ask: AnchorAsk, counts: Counter[str]) -> list[str]:
    found = []
    if not ANCHOR.fullmatch(anchor):
        found.append(f"heading {number}: {anchor!r} is not lowercase words of a-z and digits joined by single hyphens")
    if len(anchor) > MAX_CHARS:
        found.append(f"heading {number}: {anchor!r} is longer than {MAX_CHARS} characters")
    if anchor in ask.taken:
        found.append(f"heading {number}: {anchor!r} is taken on this page")
    elif counts[anchor] > 1:
        found.append(f"heading {number}: {anchor!r} is given to more than one heading")
    return found


def problems(answer: Any, ask: AnchorAsk) -> list[str]:
    """What breaks the rules in a page's answer (see the module docstring); empty: usable."""
    if answer is None:
        return [NO_ANSWER]
    if not isinstance(answer, dict) or not isinstance(answer.get("anchors"), list):
        return ["the answer has no \"anchors\" list"]
    given: dict[int, str] = {}
    found = []
    for item in answer["anchors"]:
        number = item.get("number") if isinstance(item, dict) else None
        anchor = item.get("anchor") if isinstance(item, dict) else None
        if type(number) is not int or not isinstance(anchor, str):
            found.append(f"{json.dumps(item, ensure_ascii=False)} is not a heading number with an anchor")
        elif not 1 <= number <= len(ask.headings):
            found.append(f"there is no heading {number}")
        elif number in given:
            found.append(f"heading {number} got more than one anchor")
        else:
            given[number] = anchor
    found += [f"heading {number} got no anchor" for number in range(1, len(ask.headings) + 1) if number not in given]
    counts = Counter(given.values())
    for number, anchor in sorted(given.items()):
        found += _anchor_problems(number, anchor, ask, counts)
    return found


def anchors_of(answer: Mapping[str, Any]) -> list[str]:
    """The anchors of a usable answer, in the order of the asked headings."""
    return [item["anchor"] for item in sorted(answer["anchors"], key=lambda item: item["number"])]


class AnchorWriter:
    """Asks the model for the anchors of new headings, in at most two rounds (see the module
    docstring): one batch per round when ``batch``, else one plain call per page."""

    def __init__(self, llm: LLMClient, logger: logging.Logger, *, batch: bool) -> None:
        self.llm = llm
        self.logger = logger
        self.batch = batch

    def write(self, asks: Sequence[AnchorAsk]) -> dict[str, list[str]]:
        """``{page: anchors of its ask's headings, in order}`` for every ask; ``MissingAnchor``
        when a page has none after the second round."""
        users = {ask.page: user_message(ask) for ask in asks}
        answers = self._round(1, asks, users)
        written: dict[str, list[str]] = {}
        wrong: dict[str, list[str]] = {}
        for ask in asks:
            found = problems(answers.get(ask.page), ask)
            if found:
                wrong[ask.page] = found
            else:
                written[ask.page] = anchors_of(answers[ask.page])
        again = [ask for ask in asks if ask.page in wrong]
        retries = {ask.page: retry_message(users[ask.page], answers.get(ask.page), wrong[ask.page]) for ask in again}
        answers = self._round(2, again, retries)
        failed = []
        for ask in again:
            found = problems(answers.get(ask.page), ask)
            if found:
                headings = ", ".join(f"h{heading.level} {heading.text!r}" for heading in ask.headings)
                failed.append(f"page {ask.page!r} (headings {headings}): {'; '.join(found)}")
            else:
                written[ask.page] = anchors_of(answers[ask.page])
        if failed:
            raise MissingAnchor("no usable anchors after two rounds, nothing was written: " + " | ".join(failed))
        return written

    def _round(self, number: int, asks: Sequence[AnchorAsk], users: Mapping[str, str]) -> dict[str, Any]:
        """The answers of one round, by page (a page without a usable answer is left out)."""
        if not asks:
            return {}
        requests = [BatchRequest(f"anchors-{index}", SYSTEM, users[ask.page], task=f"heading_anchors:{ask.page}",
                                 response_schema=SCHEMA) for index, ask in enumerate(asks)]
        route = "through the batch API" if self.batch else "one plain call per page"
        self.logger.info(f"Heading anchors, round {number}: {sum(len(ask.headings) for ask in asks)} headings on "
                         f"{len(asks)} pages, {route} ({self.llm.model})")
        try:
            raw = ask_json(self.llm, requests, batch=self.batch, logger=self.logger, resumable=True)
        except CALL_ERRORS as exc:
            raise RuntimeError(
                f"Heading anchors, round {number}: the batch of {len(requests)} requests ({self.llm.model}) did "
                f"not finish ({exc!r}); nothing was written. Run again: a batch already submitted is picked "
                "up, answered requests are cached.") from exc
        return {ask.page: raw[request.request_id] for ask, request in zip(asks, requests)
                if request.request_id in raw}
