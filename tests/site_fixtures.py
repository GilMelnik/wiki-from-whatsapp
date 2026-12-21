"""Synthetic step-12 inputs: a small C7 plan and C9 pages built through ``utils.okf``.

The plan is ``plan_fixtures.make_plan`` (phases ``before`` / ``during``, categories
``choosing`` / ``medical``, pages agencies, costs, clinics, hospital, country labels usa and
georgia) plus an empty category and a category whose only page is never written. The claim
records (C6, for the references) are ``claim_fixtures.claim_records(4)`` unless a test passes its
own; ``IDS[n]`` (``pages_fixtures.IDS``) is the short id of record ``n``. The files only the
about page's numbers read (the export, step 2, 7, 9 and 11) come from ``write_count_inputs``.
The anchors of the section headings come from ``FakeAnchors`` (no model) into a file of the
test's own folder. ``about_steps`` reads the steps of the about page's source.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from step_6_plan import operations
from step_6_plan.model import find_node
from step_5_same_complaint.claim_records import ClaimSources, Record
from step_12_site.entity_tags import write_decisions
from step_12_site.info_pages import ABOUT_FILE, HOME_FILE, MODELS, PLACEHOLDER, OwnPages, OwnSources, split_source
from step_12_site.link_check import REQUEST, BrowserFactory, Opened, Opener
from step_12_site.process_numbers import NUMBER_NAMES, PipelineFiles
from step_12_site.run import run
from tests.claim_fixtures import claim_records, write_claim_inputs
from tests.pages_fixtures import IDS
from tests.plan_fixtures import make_plan
from utils.config import PROJECT_ROOT, section
from utils.llm_client import BatchRequest
from utils.okf import build_front_matter

GENERATED_AT = "2026-11-01T10:00:00Z"
FIRST_MESSAGE, LAST_MESSAGE = "2023-01-15T09:30:00", "2024-06-20T21:05:00"
SOURCE_RESOURCE_PREFIX = section("pages")["source_resource_prefix"]
ANCHORS_FILE = "heading_anchors.json"
LINKS_FILE = "web_links.json"
# The claim counts of make_site_plan's metadata: 1,000 of 1,234 claims in the prompt, 81 %.
PLAN_CLAIMS, PLAN_PROMPT_CLAIMS = 1234, 1000
_ASKED = re.compile(r"^(\d+)\. h\d: (.*)$", re.MULTILINE)
_ANCHOR_MARK = re.compile(r" \{#[a-z0-9-]+\}$", re.MULTILINE)
_STEP = re.compile(r"^\d+\. \*\*(.+)\*\*$", re.MULTILINE)
_INDENT = "    "


def home_opening(first: str, last: str) -> list[str]:
    """The paragraphs of the home page's opening from its source, the chat's messages running
    from ``first`` to ``last`` (ISO times)."""
    return OwnPages(OwnSources(), None, (first, last)).body(HOME_FILE).split("\n\n")


def home_sentence(first: str, last: str, about_href: str = "about.md") -> str:
    """The first paragraph of ``home_opening``, its link to the about page pointing at ``about_href``."""
    return home_opening(first, last)[0].replace("(about.md)", f"({about_href})")


def about_steps() -> list[dict[str, Any]]:
    """The steps of the about page's source in the shape they had in config.json before task
    127d: ``title``, ``text`` (its paragraphs; the later ones indented), ``numbers`` (the
    paragraphs with a number placeholder, likewise; absent when none) and ``models`` (the dotted
    paths of its models' placeholder)."""
    body = split_source(ABOUT_FILE, OwnSources().read(ABOUT_FILE), ABOUT_FILE)[1]
    parts = _STEP.split(body)[1:]
    steps = []
    for title, item in zip(parts[::2], parts[1::2]):
        step: dict[str, Any] = {"title": title, "models": []}
        for block in item.split("\n## ", 1)[0].strip("\n").split("\n\n"):
            found = [match.groups() for match in PLACEHOLDER.finditer(block)]
            key = ("models" if found and found[0][0] == MODELS
                   else "numbers" if any(name in NUMBER_NAMES for name, _ in found) else "text")
            if key == "models":
                step["models"] = found[0][1].split(",")
            else:
                step[key] = f"{step[key]}\n\n{block}" if key in step else block.removeprefix(_INDENT)
        steps.append(step)
    return steps


def strip_anchors(text: str) -> str:
    """A docs file without the ``{#anchor}`` marks step 12 puts at the end of its headings."""
    return _ANCHOR_MARK.sub("", text)


def asked_headings(user: str) -> list[str]:
    """The texts of the headings an anchors request asks for, in their numbers' order."""
    return [text for _, text in _ASKED.findall(user)]


def auto_anchors(user: str) -> dict[str, Any]:
    """An answer giving each asked heading ``section-<hash of the request and its number>``:
    valid, distinct, and never one the request lists as taken (the list is in the hash)."""
    return {"anchors": [{"number": number, "anchor": "section-" + hashlib.sha256(f"{user}#{number}".encode()).hexdigest()[:10]}
                        for number in range(1, len(asked_headings(user)) + 1)]}


def opens_all(address: str) -> Opened:
    """A fake plain request of the link check: every address opens where it was written."""
    return Opened(REQUEST, 200, address, "כותרת")


class FakeAnchors:
    """A fake ``LLMClient`` for the heading anchors' stage: ``respond(user)`` is the answer to
    a request (``auto_anchors`` by default). ``batch``: it has a batch API. Records the tasks
    of every batch, of every plain call, and every user message."""

    model = "fake-anchors"

    def __init__(self, respond: Callable[[str], Any] = auto_anchors, *, batch: bool = True) -> None:
        self.respond = respond
        self.batch = batch
        self.batches: list[list[str]] = []
        self.calls: list[str] = []
        self.users: list[str] = []

    def supports_batch(self) -> bool:
        return self.batch

    def complete_json(self, system: Any, user: str, task: str = "", response_schema: dict | None = None) -> Any:
        self.calls.append(task)
        self.users.append(user)
        return self.respond(user)

    def complete_batch_json(self, requests: Sequence[BatchRequest], *, resumable: bool = False) -> dict[str, Any]:
        assert self.batch and resumable, "the anchors' batch is resumable"
        self.batches.append([request.task for request in requests])
        self.users += [request.user for request in requests]
        return {request.request_id: self.respond(request.user) for request in requests}


def make_site_plan() -> dict[str, Any]:
    """The site tests' plan; its metadata holds the two claim counts step 6 records (the about
    page's ``plan_claims`` and ``plan_prompt_claims``)."""
    plan = make_plan()
    plan = operations.add_node(plan, "empty", title_he="ריק", parent_id="before").plan
    plan = operations.add_node(plan, "later", title_he="מאוחר", parent_id="during").plan
    plan = operations.add_page(
        plan, "later-page", parent_id="later", title_he="עמוד מאוחר", description="ת", scope="ה"
    ).plan
    plan["metadata"].update(claim_count=PLAN_CLAIMS, shown_claim_count=PLAN_PROMPT_CLAIMS)
    return plan


def make_page(
    plan: dict[str, Any],
    page_id: str,
    body: str,
    *,
    labels: tuple[str, ...] = (),
    related: tuple[str, ...] = (),
    **optional: Any,
) -> dict[str, Any]:
    """A C9 page for ``page_id``; ``optional`` passes summary / questions / status through."""
    page = plan["pages"][page_id]
    front_matter = build_front_matter(
        title=page["title_he"],
        description=page["description"],
        tags=[],
        generated_by="wiki-from-whatsapp/test-model",
        generated_at=GENERATED_AT,
        sources=[{"id": IDS[1], "resource": f"{SOURCE_RESOURCE_PREFIX}{IDS[1]}", "usage_count": 2}],
        aliases=page["aliases"],
        entities=["Entity1"],
        claims={
            "total": 1,
            "supporting": 2,
            "opposing": 0,
            "first_claim_at": "2024-01-01",
            "last_claim_at": "2025-01-01",
        },
        related=[{"slug": slug, "relation": "see_also"} for slug in related],
        path=[{"id": node_id, "title": find_node(plan, node_id)[0]["title_he"]} for node_id in page["path"]],
        labels=[{"id": label_id, "kind": "country"} for label_id in labels],
        **optional,
    )
    return {"front_matter": front_matter, "body_md": body, "input_fingerprint": f"fp-{page_id}"}


def make_threads(*moments: str) -> dict[str, Any]:
    """A C1 threads payload with one message at each of ``moments`` (the first in a thread of its
    own, the others in a second thread, out of order on purpose)."""
    messages = [{"id": f"m{n}", "datetime": moment, "sender": "s", "content": "x"}
                for n, moment in enumerate(moments)]
    return {"threads": [{"thread_id": "t1", "messages": messages[:1]},
                        {"thread_id": "t2", "messages": messages[:0:-1]}], "metadata": {}}


def refined_section(status: str, old: str = "one two three four", new: str = "one", ask: int = 1) -> dict[str, Any]:
    """A refined section of step 10 (C15) of the ask ``ask`` with ``status``; by default it takes
    out three words."""
    return {"id": f"agencies:R{ask}.{status}", "ask": ask, "kind": "refine", "status": status,
            "edits": [{"old": old, "new": new}]}


# The refined sections of the fixes file of ``write_count_inputs``: only the accepted one counts.
REFINED = [refined_section("accepted"), refined_section("rejected"), refined_section("proposed")]


def write_count_inputs(root: Path) -> PipelineFiles:
    """Small synthetic files for the about page's numbers under ``root``: an export of three
    messages (one without text), two classified conversations (one kept), two assignments (one
    placed), a placement record of three findings (two usable, one with a problem), a move log
    of two moves (one undone), a fixes file (two asks that proposed three fixes, one of them
    accepted and one dropped when its page was asked again; a tightening ask that returned
    five edits and three refined sections, one accepted, ``REFINED``) and a step 11 record; the plan, pages, conversations and claims are
    the build's own."""
    export = [{"id": f"m{n}", "date": "15/01/2023", "time": "09:30", "sender": "s", "text": text}
              for n, text in enumerate(("שלום", "", "מה נשמע"))]
    classified = {"threads": [{"thread_id": "t1", "is_knowledge_bearing": True},
                              {"thread_id": "t2", "is_knowledge_bearing": False}], "metadata": {}}
    assignments = {"assignments": {IDS[0]: {"pages": ["agencies"], "labels": [], "p": {}},
                                   IDS[1]: {"pages": [], "labels": [], "p": {}}},
                   "proposals": [], "metadata": {}}
    placement = {"claims_seen": [], "runs": [], "metadata": {},
                 "findings": [{"run": 1, "problem": problem} for problem in ("", "", "unknown unit")]}
    moves = {"moves": [{"id": 1, "undone": "2026-01-01T00:00:00Z"}, {"id": 2}]}
    fixes = {"pages": {"agencies": {"asks": [{"ask": 1, "fixes": 2}, {"ask": 2, "fixes": 1}],
                                    "fixes": [{"id": "agencies:1.1", "status": "accepted"},
                                              {"id": "agencies:2.1", "status": "proposed"}],
                                    "refine": {"asks": [{"ask": 1, "returned": 5, "kept": 3}], "proposals": REFINED}}},
             "accepts": []}
    files = PipelineFiles(export=root / "chat_export.json", classified=root / "classified.json",
                          assignments=root / "assignments.json", placement=root / "placement.json",
                          moves=root / "section_moves.json", fixes=root / "page_fixes.json",
                          proofread=root / "proofread.json")
    payloads = {files.export: export, files.classified: classified, files.assignments: assignments,
                files.placement: placement, files.moves: moves, files.fixes: fixes,
                files.proofread: {"pages": {}, "left": [], "metadata": {}}}
    root.mkdir(parents=True, exist_ok=True)
    for path, payload in payloads.items():
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return files


def run_site(
    tmp_path: Path,
    plan: dict[str, Any],
    pages: dict[str, dict[str, Any]],
    claims: list[Record] | None = None,
    threads: dict[str, Any] | None = None,
    sources: ClaimSources | None = None,
    decisions: dict[str, str] | None = None,
    llm: FakeAnchors | None = None,
    openers: tuple[Opener, BrowserFactory | None] = (opens_all, None),
    own: OwnSources = OwnSources(),
) -> dict[str, Any]:
    """Write the inputs under ``tmp_path`` and build the site into ``tmp_path/docs``; the
    messages run from ``FIRST_MESSAGE`` to ``LAST_MESSAGE`` unless ``threads`` says otherwise.
    ``sources``: claim inputs already written (then ``claims`` is not used); ``decisions``:
    the owner's entity tag decisions (none by default); ``llm``: the anchors' fake model (a
    ``FakeAnchors`` by default), the anchors kept in ``tmp_path/ANCHORS_FILE``; ``openers``: the link check's
    ways to open an address (by default every address opens, and nothing goes to the network),
    its records kept in ``tmp_path/LINKS_FILE``; ``own``: the sources of the site's own pages."""
    plan_path, pages_path = tmp_path / "plan.json", tmp_path / "wiki_pages.json"
    threads_path = tmp_path / "threads.json"
    chat = make_threads(FIRST_MESSAGE, "2023-08-01T12:00:00", LAST_MESSAGE) if threads is None else threads
    threads_path.write_text(json.dumps(chat, ensure_ascii=False), encoding="utf-8")
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    pages_path.write_text(json.dumps({"pages": pages, "metadata": {}}, ensure_ascii=False), encoding="utf-8")
    if sources is None:
        sources = write_claim_inputs(claim_records(4) if claims is None else claims, tmp_path)
    decisions_path = tmp_path / "entity_tag_decisions.json"
    if decisions is not None:
        write_decisions(decisions, decisions_path)
    return run(
        plan_path=plan_path,
        pages_path=pages_path,
        sources=sources,
        threads_path=threads_path,
        docs_dir=tmp_path / "docs",
        mkdocs_path=tmp_path / "mkdocs.yml",
        decisions_path=decisions_path,
        numbers_files=write_count_inputs(tmp_path / "counted"),
        anchors_path=tmp_path / ANCHORS_FILE,
        llm=llm or FakeAnchors(),
        links_path=tmp_path / LINKS_FILE,
        openers=openers,
        own=own,
    )


def issues_of(result: dict[str, Any], kind: str) -> list[tuple[str, str]]:
    return [(issue["page"], issue["target"]) for issue in result["issues"] if issue["issue"] == kind]


def build_html(
    tmp_path: Path, plan: dict[str, Any], pages: dict[str, dict[str, Any]], claims: list[Record] | None = None
) -> None:
    """Step 12 into ``tmp_path/docs``, then ``mkdocs build --strict`` into ``tmp_path/out``."""
    shutil.copytree(PROJECT_ROOT / "docs" / "stylesheets", tmp_path / "docs" / "stylesheets")
    run_site(tmp_path, plan, pages, claims)
    built = mkdocs_build(tmp_path / "mkdocs.yml", tmp_path / "out")
    assert built.returncode == 0, built.stderr


def mkdocs_build(mkdocs_path: Path, out: Path) -> subprocess.CompletedProcess[str]:
    """``mkdocs build --strict`` of ``mkdocs_path`` into ``out`` (output captured, never raises)."""
    command = [sys.executable, "-m", "mkdocs", "build", "--strict", "-f", str(mkdocs_path), "-d", str(out)]
    return subprocess.run(command, capture_output=True, text=True, check=False)
