"""The build stamp: a small file step 12 writes in ``docs/`` (``site.repo_edits.stamp_file``,
``{"built_at": <UTC time to the microsecond>}``, 2-space JSON) that changes exactly when a run
wrote or removed any other file of ``docs/`` or changed ``mkdocs.yml``: a run that changes nothing
else leaves it alone, so a re-run on unchanged inputs still changes nothing. Every publish of a
new build therefore changes it, also one that changed no wiki page and so left the index alone:
``step_12_site.repo_edits`` finds the pipeline's last publish (BASE) by it. It is left out of the
built site (``exclude_docs``).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from utils.config import section
from utils.timestamps import utc_now_micro

STAMP_FILE = section("site")["repo_edits"]["stamp_file"]


def stamp_text() -> str:
    """A new stamp: the time now."""
    return json.dumps({"built_at": utc_now_micro()}, indent=2) + "\n"


def stamp_time(text: str | None) -> str:
    """The time of a stamp's text (``""``: no stamp, or one without a time)."""
    return str(json.loads(text or "{}").get("built_at") or "")


def with_stamp(docs_dir: Path, files: dict[str, str]) -> dict[str, str]:
    """``files`` (``{docs-relative path: text}``) with the stamp as it stands in ``docs_dir``, a
    new one when there is none, so writing them keeps it."""
    path = docs_dir / STAMP_FILE
    return {**files, STAMP_FILE: path.read_text(encoding="utf-8") if path.is_file() else stamp_text()}


def restamped(docs_dir: Path, written: Sequence[str], removed: Sequence[str]) -> list[str]:
    """``written`` (with the stamp when it was written now): the stamp is written again when the
    run wrote or removed any other file (``removed``; ``mkdocs.yml`` among ``written``)."""
    if not removed and not [name for name in written if name != STAMP_FILE]:
        return list(written)
    (docs_dir / STAMP_FILE).write_text(stamp_text(), encoding="utf-8")
    return [*written, *([] if STAMP_FILE in written else [STAMP_FILE])]
