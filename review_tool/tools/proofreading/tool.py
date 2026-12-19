"""The Proofreading page of the review server: ``python -m review_tool --tool proofreading``
(task 107). The language edits step 11 proposes (``step_11_proofread``: an edit ``{old, new,
kind, why}``, kept by code's rules, nothing applied) wait here for the owner, by page, in two
groups by their kind (``page_engine.fixes.language.edit_group``, ``proofread.mistake_kinds``):
the MISTAKES, accepted in bulk after a skim, and the REWORDINGS, decided one by one or
rejected in bulk. Endpoints, under ``/api/proofreading``:

- ``GET  /edits``        the pages with language edits, with their counts by status and the
  waiting edits of each group (``edits.edits_list``)
- ``GET  /edits/page?page_id=``  one page's edits, each with its group, checked and drawn in
  its paragraph on the page as it stands, with the start of what follows
  (``edits.edits_page``); 404 when the page has none
- ``POST /edits/accept`` | ``/edits/reject``  ``{page_id, fix_ids, digest, group}`` →
  ``{result, list, page}``: the edits ``fix_ids`` decided one by one; or, with ``fix_ids``
  ``null``, every waiting edit of ONE group of the page: accept takes the mistakes (``group:
  "mistake"``; those with a warning are left proposed and named, ``left``), reject the
  rewordings (``group: "rewording"``); no other bulk decision is made (422)
- ``POST /edits/undo``   ``{id}`` → ``{result, list, page}``: the last accept put back
- ``POST /edits/accept_version``  ``{page_id, fix_id, by, digest}`` → ``{result, list, page}``:
  the edit accepted in the version of the reviewer ``by`` (task 126), as the Outline's
  ``/fixes/accept_version``; there is no ``accept_sound`` (the orchestrator accepts the edits
  every reviewer called sound before the owner opens the tab)

The reviews of the edits (``PROOFREAD_REVIEWS_PATH``, read fresh for every answer) come with
the list (per page ``reviews``: ``{sound, suggestion, fault, unreviewed}`` over its waiting
edits; ``reviews_problem``) and with a page (``sound_needs``, ``reviews_problem``,
``reviews_file``, per edit ``reviews: {shown, stale, sound}``), each version checked and drawn
over the model's change (``edits.LANGUAGE_SCREENS``). The routes are the Outline's
(``review_tool.tools.outline.fix_reviews.ReviewedFixDesk``) and so is the snapshot they read: the server's one store of the pages and the fixes
(``OutlineTool.store_handle``, shared as the Plan tool's store is with the Claims tool). An
accept writes the pages' edited file and the fixes file (``WRITES``): the server answers 423
to every decision while a step that rewrites them runs.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter

from page_engine.fixes.language import MISTAKE, REWORDING
from page_engine.runs.page_files import PageFiles
from review_tool.registry import ToolSpec
from review_tool.stores import StoreHandle
from review_tool.tools.outline.fix_reviews import FixReviewScreens, ReviewedFixDesk
from review_tool.tools.outline.proposals import ACCEPT, REJECT
from review_tool.tools.outline.view import OutlineView
from review_tool.tools.proofreading.edits import LANGUAGE_SCREENS
from utils.paths import PROOFREAD_REVIEWS_PATH


class ProofreadingTool:
    NAME = "proofreading"
    TITLE = "Proofreading"
    READS = ("claims", "entities", "plan", "assignments", "pages", "proofread")
    WRITES = ("pages", "page_fixes")

    def __init__(self, view: StoreHandle[OutlineView], files: Callable[[], PageFiles],
                 reviews: Path = PROOFREAD_REVIEWS_PATH) -> None:
        router = APIRouter()
        ReviewedFixDesk(view, files, FixReviewScreens(reviews, kind=LANGUAGE_SCREENS),
                        bulk={ACCEPT: MISTAKE, REJECT: REWORDING},
                        accept_sound=False).add_routes(router, "/edits")
        self.spec = ToolSpec(name=self.NAME, title=self.TITLE, router=router,
                             reads=self.READS, writes=self.WRITES)
