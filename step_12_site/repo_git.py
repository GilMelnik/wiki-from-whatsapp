"""Read-only questions to this repository's git for ``step_12_site.repo_edits``: no checkout,
no fetch, no ref changed. A file is read as mkdocs reads it (a byte order mark is no content).
``merge_texts`` is git's own three-way merge of three texts, word by word, outside any
repository."""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
from collections.abc import Sequence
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

    def changes_of(self, ref: str, path: str) -> list[str]:
        """The commits in ``ref``'s history that changed ``path``, newest first."""
        return self._run("log", "--format=%H", ref, "--", path).stdout.split()

    def line_since(self, one: str, two: str) -> list[str]:
        """The commits of ``two``'s own line (first parents only: the states the branch itself
        was in) that ``one`` does not reach, newest first."""
        return self._run("rev-list", "--first-parent", f"{one}..{two}").stdout.split()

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

    def blob(self, commit: str, path: str) -> str | None:
        """The id of the content of ``path`` at ``commit`` (``None``: it has no such file)."""
        return self._run("rev-parse", "--verify", "-q", f"{commit}:{path}", check=False).stdout.strip() or None

    def blobs_since(self, one: str, two: str, path: str) -> set[str]:
        """The ids of every content a commit of ``two``'s history that ``one`` does not reach
        gave ``path``."""
        lines = self._run("log", "--format=", "--raw", "--no-abbrev", "-m", f"{one}..{two}", "--", path).stdout
        return {line.split()[3] for line in lines.splitlines() if line.startswith(":")}

    def uncommitted(self, paths: Sequence[str]) -> list[str]:
        """Those of ``paths`` whose file in the working tree is not what ``HEAD`` holds (changed,
        deleted, or not in ``HEAD``)."""
        changed = self._run("diff", "--name-only", "HEAD", "--", *paths).stdout.split("\n")
        new = self._run("ls-files", "--others", "--", *paths).stdout.split("\n")
        return [path for path in paths if path in {*changed, *new}]

    def show(self, commit: str, path: str) -> str | None:
        """The file ``path`` at ``commit``, read as mkdocs reads it (``None``: it has none)."""
        if self._run("cat-file", "-e", f"{commit}:{path}", check=False).returncode:
            return None
        return self._run("show", f"{commit}:{path}").stdout.removeprefix(_BOM)


# A text as tokens: each run of white space and each run between them; a passage two sides
# changed is merged again by words, marks and single characters before it is a conflict.
_TOKENS = (re.compile(r"\s+|\S+"), re.compile(r"\[\^[^\]\s]+\]|\w+|\s+|.", re.DOTALL))
_SIDES = ("ours", "base", "theirs")
_OURS, _BASE, _BETWEEN, _THEIRS = "<<<<<<<", "|||||||", "=======", ">>>>>>>"


@dataclass(frozen=True)
class Merged:
    """A three-way merge: ``text`` (``None`` when it has conflicts) and each conflict as
    ``(ours, theirs)``, the two sides' passages."""

    text: str | None
    conflicts: tuple[tuple[str, str], ...] = ()


def _merge_file(ours: str, base: str, theirs: str, token: re.Pattern[str]) -> list[str | tuple[str, str, str]]:
    """``git merge-file --diff3`` of the three texts, one token per line (JSON-encoded, so no
    token holds a line break): the merged tokens, each conflict as ``(ours, base, theirs)``."""
    with tempfile.TemporaryDirectory() as folder:
        paths = [Path(folder) / side for side in _SIDES]
        for path, text in zip(paths, (ours, base, theirs)):
            path.write_text("".join(json.dumps(part) + "\n" for part in token.findall(text)), encoding="utf-8")
        labels = [argument for side in _SIDES for argument in ("-L", side)]
        done = subprocess.run(["git", "merge-file", "-p", "--diff3", *labels, *map(str, paths)],
                              capture_output=True, text=True, encoding="utf-8", check=False)
    if not 0 <= done.returncode < 128:
        raise RepoError(f"git merge-file failed ({done.returncode}): {done.stderr.strip()}")
    out: list[str | tuple[str, str, str]] = []
    sides: list[list[str]] | None = None
    for line in done.stdout.splitlines():
        marker = next((spot for spot, mark in enumerate((_OURS, _BASE, _BETWEEN, _THEIRS)) if line.startswith(mark)),
                      None)
        if marker == 0:
            sides = [[]]
        elif marker in (1, 2) and sides is not None:
            sides.append([])
        elif marker == 3 and sides is not None:
            mine, was, theirs_part = ("".join(side) for side in sides)
            out.append((mine, was, theirs_part))
            sides = None
        else:
            (out if sides is None else sides[-1]).append(json.loads(line))
    return out


def merge_texts(ours: str, base: str, theirs: str) -> Merged:
    """The three-way merge of ``ours`` and ``theirs`` from ``base`` by git's own merge
    (``git merge-file``, which needs no repository), word by word; a passage both sides changed
    is merged again by words, marks and single characters, and is a conflict only when the two
    sides changed the same of those differently."""
    text: list[str] = []
    conflicts: list[tuple[str, str]] = []
    for part in _merge_file(ours, base, theirs, _TOKENS[0]):
        if isinstance(part, str):
            text.append(part)
            continue
        finer = _merge_file(*part, _TOKENS[1])
        if any(not isinstance(piece, str) for piece in finer):
            conflicts.append((part[0], part[2]))
        else:
            text.extend(piece for piece in finer if isinstance(piece, str))
    return Merged(None if conflicts else "".join(text), tuple(conflicts))
