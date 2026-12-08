"""Orchestrate the full threads-to-wiki pipeline (import-only, no CLI).

The steps, their order, which of them are paid and where a person reviews come from the one
step registry, ``review_tool.steps.STEP_SPECS`` (the review tool and the update driver
``update_run`` read the same rows):

    1. threads     -> conversations (contract C1; only new export messages are placed)
    2. classify    -> which conversations carry knowledge (C2)   review: threads (the split
                      and the labels, corrected by hand)
    3. extract     -> claims (C3) + the private audit             review: pii
    4. entities    -> canonical entities                         review: entities
    5. same complaint -> which lone complaints about a named thing a second person's same
                      complaint releases (one call per entity list that changed)
                                                                  review: withheld
    6. plan        -> the wiki plan (C7; planned once, then curated)   review: plan
    7. assign      -> claims on pages + labels, proposals (C8)   review: plan
    8. write pages -> wiki pages (C9; one call per new or changed page)
    9. placement   -> the placement check's record (C12; one batch of requests for the pages
                      that cite a claim it has not seen: sections and paragraphs on the
                      wrong page)                                 review: outline (the owner
                      moves them; code moves the text)
    10. proofread  -> the Hebrew language edit of every page holding text that was never
                      proofread (one batch), into the pages' edited file; after the owner's
                      moves
    11. site       -> docs/ (pages, label pages, wiki_index.json, the agents' docs/_agent/ and
                      llms.txt) + mkdocs.yml

A review is ``python -m review_tool --tool <name>``. This function runs every step once, in
order, without stopping, EXCEPT step 10: proofreading waits for the owner's moves, so this
function never runs it (run ``python -m step_10_proofread.run`` once the owner has moved what
the placement check found in the Outline tool, then step 11 again); a later chat export goes through ``python -m
update_run.run``, which stops at the reviews and before paid steps.
"""

from __future__ import annotations

import logging

from review_tool.steps import SERVED_STEPS
from update_run.record import scalar_summary
from utils.config import LLM_CONFIG
from utils.llm_client import LLMClient
from utils.logging_setup import setup_step_logging
from utils.paths import SHARED, STEP_3, STEP_10


def _log_llm_configuration(logger: logging.Logger, use_batch: bool) -> None:
    logger.info("LLM configuration:")
    for stage in LLM_CONFIG["stages"]:
        client = LLMClient.for_stage(stage, logger=logger)
        batch_note = " (batch)" if use_batch and client.supports_batch() else ""
        logger.info(f"  {stage}: {client.provider} / {client.model}{batch_note}")


def run(*, use_batch: bool = False) -> None:
    logger = setup_step_logging(SHARED)
    _log_llm_configuration(logger, use_batch)
    for step in SERVED_STEPS.steps:
        if step.key == STEP_10:
            logger.info(f"[{step.spec.title}] not run here: move what the placement check found "
                        f"in the Outline tool, then run python -m {step.spec.module} and step 11 "
                        "again")
            continue
        logger.info(f"[{step.spec.title}] {step.spec.module}")
        options = {"use_batch": use_batch} if step.key == STEP_3 else {}
        result = step.run_function()(**options)
        logger = setup_step_logging(SHARED)
        logger.info(f"    {scalar_summary(result)}")
        if step.spec.review_tool:
            logger.info(f"    -> Review: python -m review_tool --tool {step.spec.review_tool}")
