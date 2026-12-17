"""The Hebrew language edit: the editor's call, and the edits of its answer kept as proposals.

Run by ``step_11_proofread.run`` after the placement check and the owner's moves, on the text
that was never proofread. The stage ``proofread`` (config section ``proofread``: ``enabled``,
``stage``, ``max_output_tokens``) reads one page body as a Hebrew language editor (``SYSTEM``,
``SCHEMA``: the prompt tested on two pages, 2026-11-13, and narrowed on 2026-12-13 with the
owner's own decisions on the first three pages' edits: what to leave alone, what is worth an
edit) and answers with a list of replacements ``{old, new, kind, why}``. Nothing is applied (task 106): code KEEPS the edits of the answer
that pass the rules of ``page_engine.fixes.language`` (``kept_edits``: in the model's order, one
after another, each also made alone on the page as it is; one that fails a rule is dropped and
counted under its reason, the keys of ``dropped``; the page is never failed for it), and the
owner accepts or rejects each kept edit in the review tool's Proofreading tab
(``page_engine.runs.language_store``).

A page's outcome is its PROPOSALS (each kept edit with its ``warning``, ``language.
number_warning``, and ``sentences``: the fingerprints of the sentences its ``old`` stands in)
and its ``language_edits`` record ``{model, applied: [], dropped: {reason: count},
sentences}``, where ``sentences`` holds the fingerprints of every sentence of the body that no
kept edit touches: the text that has been through the editor (``sentence_split``). The
sentences a kept edit touches are pending until the owner decides it; ``applied`` grows with
each edit the owner accepts. When the call gave no usable answer (an API error, a refusal, a
truncated or unparseable answer) the outcome is ``{model, failed}``: the caller stores nothing
for the page, so the next pass sends it again.

TIGHTENING (task 124, ``proofread.tighten.enabled``, off by default): the same call also asks
for tightening edits. The system text is then ``instructions(True)``: ``SYSTEM`` with its one
sentence that forbids changing what the article says scoped to the language edits
(``SCOPED``), followed by ``tighten_rules.txt`` and the kinds of ``proofread.tighten.kinds``;
the schema (``schema(True)``) adds a second list, ``tighten``, of edits of the same form. A job
then carries a ``tighten.Tightening``, and the outcome the page's tightening proposals
(``tighten.Tightened``), with the sentences no kept tightening edit touches in the record's
``tightened``. With the switch off the request and the outcome are what they were. The whole
text can be printed with either value::

    python -c "from step_11_proofread.proofreader import instructions; print(instructions(True))"
"""

from __future__ import annotations

import copy
import logging
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import anthropic

from page_engine.fixes.fix import base_page
from page_engine.fixes.language import (
    LanguageCheck,
    kept_edits,
    page_check,
    read_sentences,
    sentence_prints,
    touched,
)
from page_engine.model.checks import SENTENCES, sentences
from page_engine.model.inputs import PageContext
from page_engine.model.rules import HEBREW_FIXED_SPELLINGS, HEBREW_WRITING_RULES
from page_engine.model.text import current_text
from step_11_proofread.tighten import KINDS, TIGHTENED, Tightened, Tightening
from utils.llm_client import BatchRequest, LLMClient
from utils.llm_client.ask import ask_json
from utils.reconcile import fingerprint

SYSTEM = """You are a senior Hebrew language editor (עורך לשון) at an Israeli publisher. \
You edit one article of a Hebrew community wiki about surrogacy for gay men. The article \
was written by a language model, and it shows: the Hebrew is grammatical but in places it \
reads like a translation from English.

Find the places where a reader would stumble: a mistake, or wording that is plainly \
translated and that an Israeli would not write. Give the replacement. Look for:
- calques: English idioms, collocations or sentence patterns carried word for word into \
Hebrew, where a native writer would say it differently;
- a loanword that is not a term of the field or of the community, where an everyday Hebrew \
word says exactly the same thing ("אספקט" for "היבט"), or one that only repeats what the \
sentence already says;
- wrong or unnatural prepositions, word order, agreement (gender, number, definiteness), \
construct state;
- heavy noun chains, needless passives and bureaucratic phrasing where plain Hebrew is \
shorter and clearer;
- a general word or phrase that stands in for something specific ("ההליך", "התהליך", \
"הנושא", "על כך") where a reader cannot tell what it stands for from its own sentence and \
the one before it, above all in a sentence that sends the reader to another page (kind \
`other`; name the specific thing with words the article already uses for it; when the \
article does not make clear what is meant, leave the sentence as it is);
- a break of this rule of the wiki (kind `other`; reword the opening only): """ + HEBREW_WRITING_RULES + """
- a word that breaks the wiki's fixed spellings (kind `other`; change only that word): """ + HEBREW_FIXED_SPELLINGS + """

Leave these alone. The owner of the wiki went through an earlier round of your edits and \
rejected every edit of these kinds:
- a term that the community or the field uses, also when it is a loanword and a Hebrew word \
exists: "קלירנס", "קליניקה", "הורים בינלאומיים";
- a word whose replacement says something slightly different: "לא קונבנציונליים" is not \
"לא מקובלים", "רספונסיבית" is not "קשובה";
- everyday Hebrew that only a purist would polish, where no reader stumbles: "אין לו את", \
"להוות בעיה", "נפוץ לעשות", "חברים שיתפו מקרה", "קיבל שיחה", "היריון בפונדקאיות";
- an Academy spelling that makes the word read like another word ("איפשר" stays as it is \
written).
The edits the owner accepted fixed a mistake or a phrase that is plainly translated: \
"מסננות החוצה" to "מסננות", "לתכנן המתנה" to "להיערך להמתנה", "הסעיף פוגע בחוק" to \
"הסעיף נוגד את החוק", "לברר מול הסוכנות" to "לברר עם הסוכנות", "לוקח 24 שעות עד ש" to \
"עוברות 24 שעות עד ש". When you are not sure the owner would accept an edit, leave the \
sentence as it is.

Do NOT change what the article says. Keep every fact, number, date, name, hedge and \
attribution ("חברים דיווחו", "נכון ל-2023") exactly. Do not add or remove content, do not \
reorder sentences, do not touch headings unless their Hebrew is wrong or they break one \
of the wiki's two rules above. The text is plain, \
neutral and informative: do not make it literary, chatty or promotional. Leave correct, \
natural Hebrew alone: an edit is only worth making when the result is clearly better.

Markup you must keep byte for byte when it falls inside the text you replace: reference \
marks like [^g-30ee5558], links like [[page-id|shown text]] and [[label:usa|shown text]] \
(you may correct the shown text, never the part before the |).

Answer with a list of edits. For each edit:
- old: the exact text to replace, copied character for character from the article, long \
enough to occur only once (a phrase or a clause, not a whole paragraph);
- new: the replacement;
- kind: one of calque, loanword, grammar, heavy, other;
- why: one short sentence in English."""

SCHEMA = {
    "type": "object",
    "properties": {"edits": {"type": "array", "items": {
        "type": "object",
        "properties": {"old": {"type": "string"}, "new": {"type": "string"},
                       "kind": {"type": "string",
                                "enum": ["calque", "loanword", "grammar", "heavy", "other"]},
                       "why": {"type": "string"}},
        "required": ["old", "new", "kind", "why"], "additionalProperties": False}}},
    "required": ["edits"], "additionalProperties": False}

NO_ANSWER = "no usable answer (the call failed, was refused or was cut off; see the LLM log)"

# With tightening on (task 124): the one sentence of the language part that forbids what
# tightening does, scoped to the language edits, and the tightening part after it.
SCOPED = ("Do NOT change what the article says.",
          "In the language edits, do NOT change what the article says.")
TIGHTEN_RULES = (Path(__file__).parent / "tighten_rules.txt").read_text(encoding="utf-8")


def instructions(tighten: bool) -> str:
    """The system text of a proofreading request: ``SYSTEM`` as it is, or with tightening on,
    ``SYSTEM`` with its one sentence scoped (``SCOPED``) and then the tightening part
    (``tighten_rules.txt`` beside this module, closed by the kinds of ``proofread.tighten.kinds``)."""
    if not tighten:
        return SYSTEM
    kinds = ", ".join(f"`{kind}` ({text})" for kind, text in KINDS.items())
    return (SYSTEM.replace(*SCOPED) + "\n\n" + TIGHTEN_RULES
            + f"- kind: one of {kinds};\n- why: one short sentence in English.")


def schema(tighten: bool) -> dict[str, Any]:
    """The answer schema: ``SCHEMA``, or with tightening on, ``SCHEMA`` with a second list
    ``tighten`` of edits of the same form whose kinds are ``proofread.tighten.kinds``."""
    if not tighten:
        return SCHEMA
    second = copy.deepcopy(SCHEMA["properties"]["edits"])
    second["items"]["properties"]["kind"]["enum"] = list(KINDS)
    return {**SCHEMA, "properties": {**SCHEMA["properties"], "tighten": second},
            "required": ["edits", "tighten"]}


def user_message(body: str) -> str:
    return f"<article>\n{body}\n</article>"


def prompt_chars(body_chars: int, tighten: bool = False) -> int:
    """Characters of the prompt that proofreads a body of ``body_chars`` characters."""
    return len(instructions(tighten)) + len(user_message("")) + body_chars


@dataclass(frozen=True)
class ProofreadJob:
    """One page to proofread: the page as its edits are checked on (``check``: its body,
    points and left-out list, and the rules it is held to, ``rules.frozen``: never edited) and,
    with tightening on, how its tightening edits are judged (``None``: off)."""

    page_id: str
    check: LanguageCheck
    tighten: Tightening | None = None


def proofread_job(page: Mapping[str, Any], context: PageContext, plan: Mapping[str, Any],
                  seen: Collection[str] | None = None) -> ProofreadJob:
    """The job of a stored page (``language.page_check``: its proofread sentences frozen);
    ``seen``: with tightening on, the sentences that have been through tightening
    (``tighten.tightened``; ``None``: off)."""
    tighten = None if seen is None else Tightening(
        base_page(current_text(page), context).page, context, plan, seen)
    return ProofreadJob(context.page_id, page_check(page, context, plan), tighten)


def sentence_split(page: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    """``(proofread, never proofread)``: the sentences of the page's body that have been
    through the editor (by its ``language_edits`` record) and those that never were (a
    sentence an edit still waits on is one of these)."""
    seen = set((page.get("language_edits") or {}).get(SENTENCES) or ())
    done, new = [], []
    for sentence in sentences(page["body_md"]):
        (done if fingerprint(sentence) in seen else new).append(sentence)
    return done, new


@dataclass(frozen=True)
class Proofread:
    """One page's outcome: the edits it proposes and its ``language_edits`` record, and with
    tightening on, its tightening outcome (``tighten.Tightened``)."""

    proposals: list[dict[str, Any]]
    language_edits: dict[str, Any]
    tightened: Tightened | None = None

    @property
    def failed(self) -> bool:
        return "failed" in self.language_edits


class Proofreader:
    """Proofreads the pages of one pass with the ``proofread`` stage client: one batch when
    ``batch`` and the provider has a batch API (half price), else one sync call per page."""

    def __init__(self, llm: LLMClient, logger: logging.Logger, *, batch: bool = True) -> None:
        self.llm = llm
        self.logger = logger
        self.batch = batch

    def run(self, jobs: Sequence[ProofreadJob]) -> dict[str, Proofread]:
        """``{page_id: Proofread}`` for every job."""
        if not jobs:
            return {}
        requests = [BatchRequest(job.page_id, instructions(job.tighten is not None),
                                 user_message(job.check.body), task=f"proofread:{job.page_id}",
                                 response_schema=schema(job.tighten is not None))
                    for job in jobs]
        self.logger.info(f"Proofreading {len(jobs)} pages ({self.llm.model})")
        error = NO_ANSWER
        try:
            answers = ask_json(self.llm, requests, batch=self.batch and self.llm.supports_batch(),
                               logger=self.logger)
        except (anthropic.APIError, RuntimeError, ValueError, OSError) as exc:
            answers, error = {}, repr(exc)
        return {job.page_id: self._outcome(job, answers.get(job.page_id), error) for job in jobs}

    def _outcome(self, job: ProofreadJob, answer: Any, error: str) -> Proofread:
        model = self.llm.model
        lists = ["edits"] if job.tighten is None else ["edits", "tighten"]
        if not isinstance(answer, dict) or not all(isinstance(answer.get(name), list)
                                                   for name in lists):
            why = error if answer is None else (f"the answer has no {' or '.join(lists)} list: "
                                                f"{str(answer)[:200]}")
            self.logger.error(f"proofread:{job.page_id}: {why}; nothing is stored and the page "
                              "is sent again on the next pass")
            return Proofread([], {"model": model, "failed": why})
        kept, dropped = kept_edits(job.check, answer["edits"])
        body = job.check.body
        proposals = [{**edit.edit, "warning": edit.warning,
                      "sentences": sentence_prints(body, touched(body, edit.place.start,
                                                                 edit.place.end))}
                     for edit in kept]
        record = {"model": model, "applied": [], "dropped": dict(dropped),
                  SENTENCES: read_sentences(body, [edit.place for edit in kept])}
        self.logger.info(f"proofread:{job.page_id}: {len(kept)} edits proposed, dropped "
                         f"{dict(dropped)}")
        if job.tighten is None:
            return Proofread(proposals, record)
        found = job.tighten.judged(body, [edit.place for edit in kept], answer["tighten"])
        record[TIGHTENED] = found.read
        self.logger.info(f"proofread:{job.page_id}: tightening: {len(found.proposals)} sections "
                         f"proposed ({sum(1 for item in found.proposals if item['problem'])} "
                         f"cannot be accepted as they are), dropped {dict(found.dropped)}")
        return Proofread(proposals, record, found)
