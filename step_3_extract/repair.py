"""The claim repair: each claim judged against its conversation, rewritten or dropped (task 90).
``python -m step_3_extract.repair [--estimate] [--only THREAD_ID ...] [--limit N] [--sync]
[--no-apply] [--apply]``.

Step 3 wrote many claims that mean little without their conversation. The repair asks the
stage ``repair.stage`` (structured JSON, ``step_3_extract.repair_prompt``) about each
conversation that holds claims: the conversation as step 3 renders it, and its claims the
repair may change (not one with the owner's hand work: ``repair_apply.blocker``). A
conversation with more than ``max_claims_per_call`` such claims is asked in several calls,
each with the whole conversation; nothing is cut. A request larger than ``max_input_tokens``
(by characters, ``estimate.chars_per_token``) stops the run before any call, with the numbers.

A conversation whose messages changed (step 3's own fingerprints of what it reads from each
message: no reactions) is asked about again with all its claims the repair may change, and its
stored answers are replaced. Otherwise only its claims that have no stored answer are asked
about (one pending on the Privacy page at an earlier run and decided since, one new), and the
new answers are merged into the stored ones: a claim already rewritten or judged is never sent
again. A second run right after a full run asks nothing. Each conversation's entry records the
prompt version and the model of the run that last added answers (a new prompt version asks
nothing again by itself). A claim deleted on the Entities page is never asked about.

The answers are stored in ``CLAIM_REPAIR_PATH`` (shape: ``step_3_extract.repair_apply``), with
the run's metadata (model, effort, prompt version, config, git commit, counts, usage). An
answer that does not fit its request is stored with its ``problem`` and applies to nothing; a
call without an answer stores nothing (the next run asks again; a batch already submitted is
picked up, answered calls are cached). Then the answers are applied (``RepairApply``) unless
``--no-apply``; ``--apply`` applies without asking.

``--estimate``: the calls the LLM disk cache cannot answer, their input tokens and a price range
(output per call and per claim, low and high, batch discount when the calls go as a batch). No
model call, nothing written.
"""

from __future__ import annotations

import argparse
import logging
import math
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from step_3_extract.claims import ThreadClaims, message_fingerprints
from step_3_extract.repair_apply import (
    RepairApply,
    RepairFiles,
    blocker,
    claims_payload,
    deleted_claims,
    load_answers,
    sent_fingerprint,
    write_answers,
)
from step_3_extract.repair_prompt import (
    REPAIR_CONFIG,
    REPAIR_SYSTEM,
    SCHEMA,
    parse_answer,
    user_prompt,
)
from step_3_extract.tagged import load_table, provider_names
from utils.config import LLM_CONFIG
from utils.llm_client import BatchRequest, LLMClient
from utils.llm_client.ask import ask_json
from utils.logging_setup import git_commit, setup_step_logging
from utils.model_prices import ESTIMATE_CONFIG, stage_model, usd
from utils.paths import STEP_3, resolve_threads_path
from utils.reconcile import fingerprint
from utils.threads_io import load_export_index, load_threads, with_export
from utils.timestamps import utc_now

ESTIMATE = REPAIR_CONFIG["estimate"]


@dataclass
class Conversation:
    """One conversation's rendering, the claims the repair may change (in file order) and its
    stored answers (``entry``, ``None`` when it was never asked)."""

    thread_id: str
    rendered: str
    refs: list[str]
    messages: str
    claims: list[dict[str, Any]] = field(default_factory=list)
    entry: Mapping[str, Any] | None = None

    @property
    def fresh(self) -> bool:
        """Never asked, or its messages changed since: every claim is asked about again."""

        return self.entry is None or self.entry.get("messages") != self.messages

    def to_ask(self) -> list[dict[str, Any]]:
        """The claims to ask about: all of them when ``fresh``, else only those without a
        stored answer (a claim already rewritten or judged is not asked and paid for twice)."""

        if self.fresh:
            return self.claims
        answered = (self.entry or {}).get("claims", {})
        return [c for c in self.claims if c["claim_id"] not in answered]

    def requests(self) -> list[tuple[BatchRequest, list[dict[str, Any]]]]:
        claims = self.to_ask()
        size = int(REPAIR_CONFIG["max_claims_per_call"])
        parts = [claims[k:k + size] for k in range(0, len(claims), size)]
        return [
            (BatchRequest(self.thread_id if len(parts) == 1 else f"{self.thread_id}_{k}",
                          REPAIR_SYSTEM, user_prompt(self.rendered, part, self.refs),
                          task=f"repair:{self.thread_id}", response_schema=SCHEMA), part)
            for k, part in enumerate(parts, start=1)
        ]

    def answered(self, claims: Mapping[str, Any]) -> dict[str, Any]:
        """The conversation's entry with the new ``claims`` answers: merged into the stored
        ones when the messages are unchanged, in their place when they changed."""

        stage = LLM_CONFIG["stages"][REPAIR_CONFIG["stage"]]
        kept = {} if self.fresh else dict((self.entry or {}).get("claims", {}))
        return {"messages": self.messages, "answered_at": utc_now(),
                "prompt_version": REPAIR_CONFIG["prompt_version"], "model": stage["model"],
                "claims": {**kept, **claims}}


def request_tokens(request: BatchRequest) -> int:
    return math.ceil((len(str(request.system)) + len(str(request.user)))
                     / ESTIMATE["chars_per_token"])


def check_fit(requests: Sequence[BatchRequest]) -> None:
    """Raise before any call when a request is larger than ``repair.max_input_tokens``."""

    limit = int(REPAIR_CONFIG["max_input_tokens"])
    largest = max(requests, key=request_tokens, default=None)
    if largest is not None and request_tokens(largest) > limit:
        raise ValueError(
            f"The repair's request {largest.request_id} is about {request_tokens(largest)} input "
            f"tokens ({len(str(largest.user))} characters of conversation and claims), more than "
            f"repair.max_input_tokens ({limit}). A conversation is never cut: raise the limit in "
            "config.json, or run with --only for other conversations."
        )


def estimate_calls(llm: LLMClient, requests: Sequence[tuple[BatchRequest, list[Any]]], *,
                   batch: bool) -> dict[str, Any]:
    """Calls, tokens and a price range of ``requests`` (see the module docstring)."""

    uncached = [(r, part) for r, part in requests if llm.cached_json(r) is None]
    tokens = sum(request_tokens(r) for r, _ in uncached)
    claims = sum(len(part) for _, part in uncached)
    model = stage_model(REPAIR_CONFIG["stage"])
    discount = ESTIMATE_CONFIG["batch_discount"] if batch else 1.0
    outputs = [len(uncached) * ESTIMATE["output_tokens_per_call"][end]
               + claims * ESTIMATE["output_tokens_per_claim"][end] for end in ("low", "high")]
    return {"calls": len(uncached), "cached": len(requests) - len(uncached), "claims": claims,
            "input_tokens": tokens, "output_tokens": outputs,
            "usd": [round(usd(model, tokens, out) * discount, 2) for out in outputs],
            "model": model, "batch": batch}


class RepairRun:
    """One run of the repair over the current claims (see the module docstring)."""

    def __init__(self, files: RepairFiles, llm: LLMClient | None, logger: logging.Logger,
                 *, use_batch: bool) -> None:
        self.files = files
        self.logger = logger
        self._llm = llm
        self.use_batch = use_batch
        self.skipped: Counter[str] = Counter()

    @property
    def llm(self) -> LLMClient:
        if self._llm is None:
            self._llm = LLMClient.for_stage(REPAIR_CONFIG["stage"], logger=self.logger,
                                            max_tokens=REPAIR_CONFIG["max_output_tokens"])
        return self._llm

    def conversations(self, entries: Mapping[str, Any]) -> dict[str, Conversation]:
        """Every conversation that holds a claim the repair may change, in file order, with
        its stored answers (``entries``)."""

        claims = claims_payload(self.files.claims).get("claims") or []
        deleted = deleted_claims(self.files.entities)
        by_thread: dict[str, list[dict[str, Any]]] = {}
        for claim in claims:
            reason = blocker(claim, deleted)
            if reason is None:
                by_thread.setdefault(claim["thread_id"], []).append(claim)
            else:
                self.skipped[reason] += 1
        threads = {t["thread_id"]: t for t in
                   load_threads(self.files.threads or resolve_threads_path())["threads"]}
        export = self.files.export
        index = load_export_index(export) if export is not None and export.is_file() else None
        providers = provider_names(load_table(self.files.tagged))
        out: dict[str, Conversation] = {}
        for thread_id, thread_claims in by_thread.items():
            if thread_id not in threads:
                self.logger.warning(f"Repair: conversation {thread_id} is not in the threads "
                                    f"file; its {len(thread_claims)} claims are not asked about")
                self.skipped["conversation_missing"] += len(thread_claims)
                continue
            thread = with_export(threads[thread_id], index)
            job = ThreadClaims(thread, providers=providers)
            out[thread_id] = Conversation(
                thread_id, job.rendered, job.refs,
                fingerprint(message_fingerprints(thread, providers)), thread_claims,
                entries.get(thread_id))
        return out

    def run(self, *, only: Collection[str] | None, limit: int | None, estimate: bool,
            apply: bool) -> dict[str, Any]:
        stored = load_answers(self.files.answers)
        entries: dict[str, Any] = dict(stored["conversations"])
        conversations = self.conversations(entries)
        for thread_id in sorted(set(only or ()) - set(conversations)):
            self.logger.warning(f"--only {thread_id}: no conversation of that id holds a claim "
                                "the repair may change; it is not asked about")
        due = [c for c in conversations.values()
               if (only is None or c.thread_id in only) and c.to_ask()]
        if limit is not None:
            due = due[:limit]
        asked = {c.thread_id: c.requests() for c in due}
        requests = [pair for pairs in asked.values() for pair in pairs]
        check_fit([r for r, _ in requests])
        batch = bool(REPAIR_CONFIG["batch"]) and self.use_batch and self.llm.supports_batch()
        self.logger.info(f"Repair: {len(conversations)} conversations hold claims it may change; "
                         f"{len(due)} to ask about in {len(requests)} calls; skipped for the "
                         f"owner's hand work or a drop: {dict(self.skipped)}")
        if estimate:
            result = estimate_calls(self.llm, requests, batch=batch)
            self.logger.info(f"Repair estimate: {result}")
            return {"estimate": result, "conversations": len(conversations), "due": len(due)}
        answers = self._ask([r for r, _ in requests], batch=batch)
        counts: Counter[str] = Counter(conversations=len(conversations), due=len(due),
                                       calls=len(requests))
        verdicts: Counter[str] = Counter()
        faults: Counter[str] = Counter()
        for conversation in due:
            claims: dict[str, Any] = {}
            for request, part in asked[conversation.thread_id]:
                if request.request_id not in answers:
                    counts["calls_without_answer"] += 1
                    continue
                parsed, problem = parse_answer(answers[request.request_id], len(part))
                if problem:
                    self.logger.warning(f"Repair: the answer of {request.request_id} is unusable "
                                        f"({problem}); it applies to nothing")
                    counts["answers_with_problem"] += 1
                for k, claim in enumerate(part):
                    sent = sent_fingerprint(claim)
                    claims[claim["claim_id"]] = ({"sent": sent, "problem": problem} if problem
                                                 else {"sent": sent, **parsed[k]})
                    if not problem:
                        verdicts[parsed[k]["verdict"]] += 1
                        faults.update(parsed[k]["faults"])
            if claims:
                entries[conversation.thread_id] = conversation.answered(claims)
        if only is None:  # a conversation without claims keeps no answers
            held = {c["thread_id"] for c in claims_payload(self.files.claims).get("claims") or []}
            entries = {tid: entry for tid, entry in entries.items() if tid in held}
        written = self._write(entries, stored, {**counts, "verdicts": dict(verdicts),
                                                "faults": dict(faults)})
        result = {**counts, "verdicts": dict(verdicts), "faults": dict(faults),
                  "skipped_for_hand_work": dict(self.skipped), "written": written}
        self.logger.info(
            f"Repair asked: {len(due)} conversations in {len(requests)} calls "
            f"({counts['calls_without_answer']} without an answer, "
            f"{counts['answers_with_problem']} answers with a problem); claims kept "
            f"{verdicts['keep']} / rewritten {verdicts['rewrite']} / dropped {verdicts['drop']}; "
            f"faults {dict(faults)}; skipped for the owner's hand work {dict(self.skipped)}"
        )
        if apply:
            result["apply"] = RepairApply(self.files, self.logger).run()
        return result

    def _ask(self, requests: Sequence[BatchRequest], *, batch: bool) -> dict[str, Any]:
        if not requests:
            return {}
        return ask_json(self.llm, requests, batch=batch, logger=self.logger, resumable=True)

    def _write(self, entries: Mapping[str, Any], stored: Mapping[str, Any],
               counts: Mapping[str, Any]) -> bool:
        """Write the answers when they changed (or the file is missing)."""

        if dict(entries) == dict(stored["conversations"]) and self.files.answers.is_file():
            return False
        stage = LLM_CONFIG["stages"][REPAIR_CONFIG["stage"]]
        metadata = {"generated_at": utc_now(), "git_commit": git_commit(),
                    "model": stage["model"], "effort": stage.get("thinking_param"),
                    "prompt_version": REPAIR_CONFIG["prompt_version"], "config": REPAIR_CONFIG,
                    "counts": dict(counts), "usage": list(self.llm.usage)}
        applied = (stored.get("metadata") or {}).get("applied")
        if applied is not None:
            metadata["applied"] = applied
        ordered = {thread_id: entries[thread_id] for thread_id in sorted(entries)}
        write_answers(self.files.answers, {"conversations": ordered, "metadata": metadata})
        return True


def run(*, files: RepairFiles = RepairFiles(), llm: LLMClient | None = None,
        use_batch: bool = True, only: Collection[str] | None = None, limit: int | None = None,
        estimate: bool = False, apply: bool = True, apply_only: bool = False
        ) -> dict[str, Any]:
    """Ask (unless ``apply_only``), then apply (unless ``apply`` is off); see the module
    docstring."""

    logger = setup_step_logging(STEP_3)
    logger.info(f"Claim repair (commit {git_commit()}; config {REPAIR_CONFIG}; only={only}, "
                f"limit={limit}, estimate={estimate}, apply={apply}, apply_only={apply_only})")
    if apply_only:
        if estimate:
            raise ValueError("--estimate writes nothing and --apply writes the claims: choose one")
        return {"apply": RepairApply(files, logger).run()}
    return RepairRun(files, llm, logger, use_batch=use_batch).run(
        only=None if only is None else set(only), limit=limit, estimate=estimate, apply=apply)


def positive_int(value: str) -> int:
    """``--limit``: a whole number of at least 1."""

    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError(f"must be 1 or more, not {number}")
    return number


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Repair the claims from their conversations: keep, rewrite or drop each "
                    "claim (one model call per conversation), then apply the answers to "
                    "claims_edited.json.")
    parser.add_argument("--only", nargs="+", metavar="THREAD_ID",
                        help="ask about these conversations only; every other answer stays. The "
                             "apply that follows (unless --no-apply) applies EVERY stored answer, "
                             "not only these conversations'")
    parser.add_argument("--limit", type=positive_int, metavar="N",
                        help="ask about the first N conversations that are due (N >= 1)")
    parser.add_argument("--sync", action="store_true", help="sync API instead of the batch API")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--estimate", action="store_true",
                         help="count the calls, tokens and price a run would make; no model "
                              "call, nothing written")
    actions.add_argument("--no-apply", action="store_true",
                         help="store the answers without applying them")
    actions.add_argument("--apply", action="store_true",
                         help="apply the stored answers only; no model call")
    args = parser.parse_args(argv)
    run(use_batch=not args.sync, only=args.only, limit=args.limit, estimate=args.estimate,
        apply=not args.no_apply, apply_only=args.apply)


if __name__ == "__main__":
    main()
