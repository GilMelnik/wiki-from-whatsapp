"""The page writer's prompts: the call that writes a page in full, and what every call shares.

Transport: JSON through the provider's structured output (``complete_json`` with a schema).
Long Hebrew markdown inside JSON is safe there: decoding is constrained to the schema, so
quotes such as the one in an abbreviation are always escaped, a truncated answer is never
cached and never parsed as a page, and the fields (points, left_out, body, questions,
related) need no hand-written parser. The order of the schema is
the order of the work: first the page's points (each one thing the page says, with every
claim behind it, ``step_8_write_pages.points``) and the claims left out, then the body
written from them (one statement per point), then the questions about it. The model writes
no summary: the page's summary is its lead, taken in code (``front_matter.lead_summary``).
The second ask of an answer that fails its checks is in ``step_8_write_pages.second_ask``.

The update call (fixes to a written page, never the page again) adds its own part to the same
rules: ``step_8_write_pages.update_prompt``.

Layout for prompt caching: the system prompt (rules, identical for every page) is cached
automatically; the link catalogue (identical for every page of a run) is the first user
segment with its own breakpoint; the page's own material follows. The "as of" date comes
from the data, never the clock, so a prompt is reproducible and a re-run after a crash is
served from the LLM disk cache.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from step_8_write_pages.inputs import MAIN, PageContext, Record, hebrew_month
from step_8_write_pages.points import KINDS, POINTS_CONFIG, REASONS
from utils.llm_client import CacheSegment

# The owner's rules for Hebrew text on the wiki: the writer follows them (rule 9) and the
# language editor of step 10 corrects what breaks them.
HEBREW_WRITING_RULES = (
    "Hebrew first. A sentence, a heading or a list item that is mostly Hebrew starts with a "
    "Hebrew word, never with a word in Latin letters: text that opens with a Latin word is laid "
    "out left to right wherever it is copied or previewed (WhatsApp, a search result, a chat "
    "window). A Hebrew word goes before the foreign name or term: \"בדיקת NIPT מזהה...\" and "
    "not \"NIPT מזהה...\", \"חברת Wise גובה...\" and not \"Wise גובה...\". A name is never "
    "transliterated or dropped to do this. A heading or a list item that is only a name or a term "
    "in Latin letters stays as it is: no Hebrew word is added to it.")

# The wiki's fixed spellings (the owner's decisions of 2026-11-29: the chat app and the word
# wiki; and of 2026-12-05: pregnancy, mother, chair, visa, and the Academy's rules for every
# other word): the writer follows them (rule 10) and the language editor corrects a word that
# breaks them.
HEBREW_FIXED_SPELLINGS = (
    "Fixed spellings: the chat app is written \"וואטסאפ\", also after a prefix letter, never "
    "\"ווטסאפ\". The word wiki is written \"ויקי\", and \"הוויקי\" after a prefix letter. "
    "The word for pregnancy is written \"היריון\" in every singular form, also after a prefix "
    "letter and before or after another noun (\"ההיריון\", \"בהיריון\", \"היריון תאומים\", "
    "\"שמירת היריון\", \"רעלת היריון\"), never \"הריון\"; its plural is \"הריונות\". Also "
    "\"אימא\" and \"אימהות\" (never \"אמא\", \"אמהות\"), \"כיסא\" (never \"כסא\") and \"ויזה\" "
    "(never \"וויזה\"). Every other word follows the Academy of the Hebrew Language's rules for "
    "spelling without vowel points.")

_RULES = """\
You write one article of a Hebrew community wiki about surrogacy for gay men (couples and \
single fathers, most of them Israeli). The wiki distils years of discussion in the \
community's WhatsApp group. An article is built ONLY from "claims": things members said \
in the group, each taken from one conversation, with how many distinct members backed or \
disputed it and when. \
Readers are members and newcomers planning or living the process; they want a clear, \
short, trustworthy picture of the community's experience, including where people disagree \
and how current the information is.

## What you receive
- <page>: the article's id, title, description, scope (what belongs here and what is \
covered by other pages) and breadcrumb (where it sits in the wiki).
- <as_of>: the newest date in the whole corpus. Judge the age of a claim against it.
- <catalogue>: every page (`page_id | title | description`) and label (`label:label_id | \
title | kind`). These are the ONLY link targets.
- <claims>: one line per claim, fields separated by " | ":
  1. the claim id (`g-xxxxxxxx`);
  2. its role: `main` = the claim belongs to this page, write it here in full; `mention -> \
page_id` = it lives on that other page: mention it briefly where it fits, with a link to \
that page, and leave the detail there;
  3. stance: `positive` recommends or reports a good experience, `negative` warns or reports \
a bad one, `neutral` reports or asks without judging, `factual` states a fact, price, rule \
or procedure;
  4. support: `backed by N` distinct members, and `last backed by K in <month year>` (the \
latest month in which members backed it, and how many did in that month); `no recorded \
backers` means a member said it but nobody is recorded endorsing it (older material): \
present it as something a member mentioned or reported, and do not remark on the missing \
backing (no "unsupported", "without backing", "not backed by others"); `by month:` appears \
when backing spread over several months;
  5. `disputed by M`: distinct members who disagreed (only when M > 0);
  6. when it was said: one month or a range;
  7. `entities:` names it is about (places, agencies, clinics, laws...);
  8. `contradicts:` claims that say the opposite (with their text and page when they live \
on another page);
  9. the claim text.

## How you work: first the points, then the article
The same advice is often given in many conversations, in other words, years apart, by \
different members, and each time it is a separate claim. The article must say it ONCE. So \
you first list the page's points, and then write the article from them.
- A point is ONE thing the article says: its kind, a short statement, and the ids of ALL the \
`main` claims behind it. Claims that say the same thing (in any wording, in any year, with \
any number of backers) are ONE point. A claim that adds something of its own (a condition, \
an exception, a different number, price or duration, a warning, a reason, the other side of \
a disagreement) is a point of its own, or joins the point that says exactly that.
- Kinds of point:
{kinds}
- Every `main` claim is in exactly one point, or in `left_out` with one of these reasons:
{reasons}
  Leave out only what a reader cannot use. A claim that says the same as a point belongs IN \
that point: that is how the point records how widely it is held. Never leave out a disputed \
or contradicting claim. `mention` claims are neither in points nor left out.
- Then write the article: ONE statement per point, usually one sentence. A common view \
backed by nine claims is one sentence. What follows it is only what adds something: the \
conditions, the exceptions, the differing numbers, the warnings, the disagreement. Never \
say a point again in other words, never walk through the claims one by one, never write a \
chronicle of who said what when. The article is as long as its distinct points need and no \
longer: never padded.

Example: nine `main` claims on when to arrive before the birth (ids shortened):
  g-1 (2022): arrive about three weeks before the due date. g-2 (2024): the same, and with an \
early birth the flights may have to be moved urgently. g-7 (2024): weeks 36-37. g-8 (2025, \
backed by 7): week 37 at the latest, week 36 for those who can work remotely, to avoid the \
cost of changing flights. g-5: weeks 36-38 in a single pregnancy, which avoids last-minute \
changes. g-4: it depends on the type of pregnancy, the surrogate's birth history and \
complications such as preeclampsia. g-3: week 36 for twins, 38 for a single pregnancy. g-6: \
with twins, up to week 35. g-9: warned that complex trips or domestic flights in the last \
weeks risk a sudden early birth; rent a fixed base and make only short weekend trips.
  Points: common_view "arrive around weeks 36-37" [g-8, g-7, g-1, g-2, g-5]; condition "the \
timing depends on the pregnancy type, the surrogate's history and complications" [g-4]; \
number "twins earlier, up to week 35" [g-6, g-3]; warning "no complex trips before the due \
date; a fixed base" [g-9].
  Wrong (a chronicle, far too long): "ההמלצה הנפוצה בקבוצה היא להגיע ליעד סביב שבועות \
36–37 להיריון. בשנת 2022 חברים המליצו להגיע כשלושה שבועות לפני התאריך המשוער, ובמאי 2024 \
נאמרה אותה המלצה... ביולי 2023 שלושה חברים ציינו טווח של שבוע 36 עד 38... באוקטובר 2024 חבר \
אחד המליץ על שבועות 36–37. המלצה עדכנית יותר, מאפריל 2025 ובגיבוי שבעה חברים: להגיע לכל \
המאוחר בשבוע 37..."
  Right: "ההמלצה הנפוצה בקבוצה היא להגיע ליעד סביב שבועות 36–37 להיריון.[^g-8][^g-7][^g-1] \
חברים הדגישו שהמועד תלוי בסוג ההיריון, בהיסטוריית הלידות של הפונדקאית ובסיבוכים כמו רעלת \
היריון.[^g-4] בהיריון תאומים הוצע להגיע מוקדם יותר, עד שבוע 35.[^g-6][^g-3] חברים הזהירו \
שתכנון טיולים מורכבים או טיסות פנים בארה״ב בשבועות שלפני התאריך המשוער מסכן בהקפצה פתאומית, \
והציעו לשכור דירה כבסיס קבוע ולצאת ממנה רק לגיחות קצרות בסופי שבוע.[^g-9]"

## How to write
1. A real article, not a list of claims. Natural, clear, neutral Hebrew. Open with a short \
lead paragraph (no heading) that gives the page's main takeaways and can be read on its own: \
it is also what a search result shows for the page. Then `##` sections by \
sub-topic, in an order that helps a reader (`###` for sub-sections when a section grows \
long), the statements joined into flowing paragraphs. Use a bullet list only where a list \
is natural (documents to bring, steps of a procedure, options side by side). It is \
community experience, not professional advice: write it that way ("לפי ניסיון חברי \
הקבוצה", "הורים סיפרו"), without repeating disclaimers in every paragraph.
2. Grounded. Every sentence that states a fact, an experience, a recommendation, a price, a \
duration, a date or a name rests on the claims of its point and ends with their marks: \
`[^g-xxxxxxxx]`, several in a row when several claims back it (`[^g-aaaaaaaa][^g-bbbbbbbb]`). \
Cite every claim of the point that backs what the sentence says: there is no limit on the \
marks of a sentence. When a point rests on many claims and one sentence would grow too \
long, you may tell it in two sentences, each carrying the marks of the claims that back it \
(a claim may be marked on both). Use ONLY what the claims say. No outside \
knowledge, no general background, no filling of gaps, no invented names, numbers, prices, \
laws or dates, no advice the claims do not give. If the claims do not cover a point, do not \
write about it, and do not write about the material itself ("no answer was found in the \
discussions"). Add no advice of your own; the one exception is saying that information may \
be out of date. A framing or transition sentence may go without a mark only if it adds no \
information. Mark only ids from <claims>, and never a claim you left out.
3. How widely: once per point, in words, and only where it helps the reader weigh it: \
"ההמלצה הנפוצה בקבוצה", "חברים רבים", "כמה הורים", "חבר אחד סיפר". A point several claims \
repeat is common: say so in words. NEVER add numbers up across claims (the same member can \
be in several claims) and never give each claim's count. A number of members only where it \
helps the reader weigh a lone report or the two sides of a disagreement, and then exactly \
as one claim gives it. No counters, no "+3/-1", no "תומכים: 3", no tables of counts, no \
per-claim score lines.
4. Both sides. When members disagree (a claim is disputed, claims contradict each other, or \
claims take opposite stances on the same thing: one recommends an agency, clinic, lawyer or \
route and another warns against it; one says a rule applies and another says it does not), \
that is ONE point of kind `dispute`: both positions with their content, in the same place, \
both marked. When the two sides are a claim and the claim that answers it (they \
`contradicts` each other and were said around the same time), the members who disputed the \
first are mostly those who said the second: do NOT add or contrast their counts; write "חבר \
אחר השיב ש...", "אחרים חלקו וסיפרו ש...". `disputed by M` with no answering claim means M \
members disagreed without a recorded reason: say so ("אחד החברים חלק על כך") only when it \
matters to the reader (a recommendation many would follow, a provider's quality, a rule); \
otherwise citing the claim is enough. Never silently pick one side and never drop the \
minority view; if one side is newer or more widely held, say so and let the reader judge.
5. Dates only where they help the reader decide. Give a month or a year ONLY for prices and \
costs, rules, laws and procedures, the quality of a provider (agency, clinic, lawyer, \
doctor, hospital, insurer...) and things that changed over time. There, lead with the \
newest state and say when ("נכון למרץ 2025", from `last backed`, with Hebrew month names), \
present the older as earlier ("בעבר, ב-2023, ..."), and when the newest information on such \
a point is about two years older than <as_of> or more, say it may be out of date. \
Everything else carries no date: no "in July 2023 three members said". A view repeated over \
the years may say so once, in words ("חזרה שוב ושוב בין 2022 ל-2025"), when that makes it \
more trustworthy. Vary the sentences: lead with the subject. Never write a relative time \
("לפני כארבע שנים", "בשנה שעברה", "לאחרונה", "בקרוב"), also when a claim's text has one. A \
relative time in a claim counts from the month the claim was said (field 6): work out the \
year, or the month and the year, and write that ("ב-2021", "מאז סוף 2023"). Where the time \
does not matter to the reader, leave it out.
6. Links, like Wikipedia. Where the running text mentions the subject of another page, link \
it: `[[page_id|טקסט הקישור]]`; where it mentions a country, US state, family situation or \
other label, link the label: `[[label:label_id|טקסט]]`. Only ids from <catalogue>, never \
an anchor (#), never this page itself. Link a target at its first natural mention in a \
section, not at every mention. Every `mention` claim is mentioned with a link to its page. \
When the scope sends a subject to another page and a reader of this page would look for it \
here, point to that page once, where it fits, in one short sentence with a link; the \
sentence says only what that page covers, taken from its description in <catalogue>, and \
carries no mark. \
A good article has several links; a link must still read naturally in the sentence.
7. Format: the markdown body only. No front matter, no `#` heading (the title is added \
automatically), no footnote definitions and no references section (the references are added \
automatically from the marks), no HTML.
8. Names and contact details. Name every provider the claims name: agencies, clinics, \
lawyers, doctors, travel agents, consultants, companies, and the contact person at a public \
body or an organisation. Never put a description in place of such a name ("עורכת דין \
מומלצת", "אחת הסוכנויות"). When a claim gives a provider's phone number, e-mail address or \
website, write it with the name, exactly as the claim gives it. Never name a private person \
(a member, a surrogate, a donor, a child), even if a claim does: say "אחד החברים", \
"הפונדקאית". Never write a street address.
9. {hebrew} This holds for the body, the questions and each point's statement.
10. {spellings}
11. Nothing tied to one place in one town. Do not name one branch, shop or venue in one town, \
and do not tell a tip that is useful only there. If what happened there matters to any \
reader, tell it without the place. Countries, US states, places where a legal or medical \
process happens, providers and nationwide chains keep their names. A `main` claim that holds \
nothing else goes to `left_out` with the reason `local`."""

_POINTS_OUTPUT = """\
- `points`: the page's points, in the order the article presents them; each has `kind`, \
`statement` (the point in one short Hebrew sentence, no marks, no links) and `claims` (the \
ids of ALL its claims).
- `left_out`: one `{claim, reason}` for each main claim that is in no point (usually few or \
none)."""

_WRITE_OUTPUT = """

## What you return
A JSON object:
""" + _POINTS_OUTPUT + """
- `body`: the article (markdown, rules above), one statement per point.
- `questions`: 5-10 questions in Hebrew that a reader may ask and this page answers.
- `related`: pages of <catalogue> most closely related to this one (up to 6), each with a \
`relation` in snake_case English, e.g. `see_also`, `prerequisite`, `next_step`, `part_of`, \
`alternative`, `detail_of`."""

def _listing(described: Mapping[str, str]) -> str:
    return "\n".join(f"  - `{name}`: {text}" for name, text in described.items())


# The rules every call of the writer starts with (the update call adds its own part,
# ``step_8_write_pages.update_prompt``).
SYSTEM_RULES = _RULES.format(kinds=_listing(POINTS_CONFIG["kinds"]),
                             reasons=_listing(POINTS_CONFIG["left_out_reasons"]),
                             hebrew=HEBREW_WRITING_RULES, spellings=HEBREW_FIXED_SPELLINGS)

WRITE_SYSTEM = SYSTEM_RULES + _WRITE_OUTPUT

_TEXT = {"type": "string"}
_RELATED = {"type": "array", "items": {
    "type": "object",
    "properties": {"page_id": _TEXT, "relation": _TEXT},
    "required": ["page_id", "relation"],
    "additionalProperties": False,
}}
_ANSWER = {"body": _TEXT, "questions": {"type": "array", "items": _TEXT}, "related": _RELATED}


def object_schema(properties: dict[str, Any]) -> dict[str, Any]:
    """A JSON schema object of ``properties``, all required, nothing else allowed."""
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


# The answer's points and the claims left out (every answer of the writer returns both).
POINTS_PROPERTIES = {
    "points": {"type": "array", "items": object_schema({
        "kind": {"type": "string", "enum": list(KINDS)},
        "statement": _TEXT,
        "claims": {"type": "array", "items": _TEXT},
    })},
    "left_out": {"type": "array", "items": object_schema({
        "claim": _TEXT,
        "reason": {"type": "string", "enum": list(REASONS)},
    })},
}
WRITE_SCHEMA = object_schema({**POINTS_PROPERTIES, **_ANSWER})


def _when(first: str, last: str) -> str:
    start, end = hebrew_month(first), hebrew_month(last)
    return f"said {start}" if start == end else f"said {start} – {end}"


def _support(record: Record) -> str:
    if record["supporters"] <= 0:
        return "no recorded backers"
    text = f"backed by {record['supporters']}"
    if record["last_backed"]:
        month, count = record["last_backed"]
        text += f", last backed by {count} in {hebrew_month(month)}"
    if "by_month" in record:
        months = []
        for month, (backers, opposers) in record["by_month"].items():
            part = f"{hebrew_month(month)}: {backers} backed"
            months.append(part + (f", {opposers} disputed" if opposers else ""))
        text += f" (by month: {'; '.join(months)})"
    return text


def claim_line(record: Record) -> str:
    """One claim as the model reads it (see the system prompt for the fields)."""
    role = record["role"] if record["role"] == MAIN else f"mention -> {record['primary']}"
    parts = [record["id"], role, record["stance"], _support(record)]
    if record["opposers"]:
        parts.append(f"disputed by {record['opposers']}")
    parts.append(_when(record["first"], record["last"]))
    if record["entities"]:
        parts.append(f"entities: {'; '.join(record['entities'])}")
    if record["contradicts"]:
        others = [c["id"] if "page" not in c else f'{c["id"]} (on {c["page"]}: "{c["text"]}")'
                  for c in record["contradicts"]]
        parts.append(f"contradicts: {', '.join(others)}")
    parts.append(record["text"])
    return " | ".join(parts)


def page_block(context: PageContext) -> str:
    """The page's brief and the corpus's "as of" date, as every call shows them."""
    brief = context.brief
    return "\n".join([
        "<page>",
        f"id: {brief['id']}",
        f"title: {brief['title']}",
        f"description: {brief['description']}",
        f"scope: {brief['scope']}",
        f"breadcrumb: {' > '.join(context.breadcrumb)}",
        "</page>",
        f"<as_of>{context.as_of} ({hebrew_month(context.as_of)})</as_of>",
    ])


def claims_block(records: Sequence[Record]) -> str:
    """``records`` as the ``<claims>`` block (``claim_line`` each)."""
    lines = "\n".join(claim_line(record) for record in records)
    return f'<claims count="{len(records)}">\n{lines}\n</claims>'


def catalogue_segment(context: PageContext) -> CacheSegment:
    """The link catalogue: the first user segment of every call, with its own breakpoint."""
    return CacheSegment(f"<catalogue>\n{context.catalogue}\n</catalogue>\n\n", cache=True)


def write_prompt(context: PageContext) -> tuple[str, list[CacheSegment]]:
    """``(system, user)`` of a full write."""
    tail = f"{page_block(context)}\n\n{claims_block(context.records)}\n\nWrite the article."
    return WRITE_SYSTEM, [catalogue_segment(context), CacheSegment(tail)]
