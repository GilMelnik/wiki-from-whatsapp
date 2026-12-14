"""A fake model for step 9's placement check, and a finding in its answer format.

``FakePlacer`` stands in for the ``review`` stage's client: every request answers the findings
``answers`` holds for its request id (``placement-1``, ``placement-2`` …; none: an empty list),
the requests in ``fail`` get no answer, and every request and batch is recorded. Nothing here
comes from real data.
"""

from __future__ import annotations

import copy
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from page_engine.runs.page_files import PageFiles
from step_9_review.run import run
from tests.written_fixtures import count_tokens
from tests.entities_fixtures import write_chat
from utils.llm_client import BatchRequest
from utils.paths import Artifact


def finding(unit: str, target: str, *, whole: bool = True, paragraphs: Sequence[int] = (),
            heading: str = "", near: str = "", certainty: str = "high",
            reason: str = "Its subject is the other page's.") -> dict[str, Any]:
    """One finding as the model answers it."""
    return {"unit": unit, "whole": whole, "paragraphs": list(paragraphs), "heading": heading,
            "target": target, "near": near, "certainty": certainty, "reason": reason}


class FakePlacer:
    """A fake ``LLMClient`` for the placement check (see the module docstring)."""

    def __init__(self, answers: Mapping[str, list[dict[str, Any]]] | None = None, *,
                 fail: Collection[str] = (), batch: bool = True) -> None:
        self.model = "fake-fable"
        self.answers = dict(answers or {})
        self.fail = set(fail)
        self.batch = batch
        self.requests: list[dict[str, Any]] = []
        self.batches: list[list[str]] = []

    def supports_batch(self) -> bool:
        return self.batch

    def _answer(self, request_id: str, system: Any, user: Any, schema: Any) -> dict[str, Any]:
        self.requests.append({"id": request_id, "system": system, "user": user, "schema": schema})
        return {"findings": copy.deepcopy(self.answers.get(request_id, []))}

    def complete_batch_json(self, requests: Sequence[BatchRequest], *, resumable: bool = False
                            ) -> dict[str, Any]:
        self.batches.append([request.request_id for request in requests])
        answers = {request.request_id: self._answer(request.request_id, request.system,
                                                    request.user, request.response_schema)
                   for request in requests}
        return {key: answer for key, answer in answers.items() if key not in self.fail}

    def complete_json(self, system: Any, user: Any, task: str = "",
                      response_schema: dict | None = None) -> dict[str, Any]:
        request_id = "placement-" + task.removeprefix("placement:")
        answer = self._answer(request_id, system, user, response_schema)
        if request_id in self.fail:
            raise RuntimeError("fake refusal")
        return answer

    def sent(self) -> list[str]:
        """The ids of the requests sent, in order."""
        return [request["id"] for request in self.requests]


def place(root: Path, pages: Artifact, plan_path: Path, llm: FakePlacer | None = None,
          **kwargs: Any) -> dict[str, Any]:
    """Step 9 on the files of a synthetic workspace, its record in ``root`` (and, unless
    ``files`` says otherwise, the moves log and the fixes file it embeds moves from), dated by a
    made-up chat, its record of asks in ``root`` too."""
    files = kwargs.pop("files", None) or PageFiles(
        pages=pages, plan_path=plan_path, moves=root / "section_moves.json",
        fixes=root / "page_fixes.json")
    threads = kwargs.pop("threads_path", None) or write_chat(root / "threads_for_the_date.json")
    return run(path=root / "placement.json", suggestions_path=root / "section_suggestions.json",
               pages_artifact=pages, plan_path=plan_path, files=files,
               llm=llm or FakePlacer(), count_tokens=kwargs.pop("count_tokens", count_tokens),
               threads_path=threads, asks_path=kwargs.pop("asks_path", root / "asks_step_9.json"),
               **kwargs)
