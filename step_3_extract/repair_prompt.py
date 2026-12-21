"""What the claim repair sends to the model and the JSON it asks back (schema-enforced).

One call reads one conversation, rendered the way step 3 renders it (numbered messages,
speaker aliases: ``ThreadClaims``), and some of its claims, each as
``C<k> [stance: ...; names: ...; messages: ...]: <text>``. The answer gives, for every claim
shown, a ``verdict`` (``keep`` / ``rewrite`` / ``drop``), the ``faults`` it has (the kinds of
``FAULTS``, each named in the system prompt with what to do about it: the owner's demand), the
new ``text`` and ``entities`` of a rewrite, and a short English ``note``.

``parse_answer`` checks an answer against its request: every claim shown answered exactly once,
known verdicts and faults, a rewrite with a text. A misfit is a ``problem`` (English) and the
answer applies to nothing.

The names rule is written anew for the repair (the owner, task 90: step 3's prompt was "too
protective to privacy" and left the providers censored): a provider is always named, also a
group member who offers a service; only private people stay unnamed.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from step_3_extract.prompt import CONVERSATION_FORMAT, STANCES
from step_3_extract.scrub import FORBIDDEN_TERM_INSTRUCTION, REDACTION_MARK
from utils.config import section
from utils.threads_io import RENDER_CONFIG

REPAIR_CONFIG = section("repair")
CLAIM_PREFIX = RENDER_CONFIG["existing_claim_prefix"]
_TAGGED_ALIAS = RENDER_CONFIG["alias"].format(n="N")
KEEP, REWRITE, DROP = "keep", "rewrite", "drop"
VERDICTS = (KEEP, REWRITE, DROP)

# kind -> (what to do, what it is). Every kind is named in the system prompt.
FAULTS: dict[str, tuple[str, str]] = {
    "context_missing": (
        REWRITE,
        "The claim leans on something only the conversation says: whose, which, where, for "
        'what, compared with what ("the request", "the document", "the deal", "there", "the '
        'screening", a bare first name). Say it in the claim.',
    ),
    "provider_name_dropped": (
        REWRITE,
        "The conversation names the business, professional, clinic, agency, office, product "
        'or person in a role the claim is about, and the claim says "a lawyer", "the agency" '
        "or leaves it out. The name may sit in the question, a few messages earlier, a tag, a "
        "signature, an e-mail address or a link. Write the fullest name the conversation "
        "gives. When the conversation gives no name, the claim stays unnamed; if it then says "
        'nothing usable ("a member recommended a lawyer"), drop it.',
    ),
    "not_faithful": (
        REWRITE,
        "The claim says something its messages do not: another body, provider, number or "
        "place (for example the national insurance institute where the messages speak of a "
        "health fund), one member's experience turned into a rule, hearsay or a question stated "
        "as fact, a comparison the message does not make; or it is filed under a name it is not "
        "about. Rewrite it to what the messages say, with the right names in the text and in "
        "entities; drop it when nothing true and usable is left.",
    ),
    "dated": (
        DROP,
        "An announcement, a call for volunteers or interviewees, a survey, the date of an "
        "event, a view of prices or exchange rates on one day, a state of things that held only "
        'at that moment. A fact with its date ("in 2024 the fee was ...") is NOT dated: keep '
        "it.",
    ),
    "irrelevant": (
        DROP,
        "About the group itself (its rules, thanks, greetings, requests to talk in private, "
        "who is tagged), off the subject of surrogacy, the journey, the paperwork, the baby and "
        "family life, or a detail of one place in one city (parking near one office, a shop on "
        "one street; a chain found across a country is fine).",
    ),
    "empty": (
        DROP,
        "Nothing a parent could act on or learn from: someone asked, someone answered "
        '"recommended", a bare remark.',
    ),
    "thin": (
        KEEP,
        "Thin but true: general advice, one person's short experience. Keep it as it is: not a "
        "reason to drop, and not a reason to pad the claim.",
    ),
}
_ACTION = {KEEP: "keep", REWRITE: "rewrite", DROP: "drop"}
_FAULT_LIST = "\n".join(
    f"{number}. {kind} -> {_ACTION[action]}. {text}"
    for number, (kind, (action, text)) in enumerate(FAULTS.items(), start=1)
)

REPAIR_SYSTEM = f"""\
You check the claims that were extracted from one conversation of an Israeli WhatsApp group of \
gay men who are having children through surrogacy. The claims are the only source of a Hebrew \
wiki for the community: its pages are written from the claims alone, by a writer who never \
sees the conversation. A claim that leans on its conversation, leaves out a name the \
conversation gives, or says something its messages do not, is of no use or misleads.

How the conversation is shown
{CONVERSATION_FORMAT}

How the claims are shown
- After the conversation, each claim as "{CLAIM_PREFIX}k [stance: <stance>; names: <name> | \
<name>; messages: <n>, <n>]: <text>": its number k, its stance, the names it is filed under, \
the numbers of the messages it rests on, and its text in Hebrew.
- "{REDACTION_MARK}" in a claim's text stands for a contact detail that was removed on purpose. \
Keep the mark where it is and never write the detail in its place.

Your job: for every claim listed, one verdict
- keep: a reader who never saw the conversation can use the claim as it is; or it is thin and \
the conversation has nothing to add.
- rewrite: the claim has a fault that the conversation can fix: write it again.
- drop: the claim should not be in the wiki at all.
- The test between keep and rewrite: read the claim's text alone, as that reader. If he would \
have to guess whose it is, which thing, document, body or provider is meant, where, when or \
what for, and the conversation says it, rewrite. A claim that only someone who knows the \
conversation's subject understands is not good as it is.
- When in doubt between drop and keep: keep.

What can be wrong with a claim, and what to do about it (the fault kinds)
{_FAULT_LIST}

Rules for a rewrite
- Keep what the claim asserts and its stance. What the claim needs in order to stand on its \
own (its subject, whose or which it is, the provider's name, the place, the time) may come \
from anywhere in the conversation. Everything else it says must come from its own messages \
and the messages they answer. Do not pull in a fact that belongs to another claim of the \
conversation, and do not merge claims.
- One or two natural, neutral Hebrew sentences. A sentence that is mostly Hebrew starts with a \
Hebrew word, never with an English name or a number.
- {FORBIDDEN_TERM_INSTRUCTION}

Names
- A provider is named, always, with the fullest name the conversation gives: a business, an \
agency, a clinic, a hospital, a doctor, a lawyer, a travel or insurance agent, a therapist, a \
product or brand, a public office, and a person acting in a role (a clerk or an official at an \
office, a coordinator, a consultant, a courier), also when that person is a member of the \
group who offers a service or is recommended for one. A recommendation or a warning without \
the provider's name is of no use to a reader. The name may be read from a tag, a signature, \
an e-mail address or a link. A name right after "@" is a member the speaker tagged who is \
known to offer a service: a provider. "@{_TAGGED_ALIAS}" is a tagged member who is not known \
as one: named only when the conversation shows him acting as a provider, never by the alias.
- A provider's contact details (a phone, an e-mail address, a website) may be written when the \
conversation gives them and the claim is about how to reach that provider.
- Private people stay unnamed, and only they: a member who tells of his own experience, asks \
or answers ("חבר בקבוצה", "חברים"), a partner, a child, a surrogate, a donor, a relative. No \
names, nicknames, phone numbers or other identifying details of theirs, and never a speaker \
alias.
- When it is unclear whether a named person is a provider or a private person, the role the \
conversation gives decides: someone recommended, hired, consulted or contacted for a service \
is a provider.

Fields of an answer: one entry for every claim listed
- claim: its number k (1 for {CLAIM_PREFIX}1).
- verdict: "keep", "rewrite" or "drop".
- faults: the kinds above that the claim has, by their names; empty for a good claim.
- text: for a rewrite, the claim written again in Hebrew; "" otherwise.
- entities: for a rewrite, the names the rewritten claim is about (providers, organisations, \
countries, cities and places), spelled as the conversation gives them: a wrong name replaced \
or removed, a missing one added; [] otherwise.
- note: one short English sentence on what was wrong; "" for a keep without faults.
"""

SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "claim": {"type": "integer"},
                    "verdict": {"type": "string", "enum": list(VERDICTS)},
                    "faults": {"type": "array", "items": {"type": "string", "enum": list(FAULTS)}},
                    "text": {"type": "string"},
                    "entities": {"type": "array", "items": {"type": "string"}},
                    "note": {"type": "string"},
                },
                "required": ["claim", "verdict", "faults", "text", "entities", "note"],
            },
        },
    },
    "required": ["claims"],
}


def claim_line(number: int, claim: Mapping[str, Any], refs: Sequence[str]) -> str:
    """One claim as the request shows it; ``refs`` are the conversation's message ids in the
    order they are numbered (a message the conversation no longer holds is not listed)."""

    position = {message_id: n for n, message_id in enumerate(refs, start=1)}
    messages = [position[str(m)] for m in claim.get("supporting_message_ids") or []
                if str(m) in position]
    stance = claim.get("stance") if claim.get("stance") in STANCES else "neutral"
    names = " | ".join(claim.get("entities") or []) or "-"
    text = " ".join(str(claim.get("claim_text") or "").split())
    shown = ", ".join(map(str, sorted(messages))) or "-"
    return f"{CLAIM_PREFIX}{number} [stance: {stance}; names: {names}; messages: {shown}]: {text}"


def user_prompt(rendered: str, claims: Sequence[Mapping[str, Any]], refs: Sequence[str]) -> str:
    lines = [claim_line(k, claim, refs) for k, claim in enumerate(claims, start=1)]
    return (f"Conversation:\n{rendered}\n\nClaims ({len(claims)}):\n" + "\n".join(lines)
            + "\n\nJudge every claim listed.")


def _entry_problem(entry: Any, count: int) -> str | None:
    if not isinstance(entry, dict):
        return "an entry is not an object"
    number = entry.get("claim")
    if not isinstance(number, int) or isinstance(number, bool) or not 1 <= number <= count:
        return f"an entry names no claim listed ({number!r})"
    if entry.get("verdict") not in VERDICTS:
        return f"{CLAIM_PREFIX}{number}: unknown verdict {entry.get('verdict')!r}"
    faults = entry.get("faults")
    if not isinstance(faults, list) or not all(f in FAULTS for f in faults):
        return f"{CLAIM_PREFIX}{number}: unknown fault in {faults!r}"
    entities = entry.get("entities")
    if not isinstance(entities, list) or not all(isinstance(e, str) for e in entities):
        return f"{CLAIM_PREFIX}{number}: entities must be a list of strings"
    if not isinstance(entry.get("text"), str) or not isinstance(entry.get("note"), str):
        return f"{CLAIM_PREFIX}{number}: text and note must be strings"
    if entry["verdict"] == REWRITE and not entry["text"].strip():
        return f"{CLAIM_PREFIX}{number}: a rewrite without text"
    return None


def parse_answer(answer: Any, count: int) -> tuple[list[dict[str, Any]], str | None]:
    """The answer's entries in the order of the claims shown (``count`` of them), or
    ``([], problem)`` when it does not fit the request."""

    entries = answer.get("claims") if isinstance(answer, dict) else None
    if not isinstance(entries, list):
        return [], "the answer has no list of claims"
    by_number: dict[int, dict[str, Any]] = {}
    for entry in entries:
        problem = _entry_problem(entry, count)
        if problem:
            return [], problem
        if entry["claim"] in by_number:
            return [], f"{CLAIM_PREFIX}{entry['claim']} is answered twice"
        by_number[entry["claim"]] = entry
    missing = [f"{CLAIM_PREFIX}{k}" for k in range(1, count + 1) if k not in by_number]
    if missing:
        return [], f"no answer for {', '.join(missing)}"
    return [
        {"verdict": e["verdict"], "faults": list(dict.fromkeys(e["faults"])),
         "text": " ".join(e["text"].split()) if e["verdict"] == REWRITE else "",
         "entities": list(e["entities"]) if e["verdict"] == REWRITE else [],
         "note": " ".join(e["note"].split())}
        for e in (by_number[k] for k in range(1, count + 1))
    ], None
