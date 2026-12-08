"""What the placement check reads: the effective pages and plan, and whether its stage can batch.

``effective_pages`` (also step 10's reader): the pages as the site will publish them, the
owner's edited copy when there is one, else step 8's own file. ``batch_available`` says whether a
stage's provider has a batch API without building a client (an estimate must not need one).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from utils.config import LLM_CONFIG
from utils.json_io import read_json_file, read_json_if_present
from utils.llm_client.providers import PROVIDERS
from utils.paths import PLAN, WIKI_PAGES, Artifact, resolve


def effective_pages(artifact: Artifact = WIKI_PAGES) -> tuple[dict[str, Any], Path]:
    """The pages as the site will publish them (edited copy if present) and their file."""
    for path in (artifact.edited, artifact.original):
        payload = read_json_if_present(path)
        if payload is not None:
            return payload, path
    raise FileNotFoundError(f"the wiki pages are missing at {artifact.original}; run step 8 first")


def effective_plan(path: Path | None = None) -> tuple[dict[str, Any], Path]:
    """The plan (the owner's edited copy if present) and its file."""
    path = path or resolve(PLAN)
    if not path.is_file():
        raise FileNotFoundError(f"the wiki plan is missing at {path}; run step 6 first")
    return read_json_file(path), path


def batch_available(stage: str) -> bool:
    """Whether the stage's provider has a batch API (read without building a client)."""
    return PROVIDERS[LLM_CONFIG["stages"][stage]["provider"]].supports_batch
