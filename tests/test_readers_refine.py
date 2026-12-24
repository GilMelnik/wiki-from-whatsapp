"""The readers' stage on step 10's tightening edits (kind ``refine``): the edits as items, the
packet and the prompt, the check of an answer, the orchestrator's files, the reviews of a section
on the site (checked by the site's own checker), what becomes of a section by the edits that pass
the owner's rule, and the check of a real decision. Fake readers on made pages; no model."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from page_engine.fixes.fixes_file import ACCEPTED_FROM, MODEL, REFINE
from page_engine.fixes.reviews_file import read_reviews
from page_engine.runs.fix_store import FixRefused
from page_engine.runs.reviews_check import check
from proposal_readers.answers import checked
from proposal_readers.kinds import KINDS
from proposal_readers.panel import READERS_CONFIG, StageError
from proposal_readers.refine_decisions import RefineNow, SectionDecision
from proposal_readers.refine_packets import reasons_of
from proposal_readers.rule import Readings
from step_10_refine.refiner import SYSTEM
from tests.readers_fixtures import LOGGER
from tests.readers_refine_fixtures import (
    B,
    C,
    EDITS,
    FAULT,
    FIRST,
    FOURTH,
    LINKS,
    MINOR,
    MORE,
    MORE_F,
    SECOND,
    SHORT_LINKS,
    SHORT_MORE,
    SOUND,
    THIRD,
    RefineReaders,
    Verdict,
    answer_of,
)
from tests.refine_support import repeated, told
from utils.config import PROJECT_ROOT
from utils.json_io import read_json_file

KIND = KINDS[REFINE]
IDS = ("p:1", "p:2")
# Sections 1 and 2 of agencies keep one edit of two; clinics' edits are two-sound.
VERDICTS: dict[str, tuple[Verdict, Verdict, Verdict]] = {
    "agencies:2": (SOUND, FAULT, MINOR), "agencies:3": (MINOR, MINOR, SOUND),
    "clinics:1": (SOUND, MINOR, SOUND), "clinics:2": (SOUND, SOUND, FAULT)}
OWN = {"clinics:1": "sound", "clinics:2": "minor"}


@pytest.fixture()
def space(tmp_path: Path) -> RefineReaders:
    return RefineReaders(tmp_path)


@pytest.fixture()
def answered(space: RefineReaders) -> RefineReaders:
    """A round read, collected and answered by the orchestrator."""
    space.collected(VERDICTS)
    space.answer("mine/M01.json", OWN)
    return space


# ------------------------------------------------------------------------------ prepare


def test_every_edit_of_the_waiting_sections_is_an_item(space: RefineReaders) -> None:
    stage = space.prepare()
    assert list(stage.items) == [f"agencies:{n}" for n in (1, 2, 3, 4)] + ["clinics:1", "clinics:2"]
    assert stage.items["agencies:4"] == {"page": "agencies", "proposal": SECOND, "index": 1,
                                         "kind": "shorter", "why": "a shorter pointer",
                                         "old": LINKS, "new": SHORT_LINKS}
    assert [(g["pages"], g["items"]) for g in stage.groups] == [(["agencies", "clinics"], 6)]


def test_the_packet_shows_each_section_its_edits_and_the_claims_left_out(space: RefineReaders
                                                                        ) -> None:
    stage = space.prepare()
    folder = stage.packets / "G01"
    article = (folder / "agencies.page.md").read_text(encoding="utf-8")
    edits = (folder / "agencies.edits.md").read_text(encoding="utf-8")
    assert told(B) in article and "## חלק ראשון" in article and "]:" not in article
    first, second = edits.split("## Section: ")[1:]
    assert first.startswith("חלק ראשון\n\n### Edit agencies:1\n\nThe model's reason (repeats): said "
                            f"again in section 2\n\nOLD:\n{repeated(C)}\n\nNEW:\n(nothing: the old "
                            "text is deleted)\n\nClaims behind the marks of this edit:\n- "
                            f"{C} (2023-09-05 to 2024-06-01; 3 for, 0 against): Synthetic claim")
    assert f"Left out by this section's edits (trivial: a story without a lesson): {B} (" in first
    assert f"Left out by this section's edits (repeats: said again in section 2): {C} (" in first
    assert "### Edit agencies:3" in second and f"NEW:\n{SHORT_LINKS}\n" in second
    message = stage.prompt_path("G01").read_text(encoding="utf-8")
    assert message.startswith(f"<editor_instructions>\n{SYSTEM}\n</editor_instructions>\n\n"
                              f'<page id="agencies">\n<article>\n{article}\n</article>\n'
                              f"<edits>\n{edits}\n</edits>\n</page>\n\n")
    brief = PROJECT_ROOT / "proposal_readers" / "briefs" / "refine.md"
    assert stage.system_path.read_bytes() == brief.read_bytes()


def test_only_the_sections_still_proposed_are_numbered(space: RefineReaders) -> None:
    space.ws.store().reject("agencies", [FIRST])
    items = space.prepare().items
    assert (items["agencies:1"]["proposal"], items["agencies:1"]["index"]) == (SECOND, 0)
    assert "agencies:3" not in items


def test_a_section_whose_reasons_do_not_match_its_edits_stops_prepare() -> None:
    edits = [{"old": "a", "new": "b"}, {"old": "c", "new": ""}]
    proposal = {"id": FIRST, "edits": edits, "why": "(shorter) one (an aside). (trivial) two"}
    assert reasons_of(proposal) == [("shorter", "one (an aside)."), ("trivial", "two")]
    with pytest.raises(StageError, match=f"{FIRST}: 0 reasons for 2 edits"):
        reasons_of({**proposal, "why": "shorter"})


def test_a_second_reading_is_refused(space: RefineReaders) -> None:
    space.prepare()
    with pytest.raises(StageError, match="refine round cannot be a second reading"):
        space.prepare("again", refix_of="one")
    assert not space.round("again").folder.exists()


def test_the_settings_of_the_kind() -> None:
    config = READERS_CONFIG["kinds"][REFINE]
    assert (config["max_words_per_group"], config["max_items_per_group"]) == (9000, 100)
    assert config["panel"] == [{"model": "claude-opus-5-5", "effort": "high"}] * 3


# ------------------------------------------------------------------------------- answers


def test_an_answer_has_a_verdict_and_a_note_and_no_suggestion() -> None:
    whole = checked(KIND, IDS, answer_of({"p:1": SOUND, "p:2": FAULT}))
    assert whole.problems == []
    assert whole.reviews["p:2"] == {"verdict": "fault", "note": "A lost story."}
    entry = KIND.schema["properties"]["reviews"]["items"]
    assert set(entry["properties"]) == set(entry["required"]) == {"id", "verdict", "note"}
    for wrong, why in (({"suggestion": None}, "exactly the fields id, verdict, note"),
                       ({"verdict": "good"}, "one of sound, minor, fault"),
                       ({"note": 3}, "its note a text")):
        answer = answer_of({"p:1": SOUND, "p:2": SOUND})
        answer["reviews"][1].update(wrong)
        [problem] = checked(KIND, IDS, answer).problems
        assert problem.startswith("p:2: ") and why in problem


# ------------------------------------------------------------------------------- collect


def test_collect_shows_the_orchestrator_the_two_sound_edits_only(space: RefineReaders) -> None:
    stage = space.collected(VERDICTS)
    outcome = read_json_file(stage.outcome_path)
    assert {item_id: entry["status"] for item_id, entry in outcome.items()} == {
        "agencies:1": "keep", "agencies:2": "wait", "agencies:3": "wait", "agencies:4": "keep",
        "clinics:1": "mine", "clinics:2": "mine"}
    assert outcome["agencies:2"]["suggestions"] == {}
    assert not (stage.folder / "wait").exists()
    assert (stage.folder / "mine" / "M01.md").read_text(encoding="utf-8").split("\n")[:5] == [
        "### clinics:1  (shorter: an aside)", f"OLD: {MORE}", f"NEW: {SHORT_MORE}",
        "reader-2 says MINOR: A small loss.", ""]


# ------------------------------------------------------------------------------- publish


def test_publish_shows_each_reader_s_review_of_a_section(space: RefineReaders) -> None:
    space.collected(VERDICTS)
    space.decision().publish(real=False)
    assert not space.reviews_path.exists()
    space.decision().publish(real=True)
    stored = read_reviews(space.reviews_path, REFINE)
    assert check(stored, space.files) == []
    assert {section for entries in stored["pages"].values() for section in entries} == {
        FIRST, SECOND, THIRD, FOURTH}
    assert space.reviews(FIRST) == {  # no answer of the orchestrator: the readers' reviews only
        "reader-1": {"by": "reader-1", "verdict": "sound", "note": "2 of 2 edits sound.",
                     "suggestion": None},
        "reader-2": {"by": "reader-2", "verdict": "fault", "suggestion": None,
                     "note": "1 of 2 edits sound. Edit 2: fault. A lost story."},
        "reader-3": {"by": "reader-3", "verdict": "minor", "suggestion": None,
                     "note": "1 of 2 edits sound. Edit 2: minor. A small loss."}}
    assert list(space.reviews(THIRD)) == ["reader-1", "reader-2", "reader-3"]
    assert set(space.statuses().values()) == {"proposed"}


def test_publish_adds_the_orchestrator_where_he_answered_a_whole_page(space: RefineReaders
                                                                      ) -> None:
    space.collected(VERDICTS)
    space.answer("mine/M01.json", {"clinics:1": "sound"})
    space.decision().publish(real=True)
    assert "orchestrator" not in space.reviews(THIRD)  # the page's other edit waits for him
    space.answer("mine/M01.json", OWN)
    space.decision().publish(real=True)
    assert space.reviews(THIRD)["orchestrator"]["note"] == "All 1 edits pass the readers' rule."
    assert space.reviews(FOURTH)["orchestrator"]["note"] == (
        "None of the 1 edits passes the readers' rule.")
    assert "orchestrator" not in space.reviews(FIRST)  # no edit of it was his to judge
    assert set(space.statuses().values()) == {"proposed"}


def test_publish_leaves_out_a_section_decided_meanwhile(space: RefineReaders) -> None:
    space.collected(VERDICTS)
    space.ws.store().reject("agencies", [FIRST])
    space.decision().publish(real=True)
    assert set(read_json_file(space.reviews_path)["pages"]["agencies"]) == {SECOND}


# -------------------------------------------------------------------------------- decide


def test_decide_takes_the_kept_edits_of_each_section(answered: RefineReaders) -> None:
    before = answered.before()
    fixes = answered.ws.fixes_path.read_bytes()
    answered.decision().decide(real=False)
    assert answered.ws.fixes_path.read_bytes() == fixes and not answered.reviews_path.exists()
    assert answered.ws.artifact.original.read_bytes() == before.read_bytes()
    answered.decision().decide(real=True)
    assert answered.statuses() == {FIRST: "accepted", SECOND: "accepted", THIRD: "accepted",
                                   FOURTH: "rejected"}
    first, third = answered.sections()[FIRST], answered.sections()[THIRD]
    # some kept: the orchestrator's version, without the edit that failed; claim C still stands
    # in section 2, so nothing is left out
    assert first["edits"] == [{"old": repeated(C), "new": ""}] and first["left_out"] == []
    assert first[ACCEPTED_FROM] == ["orchestrator"] and len(first[MODEL]["edits"]) == 2
    assert ACCEPTED_FROM not in third  # every edit kept: as the model proposed it
    body = answered.page("agencies")["body_md"]
    assert told(B) in body and told(C) in body and repeated(C) not in body and LINKS not in body
    clinics = answered.page("clinics")["body_md"]
    assert MORE not in clinics and MORE_F in clinics
    own = answered.reviews(FIRST)["orchestrator"]
    assert own["verdict"] == "minor" and own["suggestion"]["edits"] == first["edits"]
    assert own["note"] == ("1 of 2 edits pass the readers' rule; edits 2 are left out of this "
                           "version.")
    assert answered.reviews(THIRD)["orchestrator"] == {
        "by": "orchestrator", "verdict": "sound", "suggestion": None,
        "note": "All 1 edits pass the readers' rule; accepted as the model proposed."}
    assert answered.reviews(FOURTH)["orchestrator"] == {
        "by": "orchestrator", "verdict": "fault", "suggestion": None,
        "note": "None of the 1 edits passes the readers' rule; rejected."}
    assert answered.decision().verify(before) == []


def test_a_version_leaves_out_what_the_page_s_kept_edits_leave_out(space: RefineReaders) -> None:
    """Edits 1 and 3, both kept, take claim C off the page: the version of section 1 says so."""
    space.collected({"agencies:2": (FAULT, FAULT, SOUND)})
    before = space.before()
    space.decision().decide(real=True)
    first = space.sections()[FIRST]
    assert first["left_out"] == [{"claim": C, "reason": "repeats", "why": "said again in section 2"}]
    page = space.page("agencies")
    assert [entry["claim"] for entry in page["left_out"]] == [C] and told(B) in page["body_md"]
    assert space.decision().verify(before) == []


def test_decide_needs_the_orchestrator_s_verdicts(space: RefineReaders) -> None:
    space.collected(VERDICTS)
    space.answer("mine/M01.json", {"clinics:1": "sound"})
    with pytest.raises(StageError, match="1 two-sound items have no verdict of the orchestrator"):
        space.decision().decide(real=True)
    assert set(space.statuses().values()) == {"proposed"} and not space.reviews_path.exists()


def test_a_section_the_owner_decided_meanwhile_is_left_as_it_is(answered: RefineReaders) -> None:
    answered.ws.store().reject("agencies", [FIRST])
    answered.decision().decide(real=True)
    assert answered.statuses() == {FIRST: "rejected", SECOND: "accepted", THIRD: "accepted",
                                   FOURTH: "rejected"}
    assert FIRST not in read_json_file(answered.reviews_path)["pages"]["agencies"]


def test_a_section_whose_kept_edits_no_longer_fit_waits_for_the_owner(answered: RefineReaders
                                                                      ) -> None:
    answered.change_page("agencies", LINKS, "לכו אל [[costs|")
    before = answered.before()
    answered.decision().decide(real=True)
    assert answered.statuses()[SECOND] == "proposed" and answered.statuses()[FIRST] == "accepted"
    own = answered.reviews(SECOND)["orchestrator"]
    assert own["verdict"] == "minor" and own["suggestion"] is None
    assert own["note"] == ("1 of 2 edits pass the readers' rule, but step 10's own check drops them "
                           "on the page as it is now; the section waits for the owner.")
    assert answered.decision().verify(before) == []


def test_edits_that_are_not_the_ones_read_stop_the_decision(answered: RefineReaders) -> None:
    read = Readings.of(answered.round())
    items = {**read.items, "agencies:4": {**read.items["agencies:4"], "new": "אחר"}}
    readings = Readings(items, read.outcome, read.own)
    with pytest.raises(StageError, match="1 edits are not the ones that were read"):
        SectionDecision(RefineNow(answered.files), readings, LOGGER, deciding=True)


class OrderedStore:
    """A store that takes a section only after those it ``needs``, and one never."""

    def __init__(self, needs: dict[str, str]) -> None:
        self.needs = needs
        self.taken: list[str] = []

    def _take(self, section: str) -> dict[str, Any]:
        if section in self.needs and self.needs[section] not in self.taken:
            if self.needs[section] == "raises":
                raise FixRefused("not now")
            return {"accepted": [], "refused": {section: "another first"}}
        self.taken.append(section)
        return {"accepted": [section], "refused": {}}

    def accept(self, page_id: str, ids: list[str]) -> dict[str, Any]:
        return self._take(ids[0])

    def accept_as(self, page_id: str, section: str, *version: Any) -> dict[str, Any]:
        return self._take(section)

    def reject(self, page_id: str, ids: list[str]) -> dict[str, Any]:
        return {"rejected": ids}


def test_a_refused_section_is_tried_again_after_the_others(answered: RefineReaders) -> None:
    decision = SectionDecision(RefineNow(answered.files), Readings.of(answered.round()), LOGGER,
                               deciding=True)
    store = OrderedStore({FIRST: SECOND, THIRD: "raises"})
    settled = decision.apply(store)
    assert store.taken == [SECOND, FIRST]
    assert (settled.accepted, settled.rejected, settled.refused) == (2, 1, {THIRD: "not now"})


# -------------------------------------------------------------------------------- verify


def test_verify_finds_what_differs_from_the_rule(answered: RefineReaders) -> None:
    before = answered.before()
    problems = answered.decision().verify(before)
    assert problems == [f"{FIRST}: proposed, not accepted", f"{SECOND}: proposed, not accepted",
                        f"{THIRD}: proposed, not accepted", f"{FOURTH}: proposed, not rejected"]
    store = answered.ws.store()
    store.accept("agencies", [FIRST])  # as the model proposed it, with the edit that failed
    answered.change_page("clinics", MORE_F, "טקסט אחר")
    answered.change_page("agencies", LINKS, "לכו אל [[costs|")
    problems = answered.decision().verify(before)
    assert f"{FIRST}: accepted with other edits than those that pass the rule" in problems
    assert "agencies: its text is not the text before with the accepted edits" in problems
    assert "pages without an accepted section changed: ['clinics']" in problems


def test_the_fixture_s_edits_are_the_model_s(space: RefineReaders) -> None:
    """The synthetic answers all pass step 10's own judging (else a test above shows less)."""
    assert sum(len(section["edits"]) for section in space.sections().values()) == sum(
        len(edits) for edits in EDITS.values())
