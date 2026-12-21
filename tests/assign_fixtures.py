"""Synthetic inputs for the assignment step: a plan, claim inputs on disk and a fake classifier.

The plan comes from ``tests.plan_fixtures`` (pages agencies / costs / clinics / hospital, labels
usa / georgia; ``wide_plan`` adds pages no claim is about, so that the plan has more pages than
the shortlist), the claims from ``tests.claim_fixtures`` (claim ``i`` is "about topic i % 4").
The fake classifier answers every question kind from small rules, so a test can say which page
a claim "is about" by its topic number. Nothing here comes from real data.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from step_5_same_complaint.claim_records import Record, load_claim_records
from step_6_plan import operations
from step_6_plan.coverage import NONE
from step_7_assign.run import run
from tests.claim_fixtures import claim_records, write_claim_inputs
from tests.plan_fixtures import PAGE_IDS, FakeLLM, make_plan
from utils.json_io import write_json_file
from utils.llm_client import Answer, Question, RequestFit
from utils.llm_client.providers.typesafe import TypeSafeClassifierProvider
from utils.paths import Artifact

PageRule = Callable[[str, Sequence[str]], dict[str, float]]
NEW_ENTITY = ("e0042", "Made-up new body")


def wide_plan(extra: int = 2) -> dict[str, Any]:
    """``make_plan`` with ``extra`` more pages (``extra-1``, ...) at the end of "medical"."""

    plan = make_plan()
    for index in range(1, extra + 1):
        plan = operations.add_page(plan, f"extra-{index}", parent_id="medical",
                                   title_he=f"נוסף {index}", description=f"תיאור נוסף {index}",
                                   scope=f"מה שייך לעמוד הנוסף {index}.").plan
    return plan


def topic(state: str) -> int:
    return int(state.split("topic ")[1][0])


def by_topic(state: str, options: Sequence[str]) -> dict[str, float]:
    """Claim of topic t -> page PAGE_IDS[t] with 0.9 (if that page is still an option)."""

    probs = {option: 0.0 for option in options}
    page = PAGE_IDS[topic(state)]
    probs[page if page in probs else NONE] = 0.9
    probs[NONE] = probs[NONE] or 0.1
    return probs


def usa_for_even(state: str, label_id: str) -> float:
    """Label usa applies to even topics; every other label never applies."""

    return 0.95 if label_id == "usa" and topic(state) % 2 == 0 else 0.05


class FakeClassifier:
    """Answers page (choice), label and screen (noul) questions; records every request. Sizes a
    request as the TypeSafe provider does (its limits from config) and caches nothing."""

    provider = "fake"
    model = "jev-1.14.0"

    def __init__(self, page: PageRule = by_topic,
                 label: Callable[[str, str], float] = usa_for_even,
                 screen: Callable[[str, str], float] = lambda state, page_id: 0.0) -> None:
        self.page, self.label, self.screen = page, label, screen
        self.items: list[tuple[str, Sequence[Question]]] = []
        self.tasks: list[str] = []

    def classify_many(self, items: Sequence[tuple[str, Sequence[Question]]], *, task: str = ""
                      ) -> list[list[Answer]]:
        self.items.extend(items)
        self.tasks.append(task)
        return [[self._answer(state, q) for q in questions] for state, questions in items]

    def request_fit(self, state: str, questions: Sequence[Question]) -> RequestFit:
        return TypeSafeClassifierProvider(self.model, logging.getLogger(__name__)).request_fit(
            state, questions)

    def cached(self, state: str, questions: Sequence[Question]) -> list[Answer] | None:
        return None

    def _answer(self, state: str, question: Question) -> Answer:
        if question.kind == "choice":
            return Answer(question.id, self.page(state, question.options or ()))
        if question.id.startswith("label:"):
            return Answer(question.id, self.label(state, question.id.removeprefix("label:")))
        return Answer(question.id, self.screen(state, question.id.removeprefix("screen:")))

    def asked(self, kind: str) -> list[str]:
        """States that got a question of ``kind`` ("page", "label:<id>", "screen")."""
        return [state for state, questions in self.items
                if any(q.id == kind or (kind == "screen" and q.id.startswith("screen:"))
                       for q in questions)]


class Workspace:
    """Claim inputs, plan and the assignments artifact in a temp folder."""

    def __init__(self, root: Path, claim_count: int = 12) -> None:
        self.root = root
        self.plan_path = root / "plan.json"
        self.artifact = Artifact(root / "assignments.json", root / "assignments_edited.json")
        self.sources = write_claim_inputs(claim_records(claim_count), root)
        self.write_plan(make_plan())

    def write_claims(self, claims: list[Record]) -> None:
        """Write the claim inputs ``claims`` load from (``tests.claim_fixtures``)."""

        self.sources = write_claim_inputs(claims, self.root)

    def claims(self) -> list[Record]:
        return load_claim_records(self.sources)

    def write_plan(self, plan: dict[str, Any]) -> None:
        write_json_file(plan, self.plan_path)

    def plan(self) -> dict[str, Any]:
        return json.loads(self.plan_path.read_text(encoding="utf-8"))

    def edited(self) -> dict[str, Any]:
        return json.loads(self.artifact.edited.read_text(encoding="utf-8"))

    def write_edited(self, payload: dict[str, Any]) -> None:
        write_json_file(payload, self.artifact.edited)

    def run(self, classifier: FakeClassifier | None = None, llm: FakeLLM | None = None,
            **kwargs: Any) -> dict[str, Any]:
        return run(sources=self.sources, plan_path=self.plan_path,
                   artifact=self.artifact, classifier=classifier or FakeClassifier(),
                   llm=llm or FakeLLM([]), **kwargs)


def with_new_name(claims: list[Record], *numbers: int) -> list[Record]:
    """``claims`` with one more entity (``NEW_ENTITY``) filed for each claim of ``numbers``;
    their text is unchanged."""

    for n in numbers:
        claims[n]["entity_ids"] = [*claims[n]["entity_ids"], NEW_ENTITY[0]]
        claims[n]["entity_names"] = [*claims[n]["entity_names"], NEW_ENTITY[1]]
    return claims


def reworded(claims: list[Record], n: int) -> list[Record]:
    """``claims`` with the text of claim ``n`` changed (same topic)."""

    claims[n]["claim_text"] = f"Synthetic claim number {n} about topic {n % 4}, reworded."
    return claims


def drop_texts(*paths: Path) -> None:
    """Make stored assignments files look written before ``metadata.texts`` existed."""

    for path in paths:
        payload = json.loads(path.read_text(encoding="utf-8"))
        del payload["metadata"]["texts"]
        write_json_file(payload, path)


def asked_numbers(clf: FakeClassifier, kind: str = "page") -> list[int]:
    """The numbers of the made-up claims that got a question of ``kind``, sorted."""

    return sorted(int(state.split("number ")[1].split(" ")[0]) for state in clf.asked(kind))
