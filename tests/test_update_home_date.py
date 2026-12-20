"""An update whose new messages yield no claim, no plan change and no page change still
rebuilds the site, and the home page's sentence moves to the month of the newest message.

The driver walks every step it has not run in this update (it never skips a step because the
one before it changed nothing); this runs that walk on the synthetic pipeline of
``tests.update_support`` with the real step 12 as the last step. No API call, no real data."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from review_tool.steps import Step
from step_12_site.run import run as build_site
from tests.claim_fixtures import claim_records, write_claim_inputs
from tests.site_fixtures import (
    ANCHORS_FILE,
    FakeAnchors,
    home_sentence,
    make_page,
    make_site_plan,
    make_threads,
    write_count_inputs,
)
from tests.update_support import PAID_STEPS, World, message, old_chat
from utils.config import section
from utils.paths import (
    STEP_1,
    STEP_2,
    STEP_3,
    STEP_4,
    STEP_5,
    STEP_7,
    STEP_8,
    STEP_9,
    STEP_10,
    STEP_11,
    STEP_12,
)

SITE = section("site")
UNCHANGED = (STEP_2, STEP_3, STEP_4, STEP_5, STEP_7, STEP_8, STEP_9,
             STEP_10, STEP_11)


class SiteWorld(World):
    """The synthetic pipeline whose step 1 writes a C1 threads file from the pipeline input and
    whose step 12 is the real one, reading what the fake steps left under the temp folder."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.site_dir = root / "site"
        self.plan = make_site_plan()
        pages = {"clinics": make_page(self.plan, "clinics", "טקסט.\n")}
        self.write_json(self.site_dir / "plan.json", self.plan)
        self.write_json(self.site_dir / "pages.json", {"pages": pages, "metadata": {}})
        # claims the update leaves as they are (the about page's ratios divide by their count)
        self.sources = write_claim_inputs(claim_records(4), self.site_dir)
        for step in self.steps:  # outputs the fake steps will rewrite with the same content
            if step.key in UNCHANGED:
                for key in filter(None, (step.spec.produces, step.spec.review_artifact)):
                    self.write_json(self.node(key).original, {"items": ["same"], "metadata": {}})
        self.unchanged = set(UNCHANGED)
        self.write_threads()
        self.build()

    def write_threads(self) -> None:
        """Step 1's output: one message per message of the pipeline input, at its date."""
        moments = [datetime.strptime(f"{m['date']} {m['time']}", "%d/%m/%Y %H:%M").isoformat()
                   for m in json.loads(self.paths.input.read_text(encoding="utf-8"))]
        self.write_json(self.node("threads").original, make_threads(*moments))

    def build(self) -> dict[str, Any]:
        return build_site(
            plan_path=self.site_dir / "plan.json", pages_path=self.site_dir / "pages.json",
            sources=self.sources, threads_path=self.node("threads").original,
            docs_dir=self.site_dir / "docs", mkdocs_path=self.site_dir / "mkdocs.yml",
            numbers_files=write_count_inputs(self.site_dir / "counted"),
            anchors_path=self.site_dir / ANCHORS_FILE, llm=FakeAnchors())

    def home_sentence(self) -> str:
        return (self.site_dir / "docs" / "index.md").read_text(encoding="utf-8").split("\n\n")[1].split(" [")[0]

    def runner(self, step: Step) -> Any:
        if step.key == STEP_1:
            def run_step_1() -> dict[str, Any]:
                self.calls.append(step.key)
                self.write_threads()
                return {"written": True}
            return run_step_1
        if step.key == STEP_12:
            def run_step_9() -> dict[str, Any]:
                self.calls.append(step.key)
                return self.build()
            return run_step_9
        return super().runner(step)


@pytest.fixture
def world(tmp_path: Path) -> SiteWorld:
    return SiteWorld(tmp_path)


def test_new_messages_alone_move_the_end_month_of_the_home_page(world: SiteWorld) -> None:
    assert world.home_sentence() == home_sentence("2026-03-01T00:00:00", "2026-03-31T00:00:00").split(" [")[0]
    assert len(old_chat()) == 30  # the existing input is all in March 2026
    april = {**message("n1", 0), "date": "15/04/2026"}
    outcome = world.run(world.export([*old_chat(), april]), pay=PAID_STEPS, no_stops=True)
    assert outcome.status == "completed", outcome.message
    assert world.calls == [STEP_1, *UNCHANGED, STEP_12]
    # no step of the claim side changed anything: the report says so, and the site step still ran
    report = json.loads(next(world.paths.updates_dir.glob("*_report.json")).read_text(encoding="utf-8"))
    changed = {event["step"]: event["changed"] for event in report["events"] if event["kind"] == "run"}
    assert [step for step in UNCHANGED if changed[step]] == []
    assert world.home_sentence() == home_sentence("2026-03-01T00:00:00", "2026-04-15T00:00:00").split(" [")[0]
