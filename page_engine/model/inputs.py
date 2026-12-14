"""What the page steps read (step 8 first), and what one page's text depends on.

The step reads the claim records (C6, ``step_5_same_complaint.claim_records.load_claim_records``: one
record per claim, joined on read from the effective claims and entities and step 3's private
audit), the plan (C7) and the assignment of claims to
pages (C8), each in its effective (edited-if-present) form, and every entity's names
(``load_entity_names``: canonical name and aliases, for the front matter's ``entities``).
Only the record fields listed in ``record`` reach the model: never a claim or thread id
(WhatsApp message ids), an identity or the participant count. A record already counts the distinct people per claim and per month,
with neutral reactions (a heart, praying hands) left out. A claim is referred to by its
``short_id`` only.

Claims withheld from the wiki now (``step_5_same_complaint.release.withheld_ids``: the owner's rule
of ``step_5_same_complaint.withhold``, a negative statement about a named entity that fewer than
two members reported, minus what the same-complaint check or the owner released) are treated as placed on
no page:
they are in no page's claims, in no other claim's ``contradicts``, in no front matter and in
no label count. Each is accounted for in its primary page's ``left_out`` (``withheld_on``)
and listed in the run's metadata (``withheld_list``).

A page's claims are ``claims_on_page(assignments, page_id)`` in C6 order. A claim whose
``pages[0]`` is the page is a ``main`` claim (written there in full); a claim that has the
page second is a ``mention`` (mentioned there, with a link to its primary page). Unplaced
claims are on no page; a claim with no assignment record is skipped and counted (the
assignment step is behind).

Each claim is turned into a compact ``record`` (the fields the model sees). The page's
``input_fingerprint`` covers the page's own plan fields, its records (with their role) and
the writer (write-stage model + ``pages.prompt_version``). It does not cover the link
catalogue, the breadcrumb, the labels or the corpus-wide "as of" date: renaming a page or a
category must not rewrite the wiki (step 11 follows merged ids and unlinks unpublished
targets; front matter is rebuilt in code).

A page's stored state (``page_state``) also keeps each record's fingerprint without its entity
names (``facts``). A claim whose record changed only in its names since the page was stored
(``names_only``) is not a changed claim for the page (the owner's rule for an update, task
115): every comparison first takes the stored state ``rebased`` on today's. A state stored
before ``facts`` existed has none, so its claims compare by their whole record as before;
``known_facts`` gives the entry a one-time fill writes.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from step_5_same_complaint.claim_records import ClaimSources, load_claim_records
from step_6_plan.model import find_node, validation_errors, PlanError
from step_5_same_complaint.release import withheld_ids
from step_5_same_complaint.withhold import REASON as WITHHELD
from utils.config import section
from utils.json_io import read_input, read_json_file
from utils.paths import ASSIGNMENTS, PLAN, resolve, resolve_entities_path
from utils.reconcile import fingerprint

PAGES_CONFIG = section("pages")
WRITE_CONFIG = PAGES_CONFIG["write"]
UPDATE_CONFIG = PAGES_CONFIG["update"]
MAIN = "main"
MENTION = "mention"
NAMES = "entities"   # the record field of the claim's entity names
FACTS = "facts"      # the page state's fingerprints of the records without NAMES
Record = dict[str, Any]


def hebrew_month(month: str) -> str:
    """``"2024-11"`` (or a full date) -> ``"נובמבר 2024"``."""
    year, number = month[:4], int(month[5:7])
    return f"{PAGES_CONFIG['hebrew_months'][number - 1]} {year}"


def last_backed(by_month: Mapping[str, Mapping[str, int]]) -> tuple[str, int] | None:
    """The latest month in which the claim had supporters, and how many (None if never)."""
    months = [month for month, counts in by_month.items() if counts.get("supporters", 0) > 0]
    if not months:
        return None
    month = max(months)
    return month, by_month[month]["supporters"]


def entity_names(entities: Mapping[str, Any]) -> dict[str, list[str]]:
    """``{entity_id: [canonical name, *aliases]}`` of a step-4 entities payload."""
    names = {}
    for entity in entities.get("entities") or []:
        canonical = entity.get("canonical_name") or entity["entity_id"]
        names[entity["entity_id"]] = list(dict.fromkeys([canonical, *(entity.get("aliases") or [])]))
    return names


def load_entity_names(sources: ClaimSources) -> dict[str, list[str]]:
    """``entity_names`` of the entities file the claim records are joined from (``{}`` when
    there is none)."""
    path = sources.entities or resolve_entities_path()
    return entity_names(read_json_file(path)) if path.is_file() else {}


@dataclass(frozen=True)
class PageContext:
    """Everything one page's prompt is built from."""

    page_id: str
    brief: dict[str, Any]          # id, title, description, scope (fingerprinted)
    breadcrumb: tuple[str, ...]    # ancestor titles, top first (not fingerprinted)
    records: tuple[Record, ...]    # C6 order
    catalogue: str                 # every page and label, the link vocabulary
    as_of: str                     # newest last_date of the corpus, YYYY-MM-DD
    withheld: frozenset[str] = frozenset()  # withheld short ids (any page; never shown)

    @property
    def ids(self) -> set[str]:
        return {record["id"] for record in self.records}

    @property
    def main_ids(self) -> list[str]:
        return [record["id"] for record in self.records if record["role"] == MAIN]

    def required_ids(self, among: Sequence[str] | None = None) -> list[str]:
        """Claims that must be cited (the "both sides" floor): disputed or contradicted."""
        wanted = None if among is None else set(among)
        return [record["id"] for record in self.records
                if (wanted is None or record["id"] in wanted)
                and (record["opposers"] > 0 or record["contradicts"])]


@dataclass
class Corpus:
    """The C6 claim records (by short id), the effective C7 plan and C8 assignments of one
    run, the claims withheld from the wiki now, the names of every entity (``entity_names``:
    canonical name and aliases, ``load_entity_names``), and the files they were
    read from (by role: ``claims``, ``entities``, ``audit``, ``plan``,
    ``assignments``)."""

    claims: dict[str, Record]
    plan: dict[str, Any]
    assignments: dict[str, dict[str, Any]]
    sources: dict[str, Path]
    skipped: list[str] = field(default_factory=list)
    withheld: frozenset[str] = frozenset()
    entity_names: dict[str, list[str]] = field(default_factory=dict)
    _built: tuple[Any, ...] | None = field(default=None, init=False, repr=False, compare=False)

    @classmethod
    def load(cls, sources: ClaimSources = ClaimSources(), plan_path: Path | None = None,
             assignments_path: Path | None = None) -> Corpus:
        plan_path = plan_path or resolve(PLAN)
        assignments_path = assignments_path or resolve(ASSIGNMENTS)
        claims = load_claim_records(sources)
        plan = read_input(plan_path, "step 8", "plan (step 6)")
        errors = validation_errors(plan)
        if errors:
            raise PlanError([f"{plan_path} is not a valid C7 plan; fix it in the plan tool", *errors])
        assignments = read_input(assignments_path, "step 8", "assignments (step 7)")["assignments"]
        files = {**sources.files(), "plan": plan_path, "assignments": assignments_path}
        corpus = cls({claim["short_id"]: claim for claim in claims}, plan, assignments, files,
                     withheld=withheld_ids(claims, sources),
                     entity_names=load_entity_names(sources))
        corpus.skipped = [sid for sid in corpus.claims if sid not in assignments]
        return corpus

    @property
    def as_of(self) -> str:
        return self._index()[2]

    def _index(self) -> tuple[dict[str, dict[str, Any]], dict[str, list[str]], str]:
        """The placed assignment records, by page the short ids on it in C6 order (as
        ``step_7_assign.rules.claims_on_page`` lists them) and the newest ``last_date``,
        worked out once: again only when the claims, the assignments or the withheld set is
        replaced by another object (``replace`` makes a new corpus). The corpus's dicts are
        not changed in place once it is loaded."""
        key = (self.claims, self.assignments, self.withheld)
        built = self._built
        if built is None or any(old is not new for old, new in zip(built[0], key)):
            placed = {sid: rec for sid, rec in self.assignments.items()
                      if sid in self.claims and sid not in self.withheld}
            on_page: dict[str, list[str]] = {}
            for sid, rec in placed.items():
                for page_id in dict.fromkeys(rec["pages"]):
                    on_page.setdefault(page_id, []).append(sid)
            as_of = max((claim["last_date"] for claim in self.claims.values()), default="")
            built = self._built = (key, placed, on_page, as_of)
        return built[1], built[2], built[3]

    def placed(self) -> dict[str, dict[str, Any]]:
        """Assignment records of current claims only (stale ids in C8 and withheld claims are
        ignored)."""
        return dict(self._index()[0])

    def _assigned_page(self, short_id: str) -> str | None:
        record = self.assignments.get(short_id)
        return record["pages"][0] if record and record["pages"] else None

    def primary_page(self, short_id: str) -> str | None:
        """The page a claim is written on (``None``: unplaced or withheld)."""
        return None if short_id in self.withheld else self._assigned_page(short_id)

    def withheld_on(self, page_id: str) -> list[str]:
        """Withheld claims that would be ``main`` claims of the page, in C6 order."""
        return [sid for sid in self.claims
                if sid in self.withheld and self._assigned_page(sid) == page_id]

    def accounted_left_out(self, page_id: str, left_out: Sequence[Mapping[str, str]]
                           ) -> list[dict[str, str]]:
        """A page's ``left_out`` with its withheld claims accounted for (code adds them, with
        reason ``withheld``; the writer never saw them)."""
        return [dict(entry) for entry in left_out if entry["reason"] != WITHHELD] + [
            {"claim": sid, "reason": WITHHELD} for sid in self.withheld_on(page_id)]

    def withheld_list(self) -> list[dict[str, Any]]:
        """Every withheld claim placed on a page: ids and numbers only, never text."""
        return [{"claim": sid, "page_id": page_id,
                 "entity_ids": list(self.claims[sid]["entity_ids"]),
                 "supporter_count": self.claims[sid]["supporter_count"]}
                for sid in self.claims
                if sid in self.withheld and (page_id := self._assigned_page(sid)) is not None]

    def page_claims(self, page_id: str) -> list[str]:
        """The short ids of the claims on the page (main and mention), in C6 order."""
        return list(self._index()[1].get(page_id, ()))

    def catalogue(self) -> str:
        """Every page (``id | title | description``) and label (``label:id | title | kind``)."""
        pages = [f"{pid} | {p['title_he']} | {' '.join(p['description'].split())}"
                 for pid, p in self.plan["pages"].items()]
        labels = [f"label:{lid} | {lab['title_he']} | {lab['kind']}"
                  for lid, lab in self.plan["labels"].items()]
        return "\n".join(["<pages>", *pages, "</pages>", "<labels>", *labels, "</labels>"])

    def record(self, short_id: str, page_id: str) -> Record:
        """The compact form of one claim the model reads (and the page fingerprints)."""
        claim = self.claims[short_id]
        primary = self.primary_page(short_id)
        backed = last_backed(claim["by_month"])
        contradicts = []
        for other_id in claim["contradicts"]:
            other_page = self.primary_page(other_id)
            if other_id not in self.claims or other_page is None:
                continue  # unplaced and withheld claims appear nowhere
            on_page = page_id in self.assignments[other_id]["pages"]
            contradicts.append({"id": other_id} if on_page else {
                "id": other_id, "page": other_page,
                "text": " ".join(self.claims[other_id]["claim_text"].split())})
        record: Record = {
            "id": short_id,
            "role": MAIN if primary == page_id else MENTION,
            "primary": primary,
            "stance": claim["stance"],
            "text": " ".join(claim["claim_text"].split()),
            NAMES: list(claim["entity_names"]),
            "supporters": claim["supporter_count"],
            "opposers": claim["opposer_count"],
            "first": claim["first_date"],
            "last": claim["last_date"],
            "last_backed": list(backed) if backed else None,
            "contradicts": contradicts,
        }
        if len(claim["by_month"]) > 1:
            record["by_month"] = {m: [c["supporters"], c["opposers"]]
                                  for m, c in sorted(claim["by_month"].items())}
        return record

    def context(self, page_id: str, catalogue: str) -> PageContext | None:
        """The page's context, or None when no claim is on it."""
        ids = self.page_claims(page_id)
        if not ids:
            return None
        page = self.plan["pages"][page_id]
        brief = {"id": page_id, "title": page["title_he"], "description": page["description"],
                 "scope": page["scope"]}
        breadcrumb = tuple(find_node(self.plan, node_id)[0]["title_he"] for node_id in page["path"])
        return PageContext(page_id, brief, breadcrumb,
                           tuple(self.record(sid, page_id) for sid in ids), catalogue, self.as_of,
                           self.withheld)

    def label_shares(self) -> Counter[str]:
        """How many placed claims carry each label (for the label rule's lift)."""
        return Counter(lab for rec in self.placed().values() for lab in rec["labels"])


def writer_fingerprint(model: str) -> str:
    """Who writes the text: a new model or prompt version rewrites the page in full."""
    return fingerprint({"model": model, "prompt_version": PAGES_CONFIG["prompt_version"]})


def claim_facts(records: Iterable[Record]) -> dict[str, str]:
    """By short id, the fingerprint of each record without its entity names (``NAMES``): what
    the page tells of the claim. A record whose names alone changed keeps it."""
    return {record["id"]: fingerprint({key: value for key, value in record.items()
                                       if key != NAMES})
            for record in records}


def page_state(context: PageContext, writer: str) -> dict[str, Any]:
    """What a run stores per page in ``metadata.pages`` to diff the next run against: the
    writer, the brief, each claim's record (``claims``) and the record without its entity
    names (``facts``, ``claim_facts``; a state stored before task 115 has none)."""
    return {
        "writer": writer,
        "brief": fingerprint(context.brief),
        "claims": {record["id"]: fingerprint(record) for record in context.records},
        FACTS: claim_facts(context.records),
    }


def matching_facts(claims: Mapping[str, str], *states: Mapping[str, Any]) -> dict[str, str]:
    """The ``facts`` entry of each claim of ``claims`` (short id -> record fingerprint) that
    one of ``states`` holds with the same record fingerprint (so of the same record), in the
    order of ``claims``; a claim none of them holds so is left out."""
    found = {}
    for short_id, record_fp in claims.items():
        for state in states:
            facts = state.get(FACTS) or {}
            if short_id in facts and state["claims"].get(short_id) == record_fp:
                found[short_id] = facts[short_id]
                break
    return found


def with_facts(state: Mapping[str, Any], facts: Mapping[str, str]) -> dict[str, Any]:
    """``state`` with ``facts`` as its ``facts`` entry; with none when ``facts`` is empty (as a
    state stored before task 115)."""
    rest = {key: value for key, value in state.items() if key != FACTS}
    return {**rest, FACTS: dict(facts)} if facts else rest


def known_facts(stored: Mapping[str, Any], records: Iterable[Record]) -> dict[str, str]:
    """The ``facts`` entry a state stored before task 115 can be given (a one-time fill):
    ``claim_facts`` of each of ``records`` (``Corpus.record`` of the page's claims, as they
    were when the page was stored) whose fingerprint is the one ``stored["claims"]`` holds for
    it, in the order of ``stored["claims"]``. A record that differs is left out: that claim is
    compared as before (a change of its names alone still counts)."""
    records = list(records)
    return matching_facts(stored["claims"], {
        "claims": {record["id"]: fingerprint(record) for record in records},
        FACTS: claim_facts(records)})


def names_only(old: Mapping[str, Any], now: Mapping[str, Any]) -> list[str]:
    """The claims of ``old`` (a stored state, or the one an ask was built from) whose record
    differs from ``now``'s only in its entity names: both states hold their ``facts`` and
    those are the same. Such a claim is not a changed claim for the page (task 115)."""
    old_facts, now_facts = old.get(FACTS) or {}, now.get(FACTS) or {}
    return [short_id for short_id, record_fp in old["claims"].items()
            if short_id in old_facts and old_facts[short_id] == now_facts.get(short_id)
            and record_fp != now["claims"][short_id]]


def rebased(old: Mapping[str, Any], now: Mapping[str, Any]) -> dict[str, Any]:
    """``old`` (a stored state, or the one an ask was built from) with each ``names_only``
    claim taking ``now``'s record fingerprint, and the ``facts`` of every claim whose record
    one of them holds (so a state stored before task 115 gains those of its current claims,
    and compares as before). Its other keys stay."""
    moved = set(names_only(old, now))
    claims = {short_id: now["claims"][short_id] if short_id in moved else record_fp
              for short_id, record_fp in old["claims"].items()}
    return with_facts({**old, "claims": claims}, matching_facts(claims, now, old))


def input_fingerprint(state: Mapping[str, Any]) -> str:
    """The C9 ``input_fingerprint``: the writer, the page's plan fields and its claim records
    (keyed by short id)."""
    return fingerprint({key: state[key] for key in ("writer", "brief", "claims")})
