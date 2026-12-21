"""Guarantees enforced in code on every answer of the page writer, never trusted to the model.

``AnswerRules`` says what one answer is checked against: the short ids it may cite, the page's
``main`` claims (which its points must account for), the ids it must cite (the "both sides"
floor: disputed or contradicted claims), the link targets (the plan's pages and labels) and,
for an update, the sentences of the current body (kept text is not held to the statement
rules it may predate). ``problems`` lists what is wrong in words the model can act on (the
writer sends them back in its one second ask, ``step_8_write_pages.second_ask``):
- the body: only the page's claims cited, valid links, every disputed / contradicted claim
  cited, no sentence resting on a withheld claim (``step_5_same_complaint.withhold``; an update
  of a text written before the rule), no heading, list item or sentence that holds Hebrew
  opening with a Latin letter (``step_6_plan.hebrew_first``; one whose opening is in kept text
  is not held to it), no word that holds letters of two alphabets or a digit inside a Hebrew
  word (``page_engine.model.odd_words``; kept sentences are not held to it);
- the points (``page_engine.model.points``): every main claim in exactly one point or left
  out with a reason; no mark on a claim that was left out; every point carried by a statement
  that cites one of its claims (a statement may carry any number of marks);
  a point told in at most ``pages.max_statements_per_point`` statements after the lead (that
  cap is per point kind: a dispute and a change may take more than the default; the items of
  one markdown list count as one statement for each point they tell). The rules of a refined
  section of step 10 (``page_engine.fixes.refine``) hold no such cap (``cap_told`` false): its
  instructions ask for short sentences, so a long sentence split in two is told twice.
The second ask is for what code cannot fix. ``repair`` fixes what code can fix: a sentence that
cites a withheld claim is deleted whole (its statement is never kept without its mark), an
unknown citation is removed, an unknown or malformed link becomes its plain text (``utils.wiki_links``), a front-matter block, a ``#`` heading and
any footnote definition the model wrote are taken out, each list gets an empty line before
and after it (``spaced_lists``), a question that holds Hebrew and opens with a Latin
letter is dropped (the second ask cannot change the questions), ``related`` keeps only planned pages,
the points keep only the page's main claims, each once. A missing citation or an unaccounted
claim cannot be repaired; it is recorded. ``new_problems`` says which problems of a text are
new to it after a change (a fix, a proofreading pass, a section move): a problem whose list
only shrank is not. A page body holds the marks only: step 12 renders the
references from the claims. A mark is ``[^<short id>]``, the short id's prefix from the
``claim_records`` section of ``config.json``; ``any_marks`` lists every ``[^…]`` mark of a body, a
claim's or not (the review site's Editor refuses one the page did not hold).
``strip_definitions`` takes the definitions out of a body stored before that change.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from page_engine.model.inputs import MAIN, PAGES_CONFIG, Record
from page_engine.model.odd_words import odd_words
from page_engine.model.points import Statement, account, citing, retold, tidy, told_cap
from step_3_extract.short_ids import SHORT_ID_PREFIX
from step_6_plan.hebrew_first import fails, latin_first
from utils.markdown import LIST_MARKER
from utils.wiki_links import WikiLink, find_wiki_links, replace_wiki_links

_PREFIX = re.escape(SHORT_ID_PREFIX)
CITATION = re.compile(rf"\[\^({_PREFIX}[0-9a-f]+)\](?!:)")
_ANY_MARK = re.compile(r"\[\^([^\]\s]+)\](?!:)")
_DEFINITION = re.compile(r"^\[\^[^\]\s]+\]:.*(?:\n|$)", re.MULTILINE)
_H1 = re.compile(r"^#(?=\s)", re.MULTILINE)
_HEADING = re.compile(r"^#{1,6}\s", re.MULTILINE)
_PARAGRAPH_END = re.compile(r"\n[ \t]*\n")
_FRONT_MATTER = re.compile(r"\A---\n.*?\n---[ \t]*\n", re.DOTALL)
_MALFORMED = re.compile(r"\[\[(?:[^\[\]\n|]*\|)?([^\[\]\n]+)\]\]")
_RELATION = re.compile(r"[^a-z0-9_]+")
_PLACEHOLDER = "\x00{}\x00"
# A sentence: up to its end mark (not a decimal point) and the citation marks right after it,
# or up to the end of its line.
_SENTENCE = re.compile(r"(?:[^.!?\n]|[.!?](?=\d))+(?:[.!?]+(?:\[\^[^\]\s]+\])*)?")
# A markdown list item: a bullet (-, *, +) or a number (1. or 1)) and a space, at a line's start.
_LIST_ITEM = re.compile(rf"^[ \t]*{LIST_MARKER}\S")
_ITEMS = re.compile(r", |; ")
_QUOTED = 80  # characters of a statement quoted in a problem
# The key of a page's ``language_edits`` record (``step_11_proofread.proofreader``) that holds
# the fingerprints of the sentences that have been through the language editor.
SENTENCES = "sentences"


def cited_ids(body: str) -> list[str]:
    """Short ids cited in ``body``, in order of first citation."""
    return list(dict.fromkeys(CITATION.findall(body)))


def any_marks(body: str) -> list[str]:
    """The ids of every ``[^…]`` mark in ``body``, a claim's or not, in order of first use."""
    return list(dict.fromkeys(_ANY_MARK.findall(body)))


def strip_definitions(body: str) -> str:
    """The body without footnote definition lines (the form the model reads and writes)."""
    return _DEFINITION.sub("", body).rstrip() + "\n"


def sentence_spans(body: str) -> list[tuple[int, int]]:
    """Where each sentence of ``body`` starts and ends, surrounding white space left out
    (``body`` as it is: footnote definitions count as text)."""
    spans = []
    for match in _SENTENCE.finditer(body):
        text = match.group(0)
        start = match.start() + len(text) - len(text.lstrip())
        if text.strip():
            spans.append((start, start + len(text.strip())))
    return spans


def sentences(body: str) -> list[str]:
    """The body's sentences (footnote definitions left out), stripped."""
    body = strip_definitions(body)
    return [body[start:end] for start, end in sentence_spans(body)]


def _lead_end(body: str) -> int:
    """Where the lead of ``body`` (stripped of definitions and leading white space) ends: at
    its first blank line or heading."""
    ends = [match.start() for match in (_HEADING.search(body), _PARAGRAPH_END.search(body)) if match]
    return min(ends, default=len(body))


def lead(body: str) -> str:
    """The body's lead: its first paragraph, the text before the first blank line or heading
    (empty when the body opens with a heading)."""
    body = strip_definitions(body).lstrip()
    return body[:_lead_end(body)]


def _list_spans(body: str) -> list[tuple[int, int]]:
    """Where each markdown list of ``body`` starts and ends: a run of list items with their
    indented continuation lines and the blank lines between them."""
    spans: list[tuple[int, int]] = []
    start, end, offset = None, 0, 0
    for line in body.splitlines(keepends=True):
        if _LIST_ITEM.match(line) or (start is not None and line.strip() and line[0] in " \t"):
            start = offset if start is None else start
            end = offset + len(line)
        elif start is not None and line.strip():
            spans.append((start, end))
            start = None
        offset += len(line)
    if start is not None:
        spans.append((start, end))
    return spans


def spaced_lists(body: str) -> str:
    """``body`` with an empty line before and after each markdown list. Without the one before,
    the site's markdown reads the items as more text of the paragraph above (every item shown
    as a sentence that opens with its "-"); without the one after, it reads the next line as
    more of the last item."""
    for start, end in reversed(_list_spans(body)):
        if body[end:].strip() and not body[end:].startswith("\n"):
            body = f"{body[:end]}\n{body[end:]}"
        if body[:start].strip() and not body[:start].endswith("\n\n"):
            body = f"{body[:start]}\n{body[start:]}"
    return body


def statements(body: str) -> list[Statement]:
    """The body's sentences that cite at least one claim (see ``points.Statement``), each with
    the start of the markdown list it is an item of, if any."""
    body = strip_definitions(body).lstrip()
    lead_end = _lead_end(body)
    lists = _list_spans(body)
    found = []
    for match in _SENTENCE.finditer(body):
        marks = tuple(dict.fromkeys(CITATION.findall(match.group(0))))
        if marks:
            within = next((start for start, end in lists if start <= match.start() < end), None)
            found.append(Statement(match.group(0).strip(), marks, match.start() < lead_end,
                                   within))
    return found


def prose_words(body: str) -> int:
    """Words a reader sees (marks and definitions left out; a link counts as its text)."""
    text = replace_wiki_links(strip_definitions(body), lambda link: link.text or link.target)
    return len(_ANY_MARK.sub("", text).split())


@dataclass(frozen=True)
class AnswerRules:
    """What one answer is checked against (see the module docstring)."""

    page_id: str
    allowed_ids: frozenset[str]
    main_ids: tuple[str, ...]
    required_ids: tuple[str, ...]
    page_targets: frozenset[str]
    label_targets: frozenset[str]
    frozen: frozenset[str] = frozenset()
    withheld: frozenset[str] = frozenset()
    cap_told: bool = True

    def valid_link(self, link: WikiLink) -> bool:
        if link.kind == "label":
            return link.target in self.label_targets
        return link.target in self.page_targets and link.target != self.page_id


def _malformed_spans(body: str) -> list[str]:
    """``[[...]]`` texts that are not wiki links ``utils.wiki_links`` recognises."""
    links = find_wiki_links(body)
    inside = [(link.start, link.end) for link in links]
    return [match.group(0) for match in _MALFORMED.finditer(body)
            if not any(start <= match.start() < end for start, end in inside)]


def uncited_required(body: str, rules: AnswerRules) -> list[str]:
    """Disputed or contradicted claims the body does not cite."""
    cited = set(cited_ids(body))
    return [sid for sid in rules.required_ids if sid not in cited]


def _quote(text: str) -> str:
    return f"«{text[:_QUOTED]}{'…' if len(text) > _QUOTED else ''}»"


def _latin_first(body: str, rules: AnswerRules) -> list[str]:
    """The heading, list item and sentence starts of ``body`` that hold Hebrew and open with a
    Latin letter (``step_6_plan.hebrew_first``), each quoted with its kind; one whose opening
    is in a kept sentence (``rules.frozen``) is not held to the rule."""
    body = strip_definitions(body)
    spans = sentence_spans(body)
    found = [f"{_quote(unit.text)} ({unit.kind})" for unit in latin_first(body)
             if not any(start <= unit.opening < end and body[start:end] in rules.frozen
                        for start, end in spans)]
    if not found:
        return []
    return ["these open with a word in Latin letters though they hold Hebrew; start each with a "
            "Hebrew word that says what the name or term is, and keep the name itself as it is "
            "written: " + "; ".join(dict.fromkeys(found))]


def _body_problems(body: str, rules: AnswerRules) -> list[str]:
    found: list[str] = []
    marks = any_marks(body)
    withheld = [mark for mark in marks if mark in rules.withheld]
    if withheld:
        found.append(f"cites claims that may appear on no page: {', '.join(withheld)}; delete "
                     "every sentence that rests on them, and do not say what they said in any "
                     "other words")
    unknown = [mark for mark in marks if mark not in rules.allowed_ids and mark not in rules.withheld]
    if unknown:
        found.append(f"cites ids that are not claims of this page: {', '.join(unknown)}; "
                     "mark only ids from <claims>")
    bad_links = [f"[[{'label:' if link.kind == 'label' else ''}{link.target}|...]]"
                 for link in find_wiki_links(body) if not rules.valid_link(link)]
    if bad_links:
        found.append(f"links to targets that are not in <catalogue> (or to this page itself): "
                     f"{', '.join(dict.fromkeys(bad_links))}")
    malformed = _malformed_spans(body)
    if malformed:
        found.append(f"malformed links (anchors or other syntax): {', '.join(malformed[:10])}; "
                     "write [[page_id|text]] or [[label:label_id|text]]")
    uncited = uncited_required(body, rules)
    if uncited:
        found.append("these claims are disputed or contradicted but not cited; present both "
                     f"sides and cite them: {', '.join(uncited)}")
    return found + _latin_first(body, rules) + _odd_words(body, rules)


def _odd_words(body: str, rules: AnswerRules) -> list[str]:
    """The words of ``body`` that hold letters of two alphabets or a digit inside a Hebrew word
    (``page_engine.model.odd_words``); a word of a kept sentence (``rules.frozen``) is not
    held to the rule."""
    body = strip_definitions(body)
    new = "\n".join(body[start:end] for start, end in sentence_spans(body)
                    if body[start:end] not in rules.frozen)
    found = odd_words(new)
    if not found:
        return []
    return ["these words hold letters of two alphabets, or a digit inside a Hebrew word; write "
            "each as the word it is meant to be, in one alphabet: " + ", ".join(found)]


def _point_problems(answer: Mapping[str, Any], rules: AnswerRules) -> list[str]:
    points, left_out, body = answer["points"], answer["left_out"], answer["body"]
    found = account(points, left_out, rules.main_ids).problems()
    stated = statements(body)
    cited = set(cited_ids(body))
    marked = [entry["claim"] for entry in left_out if entry["claim"] in cited]
    if marked:
        found.append("the body cites claims listed in left_out; put each in the point its "
                     f"sentence says, or take its mark out: {', '.join(marked)}")
    uncarried = [f"{_quote(p['statement'])} ({', '.join(p['claims'])})"
                 for p in points if p["claims"] and not citing(p, stated)]
    if uncarried:
        found.append("these points are carried by no statement; say each in the article, citing "
                     "one or more of its claims (or fold it into the point it belongs to): "
                     + "; ".join(uncarried))
    told = retold(points, stated, rules.frozen) if rules.cap_told else []
    for cap in dict.fromkeys(told_cap(p["kind"]) for p, _ in told):
        found.append(f"these points are told in more than {cap} statements after the lead; "
                     "say each point once, and after it only what adds something: "
                     + "; ".join(f"{_quote(p['statement'])} ({count} statements)"
                                 for p, count in told if told_cap(p["kind"]) == cap))
    return found


def problems(answer: Mapping[str, Any], rules: AnswerRules) -> list[str]:
    """What is wrong with ``answer`` (empty list = it passes every check)."""
    body = answer["body"]
    if not body.strip():
        return ["the body is empty: return the whole article"]
    return _body_problems(body, rules) + _point_problems(answer, rules)


def _head_and_items(problem: str) -> tuple[str, set[str]]:
    head, _, rest = problem.partition(": ")
    return head, set(_ITEMS.split(rest))


def new_problems(before: Collection[str], after: Sequence[str]) -> list[str]:
    """The problems of ``after`` that were not there before: neither the same text nor a
    problem of the same kind (the text up to its first ": ") whose items (split at ", " and
    "; ") were all there already."""
    heads = [_head_and_items(problem) for problem in before]
    found = []
    for problem in after:
        if problem in before:
            continue
        head, items = _head_and_items(problem)
        if not any(head == old_head and items <= old_items for old_head, old_items in heads):
            found.append(problem)
    return found


def _clean_links(body: str, rules: AnswerRules, repairs: list[str]) -> str:
    def resolve(link: WikiLink) -> str | None:
        if rules.valid_link(link):
            return _markup(link)
        repairs.append(f"unlinked {link.kind} {link.target}")
        return None

    body = replace_wiki_links(body, resolve)
    links = find_wiki_links(body)
    kept = [body[link.start:link.end] for link in links]
    protected = body
    for index, link in reversed(list(enumerate(links))):
        protected = protected[:link.start] + _PLACEHOLDER.format(index) + protected[link.end:]

    def plain(match: re.Match[str]) -> str:
        repairs.append(f"unlinked malformed {match.group(0)}")
        return match.group(1)

    protected = _MALFORMED.sub(plain, protected)
    for index, text in enumerate(kept):
        protected = protected.replace(_PLACEHOLDER.format(index), text)
    return protected


def _markup(link: WikiLink) -> str:
    prefix = "label:" if link.kind == "label" else ""
    return f"[[{prefix}{link.target}|{link.text}]]" if link.text else f"[[{prefix}{link.target}]]"


def plain(text: str, visible: Callable[[WikiLink], str | None] = lambda link: None) -> str:
    """``text`` with no marks and no links, white space normalised (a question, the summary):
    each link becomes ``visible(link)``, by default its own text (else its target)."""
    text = _ANY_MARK.sub("", replace_wiki_links(text, visible))
    return " ".join(text.split())


def _related(raw: Sequence[Mapping[str, Any]], rules: AnswerRules) -> list[dict[str, str]]:
    related: dict[str, str] = {}
    for entry in raw:
        slug = str(entry.get("page_id") or entry.get("slug") or "").strip()
        if slug in rules.page_targets and slug != rules.page_id and slug not in related:
            relation = _RELATION.sub("_", str(entry.get("relation") or "").lower()).strip("_")
            if not relation or not relation[0].isalpha():
                relation = PAGES_CONFIG["default_relation"]
            related[slug] = relation
    return [{"slug": slug, "relation": relation} for slug, relation in related.items()]


def without_withheld(body: str, withheld: Collection[str]) -> tuple[str, list[list[str]]]:
    """``body`` without every sentence that cites a withheld claim (deleted whole: its statement
    is never kept without its mark), and the withheld claims each deleted sentence cited."""
    dropped: list[list[str]] = []

    def drop(match: re.Match[str]) -> str:
        cited = sorted(set(withheld).intersection(_ANY_MARK.findall(match.group(0))))
        if not cited:
            return match.group(0)
        dropped.append(cited)
        return ""

    return _SENTENCE.sub(drop, body), dropped


def repair(answer: Mapping[str, Any], rules: AnswerRules) -> tuple[dict[str, Any], list[str]]:
    """``answer`` with everything code can fix fixed, and what was changed.

    The returned ``related`` uses the C9 form ``[{slug, relation}]``."""
    repairs: list[str] = []
    body = answer["body"]
    if _FRONT_MATTER.match(body):
        body = _FRONT_MATTER.sub("", body, count=1)
        repairs.append("removed a front-matter block")
    if _DEFINITION.search(body):
        body = _DEFINITION.sub("", body)
        repairs.append("removed footnote definitions written by the model")
    if _H1.search(body):
        body = _H1.sub("##", body)
        repairs.append("turned '#' headings into '##'")

    def keep_mark(match: re.Match[str]) -> str:
        if match.group(1) in rules.allowed_ids:
            return match.group(0)
        repairs.append(f"removed citation {match.group(1)}")
        return ""

    body, dropped = without_withheld(body, rules.withheld)
    repairs += [f"deleted a sentence resting on withheld claim(s) {', '.join(cited)}"
                for cited in dropped]
    body = _ANY_MARK.sub(keep_mark, body)
    body = _clean_links(body, rules, repairs)
    if spaced_lists(body) != body:
        body = spaced_lists(body)
        repairs.append("put an empty line around a list")
    tidied = tidy(answer["points"], answer["left_out"], rules.main_ids)
    if tidied.dropped:
        repairs.append(f"took out of the points ids that are not main claims or were listed "
                       f"again: {', '.join(dict.fromkeys(tidied.dropped))}")
    questions = [q for q in (plain(q) for q in answer.get("questions") or []) if q]
    repairs += [f"dropped a question that opens with a word in Latin letters: {_quote(q)}"
                for q in questions if fails(q)]
    fixed = {
        "points": tidied.points,
        "left_out": tidied.left_out,
        "body": body.strip() + "\n",
        "questions": [q for q in questions if not fails(q)],
        "related": _related(answer.get("related") or [], rules),
    }
    return fixed, repairs


def rules_for(page_id: str, records: Sequence[Record], plan: Mapping[str, Any], *,
              required: Collection[str], frozen: Collection[str] = (),
              withheld: Collection[str] = (), cap_told: bool = True) -> AnswerRules:
    """The rules of one answer about ``records`` (the page's claims now); ``frozen``: the
    sentences of the current body when updating; ``withheld``: the claims no page may rest
    on; ``cap_told``: whether a point may be told in at most ``points.told_cap`` statements
    after the lead."""
    return AnswerRules(
        page_id=page_id,
        allowed_ids=frozenset(record["id"] for record in records),
        main_ids=tuple(record["id"] for record in records if record["role"] == MAIN),
        required_ids=tuple(required),
        page_targets=frozenset(plan["pages"]),
        label_targets=frozenset(plan["labels"]),
        frozen=frozenset(frozen),
        withheld=frozenset(withheld),
        cap_told=cap_told,
    )
