"""The reviews of the proposed fixes in the Outline's Fixes view (task 116): what the
orchestrator and the readers said of each fix (``page_engine.fixes.reviews_file``), their
versions of a fix checked on the page as it stands, and the two accepts they allow. Every change
is still the owner's own press. What differs by kind of proposal is a ``ReviewedKind``: the
store's kind, the list and the page of its screens, and how a reviewer's version is checked and
drawn on a page (``versions``). The refined sections of step 10 (task 120) have the same
screens and routes on their own reviews file (``REFINE_SCREENS``; ``REFINE_REVIEWS_PATH``): a
page is ``refine.refine_page``, every check is a refined section's (``refine.refine_check``)
and every drawing shows the whole section (``refine.section_drawing``). The language edits of
step 11 (task 126) have them in the Proofreading tool, on ``PROOFREAD_REVIEWS_PATH``
(``review_tool.tools.proofreading.edits.LANGUAGE_SCREENS``: a version is checked and drawn in
the edit's paragraph as the edit is), without the accept of the sound set. Each word below said
of a fix holds for a refined section and a language edit.

The reviews file is read fresh for every answer (the orchestrator's script writes it while the
site runs); a file that is missing holds no review, and one that is not JSON or not of the
right shape shows no review and says why (``reviews_problem``). On top of
``fixes.fixes_list`` and ``fixes.fixes_page`` (``FixReviewScreens.listing`` / ``page``):

- the list: per page ``reviews: {sound, suggestion, fault, unreviewed}``, counted over its
  proposed fixes: how many are sound for the reviews (at least ``review.outline.
  sound_needs_reviews`` reviews, every one ``sound``), carry a suggestion, have a ``fault``, have
  no review yet; and ``reviews_problem``;
- a page: ``sound_needs``, ``reviews_problem`` and ``reviews_file`` (whether the file exists),
  and per fix ``reviews: {shown: [{by, verdict,
  note, suggestion}], stale, sound}`` (``stale``: how many are for an earlier version of the fix,
  not shown; ``sound`` for the reviews). For a proposed fix each suggestion is checked as an
  accept checks a fix, with its edits drawn where they stand OVER THE MODEL'S FIX
  (``fixes.checked_here``: ``acceptable``, ``problem``, ``passages``, ``undrawn``,
  ``against_model``; ``version_highlights``: the model's change in its own kinds, what the
  version changes in the model's version in four more; ``against_model: false`` when the
  model's fix cannot be drawn whole on the page, and the version is drawn against the page
  alone); a decided fix's are not (``against_model: false``, no passages). A fix
  accepted in a reviewer's version holds the model's own fields in ``model`` and who proposed
  the version in ``accepted_from`` (``fixes_file``).

The SOUND SET of a page (``sound``): its proposed fixes that are sound for the reviews and that
code finds acceptable now. Routes (``ReviewedFixDesk``, under ``/fixes``; a desk made with
``accept_sound=False`` has no ``accept_sound``), each answering ``{result, list, page}`` as the
desk's decisions do:

- ``POST /fixes/accept_version`` ``{page_id, fix_id, by, digest}``: the fix accepted in the
  version of the reviewer ``by`` (``FixStore.accept_as``; ``accepted_from`` names every reviewer
  who proposed the same change, ``reviews_file.same_version``); 409 when that reviewer
  proposed none, when the file has problems or when the fix changed since it was reviewed;
- ``POST /fixes/accept_sound`` ``{page_id, fix_ids, digest}``: the page's sound set accepted
  (``FixStore.accept``); ``fix_ids`` is the set the screen showed, refused (409) when it is not
  the sound set now.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from page_engine.fixes.fixes_file import PROPOSED, REFINE, page_proposals
from page_engine.fixes.reviews_file import (
    FAULT,
    FixReviews,
    in_version,
    read_reviews,
    reviews_of,
    same_version,
    shape_problems,
)
from page_engine.runs.fix_store import CONTENT, FixStore, Proposals
from page_engine.runs.page_files import PageFiles
from page_engine.runs.planner import Job
from page_engine.runs.refine_store import REFINED_SECTIONS
from review_tool.stores import StoreHandle
from review_tool.tools.outline.fixes import (
    Check,
    Draw,
    checked_here,
    fix_check,
    fix_drawing,
    fixes_list,
    fixes_page,
    page_base,
)
from review_tool.tools.outline.proposals import (
    NO_GROUPS,
    Listing,
    ProposalDesk,
    Shown,
    as_http_errors,
)
from review_tool.tools.outline.refine import refine_check, refine_page, section_drawing
from review_tool.tools.outline.view import OutlineView
from utils.config import section

SOUND_NEEDS = int(section("review")["outline"]["sound_needs_reviews"])
UNCHECKED = {"acceptable": False, "problem": "", "passages": [], "undrawn": [],
             "against_model": False}
# A reviewer's version shown on a page: (the model's proposal, the proposal in the version) →
# its check and drawing (``UNCHECKED`` for a decided proposal).
VersionShown = Callable[[Mapping[str, Any], Mapping[str, Any]], dict[str, Any]]


@dataclass(frozen=True)
class ReviewedKind:
    """What the screens of one kind of proposal with reviews differ by: ``proposals``, the kind
    the store decides; ``listing`` and ``page_of``, its list and one page as the screens show
    them; ``versions(view, page_id)``, how a reviewer's version is shown on that page."""

    proposals: Proposals
    listing: Listing
    page_of: Shown
    versions: Callable[[OutlineView, str], VersionShown]

    @property
    def name(self) -> str:
        return self.proposals.name


def drawn_versions(check: Callable[[OutlineView, Job], Check], draw: Draw
                   ) -> Callable[[OutlineView, str], VersionShown]:
    """How a version of a fix (or a refined section) is shown on a page: checked as an accept
    checks it (``check``) and drawn over the model's (``draw``), on ``fixes.page_base``."""

    def on_page(view: OutlineView, page_id: str) -> VersionShown:
        job, base = page_base(view, page_id)

        def shown(fix: Mapping[str, Any], version: Mapping[str, Any]) -> dict[str, Any]:
            if fix["status"] != PROPOSED:
                return UNCHECKED
            return checked_here(view, job, base, version, fix, check, draw)

        return shown

    return on_page


FIX_SCREENS = ReviewedKind(CONTENT, fixes_list, fixes_page, drawn_versions(fix_check, fix_drawing))
REFINE_SCREENS = ReviewedKind(REFINED_SECTIONS, partial(fixes_list, kind=REFINE), refine_page,
                              drawn_versions(refine_check, section_drawing))


class VersionBody(BaseModel):
    page_id: str
    fix_id: str
    by: str
    digest: str


class SoundBody(BaseModel):
    page_id: str
    fix_ids: list[str]
    digest: str


class FixReviewScreens:
    """The list and a page of proposals with the reviews of ``path`` (see the module
    docstring); ``needs``: how many reviews make a proposal sound; ``kind``: the kind of
    proposal (``FIX_SCREENS``, ``REFINE_SCREENS`` or the Proofreading tool's
    ``LANGUAGE_SCREENS``)."""

    def __init__(self, path: Path, needs: int = SOUND_NEEDS,
                 kind: ReviewedKind = FIX_SCREENS) -> None:
        self.path = path
        self.needs = needs
        self.kind = kind
        self.proposals = kind.proposals

    def read(self) -> tuple[dict[str, Any], str | None]:
        """The reviews file as it is now and why it cannot be used (``None``: it can)."""
        try:
            payload = read_reviews(self.path, self.kind.name)
        except ValueError as exc:
            return {"pages": {}}, str(exc.args[0])
        found = shape_problems(payload, self.kind.name)
        if found:
            return {"pages": {}}, (f"{self.path.name} has {len(found)} problems (check it with "
                                   f"python -m page_engine.runs.reviews_check): {found[0]}")
        return payload, None

    def listing(self, view: OutlineView, fixes_path: Path) -> dict[str, Any]:
        payload, problem = self.read()
        listing = self.kind.listing(view, fixes_path)
        for page in listing["pages"]:
            page_id = page["page_id"]
            proposed = [reviews_of(payload, page_id, fix)
                        for fix in page_proposals(view.wiki.fixes, page_id, self.kind.name)
                        if fix["status"] == PROPOSED]
            page["reviews"] = {
                "sound": sum(1 for found in proposed if found.sound(self.needs)),
                "suggestion": sum(1 for found in proposed
                                  if any(r["suggestion"] is not None for r in found.reviews)),
                "fault": sum(1 for found in proposed
                             if any(r["verdict"] == FAULT for r in found.reviews)),
                "unreviewed": sum(1 for found in proposed if not found.reviews)}
        return {**listing, "reviews_problem": problem}

    def _shown(self, here: VersionShown, fix: Mapping[str, Any], found: FixReviews
               ) -> dict[str, Any]:
        reviews = []
        for review in found.reviews:
            suggestion = review["suggestion"]
            if suggestion is not None:
                version = in_version(fix, suggestion, self.kind.name)
                suggestion = {**suggestion, **here(fix, version)}
            reviews.append({**review, "suggestion": suggestion})
        return {"shown": reviews, "stale": found.stale, "sound": found.sound(self.needs)}

    def page(self, view: OutlineView, page_id: str) -> dict[str, Any]:
        payload, problem = self.read()
        shown = self.kind.page_of(view, page_id)
        here = self.kind.versions(view, page_id)
        for fix in shown["fixes"]:
            fix["reviews"] = self._shown(here, fix, reviews_of(payload, page_id, fix))
        return {**shown, "sound_needs": self.needs, "reviews_problem": problem,
                "reviews_file": self.path.is_file()}

    def sound(self, view: OutlineView, page_id: str) -> list[str]:
        """The page's sound set (see the module docstring), in its order."""
        return [fix["id"] for fix in self.page(view, page_id)["fixes"]
                if fix["status"] == PROPOSED and fix["acceptable"] and fix["reviews"]["sound"]]


class ReviewedFixDesk(ProposalDesk):
    """The desk of a kind's proposals with the two accepts the reviews allow (see the module
    docstring); ``bulk``: as ``ProposalDesk``'s; ``accept_sound=False``: no accept of the sound
    set (the language edits)."""

    def __init__(self, view: StoreHandle[OutlineView], files: Callable[[], PageFiles],
                 screens: FixReviewScreens, bulk: Mapping[str, str | None] = NO_GROUPS,
                 accept_sound: bool = True) -> None:
        super().__init__(view, files, screens.proposals, screens.listing, screens.page, bulk)
        self.screens = screens
        self.with_sound = accept_sound

    def add_routes(self, router: APIRouter, route: str) -> None:
        super().add_routes(router, route)
        router.add_api_route(f"{route}/accept_version", self.accept_version, methods=["POST"])
        if self.with_sound:
            router.add_api_route(f"{route}/accept_sound", self.accept_sound, methods=["POST"])

    def accept_version(self, body: VersionBody) -> dict[str, Any]:
        payload, problem = self.screens.read()
        if problem:
            raise HTTPException(status_code=409, detail=problem)
        entry = ((payload["pages"].get(body.page_id) or {}).get(body.fix_id)
                 or {"of": "", "reviews": []})
        version = next((review["suggestion"] for review in entry["reviews"]
                        if review["by"] == body.by), None)
        if version is None:
            raise HTTPException(status_code=409, detail=f"{body.by} proposed no version of the "
                                                        f"{self.kind.one} {body.fix_id}.")
        same = [review["by"] for review in entry["reviews"]
                if review["suggestion"] is not None
                and same_version(review["suggestion"], version, self.kind.name)]
        with as_http_errors():
            result = FixStore(self.files(), self.kind).accept_as(
                body.page_id, body.fix_id, version, entry["of"], same, digest=body.digest)
        return self._decided(result, body.page_id)

    def accept_sound(self, body: SoundBody) -> dict[str, Any]:
        sound = self.screens.sound(self._get(), body.page_id)
        if not sound:
            raise HTTPException(status_code=409, detail=f"No {self.kind.one} of the page "
                                                        f"{body.page_id} is sound for every "
                                                        "reviewer now.")
        if sorted(body.fix_ids) != sorted(sound):
            raise HTTPException(status_code=409, detail="The reviews or the fixes changed since "
                                                        "this screen was loaded: look at them "
                                                        "again.")
        with as_http_errors():
            result = FixStore(self.files(), self.kind).accept(body.page_id, sound,
                                                              digest=body.digest)
        return self._decided(result, body.page_id)
