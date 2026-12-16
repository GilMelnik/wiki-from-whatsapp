"""The refined sections step 10 proposes, as the third kind of proposal of the one store
(``page_engine.runs.fix_store.FixStore``, task 120): what differs from a fix.

- Where they are: the page's ``refine.proposals`` of the fixes file
  (``page_engine.fixes.fixes_file``).
- How one is checked and applied: on the page as it stands after what needs no model
  (``fix.base_page``, as a fix), by ``page_engine.fixes.refine.refine_checked``: its claims left
  out are resolved on that page (a claim that loses its last mark with it must be in its
  ``left_out``; the page's other still-proposed refined sections, not taken yet, say which to
  accept first). An accept of several takes them in more passes until a pass takes none
  (``Proposals.passes``): each is checked on the page as it then stands, so two sections that
  each keep the other's claims are accepted in an order that works; what cannot be taken stays
  proposed and the answer says why. An accept in a reviewer's version
  (``FixStore.accept_as``) is resolved the same way, with the version's ``left_out``.
- What is stored on the page: its parts (body, points, left-out list) as a fix stores them
  (``PageRun.fixed``) with its stored state as it is: a refined section changes no claim of the
  page and covers no ask of step 8. The page keeps its ``language_edits`` record, so the
  sentences a refined section wrote are never proofread and step 11 reads them. A reject stores
  nothing on the page. The undo is the store's own (the page, its points and its left-out list
  put back).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from page_engine.fixes.fixes_file import REFINE, side_waiting, stored_state
from page_engine.fixes.refine import refine_checked
from page_engine.model.inputs import rebased
from page_engine.runs.fix_store import ContentDecision, Decision, Proposals
from page_engine.runs.page_files import PageFiles, Wiki


class RefineDecision(ContentDecision):
    """A page's refined sections taken one after another on the page as it stands (see the
    module docstring)."""

    def __init__(self, files: PageFiles, wiki: Wiki, payload: Mapping[str, Any],
                 page_id: str) -> None:
        super().__init__(files, wiki, page_id)
        self.payload = payload
        self.taken: list[str] = []  # the sections accepted in this decision

    def take(self, proposal: dict[str, Any]) -> str:
        others = [other for other in side_waiting(self.payload, self.job.page_id, REFINE)
                  if other["id"] != proposal["id"] and other["id"] not in self.taken]
        result = refine_checked(self.parts, proposal, others, self.job.context,
                                self.wiki.corpus.plan)
        if result.acceptable:
            self.parts = result.after
            self.taken.append(proposal["id"])
        return result.problem

    def store(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Write the page with its parts and its stored state as it is."""
        page_id = self.job.page_id
        # a claim whose entity names alone changed takes its record of today (task 115)
        state = rebased(stored_state(self.wiki.previous["metadata"]["pages"][page_id]),
                        self.job.state)
        record = self.written(self.parts, state,
                              {"ask": None, "accepted": [], REFINE: list(self.taken)})
        return {"finished": not side_waiting(payload, page_id, REFINE), "record": record}


class RefinedSections(Proposals):
    """The refined sections as a kind of proposal (see the module docstring)."""

    name = REFINE
    one = "refined section"
    passes = True

    def open(self, files: PageFiles, wiki: Wiki, payload: dict[str, Any],
             page_id: str) -> Decision:
        return RefineDecision(files, wiki, payload, page_id)

    def rejected(self, files: PageFiles, wiki: Wiki, payload: dict[str, Any], page_id: str,
                 chosen: Sequence[dict[str, Any]]) -> dict[str, Any]:
        """Nothing is stored on the page."""
        return {"finished": not side_waiting(payload, page_id, REFINE)}


REFINED_SECTIONS = RefinedSections()
