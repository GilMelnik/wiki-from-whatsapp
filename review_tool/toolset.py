"""The one list of review tools the server hosts, in the order the header shows them.

To add a tool: put its code in ``review_tool/tools/<name>/`` (an empty ``__init__.py``),
import its ``ToolSpec`` here and add it to ``TOOL_SPECS`` (one line each).
A tool's module must not load its data at import time; it reaches its store through a
``review_tool.stores.StoreHandle`` on first use.
"""

from __future__ import annotations

from review_tool.artifacts import GRAPH
from review_tool.registry import ToolSpec
from review_tool.steps import SERVED_STEPS
from review_tool.tools.claims.tool import ClaimsTool
from review_tool.tools.editor.tool import EditorTool
from review_tool.tools.entities.tool import EntitiesTool
from review_tool.tools.outline.tool import OutlineTool
from review_tool.tools.pii.tool import PiiTool
from review_tool.tools.plan.tool import PlanTool
from review_tool.tools.proofreading.tool import ProofreadingTool
from review_tool.tools.status.tool import StatusTool
from review_tool.tools.status.update_status import UpdateStatus
from review_tool.tools.tagged.tool import TaggedTool
from review_tool.tools.threads.tool import ThreadsTool
from review_tool.tools.withheld.tool import WithheldTool
from utils.config import DATA_DIR
from utils.paths import (
    AUDIT_PATH,
    SECTION_MOVES_PATH,
    SECTION_SUGGESTIONS_PATH,
    UPDATE_LEASE_PATH,
    UPDATE_STATE_PATH,
)

# One conversations store for the server: the Conversations tool's, also read by the Plan and
# the Claims tools; one plan store: the Plan tool's, also read by the Claims tool; one store of
# the pages and the fixes: the Outline tool's, also read by the Proofreading and the Editor
# tools.
THREADS_TOOL = ThreadsTool(GRAPH)
PLAN_TOOL = PlanTool(GRAPH, threads=THREADS_TOOL.store_handle)
OUTLINE_TOOL = OutlineTool(
    (*GRAPH.files(*OutlineTool.READS, "same_complaint", "withheld_vetoes"), AUDIT_PATH),
    SECTION_SUGGESTIONS_PATH, SECTION_MOVES_PATH,
)
TOOL_SPECS: tuple[ToolSpec, ...] = (
    StatusTool(
        GRAPH, DATA_DIR, UpdateStatus(UPDATE_STATE_PATH, UPDATE_LEASE_PATH, SERVED_STEPS.steps, GRAPH)
    ).spec,
    THREADS_TOOL.spec,
    TaggedTool(GRAPH).spec,
    PiiTool(GRAPH).spec,
    EntitiesTool(GRAPH).spec,
    PLAN_TOOL.spec,
    WithheldTool(GRAPH, threads=THREADS_TOOL.store_handle).spec,
    OUTLINE_TOOL.spec,
    ProofreadingTool(OUTLINE_TOOL.store_handle, OUTLINE_TOOL.mover).spec,
    EditorTool(OUTLINE_TOOL.store_handle, OUTLINE_TOOL.mover).spec,
    ClaimsTool(PLAN_TOOL.store_handle, THREADS_TOOL.store_handle).spec,
)
