"""The write call must not change: its prompt, its schema and who writes the pages (task 98).

A change to any of them makes every written page due for a full paid rewrite (the stored
``writer`` of each page is ``writer_fingerprint`` of the write model and
``pages.prompt_version``). The update call's prompt is free to change; this one is not. The
fingerprints below were taken before task 98 changed the update call.

The system prompt's fingerprint was retaken once, on 2026-12-14, on the owner's word
(OWNER-REQUESTS 170): one sentence added to rule 5 (a caution names the time the information
is from, never its age). ``pages.prompt_version`` stays 8, so no page is written again.
It was retaken again on 2026-12-16, on the owner's word (OWNER-REQUESTS 181): rule 5 tells no
older figure of the same thing (the claim that only gives it is left out as ``trivial``), and
figures that may be of different things all stay. ``pages.prompt_version`` stays 8 again.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from page_engine.model.inputs import PAGES_CONFIG, WRITE_CONFIG, Corpus, writer_fingerprint
from step_8_write_pages.prompts import WRITE_SCHEMA, WRITE_SYSTEM, write_prompt
from tests.pages_fixtures import PagesWorkspace
from utils.config import LLM_CONFIG
from utils.llm_client import _flatten

WRITE_SYSTEM_SHA256 = "97edcbf6afb3f94d5ed55b8b6655a60d1edfee2cc4d541c7c089e637a6b53520"
WRITE_SCHEMA_SHA256 = "8a402645954738cb69ad49e3c174a08d958cd91bba363fe51caad7a56283c92d"
OPUS_WRITER = "31bc417874972d281acbb1b81de5e49b4c243870"
WRITE_USER_SHA256 = "f25874c8d1915e974137fdee2adc3c26f9c8560b3e8c12900cde2ae9cbcba40d"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_the_write_system_prompt_and_schema_are_unchanged() -> None:
    assert _sha256(WRITE_SYSTEM) == WRITE_SYSTEM_SHA256
    assert _sha256(json.dumps(WRITE_SCHEMA, sort_keys=True)) == WRITE_SCHEMA_SHA256


def test_the_stored_writer_of_every_page_is_unchanged() -> None:
    assert PAGES_CONFIG["prompt_version"] == 8
    model = LLM_CONFIG["stages"][WRITE_CONFIG["stage"]]["model"]
    assert model == "claude-opus-5-5"
    assert writer_fingerprint(model) == OPUS_WRITER


def test_the_write_request_of_a_page_is_unchanged(tmp_path: Path) -> None:
    space = PagesWorkspace(tmp_path)
    corpus = Corpus.load(space.sources, space.plan_path, space.assignments_path)
    system, user = write_prompt(corpus.context("agencies", corpus.catalogue()))
    assert system == WRITE_SYSTEM
    assert _sha256(_flatten(user)) == WRITE_USER_SHA256
