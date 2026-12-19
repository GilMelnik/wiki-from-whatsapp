"""Resolve pipeline artifact paths: prefer human-reviewed edits when present.

Every artifact lives under ``<data_dir>/<step_folder>/<filename>`` where
``data_dir`` comes from the root ``config.json`` (default ``data``), so the
parent folder is a one-line config change. This module is the single source of
truth for those locations; nothing else hardcodes a ``data/...`` literal.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from utils.config import DATA_DIR, PROJECT_ROOT, section

STEP_1 = "step_1_threads_split"
STEP_2 = "step_2_classify"
STEP_3 = "step_3_extract"
STEP_4 = "step_4_entities"
STEP_5 = "step_5_same_complaint"
STEP_6 = "step_6_plan"
STEP_7 = "step_7_assign"
STEP_8 = "step_8_write_pages"
STEP_9 = "step_9_review"
STEP_10 = "step_10_refine"
STEP_11 = "step_11_proofread"
STEP_12 = "step_12_site"
UPDATE_RUN = "update_run"
SHARED = "shared"


def step_path(step_folder: str, *parts: str) -> Path:
    return DATA_DIR.joinpath(step_folder, *parts)


@dataclass(frozen=True)
class Artifact:
    original: Path
    edited: Path


# ------------------------------------------------- input (from the scraper)
# Produced by the whatsapp-group-scraper crypt15 exporter; copy it here.
INPUT_CONFIG = section("input")
CHAT_ANDROID_PATH = DATA_DIR / INPUT_CONFIG["export_filename"]
UPDATES_DIR = DATA_DIR / INPUT_CONFIG["updates_dir"]

# ------------------------------------------------------- step 1 threads_split
# The splitter's measurement against the gold windows (``step_1_threads_split.measure``).
MEASURE_REPORT_PATH = step_path(STEP_1, "measure_report.md")
# Hand-tagged gold clustering, frozen by ``step_1_threads_split.evaluate --freeze-gold``.
GOLD_THREADS_PATH = step_path(STEP_1, "gold_threads.json")
# Which gold windows the user marked as done in the thread tagger's gold mode.
GOLD_PROGRESS_PATH = step_path(STEP_1, "gold_progress.json")

# ------------------------------------------------------- reviewed artifacts
THREADS = Artifact(
    step_path(STEP_1, "threads.json"), step_path(STEP_1, "threads_edited.json")
)
CLASSIFIED = Artifact(
    step_path(STEP_2, "threads_classified.json"),
    step_path(STEP_2, "threads_classified_edited.json"),
)
CLAIMS = Artifact(
    step_path(STEP_3, "claims.json"), step_path(STEP_3, "claims_edited.json")
)
ENTITIES = Artifact(
    step_path(STEP_4, "entities.json"), step_path(STEP_4, "entities_edited.json")
)
PLAN = Artifact(
    step_path(STEP_6, "wiki_plan.json"), step_path(STEP_6, "wiki_plan_edited.json")
)
# Which claims go on which page and carry which labels (contract C8).
ASSIGNMENTS = Artifact(
    step_path(STEP_7, "assignments.json"), step_path(STEP_7, "assignments_edited.json")
)
WIKI_PAGES = Artifact(
    step_path(STEP_8, "wiki_pages.json"), step_path(STEP_8, "wiki_pages_edited.json")
)
# The placement check's record: the claims it has seen and every finding of every run
# (``step_9_review.run``; no edited copy: the owner acts on the findings in the Outline tool).
PLACEMENT_PATH = step_path(STEP_9, "placement.json")
# What step 10's refining runs read and sent (``step_10_refine.run``; the proposals are in the
# fixes file, the text in the pages).
REFINE_RECORD = step_path(STEP_10, "refine.json")
# What the orchestrator and readers say of each refined section before the owner decides it
# (``page_engine.fixes.reviews_file``, ``"kind": "refine"``); private.
REFINE_REVIEWS_PATH = step_path(STEP_10, "refine_reviews.json")
# What the last proofreading pass did (``step_11_proofread.run``; the text is in the pages).
PROOFREAD_RECORD = step_path(STEP_11, "proofread.json")
# What the orchestrator and readers say of each language edit before the owner decides it
# (``page_engine.fixes.reviews_file``, ``"kind": "language"``); private.
PROOFREAD_REVIEWS_PATH = step_path(STEP_11, "proofread_reviews.json")

# ponytail: named aliases for call-site readability
ORIGINAL_THREADS_PATH = THREADS.original
EDITED_THREADS_PATH = THREADS.edited
ORIGINAL_CLAIMS_PATH = CLAIMS.original

# --------------------------------------------------------------- step 3 extract
AUDIT_DIR = step_path(STEP_3, "audit")
AUDIT_PATH = AUDIT_DIR / "claims_audit.json"
# The owner's table of tagged group members: who is a provider, under which public name
# (private, hand-made in the review site's Tagged members page; ``step_3_extract.tagged``).
TAGGED_MEMBERS_PATH = step_path(STEP_3, "tagged_members.json")
# The repair's stored answers (``step_3_extract.repair``): per conversation what was asked
# and per claim the model's verdict; applied to ``claims_edited.json`` by ``--apply``.
CLAIM_REPAIR_PATH = step_path(STEP_3, section("repair")["answers_file"])

# -------------------------------------------------------------- step 4 entities
ENTITIES_SEED_PATH = step_path(STEP_4, "entities_seed.json")
ENTITY_ANALYSIS_PATH = step_path(STEP_4, "entity_claim_analysis.json")
ENTITY_MATCHES_PATH = step_path(STEP_4, "entity_matches.json")
# What each incremental fold of step 4 changed (``step_4_entities.changes``); the Entities
# tab's "Changed by the last update" reads it.
ENTITY_CHANGES_PATH = step_path(STEP_4, "entity_changes.json")

# ------------------------------------------------------- step 5 same complaint
# The same-complaint check (``step_5_same_complaint.run``): per entity the fingerprint
# of its list of negative claims and the model's groups of short ids (private: no text, no
# person). Re-made by the check's runs only.
SAME_COMPLAINT_PATH = step_path(STEP_5, "same_complaint.json")
# The owner's "keep withheld" marks on the Withheld page (short ids). No run ever writes or
# deletes it.
SAME_COMPLAINT_VETOES_PATH = step_path(STEP_5, "same_complaint_vetoes.json")
# What the check released and withheld at the end of each run, update by update
# (``step_5_same_complaint.changes``); the Withheld tab's "Changed by the last update" reads it.
SAME_COMPLAINT_CHANGES_PATH = step_path(STEP_5, "same_complaint_changes.json")

# ---------------------------------------------------------------- step 6 plan
# The coverage check of the last planning run (not part of the plan itself).
PLAN_COVERAGE_PATH = step_path(STEP_6, "coverage_report.json")
# Proposed changes to the plan, written by hand (outside the pipeline) for the owner to apply one
# set at a time in the Plan tool (``review_tool.tools.plan.change_sets``); optional, private.
PLAN_CHANGE_SETS_PATH = step_path(STEP_6, section("plan")["change_sets_file"])

# ------------------------------------------------------------- step 7 assign
# Suggested moves of claims to pages, written by hand (outside the pipeline) for the owner to
# accept or dismiss one claim at a time in the Plan tool (``review_tool.tools.plan.
# move_suggestions``); optional, private (short ids and page ids only).
PLAN_MOVE_SUGGESTIONS_PATH = step_path(STEP_7, section("plan")["review"]["move_suggestions_file"])

# --------------------------------------------------------- step 8 write pages
# Every section the owner moved or cut between written pages (``step_9_review.
# section_store``): ids, headings and the backups of each stored move, no text of the pages.
SECTION_MOVES_PATH = step_path(STEP_8, section("pages")["sections"]["moves_file"])
# Suggested section moves for the Outline page of the review site, written by hand and by step 9's
# placement check (``step_9_review.suggestions_file``); optional, private.
SECTION_SUGGESTIONS_PATH = step_path(STEP_8, section("pages")["sections"]["suggestions_file"])
# The fixes the update call proposes for written pages and the owner's decisions on them
# (``page_engine.fixes.fixes_file``): ids, short ids and the model's edits; private.
PAGE_FIXES_PATH = step_path(STEP_8, section("pages")["fixes"]["file"])
# What the orchestrator and readers say of each proposed fix before the owner decides it, written
# by the orchestrator's script, read by the Outline (``page_engine.fixes.reviews_file``); private.
FIX_REVIEWS_PATH = step_path(STEP_8, section("pages")["fixes"]["reviews_file"])
# What steps 8, 9 and 11 asked in each update (``page_engine.runs.ask_record``): the asks per
# page (step 9 also its new suggestions); the Outline and Proofreading tabs' "Changed by the last
# update" read them.
PAGE_ASKS_PATH = step_path(STEP_8, "page_asks.json")
PLACEMENT_ASKS_PATH = step_path(STEP_9, "placement_asks.json")
PROOFREAD_ASKS_PATH = step_path(STEP_11, "proofread_asks.json")

# --------------------------------------------------------------- step 12 site
# The published site lives in the repository, not under data_dir: step 12 owns ``docs/`` and
# writes ``mkdocs.yml``; ``docs/wiki_index.json`` is the MCP index (contract C11).
DOCS_DIR = PROJECT_ROOT / section("site")["docs_dir"]
MKDOCS_PATH = PROJECT_ROOT / section("site")["mkdocs_file"]
WIKI_INDEX_FILE = section("mcp")["index_file"]
# The owner's word on the entities whose name only partly matches a page or label of the plan
# (``step_12_site.entity_tags``; the Plan page writes it, no run deletes it):
# ``{"decisions": {entity_id: "covered" | "tag"}, "metadata": {...}}``.
ENTITY_TAG_DECISIONS_PATH = step_path(STEP_12, "entity_tag_decisions.json")

# --------------------------------------------------------------- the update run
# Contract C13. Per update ``<stamp>``, all in ``UPDATES_DIR`` (private, like the export):
# ``<stamp>_<export_filename>`` (the full export), ``<stamp>_new_messages.json`` (what was not
# seen before), ``<stamp>_report.json`` (config, commit, fingerprint, each step's summary) and
# ``<stamp>_update.log``.
UPDATE_STATE_PATH = step_path(UPDATE_RUN, "state.json")
# Held (``flock``) by a running update; names the step it runs (``utils.step_lease``).
UPDATE_LEASE_PATH = step_path(UPDATE_RUN, "running.json")
NEW_MESSAGES_SUFFIX = "new_messages.json"
UPDATE_REPORT_SUFFIX = "report.json"
UPDATE_LOG_SUFFIX = "update.log"

# ------------------------------------------------------------------- shared
BACKUPS_DIR = step_path(SHARED, "backups")
# The export tool's members file (``--members``): every member id with its raw WhatsApp ids.
MEMBERS_PATH = step_path(SHARED, "members.json")


def resolve(artifact: Artifact) -> Path:
    return artifact.edited if artifact.edited.exists() else artifact.original


def resolve_threads_path() -> Path:
    return resolve(THREADS)


def resolve_classified_path() -> Path:
    return resolve(CLASSIFIED)


def resolve_claims_path() -> Path:
    return resolve(CLAIMS)


def resolve_entities_path() -> Path:
    return resolve(ENTITIES)


def resolve_plan_path() -> Path:
    return resolve(PLAN)


def resolve_wiki_pages_path() -> Path:
    return resolve(WIKI_PAGES)
