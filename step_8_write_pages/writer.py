"""The two model calls of step 8: write a page in full, or ask for FIXES to its current text.

``PageWriter.write(context)`` returns a ``PageText``: the page's points and the claims left
out (``step_8_write_pages.points``), the body with its ``[^g-…]`` marks and no footnote
definitions (step 11 renders the references from the claims), the questions, ``related`` in
the C9 form ``[{slug, relation}]`` and a ``report`` (calls, problems found, the second ask,
repairs, points by kind, claims left out and why, statements, marks, uncited disputed claims).
Each answer is checked (``step_8_write_pages.checks``); a failing answer gets ONE second ask
that names the problems and asks only for the changes (``step_8_write_pages.second_ask``:
edits to the body and, when they change, the points; the whole answer again only when the body
was empty), then whatever is still wrong is repaired and recorded. A page leaving out more than
``pages.max_left_out_share`` of its main claims is logged as a warning.

The update call (task 98) never returns the page: ``update_call`` prepares the request of an
``update_prompt.UpdateRequest`` and ``fixes_of`` reads its answer as a list of fixes
(``step_8_write_pages.fixes``), each a proposal the owner accepts or rejects
(``step_8_write_pages.fixes_file``). There is no second ask for an update: what the model
returns is checked, stored and shown; a claim the answer does not account for stays due.

A call is prepared first (``write_call`` / ``update_call``) and then completed: one sync call
after the other (``complete`` / ``ask_fixes``), or with every page's call in one batch per
round (``step_8_write_pages.batch``). Both routes read an answer with the same methods
(``checked``, ``retry_problems``, ``second_ask.second_ask``, ``finish_second``, ``finish``,
``fixes_of``), so they send the same requests and treat the same answer the same way.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from step_8_write_pages.checks import (
    AnswerRules,
    problems,
    prose_words,
    repair,
    rules_for,
    statements,
    strip_definitions,
    uncited_required,
)
from step_8_write_pages.fixes import Fix, fix_from
from step_8_write_pages.inputs import MAIN, PAGES_CONFIG, PageContext
from step_8_write_pages.points import LeftOut, Point, point_report
from step_8_write_pages.prompts import WRITE_SCHEMA, write_prompt
from step_8_write_pages.second_ask import SecondAsk, second_ask
from step_8_write_pages.update_prompt import (
    UPDATE_SCHEMA,
    ClaimDelta,
    UpdateRequest,
    update_prompt,
)
from utils.llm_client import CacheSegment, LLMClient
from utils.wiki_links import find_wiki_links


@dataclass
class PageText:
    """A written page's model-owned parts (see the module docstring)."""

    body: str
    questions: list[str]
    related: list[dict[str, str]]
    points: list[Point] = field(default_factory=list)
    left_out: list[LeftOut] = field(default_factory=list)
    report: dict[str, Any] = field(default_factory=dict)


def current_text(page: Mapping[str, Any]) -> dict[str, Any]:
    """The model-owned parts of a stored C9 page, as an update (and a move) reads them."""
    front_matter = page["front_matter"]
    return {
        "body": strip_definitions(page["body_md"]),
        "questions": list(front_matter.get("questions", [])),
        "related": [{"page_id": r["slug"], "relation": r["relation"]}
                    for r in front_matter.get("related", [])],
        "points": list(page.get("points", [])),
        "left_out": list(page.get("left_out", [])),
    }


@dataclass(frozen=True)
class PageCall:
    """One page's request to the model and the rules its answer is checked by."""

    llm: LLMClient
    system: str
    user: list[CacheSegment]
    schema: dict[str, Any]
    rules: AnswerRules
    context: PageContext
    task: str


@dataclass(frozen=True)
class UpdateCall:
    """One page's request for fixes (``update_prompt``) and what it was built from."""

    llm: LLMClient
    system: str
    user: list[CacheSegment]
    schema: dict[str, Any]
    context: PageContext
    task: str
    request: UpdateRequest


class PageWriter:
    """Writes and updates pages with the ``write`` and ``update`` stage clients."""

    def __init__(self, write_llm: LLMClient, update_llm: LLMClient, plan: Mapping[str, Any],
                 logger: logging.Logger) -> None:
        self.write_llm = write_llm
        self.update_llm = update_llm
        self.plan = plan
        self.logger = logger

    def write_call(self, context: PageContext) -> PageCall:
        """The call that writes the page in full from its claims (stage ``write``)."""
        rules = rules_for(context.page_id, context.records, self.plan,
                          required=context.required_ids(), withheld=context.withheld)
        system, user = write_prompt(context)
        return PageCall(self.write_llm, system, user, WRITE_SCHEMA, rules, context,
                        task=f"write:{context.page_id}")

    def update_call(self, context: PageContext, request: UpdateRequest) -> UpdateCall:
        """The call that asks for fixes to the page (stage ``update``)."""
        system, user = update_prompt(context, request)
        return UpdateCall(self.update_llm, system, user, UPDATE_SCHEMA, context,
                          task=f"update:{context.page_id}", request=request)

    def write(self, context: PageContext) -> PageText:
        """The page in full from its claims (stage ``write``), by sync calls."""
        return self.complete(self.write_call(context))

    def ask_fixes(self, call: UpdateCall) -> list[Fix]:
        """The fixes of ``call`` by one sync call (a call error or an unusable answer
        raises)."""
        raw = call.llm.complete_json(call.system, call.user, task=call.task,
                                     response_schema=call.schema)
        return self.fixes_of(call, raw)

    def fixes_of(self, call: UpdateCall, raw: Any) -> list[Fix]:
        """The fixes of the answer ``raw`` (``ValueError`` when it has no list of fixes; a
        fix that is not one is logged and left out)."""
        if not isinstance(raw, dict) or not isinstance(raw.get("fixes"), list):
            raise ValueError(f"{call.task}: the model's answer has no list of fixes: "
                             f"{str(raw)[:200]}")
        fixes = [fix_from(item) for item in raw["fixes"]]
        if None in fixes:
            self.logger.warning(f"{call.task}: {fixes.count(None)} of {len(fixes)} fixes are "
                                "not fixes and are left out")
        return [fix for fix in fixes if fix is not None]

    def complete(self, call: PageCall) -> PageText:
        """The page of ``call`` by sync calls: the answer, then ONE second ask naming its
        problems when it has any (``finish_second``), else ``finish``. A call error or an
        unusable first answer raises (and an unusable whole second answer)."""
        answer = self.checked(call, self._ask(call, call.user, call.schema))
        first = self.retry_problems(call, answer)
        if not first:
            return self.finish(call, answer)
        ask = second_ask(call.user, call.schema, answer, first)
        return self.finish_second(call, ask, self._ask(call, ask.user, ask.schema))

    @staticmethod
    def _ask(call: PageCall, user: list[CacheSegment], schema: dict[str, Any]) -> Any:
        return call.llm.complete_json(call.system, user, task=call.task, response_schema=schema)

    @staticmethod
    def checked(call: PageCall, answer: Any) -> dict[str, Any]:
        """The model's ``answer`` as the checks read it; ``ValueError`` when it has no body or
        no points / left_out lists."""
        task = call.task
        if not isinstance(answer, dict) or not isinstance(answer.get("body"), str):
            raise ValueError(f"{task}: the model's answer has no body: {str(answer)[:200]}")
        if not all(isinstance(answer.get(key), list) for key in ("points", "left_out")):
            raise ValueError(f"{task}: the model's answer has no points / left_out lists: "
                             f"{str(answer)[:200]}")
        return answer

    def retry_problems(self, call: PageCall, answer: Mapping[str, Any]) -> list[str]:
        """The problems of a first answer (logged); an answer with any gets ONE second ask
        (``second_ask.second_ask``)."""
        first = problems(answer, call.rules)
        if first:
            self.logger.info(f"{call.task}: {len(first)} problem(s), one second ask: {first}")
        return first

    def finish_second(self, call: PageCall, ask: SecondAsk, raw: Any) -> PageText:
        """The page from the second answer ``raw`` to ``ask``: by edits, the first answer
        patched (or kept, when ``raw`` is unusable); whole, the checked answer (``ValueError``
        when it is unusable). Then ``finish``."""
        if not ask.by_edits:
            return self.finish(call, self.checked(call, raw), ask.problems, ask.record())
        answer, record = ask.patched(raw)
        if not record["usable"]:
            self.logger.warning(f"{call.task}: the second answer is unusable ({record}); the "
                                "first answer is kept and repaired")
        else:
            self.logger.info(f"{call.task}: second ask by edits: {record}")
        return self.finish(call, answer, ask.problems, record)

    def finish(self, call: PageCall, answer: Mapping[str, Any], first: list[str] | None = None,
               second: Mapping[str, Any] | None = None) -> PageText:
        """The page from its last checked ``answer`` (after a second ask: ``first`` holds the
        problems of the first answer and ``second`` the ask's record, ``SecondAsk.record``):
        whatever is still wrong is repaired and recorded."""
        rules, context, task = call.rules, call.context, call.task
        first = first or []
        final = problems(answer, rules)
        fixed, repairs = repair(answer, rules)
        body = fixed["body"]
        report = {
            "calls": 2 if first else 1,
            "first_problems": first,
            **({"second_ask": dict(second)} if second is not None else {}),
            "final_problems": final,
            "repairs": repairs,
            **text_report(fixed, rules, context),
        }
        if final:
            self.logger.warning(f"{task}: still wrong after the second ask (repaired / recorded): "
                                f"{final}")
        if report["left_out_share"] > PAGES_CONFIG["max_left_out_share"]:
            self.logger.warning(f"{task}: {report['left_out_share']:.0%} of the main claims were "
                                f"left out ({report['left_out_by_reason']}); check the points")
        return PageText(
            body=body,
            questions=fixed["questions"],
            related=fixed["related"],
            points=fixed["points"],
            left_out=fixed["left_out"],
            report=report,
        )


def text_report(answer: Mapping[str, Any], rules: AnswerRules, context: PageContext
                ) -> dict[str, Any]:
    """The numbers of a page's stored text (``body``, ``points``, ``left_out`` of
    ``answer``) in its run report: points by kind, claims left out, statements, marks,
    uncited disputed claims, links, words and the page's claims."""
    body = answer["body"]
    return {
        **point_report(answer["points"], answer["left_out"], statements(body), rules.main_ids),
        "uncited_required": uncited_required(body, rules),
        "links": len(find_wiki_links(body)),
        "words": prose_words(body),
        "main_claims": sum(1 for r in context.records if r["role"] == MAIN),
        "claims": len(context.records),
    }


def changed_share(delta: ClaimDelta, claim_count: int) -> float:
    """How much of a page's material changed: (new + changed + removed) / (now + removed)."""
    touched = len(delta.new) + len(delta.changed) + len(delta.removed)
    return touched / max(claim_count + len(delta.removed), 1)

