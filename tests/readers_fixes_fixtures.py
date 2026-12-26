"""Synthetic rounds of the readers' stage for the fixes: the sectioned wiki of
``tests.section_fixtures`` where step 8 proposed fixes for a page that got a new claim and step 9
for a page a move touched (a fake update stage), and fake readers that answer from the prompt they
get. Nothing here comes from real data and no model is called."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from page_engine.fixes.fixes_file import page_fixes, read_fixes
from proposal_readers.collect import collect
from proposal_readers.fixes import FixesKind
from proposal_readers.round import Round
from tests.fixes_support import MOVE, SHORTER, TOR, edit_fix, place_claim, step_8, step_9_moves
from tests.pages_fixtures import IDS
from tests.readers_fixtures import LOGGER, FakeRoute, ReadersWorkspace
from tests.section_fixtures import SectionWorkspace

QUEUE, CHECKS, OPENING = "clinics:1.1", "clinics:1.2", "clinics:1.3"
INSURANCE, FLAGGED = "hospital:1.1", "hospital:1.2"
CHECK = f"משפט על בדיקות.[^{IDS[6]}]"
OPEN = f"פתיח על מרפאות.[^{IDS[2]}]"
BIRTH = f"משפט על לידה.[^{IDS[7]}]"
TOLD = f"{BIRTH} משפט על ביטוח.[^{IDS[11]}]"
POINT = "נקודה על ביטוח"
ANSWERS = {
    "clinics": [edit_fix(TOR, SHORTER),
                edit_fix(CHECK, f"משפט קצר על בדיקות.[^{IDS[6]}]"),
                edit_fix(OPEN, f"פתיח קצר על מרפאות.[^{IDS[2]}]")],
    "hospital": [edit_fix(BIRTH, TOLD, "new_claim", points=[
                     {"kind": "warning", "statement": POINT, "claims": [IDS[11]]}]),
                 edit_fix("טקסט שאינו בדף", "חדש")]}
_ITEM = re.compile(r"^=== FIX (\S+)$", re.MULTILINE)
# new_information, verdict, note, suggestion
Said = tuple[str, str, str, dict[str, Any] | None]
SOUND: Said = ("new", "sound", "It is right.", None)


def items_in(user: str) -> list[str]:
    """The ids of the fixes a prompt shows."""
    return _ITEM.findall(user)


def placed(claim: str, place: str, **fields: str) -> dict[str, Any]:
    """An entry of a suggestion's ``claims``, every field present."""
    return {"claim": claim, "as": place, "statement": None, "to": None, "reason": None, **fields}


def suggestion(old: str, new: str, *claims: dict[str, Any]) -> dict[str, Any]:
    return {"edits": [{"old": old, "new": new}], "claims": list(claims)}


def answer_of(said: Mapping[str, Said]) -> dict[str, Any]:
    """A reader's answer with these reviews by fix id."""
    return {"reviews": [{"id": item_id, "new_information": told, "verdict": verdict, "note": note,
                         "suggestion": version}
                        for item_id, (told, verdict, note, version) in said.items()],
            "summary": "A synthetic summary."}


def by_reader(said: Mapping[str, Sequence[Said]]) -> FakeRoute:
    """A route whose readers 1 to 3 say of a fix what is listed for it (default: sound)."""
    return FakeRoute(lambda call: answer_of({
        item_id: said[item_id][call.reader.number - 1] if item_id in said else SOUND
        for item_id in items_in(call.user)}))


class FixesWorkspace(ReadersWorkspace):
    """The synthetic wiki with five proposed fixes, and the stage's commands on it."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.ws = ws = SectionWorkspace(root)
        self.files = ws.page_files()
        self.reviews_path = root / "fix_reviews.json"
        self.kind = FixesKind(self.reviews_path, root / "readers")
        place_claim(ws, 11, "hospital")
        step_8(ws, ANSWERS)
        ws.move(MOVE)
        step_9_moves(ws, ANSWERS)

    def collected(self, said: Mapping[str, Sequence[Said]], name: str = "one", **options: Any
                  ) -> Round:
        self.prepare(name, **options)
        assert self.read(by_reader(said), name) == []
        collect(self.kind, self.round(name), LOGGER)
        return self.round(name)

    def edits(self) -> dict[str, dict[str, Any]]:
        fixes = read_fixes(self.ws.fixes_path)
        return {fix["id"]: fix for page_id in ANSWERS for fix in page_fixes(fixes, page_id)}

    def pages(self) -> dict[str, Any]:
        return self.ws.page_files().load().effective

    def body(self, page_id: str) -> str:
        return self.pages()[page_id]["body_md"]
