"""``read``: the calls to the readers that a round still misses.

For every group and reader without a valid review file, one call with the round's stored prompt,
after a line that names the reader (``Reader 1 of 3.``: two readers on the same model must not
send the same request, or a cache or a batch would give both the same answer). An answer is
checked by code (``proposal_readers.answers``) and stored as the review file ``{reader, letter,
model, effort, route, asked_at, usage, reviews, summary}``; one that failed or does not count goes
to ``failed/`` and is asked again, at most ``attempts`` calls in all for a reader and group in one
run. Only the round's folder is read.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Sequence
from typing import Any

from proposal_readers.answers import checked, valid_reviews
from proposal_readers.kind import Kind
from proposal_readers.panel import Reader, StageError
from proposal_readers.round import Round
from proposal_readers.routes import Answer, Call, Route
from utils.json_io import write_json_file
from utils.timestamps import utc_now_z


def user_prompt(reader: Reader, count: int, stored: str) -> str:
    """The user message ``reader`` of ``count`` gets (``stored``: the group's prompt file)."""
    return f"Reader {reader.number} of {count}.\n\n{stored}"


class Reading:
    """The reading of a round through ``route``; ``only``: these groups (default: all)."""

    def __init__(self, kind: Kind, stage: Round, route: Route, logger: logging.Logger,
                 only: Collection[str] | None = None) -> None:
        self.kind = kind
        self.stage = stage
        self.route = route
        self.logger = logger
        names = [group["name"] for group in stage.groups]
        unknown = sorted(set(only or ()) - set(names))
        if unknown:
            raise StageError(f"the round {stage.name} has no groups {unknown}; it has {names}")
        self.groups = {group["name"]: group for group in stage.groups
                       if only is None or group["name"] in only}
        self.answered: list[Answer] = []

    def missing(self) -> list[Call]:
        """A call for every reader and group without a valid review."""
        system = self.stage.system_path.read_text(encoding="utf-8")
        calls = []
        for name, group in self.groups.items():
            stored = self.stage.prompt_path(name).read_text(encoding="utf-8")
            for reader in self.stage.panel:
                if valid_reviews(self.kind, self.stage, group, reader) is None:
                    call_id = self.stage.review_path(name, reader).stem
                    calls.append(Call(
                        call_id, reader, system,
                        user_prompt(reader, len(self.stage.panel), stored), self.kind.schema,
                        len(self.stage.item_ids(group)), again=self._refused(call_id)))
        return calls

    def _refused(self, call_id: str) -> bool:
        """Whether an answer to this call came, in this run or an earlier one, and did not
        count."""
        return any(self.stage.read(path)["answer"] is not None
                   for path in self.stage.failed.glob(f"{call_id}-*.json"))

    def run(self, attempts: int) -> list[str]:
        """Ask what is missing; returns the ids of the calls still without a valid review."""
        calls = self.missing()
        for attempt in range(1, attempts + 1):
            if not calls:
                break
            self.logger.info(f"Attempt {attempt} of {attempts}: {len(calls)} calls through the "
                             f"{self.route.name} route: {[call.id for call in calls]}")
            for answer in self.route.ask(calls):
                self._take(answer)
            calls = self.missing()
        if self.answered:
            for line in self.route.spent(self.answered):
                self.logger.info(line)
        return [call.id for call in calls]

    def _take(self, answer: Answer) -> None:
        self.answered.append(answer)
        call, reader = answer.call, answer.call.reader
        group = self.groups[call.id.rpartition("-")[0]]
        if answer.error:
            self._fail(answer, [answer.error])
            return
        found = checked(self.kind, self.stage.item_ids(group), answer.value)
        if found.problems:
            self._fail(answer, found.problems)
            return
        write_json_file({
            "reader": reader.name, "letter": reader.letter, "model": reader.model,
            "effort": reader.effort, "route": self.route.name, "asked_at": utc_now_z(),
            "usage": answer.usage, "reviews": found.reviews, "summary": found.summary},
            self.stage.review_path(group["name"], reader))
        self.logger.info(f"{call.id}: a valid review of {len(found.reviews)} items")

    def _fail(self, answer: Answer, problems: Sequence[str]) -> None:
        """Keep an answer that does not count, with why."""
        call = answer.call
        number = 1 + len(list(self.stage.failed.glob(f"{call.id}-*.json")))
        path = self.stage.failed / f"{call.id}-{number:02d}.json"
        kept: dict[str, Any] = {"call": call.id, "model": call.reader.model,
                                "route": self.route.name, "at": utc_now_z(),
                                "problems": list(problems), "usage": answer.usage,
                                "answer": answer.value, "raw": answer.raw}
        write_json_file(kept, path)
        self.logger.warning(f"{call.id}: the answer does not count ({len(problems)} problems: "
                            f"{'; '.join(problems[:3])}); kept in failed/{path.name}")
