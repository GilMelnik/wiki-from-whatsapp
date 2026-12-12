"""Step 8's model call: write a page in full (the update call, which asks for FIXES, is
``page_engine.fixes.ask``).

``PageWriter.write(context)`` returns a ``PageText`` (``page_engine.model.text``): the page's
points and the claims left out (``page_engine.model.points``), the body with its ``[^g-…]``
marks and no footnote definitions (step 11 renders the references from the claims), the
questions, ``related`` in the C9 form ``[{slug, relation}]`` and a ``report`` (calls, problems
found, the second ask, repairs, points by kind, claims left out and why, statements, marks,
uncited disputed claims). Each answer is checked (``page_engine.model.checks``); a failing
answer gets ONE second ask that names the problems and asks only for the changes
(``step_8_write_pages.second_ask``: edits to the body and, when they change, the points; the
whole answer again only when the body was empty), then whatever is still wrong is repaired and
recorded. A page leaving out more than ``pages.max_left_out_share`` of its main claims is logged
as a warning.

A call is prepared first (``write_call``) and then completed: one sync call after the other
(``complete``), or with every page's call in one batch per round
(``step_8_write_pages.batch``). Both routes read an answer with the same methods (``checked``,
``retry_problems``, ``second_ask.second_ask``, ``finish_second``, ``finish``), so they send the
same requests and treat the same answer the same way.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from page_engine.fixes.update_prompt import ClaimDelta
from page_engine.model.checks import AnswerRules, problems, repair, rules_for
from page_engine.model.inputs import PAGES_CONFIG, PageContext
from page_engine.model.text import PageText, text_report
from step_8_write_pages.prompts import WRITE_SCHEMA, write_prompt
from step_8_write_pages.second_ask import SecondAsk, second_ask
from utils.llm_client import CacheSegment, LLMClient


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


class PageWriter:
    """Writes pages with the ``write`` stage's client."""

    def __init__(self, write_llm: LLMClient, plan: Mapping[str, Any],
                 logger: logging.Logger) -> None:
        self.write_llm = write_llm
        self.plan = plan
        self.logger = logger

    def write_call(self, context: PageContext) -> PageCall:
        """The call that writes the page in full from its claims (stage ``write``)."""
        rules = rules_for(context.page_id, context.records, self.plan,
                          required=context.required_ids(), withheld=context.withheld)
        system, user = write_prompt(context)
        return PageCall(self.write_llm, system, user, WRITE_SCHEMA, rules, context,
                        task=f"write:{context.page_id}")

    def write(self, context: PageContext) -> PageText:
        """The page in full from its claims (stage ``write``), by sync calls."""
        return self.complete(self.write_call(context))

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


def changed_share(delta: ClaimDelta, claim_count: int) -> float:
    """How much of a page's material changed: (new + changed + removed) / (now + removed)."""
    touched = len(delta.new) + len(delta.changed) + len(delta.removed)
    return touched / max(claim_count + len(delta.removed), 1)

