"""Proposals for claims that fit no page (contract C8 ``proposals``).

The chat stage ``assign.proposals.stage`` (Opus 5.5; by the batch route when
``assign.proposals.batch``, see ``Proposer``) reads the plan (pages with their
scopes, categories, labels), the proposals already made (pending, accepted or rejected: never
to be made again) and the unplaced claims, one compact line each (``step_6_plan.prompt.claim_line``: short
id, stance, support counts, months, entity names, claim text; nothing about people). It answers
with few, concrete proposals: a new page, a new label, or a wider scope for an existing page,
each naming the claims it would house. Nothing here changes the plan: the owner accepts a
proposal in the plan tool, which calls the plan operations (``add_page`` / ``add_label`` /
``edit``) and sets ``status: "accepted"``; the next assignment run then places the claims.

A stored proposal::

    {"id": "prop-<sha1[:8]>", "kind": "page|label|scope", "claims": [short_id], "title_he",
     "description", "reason", "status": "pending|accepted|rejected",
     "target_id": new page / label id suggested (page, label; "" if none was usable) or the
                  existing page to widen (scope),
     "parent_id": category for a new page (page; "" if none was usable),
     "label_kind": kind of a new label (label),
     "scope": the new page's scope, or the widened scope (page, scope)}
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
from collections.abc import Mapping, Sequence
from typing import Any

from step_3_extract.scrub import FORBIDDEN_TERM_INSTRUCTION
from step_4_entities.match_judge import CALL_ERRORS
from step_5_same_complaint.claim_records import Record
from step_6_plan.model import PLAN_CONFIG, iter_nodes, live_ids, retired_ids, slug_error
from step_6_plan.prompt import claims_block, proposal_from_plan
from step_7_assign.rules import ASSIGN_CONFIG
from utils.llm_client import BatchRequest, LLMClient
from utils.llm_client.ask import ask_json, batch_route

PROPOSALS_CONFIG = ASSIGN_CONFIG["proposals"]
KINDS = ("page", "label", "scope")
PENDING = "pending"

PROPOSE_SYSTEM = f"""\
You help the owner curate a Hebrew wiki for an Israeli WhatsApp community of gay couples and \
gay men going through surrogacy, mostly abroad and in some cases in Israel. The wiki's \
structure is a plan: categories, pages \
(each with a scope that says what belongs on it and what does not) and labels that cut across \
pages (for example by country). Claims were extracted from the chat, each from one \
conversation, and a fast classifier put each claim on a page by reading only the page titles, \
descriptions and scopes. The user message lists the plan and the claims the classifier could \
NOT place on \
any page. The same thing may be said by several claims from different conversations; that is \
normal.

Your job: go through these claims, find the subjects they share, and for every subject the \
plan has no home for, propose the change that gives it one. Three kinds:
- "page": a new page, when several claims share a subject that no page covers and that a \
member would look up. Give target_id (a new lowercase Latin slug, letters, digits and single \
hyphens, at most {PLAN_CONFIG["slug_max_length"]} characters, not used by the plan), \
parent_id (the id of the category it belongs in), title_he, description (one Hebrew \
sentence) and scope (two or three Hebrew sentences: what belongs on it and what does not). \
The plan holds at most {PLAN_CONFIG["max_pages"]} pages.
- "label": a new label, when the claims share a facet value that cuts across pages and the \
labels lack it (for example a country). Give target_id (a new slug), label_kind (the kind, \
an existing one when it fits), title_he and description (one Hebrew sentence precise enough \
to decide yes or no for a single claim).
- "scope": a wider scope for an existing page, when the claims belong on that page but its \
scope does not say so. Give target_id (the existing page id), title_he (a short Hebrew name \
of what is added), description (one Hebrew sentence) and scope (the complete new scope text).

Rules:
- Few and concrete: at most {PROPOSALS_CONFIG["max_proposals"]} proposals, each backed by the \
claims it would house (their ids, in "claims", from the list only). A subject that two or more \
claims share is worth a proposal; a single claim rarely is. Prefer "scope" over a new page \
when an existing page is the natural home. Claims that are too vague or off-topic, or that clearly fit \
a page as its scope is written (the classifier was only unsure), need no proposal.
- Every proposal is complete: a kind, its texts and its claims. Return an empty list when \
nothing is missing.
- Never repeat a proposal that is listed as already made (pending, accepted or rejected), in \
the same or other words.
- reason: one Hebrew sentence on why the plan needs it.
- Fields that do not apply to a kind are empty strings.
- Write Hebrew texts. {FORBIDDEN_TERM_INSTRUCTION}
- Never put a private person's name into a title, description or scope.
- Return only the JSON object asked for."""

_TEXT = {"type": "string"}
PROPOSALS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"proposals": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": list(KINDS)},
            "target_id": _TEXT, "parent_id": _TEXT, "label_kind": _TEXT,
            "title_he": _TEXT, "description": _TEXT, "scope": _TEXT, "reason": _TEXT,
            "claims": {"type": "array", "items": _TEXT},
        },
        "required": ["kind", "target_id", "parent_id", "label_kind", "title_he",
                     "description", "scope", "reason", "claims"],
        "additionalProperties": False,
    }}},
    "required": ["proposals"],
    "additionalProperties": False,
}

# The fields a stored proposal of each kind keeps, besides id, kind, claims and status.
KIND_FIELDS = {
    "page": ("title_he", "description", "scope", "reason", "target_id", "parent_id"),
    "label": ("title_he", "description", "reason", "target_id", "label_kind"),
    "scope": ("title_he", "description", "scope", "reason", "target_id"),
}


def _same_title(text: str) -> str:
    return " ".join(text.split()).casefold()


def proposed_claims(proposals: Sequence[Mapping[str, Any]]) -> set[str]:
    """Every claim (short id) already named by a proposal, whatever its status."""

    return {sid for proposal in proposals for sid in proposal["claims"]}


def user_prompt(plan: Mapping[str, Any], claims: Sequence[Record],
                existing: Sequence[Mapping[str, Any]]) -> str:
    """The plan, the proposals already made and the unplaced claims."""

    flat = proposal_from_plan(dict(plan))
    for page in flat["pages"]:
        del page["example_claims"]
    made = [{key: proposal.get(key, "") for key in ("kind", "title_he", "description", "status")}
            for proposal in existing]
    return (
        f"<plan pages=\"{len(plan['pages'])}\">\n{json.dumps(flat, ensure_ascii=False)}\n</plan>\n\n"
        f"<proposals_already_made>\n{json.dumps(made, ensure_ascii=False)}\n"
        f"</proposals_already_made>\n\n{claims_block(claims)}\n\n"
        "Each claim line: id | stance | support (+backers -disputers) | month or first..last "
        "month | [entity names] | claim. Propose what the plan is missing for these "
        "unplaced claims."
    )


def proposal_batch(llm: LLMClient | None) -> bool:
    """Whether the proposal calls go by the batch route (``proposals.batch`` and a batch API;
    without a client, the stage's provider decides, for an estimate)."""

    return batch_route(bool(PROPOSALS_CONFIG["batch"]), llm, PROPOSALS_CONFIG["stage"])


class Proposer:
    """Asks the chat model for proposals and keeps only the usable ones.

    One call per chunk of ``max_claims_per_call`` claims, a chunk only after the one before
    it is answered and cleaned: a later chunk's prompt lists the proposals the earlier ones
    made. A call goes as a batch job of its own (resumable) when ``proposal_batch``, else
    directly. A call that does not finish or gives no parseable answer raises: the run stops
    and writes nothing, and a run again reuses the cached answers of the earlier chunks and
    picks up a batch already submitted. A parseable answer that ``clean`` cannot use gives no
    proposal; its claims still count as shown to the proposer."""

    def __init__(self, llm: LLMClient, logger: logging.Logger) -> None:
        self.llm = llm
        self.logger = logger
        self.calls = 0
        self.batch = proposal_batch(llm)

    def propose(self, plan: Mapping[str, Any], claims: Sequence[Record],
                existing: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        """New pending proposals for ``claims`` (chunks of ``max_claims_per_call``)."""

        made: list[dict[str, Any]] = []
        size = PROPOSALS_CONFIG["max_claims_per_call"]
        chunks = math.ceil(len(claims) / size)
        self.logger.info(f"Proposals for {len(claims)} claims: {chunks} call(s), "
                         + ("each a batch job of its own" if self.batch else "direct"))
        for number, start in enumerate(range(0, len(claims), size), 1):
            chunk = claims[start:start + size]
            raw = self._ask(BatchRequest(
                f"propose-{number}", PROPOSE_SYSTEM, user_prompt(plan, chunk, [*existing, *made]),
                task="assign-propose", response_schema=PROPOSALS_SCHEMA,
            ), f"{number} of {chunks}")
            self.calls += 1
            made += self.clean(raw, plan, {c["short_id"] for c in chunk}, [*existing, *made])
        return made

    def _ask(self, request: BatchRequest, which: str) -> Any:
        """The parsed answer of one proposal call; raises when there is none."""

        try:
            answers = ask_json(self.llm, [request], batch=self.batch, logger=self.logger,
                               resumable=True)
        except CALL_ERRORS as exc:
            raise RuntimeError(
                f"The proposal call {which} did not finish ({exc!r}); nothing was written. "
                "Run again: a batch already submitted is picked up, answered calls are cached."
            ) from exc
        if request.request_id not in answers:
            raise RuntimeError(
                f"The proposal call {which} got no usable answer (see the log and the failure "
                "log); nothing was written. Run again: answered calls are cached."
            )
        return answers[request.request_id]

    def clean(self, raw: Any, plan: Mapping[str, Any], short_ids: set[str],
              existing: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        """The usable proposals of one answer, with ids, as pending proposals."""

        answers = raw.get("proposals") if isinstance(raw, dict) else None
        if not isinstance(answers, list):
            self.logger.warning(f"Proposal answer has no proposals list; ignored: {raw!r}")
            return []
        seen = {(p.get("kind"), _same_title(p.get("title_he", ""))) for p in existing}
        used_ids = {p.get("id") for p in existing}
        out: list[dict[str, Any]] = []
        for answer in answers[:PROPOSALS_CONFIG["max_proposals"]]:
            proposal = self._usable(answer, plan, short_ids)
            if proposal is None:
                continue
            key = (proposal["kind"], _same_title(proposal["title_he"]))
            if key in seen:
                self.logger.info(f"Proposal {proposal['title_he']!r} repeats one already made; dropped")
                continue
            seen.add(key)
            proposal = {"id": self._new_id(proposal, used_ids), **proposal, "status": PENDING}
            used_ids.add(proposal["id"])
            out.append(proposal)
        return out

    def _usable(self, answer: Any, plan: Mapping[str, Any], short_ids: set[str]
                ) -> dict[str, Any] | None:
        if not isinstance(answer, dict) or answer.get("kind") not in KINDS:
            self.logger.warning(f"Proposal of unknown kind dropped: {answer!r}")
            return None
        kind = answer["kind"]
        members = list(dict.fromkeys(s for s in answer.get("claims") or [] if s in short_ids))
        texts = {key: " ".join(str(answer.get(key) or "").split()) for key in KIND_FIELDS[kind]}
        missing = [key for key in ("title_he", "description", "scope")
                   if key in KIND_FIELDS[kind] and not texts[key]]
        if not members or missing:
            self.logger.warning(f"Proposal {texts['title_he']!r} dropped: claims {members}, "
                                f"missing texts {missing}")
            return None
        taken = live_ids(dict(plan)) | retired_ids(dict(plan))
        if kind == "scope":
            if texts["target_id"] not in plan["pages"]:
                self.logger.warning(f"Scope proposal for unknown page {texts['target_id']!r} dropped")
                return None
        elif slug_error(texts["target_id"]) or texts["target_id"] in taken:
            texts["target_id"] = ""
        categories = {node["id"] for node, _ in iter_nodes(plan["tree"])} - set(plan["pages"])
        if kind == "page" and texts["parent_id"] not in categories:
            texts["parent_id"] = ""
        if kind == "label" and slug_error(texts["label_kind"]):
            texts["label_kind"] = ""
        return {"kind": kind, "claims": members, **texts}

    @staticmethod
    def _new_id(proposal: Mapping[str, Any], used: set[Any]) -> str:
        seed = json.dumps([proposal["kind"], proposal["title_he"], sorted(proposal["claims"])],
                          ensure_ascii=False)
        digest = hashlib.sha1(seed.encode("utf-8")).hexdigest()
        chars = PROPOSALS_CONFIG["id_hash_chars"]
        for start in range(0, len(digest) - chars + 1):
            candidate = f"{PROPOSALS_CONFIG['id_prefix']}{digest[start:start + chars]}"
            if candidate not in used:
                return candidate
        raise ValueError(f"no free proposal id for {proposal['title_he']!r}")
