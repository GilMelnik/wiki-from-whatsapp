"""The step registry: which pipeline step brings each artifact up to date.

One row per step that produces an artifact of ``review_tool.artifacts.GRAPH``. A row names the
artifact key it produces (the step id is that node's ``step``), an English title, the module
behind ``python -m <module>`` and what the tools need to know about it. Every step follows
contract C14 (it reprocesses only new and changed upstream items and keeps manual edits), so
one click in the review tool cannot destroy work: every step can be started from the tool. A
row also says:

- ``paid``: a run makes paid API calls worth asking about first (the tool shows a
  confirmation dialog; the update driver runs it only when allowed, or when its estimate says
  it would make no paid call).
- ``review_tool``: the review tool where a person looks at the step's output before the
  pipeline goes on (``python -m review_tool --tool <name>``); the update driver stops there
  when the step changed what the tool shows.
- ``review_artifact``: what the tool shows, when it is not the artifact the step produces
  (step 9 produces its record; the Outline tool shows the suggested moves the step writes
  there; step 8 writes the pages, and the Outline tool shows the fixes it proposed): the
  update driver stops only when that artifact changed. The stop's hint
  (``update.review_hints``) is keyed by it, else by the tool (steps 10 and 11 name their own
  records, so that their hints, about the refined sections in the Outline tool and the language
  edits in the Proofreading tool, are their own).
- ``stop_on_change`` (default true): the update driver stops at the review tool when the
  step changed what the tool shows. A step's result may also say that its review waits
  (``review_waiting`` > 0: fixes it asked for wait for the owner), which stops it too. Step 8
  stops only for that (its fixes; a page it wrote is not reviewed there); step 9 for either
  (its suggested moves changed, or fixes it asked about the owner's moves wait); step 10 only
  while the refined sections it proposed wait; step 11 only while the language edits it
  proposed wait.
- ``also_writes``: what else a run rewrites besides what it produces (step 9 embeds the
  owner's moves: it rewrites the pages and the fixes file; step 10 writes its proposals into
  the fixes file; step 11 writes its proposals into
  the fixes file and its records into the pages' edited file). The review server treats a running
  step as rewriting all of them: no tool save to them, and no step that rewrites one of them
  starts, until it finishes (``Step.writes``).
- ``review_before``: the review tool where a person decides what the step reads, before it
  runs (step 3: the Tagged members page); the update driver says how many decisions wait
  (``update.waiting_hints``) and goes on.

The rows are the one description of the pipeline: their order is the order the steps run in
(the update run walks them), ``Step.run_function`` is the step's own
``run()``. ``SERVED_STEPS`` is the registry the server uses.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from importlib import import_module
from typing import Any

from review_tool.artifacts import GRAPH, ArtifactGraph

REBUILD_FLAG = "--rebuild"


@dataclass(frozen=True)
class StepSpec:
    produces: str
    title: str
    module: str
    paid: bool = False
    review_tool: str | None = None
    review_before: str | None = None
    review_artifact: str | None = None
    stop_on_change: bool = True
    also_writes: tuple[str, ...] = ()


STEP_SPECS: tuple[StepSpec, ...] = (
    StepSpec("threads", "Step 1 · Split into conversations", "step_1_threads_split.run"),
    StepSpec(
        "classified", "Step 2 · Classify conversations", "step_2_classify.run",
        review_tool="threads",
    ),
    StepSpec(
        "claims", "Step 3 · Extract claims", "step_3_extract.run",
        paid=True, review_tool="pii", review_before="tagged",
    ),
    StepSpec(
        "entities", "Step 4 · Find entities", "step_4_entities.run",
        paid=True, review_tool="entities",
    ),
    StepSpec(
        "same_complaint", "Step 5 · Check same complaints", "step_5_same_complaint.run",
        paid=True, review_tool="withheld",
    ),
    StepSpec("plan", "Step 6 · Plan the wiki", "step_6_plan.run", paid=True, review_tool="plan"),
    StepSpec(
        "assignments", "Step 7 · Assign claims to pages", "step_7_assign.run",
        paid=True, review_tool="plan",
    ),
    StepSpec(
        "pages", "Step 8 · Write the pages", "step_8_write_pages.run",
        paid=True, review_tool="outline", review_artifact="page_fixes", stop_on_change=False,
    ),
    StepSpec(
        "placement", "Step 9 · Find and move misplaced sections", "step_9_review.run",
        paid=True, review_tool="outline", review_artifact="section_suggestions",
        also_writes=("pages", "page_fixes"),
    ),
    StepSpec(
        "refine", "Step 10 · Refine the text", "step_10_refine.run",
        paid=True, review_tool="outline", review_artifact="refine", stop_on_change=False,
        also_writes=("page_fixes",),
    ),
    StepSpec(
        "proofread", "Step 11 · Proofread the Hebrew", "step_11_proofread.run",
        paid=True, review_tool="proofreading", review_artifact="proofread", stop_on_change=False,
        also_writes=("pages", "page_fixes"),
    ),
    StepSpec("site", "Step 12 · Build the site", "step_12_site.run"),
)


@dataclass(frozen=True)
class Step:
    """A registry row resolved against the artifact graph (``upstream``: what the step reads)."""

    key: str
    spec: StepSpec
    upstream: tuple[str, ...]

    @property
    def writes(self) -> tuple[str, ...]:
        """Every artifact a run rewrites: what it produces, then ``also_writes``."""
        return (self.spec.produces, *self.spec.also_writes)

    def command(self, *, rebuild: bool = False) -> list[str]:
        """The subprocess command: this interpreter, ``-m <module>``, optionally ``--rebuild``."""
        return [sys.executable, "-m", self.spec.module, *([REBUILD_FLAG] if rebuild else [])]

    def run_function(self) -> Callable[..., dict[str, Any]]:
        """The step's own ``run()`` (its module is imported only now: some are heavy)."""
        return import_module(self.spec.module).run

    def to_json(self) -> dict[str, Any]:
        spec = self.spec
        return {
            "key": self.key,
            "title": spec.title,
            "produces": spec.produces,
            "writes": list(self.writes),
            "paid": spec.paid,
            "review_tool": spec.review_tool,
            "review_before": spec.review_before,
            "command": self._shown(rebuild=False),
            "rebuild_command": self._shown(rebuild=True),
        }

    def _shown(self, *, rebuild: bool) -> str:
        """The command as a user would type it (``python`` instead of this interpreter's path)."""
        return " ".join(["python", *self.command(rebuild=rebuild)[1:]])


class StepRegistry:
    """The rows by step id, checked against the graph when built."""

    def __init__(self, specs: Iterable[StepSpec], graph: ArtifactGraph) -> None:
        self._steps: dict[str, Step] = {}
        for spec in specs:
            step = self._resolve(spec, graph)
            if step.key in self._steps:
                raise ValueError(f"step {step.key!r} is listed twice in the step registry")
            self._steps[step.key] = step

    @staticmethod
    def _resolve(spec: StepSpec, graph: ArtifactGraph) -> Step:
        node = graph.node(spec.produces)
        if node.step is None:
            raise ValueError(
                f"step registry row {spec.title!r}: artifact {spec.produces!r} has no producing "
                "step in the artifact graph"
            )
        for key in (spec.review_artifact, *spec.also_writes):
            if key is not None:
                graph.node(key)  # an unknown key raises
        return Step(node.step, spec, node.upstream)

    @property
    def steps(self) -> tuple[Step, ...]:
        return tuple(self._steps.values())

    def step(self, key: str) -> Step:
        try:
            return self._steps[key]
        except KeyError:
            raise KeyError(f"unknown step {key!r}; known steps: {list(self._steps)}") from None


SERVED_STEPS = StepRegistry(STEP_SPECS, GRAPH)
