"""Synthetic conversations, claims and a fake model for the claim repair's tests (nothing real).

``RepairWorld`` writes a threads file and a claims file (C3) in a temp folder, with Hebrew text
made up for the tests, and runs the repair on them. ``FakeRepairModel`` answers each request
from a callback that gets the claims shown (``{k: text}``) and keeps its answers in a cache like
the real client, so a repeated request is not a new call.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from step_3_extract.claims import claim_id_for
from step_3_extract.repair import run
from step_3_extract.repair_apply import RepairFiles
from utils.json_io import read_json_file, write_json_file
from utils.llm_client import BatchRequest
from utils.paths import Artifact

CLAIM_LINE = re.compile(r"^C(\d+) \[[^\]]*\]: (.*)$")
SENDERS = [f"9725000000{k:02d}@s.whatsapp.net" for k in range(10)]

Answer = Callable[[dict[int, str]], Any]


def entry(claim: int, verdict: str = "keep", faults: Sequence[str] = (), text: str = "",
          entities: Sequence[str] = (), note: str = "") -> dict[str, Any]:
    return {"claim": claim, "verdict": verdict, "faults": list(faults), "text": text,
            "entities": list(entities), "note": note}


def by_text(plan: Mapping[str, dict[str, Any]]) -> Answer:
    """An answer per claim text: ``plan[text]`` (without ``claim``), else ``keep``."""

    def answer(claims: dict[int, str]) -> dict[str, Any]:
        return {"claims": [{**entry(k), **plan.get(text, {}), "claim": k}
                           for k, text in claims.items()]}

    return answer


class FakeRepairModel:
    """Answers each request with ``answer({k: text})`` (``None``: no answer)."""

    provider, model = "fake", "claude-opus-5-5"

    def __init__(self, answer: Answer, batch: bool = True) -> None:
        self.answer = answer
        self.batch = batch
        self.cache: dict[str, Any] = {}
        self.calls: list[BatchRequest] = []
        self.usage: list[dict[str, int]] = []

    def supports_batch(self) -> bool:
        return self.batch

    @staticmethod
    def _key(request: BatchRequest) -> str:
        return json.dumps([str(request.system), str(request.user), request.response_schema])

    def cached_json(self, request: BatchRequest) -> Any | None:
        return self.cache.get(self._key(request))

    def _answer(self, request: BatchRequest) -> Any | None:
        key = self._key(request)
        if key in self.cache:
            return self.cache[key]
        self.calls.append(request)
        self.usage.append({"input_tokens": 10, "output_tokens": 5})
        shown = {int(m.group(1)): m.group(2) for line in str(request.user).splitlines()
                 if (m := CLAIM_LINE.match(line))}
        answer = self.answer(shown)
        if answer is not None:
            self.cache[key] = answer
        return answer

    def complete_batch_json(self, requests: Sequence[BatchRequest], *,
                            resumable: bool = False) -> dict[str, Any]:
        answers = {request.request_id: self._answer(request) for request in requests}
        return {rid: answer for rid, answer in answers.items() if answer is not None}

    def complete_json(self, system: Any, user: Any, task: str = "",
                      response_schema: dict | None = None) -> Any:
        answer = self._answer(BatchRequest("sync", system, user, task, response_schema))
        if answer is None:
            raise ValueError("no usable answer")
        return answer


def message(wa_id: str, sender: int, content: str, day: str = "2024-03-01") -> dict[str, Any]:
    return {"id": wa_id, "datetime": f"{day}T10:00:00", "sender": SENDERS[sender],
            "content": content}


class RepairWorld:
    """Conversations and their claims as the repair's input files, in ``root``."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.threads: dict[str, list[dict[str, Any]]] = {}
        self.claims: list[dict[str, Any]] = []
        self.files = RepairFiles(
            claims=Artifact(root / "claims.json", root / "claims_edited.json"),
            answers=root / "claim_repair.json", assignments=root / "assignments_edited.json",
            threads=root / "threads.json", entities=root / "entities.json", export=None,
            tagged=root / "tagged.json")

    def conversation(self, thread_id: str, *messages: dict[str, Any]) -> None:
        self.threads[thread_id] = list(messages)

    def claim(self, thread_id: str, text: str, entities: Sequence[str] = (),
              supporting: Sequence[str] = (), stance: str = "factual", **extra: Any) -> str:
        claim_id = claim_id_for(thread_id, text)
        self.claims.append({
            "claim_id": claim_id, "thread_id": thread_id, "claim_text": text,
            "entities": list(entities), "stance": stance,
            "supporting_message_ids": list(supporting) or [self.threads[thread_id][0]["id"]],
            "opposing_message_ids": [], "counters": [], "first_date": "2024-03-01",
            "last_date": "2024-03-01", "supporter_count": 1, "opposer_count": 0,
            "participant_count": 2, "reaction_summary": [], **extra})
        return claim_id

    def write(self) -> None:
        threads = [{"thread_id": tid, "messages": msgs} for tid, msgs in self.threads.items()]
        write_json_file({"threads": threads}, self.root / "threads.json")
        write_json_file({"claims": self.claims, "metadata": {}}, self.files.claims.original)

    def run(self, model: FakeRepairModel, **kwargs: Any) -> dict[str, Any]:
        return run(files=self.files, llm=model, use_batch=model.batch,  # type: ignore[arg-type]
                   **kwargs)

    def edited(self) -> dict[str, dict[str, Any]]:
        payload = read_json_file(self.files.claims.edited)
        return {c["claim_id"]: c for c in payload["claims"]}

    def write_edited(self, claims: Mapping[str, dict[str, Any]]) -> None:
        payload = read_json_file(self.files.claims.edited)
        payload["claims"] = list(claims.values())
        write_json_file(payload, self.files.claims.edited)

    def answers(self) -> dict[str, Any]:
        return read_json_file(self.files.answers)

    def pin(self, *short_ids: str) -> None:
        write_json_file({"assignments": {sid: {"pages": ["p1"], "labels": [], "manual": True}
                                         for sid in short_ids}}, self.files.assignments)
