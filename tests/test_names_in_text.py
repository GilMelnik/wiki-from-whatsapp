"""A page lists a name only when its text holds it (``step_8_write_pages.names_in_text``): the
matcher, the front matter of step 8 (a written page, a kept page with no model call), step 10's
language edit and an applied suggestion. Synthetic names only."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from step_8_write_pages.front_matter import page_entities
from step_8_write_pages.inputs import PAGES_CONFIG, Corpus
from step_8_write_pages.names_in_text import TextNames
from step_10_proofread.run import run as proofread_run
from tests.pages_fixtures import IDS, FakeProofreader, FakeWriter, PagesWorkspace
from tests.plan_fixtures import make_plan
from tests.review_fixtures import FakeReviewer, ReviewWorkspace, corrector, sentence_a, valid_answers
from utils.json_io import write_json_file
from utils.paths import resolve

PLAN = make_plan()  # page "agencies" is titled "כותרת agencies"


def holds(body: str, *names: str) -> bool:
    return TextNames(body, PLAN).holds(names)


@pytest.mark.parametrize(("body", "name"), [
    ("ממליצים על קליניקה סול.", "קליניקה סול"),
    ("טיפלו בנו בקליניקה סול.", "קליניקה סול"),  # one prefix letter
    ("ושבקליניקה סול טיפלו.", "קליניקה סול"),  # a combined prefix of the list
    ("we went to CLINICA sol twice", "Clinica Sol"),  # Latin, another case
    ("פגשנו את dr alpha.", "Dr. Alpha"),  # step 4's normalisation: a title and punctuation
    ("## Clinica Sol\n\nטקסט.", "Clinica Sol"),  # a heading is text
    ("ראו [[agencies|Clinica Sol]].", "Clinica Sol"),  # a link's own text
    ("ראו [[agencies]].", "כותרת agencies"),  # a link without text: the page's title
])
def test_the_text_holds_the_name(body: str, name: str) -> None:
    assert holds(body, name)


@pytest.mark.parametrize(("body", "name"), [
    ("we went to Solaris twice", "Sol"),  # part of a longer word
    ("קליניקה סולרית", "קליניקה סול"),  # the last word is longer
    ("Sol Clinica", "Clinica Sol"),  # not in order
    ("Clinica del Sol", "Clinica Sol"),  # not next to each other
    ("מרפאה בטובה", "מרפאה טובה"),  # a prefix on a word other than the first
    ("ראו [[clinica-sol|דף אחר]].", "Clinica Sol"),  # only in a link's target
    ("ראו [[clinica-sol]].", "Clinica Sol"),  # a link to nothing planned: its target never counts
    ("טקסט.[^g-1]\n\n[^g-1]: Clinica Sol\n", "Clinica Sol"),  # a stored reference definition
    ("AB עשו הכל.", "AB"),  # shorter than min_stem_length: never held by itself
])
def test_the_text_does_not_hold_the_name(body: str, name: str) -> None:
    assert not holds(body, name)


def test_an_entity_is_held_by_any_of_its_names() -> None:
    assert holds("הגענו לסנטרו מאר.", "מרכז הים", "סנטרו מאר")
    assert not holds("הגענו למקום אחר.", "מרכז הים", "סנטרו מאר")


# ------------------------------------------------------------------ the front matter of step 8


def named_corpus(ws: PagesWorkspace) -> Corpus:
    """The page "costs" (claims 1, 5, 9 and the mention 4) with three entities: claim 1 names
    Clinica Sol and Agencia Luna, claim 5 Agencia Luna, claim 9 "מרכז הים" (alias Centro Mar)."""
    claims = ws.claims()
    for n, entities in {1: {"e0011": "Clinica Sol", "e0012": "Agencia Luna"},
                        5: {"e0012": "Agencia Luna"}, 9: {"e0013": "מרכז הים"}}.items():
        claims[n]["entity_ids"], claims[n]["entity_names"] = list(entities), list(entities.values())
    ws.write_claims(claims)
    payload = json.loads(ws.sources.entities.read_text(encoding="utf-8"))
    for entity in payload["entities"]:
        entity["aliases"] = ["Centro Mar"] if entity["entity_id"] == "e0013" else []
    write_json_file(payload, ws.sources.entities)
    return Corpus.load(ws.sources, ws.plan_path, ws.assignments_path)


COSTS = f"פתיח על clinica SOL.[^{IDS[1]}] ראו [[agencies|Centro Mar]].[^{IDS[5]}][^{IDS[9]}]\n"


def test_a_page_lists_the_cited_entities_its_text_names_by_their_canonical_name(
        tmp_path: Path) -> None:
    corpus = named_corpus(PagesWorkspace(tmp_path))
    context = corpus.context("costs", corpus.catalogue())
    # Agencia Luna is cited twice but never named; "מרכז הים" is named by its alias.
    assert page_entities(context, corpus, COSTS) == ["Clinica Sol", "מרכז הים"]


def test_the_cap_applies_after_the_filter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    corpus = named_corpus(PagesWorkspace(tmp_path))
    context = corpus.context("costs", corpus.catalogue())
    monkeypatch.setitem(PAGES_CONFIG, "max_entities", 1)
    assert page_entities(context, corpus, COSTS) == ["Clinica Sol"]  # not the unnamed Agencia Luna


def test_a_kept_page_gets_the_list_its_text_holds_with_no_model_call(tmp_path: Path) -> None:
    ws = PagesWorkspace(tmp_path)
    ws.run()
    stored = ws.pages()
    assert stored["pages"]["costs"]["front_matter"]["entities"] == []  # cites Entity1, never names it
    stored["pages"]["costs"]["front_matter"]["entities"] = ["Entity1"]  # as the old rule stored it
    write_json_file(stored, ws.artifact.original)
    writer = FakeWriter()
    assert ws.run(llm=writer, update_llm=writer)["written"] is True and writer.calls == []
    assert ws.pages()["pages"]["costs"]["front_matter"]["entities"] == []
    edited = ws.pages()
    costs = edited["pages"]["costs"]
    costs["body_md"] = costs["body_md"].replace("פתיח קצר על הדף.", "פתיח קצר על Entity1.")
    ws.write_edited(edited)  # the owner names the entity by hand
    assert ws.run(llm=writer, update_llm=writer)["written"] is True and writer.calls == []
    assert ws.pages(edited=True)["pages"]["costs"]["front_matter"]["entities"] == ["Entity1"]
    assert ws.pages()["pages"]["costs"]["front_matter"]["entities"] == ["Entity1"]


# ------------------------------------------------------------------ the paths that change a body


def rename_entity(ws: PagesWorkspace, entity_id: str, name: str) -> None:
    payload = json.loads(ws.sources.entities.read_text(encoding="utf-8"))
    for entity in payload["entities"]:
        if entity["entity_id"] == entity_id:
            entity["canonical_name"] = name
    write_json_file(payload, ws.sources.entities)


def test_a_language_edit_that_changes_the_names_changes_the_list(tmp_path: Path) -> None:
    ws = ReviewWorkspace(tmp_path)
    rename_entity(ws, "e0001", "Clinica Sol")  # cited on costs (claims 1, 5, 9)
    assert ws.pages()["pages"]["costs"]["front_matter"]["entities"] == []
    lead = "פתיח קצר על הדף costs"
    edits = {"costs": [{"old": lead, "new": f"{lead} ועל Clinica Sol", "kind": "grammar",
                        "why": "reads better"}]}
    proofread_run(pages_artifact=ws.artifact, record_path=tmp_path / "proofread.json",
                  sources=ws.sources, plan_path=resolve(ws.plan_artifact),
                  assignments_path=ws.assignments_path,
                  llm=FakeProofreader(lambda page_id, body: edits.get(page_id, [])))
    costs = ws.pages(edited=True)["pages"]["costs"]
    assert "ועל Clinica Sol" in costs["body_md"]
    assert costs["front_matter"]["entities"] == ["Clinica Sol"]


def test_an_applied_correction_lists_the_names_of_its_new_text(tmp_path: Path) -> None:
    ws = ReviewWorkspace(tmp_path)
    ws.review(FakeReviewer(valid_answers()))
    claims = ws.claims()
    claims[4]["entity_ids"], claims[4]["entity_names"] = ["e0009"], ["Clinica Sol"]  # on agencies
    ws.write_claims(claims)
    fixed = f"הטענה {IDS[4]} מספרת על Clinica Sol.[^{IDS[4]}]"
    suggestion = next(s for s in ws.suggestions_payload()["suggestions"] if s["kind"] == "mistake")
    ws.applier(FakeWriter("fake-apply", respond=corrector(sentence_a(IDS[4]), fixed))).apply(suggestion)
    assert ws.effective_page("agencies")["front_matter"]["entities"] == ["Clinica Sol"]
