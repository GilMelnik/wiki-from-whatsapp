"""The git repository of the tests of ``step_12_site.repo_edits``: made in the test's folder,
with a copy of this repository's sources of the site's own pages (``info_pages.SOURCES``), its
``docs/`` built by step 12 from them and the synthetic wiki of ``tests.editor_support`` and
committed on the pipeline's branch ``v2`` (BASE, ``base``); the published branch ``main``
starts there. The owner edits on ``main`` (``on_main``), the pipeline publishes as the
routine says: the published branch's ``docs/`` and ``mkdocs.yml`` exactly as step 12 wrote
them (``publish``). Each build stamps its index with a later ``generated_at`` (``clock``).
Nothing here comes from real data."""

from __future__ import annotations

import itertools
import shutil
import subprocess
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from step_12_site.build_stamp import STAMP_FILE, stamp_text
from step_12_site.info_pages import SOURCES, OwnSources
from step_12_site.repo_edits import BuildFiles, RepoEdits, run
from step_12_site.repo_git import Git
from step_12_site.run import run as build
from tests.editor_support import Owner
from tests.site_fixtures import (
    ANCHORS_FILE,
    LINKS_FILE,
    PLAN_CLAIMS,
    PLAN_PROMPT_CLAIMS,
    FakeAnchors,
    opens_all,
    write_count_inputs,
)
from utils.config import PROJECT_ROOT, section

NOTE = section("site")["repo_edits"]["note"]
OPENING = "פתיח על מרפאות."
PIPELINE, PUBLISHED = "v2", "main"
# What the routine's publish makes exactly the pipeline's branch's.
PUBLISHED_PATHS = ("docs", "mkdocs.yml", "step_12_site/pages")


class Repository:
    """A git repository in ``root / "repo"`` whose ``docs/`` step 12 built from the owner's
    wiki, committed on ``v2`` as BASE, where ``main`` starts too (see the module docstring)."""

    def __init__(self, owner: Owner, root: Path) -> None:
        self.owner = owner
        self.root = root / "repo"
        self.record = root / "repo_edits.json"  # what the last --apply run read
        self.root.mkdir()
        self.git("init", "-q", "-b", PIPELINE)
        plan = owner.ws.plan()  # the claim counts the about page shows
        plan["metadata"].update(claim_count=PLAN_CLAIMS, shown_claim_count=PLAN_PROMPT_CLAIMS)
        owner.ws.write_plan(plan)
        self.build_files = BuildFiles(threads_path=owner.ws.threads, decisions_path=root / "decisions.json",
                                      links_path=root / LINKS_FILE, anchors_path=root / ANCHORS_FILE,
                                      numbers_files=write_count_inputs(root / "counted"))
        self.own = OwnSources(self.root)
        for source in SOURCES.values():
            (self.root / source).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(PROJECT_ROOT / source, self.root / source)
        self.build()
        self.base = self.commit("step 12")
        self.git("branch", PUBLISHED)

    def git(self, *args: str, check: bool = True) -> str:
        command = ["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid",
                   "-c", "commit.gpgsign=false", *args]
        return subprocess.run(command, cwd=self.root, capture_output=True, text=True, check=check).stdout

    def build(self) -> dict[str, Any]:
        """Step 12 on the owner's wiki into the repository (no model: fake anchors)."""
        ws, files = self.owner.ws, self.build_files
        return build(plan_path=ws.plan_path, pages_path=self.owner.ws.artifact.edited
                     if ws.artifact.edited.is_file() else ws.artifact.original, sources=ws.sources,
                     threads_path=files.threads_path, docs_dir=self.root / "docs",
                     mkdocs_path=self.root / "mkdocs.yml", decisions_path=files.decisions_path,
                     numbers_files=files.numbers_files, own=self.own,
                     anchors_path=files.anchors_path, llm=FakeAnchors(), links_path=files.links_path,
                     openers=(opens_all, None))

    def restamp(self) -> None:
        """The build stamp written again, as step 12 does when its build changed a file (for a
        test that changes the pipeline's files by hand)."""
        (self.root / "docs" / STAMP_FILE).write_text(stamp_text(), encoding="utf-8")

    def commit(self, message: str) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD").strip()

    def docs(self, page_id: str) -> str:
        return (self.root / "docs" / f"{page_id}.md").read_text(encoding="utf-8")

    def edit(self, page_id: str, old: str, new: str, *, front_matter: bool = False) -> None:
        """``old`` (once in the page's body, or in its front matter) made ``new``."""
        head, mark, body = self.docs(page_id).partition("\n---\n")
        if front_matter:
            head, body = body, head
        assert body.count(old) == 1, old
        body = body.replace(old, new)
        text = head + mark + body if not front_matter else body + mark + head
        (self.root / "docs" / f"{page_id}.md").write_text(text, encoding="utf-8")

    def edits(self) -> RepoEdits:
        return RepoEdits(self.owner.files, self.build_files, Git(self.root), "docs")

    def take(self, theirs: str, apply: bool = False, base: str | None = None) -> dict[str, Any]:
        """The command with BASE ``base`` (default: the first build)."""
        return run(base=base or self.base, theirs=theirs, apply=apply, edits=self.edits(), record_path=self.record)

    def take_published(self, apply: bool = False) -> dict[str, Any]:
        """The command as the routine runs it: THEIRS the published branch, the default BASE."""
        return run(theirs=PUBLISHED, apply=apply, edits=self.edits(), record_path=self.record)

    @contextmanager
    def on_main(self) -> Iterator[None]:
        """The published branch checked out for the block (the owner's edits), then ``v2`` again."""
        self.git("checkout", "-q", PUBLISHED)
        try:
            yield
        finally:
            self.git("checkout", "-q", PIPELINE)

    def owner_commit(self, message: str, *changes: tuple[str, str, str]) -> str:
        """The owner's commit on the published branch: each ``(page, old, new)`` made."""
        with self.on_main():
            for change in changes:
                self.edit(*change)
            return self.commit(message)

    def publish(self, squash: bool = False) -> str:
        """Step 12 on ``v2``, committed, then published: the published branch's ``docs/`` and
        ``mkdocs.yml`` made exactly ``v2``'s, by a merge (or a squash); the publish commit."""
        self.build()
        self.commit("step 12")
        with self.on_main():
            self.git("merge", "-q", "--squash" if squash else "--no-ff", *([] if squash else ["--no-commit"]),
                     PIPELINE, check=False)
            self.git("rm", "-r", "-q", "-f", "--ignore-unmatch", "docs", "mkdocs.yml")
            self.git("checkout", PIPELINE, "--", *PUBLISHED_PATHS)
            published = self.commit("publish")
            assert self.git("diff", "--name-only", PIPELINE, PUBLISHED, "--", *PUBLISHED_PATHS) == ""
            return published


def page_of(result: dict[str, Any], page_id: str) -> dict[str, Any]:
    [found] = [page for page in result["pages"] if page["page_id"] == page_id]
    return found


def clock() -> Callable[[], str]:
    """A clock for the index's ``generated_at``: one second later at each call."""
    seconds = itertools.count()

    def now() -> str:
        second = next(seconds)
        return f"2026-12-19T{second // 3600:02d}:{second // 60 % 60:02d}:{second % 60:02d}Z"

    return now
