"""Synthetic rounds of the readers' stage on step 10's tightening edits: the two-section wiki of
``tests.refine_support`` with refined sections proposed by step 10 (a fake refiner), the kind with
its folders in a temp folder, and readers who answer from a table. Nothing here comes from real
data and no model is called.

The round's items: on ``agencies``, edits 1 and 2 of section 1 (``FIRST``) and 3 and 4 of section
2 (``SECOND``); on ``clinics``, edit 1 of section 1 (``THIRD``) and 2 of section 2 (``FOURTH``).
Edits 1 and 3 together take the last mark of claim ``C`` off the page.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from page_engine.fixes.fixes_file import REFINE, page_proposals, read_fixes
from proposal_readers.collect import collect
from proposal_readers.refine import RefineKind
from proposal_readers.round import Round
from tests.pages_fixtures import IDS
from tests.readers_fixtures import LOGGER, FakeRoute, ReadersWorkspace, items_in
from tests.refine_support import RefineWorkspace, edit, repeated, told
from utils.json_io import read_json_file

A, B, C = IDS[0], IDS[4], IDS[8]  # the claims of agencies (see refine_support)
D, E, F = IDS[2], IDS[6], IDS[10]  # those of clinics
FIRST, SECOND = "agencies:R1.1", "agencies:R1.2"
THIRD, FOURTH = "clinics:R1.1", "clinics:R1.2"
LINKS, SHORT_LINKS = "ראו גם [[costs|", "ראו [[costs|"
MORE, SHORT_MORE = f"עוד פרט על {D} מאותה שיחה", f"עוד פרט על {D}"
MORE_F, SHORT_MORE_F = f"עוד פרט על {F} מאותה שיחה", f"עוד פרט על {F}"
EDITS = {
    "agencies": [edit(repeated(C), "", "repeats", "said again in section 2"),
                 edit(told(B), "", "trivial", "a story without a lesson"),
                 edit(told(C), "", "trivial", "adds nothing"),
                 edit(LINKS, SHORT_LINKS, "shorter", "a shorter pointer")],
    "clinics": [edit(MORE, SHORT_MORE, "shorter", "an aside"),
                edit(MORE_F, SHORT_MORE_F, "shorter", "another aside")]}
Verdict = tuple[str, str]  # verdict, note
SOUND: Verdict = ("sound", "")
MINOR: Verdict = ("minor", "A small loss.")
FAULT: Verdict = ("fault", "A lost story.")


def answer_of(verdicts: Mapping[str, Verdict]) -> dict[str, Any]:
    """A reader's answer with these verdicts by item id."""
    return {"reviews": [{"id": item_id, "verdict": verdict, "note": note}
                        for item_id, (verdict, note) in verdicts.items()],
            "summary": "A synthetic summary."}


class RefineReaders(ReadersWorkspace):
    """The synthetic wiki with four proposed refined sections, and the stage's commands on it."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.ws = RefineWorkspace(root)
        self.ws.refine(lambda page_id, body: {"edits": EDITS.get(page_id, [])})
        self.files = self.ws.files()
        self.reviews_path = root / "refine_reviews.json"
        self.kind = RefineKind(self.reviews_path, root / "readers")

    def collected(self, verdicts: Mapping[str, Sequence[Verdict]], name: str = "one",
                  **options: Any) -> Round:
        """A round prepared, read with ``verdicts`` (by item, of readers 1 to 3; default: sound)
        and collected."""
        self.prepare(name, **options)
        route = FakeRoute(lambda call: answer_of({
            item_id: verdicts[item_id][call.reader.number - 1] if item_id in verdicts else SOUND
            for item_id in items_in(call.user)}))
        assert self.read(route, name) == []
        collect(self.kind, self.round(name), LOGGER)
        return self.round(name)

    def sections(self) -> dict[str, dict[str, Any]]:
        """The stored refined sections by id."""
        fixes = read_fixes(self.ws.fixes_path)
        return {proposal["id"]: proposal for page_id in EDITS
                for proposal in page_proposals(fixes, page_id, REFINE)}

    def statuses(self) -> dict[str, str]:
        return {section: proposal["status"] for section, proposal in self.sections().items()}

    def page(self, page_id: str) -> dict[str, Any]:
        """The effective page."""
        return self.files.load().effective[page_id]

    def before(self) -> Path:
        """A safe copy of the effective pages, as ``verify`` takes it."""
        path = self.root / "before.json"
        artifact = self.ws.artifact
        source = artifact.edited if artifact.edited.is_file() else artifact.original
        path.write_bytes(source.read_bytes())
        return path

    def change_page(self, page_id: str, old: str, new: str) -> None:
        """Change a page's text by hand, in the owner's edited copy."""
        artifact = self.ws.artifact
        payload = read_json_file(artifact.edited if artifact.edited.is_file()
                                 else artifact.original)
        body = payload["pages"][page_id]["body_md"]
        assert body.count(old) == 1
        payload["pages"][page_id]["body_md"] = body.replace(old, new)
        self.ws.write_edited(payload)
