"""Read-only questions to this repository's git for ``step_12_site.repo_edits``: no checkout,
no fetch, no ref changed. A file is read as mkdocs reads it (a byte order mark is no content)."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

_BOM = "\ufeff"


class RepoError(RuntimeError):
    """A git command failed; ``args[0]`` names it with git's own words."""


@dataclass(frozen=True)
class Change:
    """A file that differs between two commits: ``status`` is git's letter (``M``, ``A``,
    ``D``, ``R``...), ``path`` the file at the first commit (the new one when added), ``to``
    where a renamed file went (``None`` otherwise)."""

    status: str
    path: str
    to: str | None = None


class Git:
    """The git repository at ``root``."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def _run(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        done = subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, check=False)
        if check and done.returncode:
            raise RepoError(f"git {' '.join(args)} failed in {self.root}: {done.stderr.strip()}")
        return done

    def commit(self, ref: str) -> str:
        return self._run("rev-parse", "--verify", f"{ref}^{{commit}}").stdout.strip()

    def merge_base(self, one: str, two: str) -> str:
        return self._run("merge-base", one, two).stdout.strip()

    def is_ancestor(self, one: str, two: str) -> bool:
        """Whether the commit ``one`` is ``two`` or one of its ancestors (``False`` when this
        repository does not have ``one``)."""
        return self._run("merge-base", "--is-ancestor", one, two, check=False).returncode == 0

    def describe(self, commit: str) -> str:
        """``<short hash> <date> <subject>`` of a commit."""
        return self._run("show", "-s", "--format=%h %cs %s", commit).stdout.strip()

    def changes(self, base: str, theirs: str, folder: str) -> list[Change]:
        """The files under ``folder`` that differ between the two commits, renames found."""
        found = []
        for line in self._run("diff", "--name-status", "-M", base, theirs, "--", folder).stdout.splitlines():
            status, *paths = line.split("\t")
            found.append(Change(status[0], paths[0], paths[1] if len(paths) > 1 else None))
        return found

    def differ(self, one: str, two: str, folder: str) -> bool:
        """Whether ``folder`` differs between the two commits."""
        return self._run("diff", "--quiet", one, two, "--", folder, check=False).returncode != 0

    def show(self, commit: str, path: str) -> str | None:
        """The file ``path`` at ``commit``, read as mkdocs reads it (``None``: it has none)."""
        if self._run("cat-file", "-e", f"{commit}:{path}", check=False).returncode:
            return None
        return self._run("show", f"{commit}:{path}").stdout.removeprefix(_BOM)
