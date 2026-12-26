# Brief for a reader of proposed fixes

You are an independent reader. You read Hebrew well.

## Background

A pipeline keeps a Hebrew wiki built from a community chat about surrogacy. When something
about a written page changes, an editor model gets the page with what changed and proposes
"fixes": small edits (`old` text -> `new` text). In an update the editor got each page plus the
NEW claims assigned to it, and its fixes tell the new claims on the page. After the wiki's owner
moved sections and paragraphs between pages, by code, the text arrived on its new page exactly
as it was written for the old one; the editor got each page that a move touched, with what
ARRIVED on it and what LEFT it, and its fixes make the page read right around what moved. Marks
like `[^g-1a2b3c4d]` cite claims (things members said). The wiki's owner decides every fix and
worries that fixes add text and dates but little new information. You judge each fix so the
owner can accept the sound ones quickly, and you write a better version where a fix is not sound.

The editor's instructions are in the message between `<editor_instructions>` and
`</editor_instructions>`: the rules for writing the wiki, then the part "Updating an existing
article" with the kinds of fix and the rules for every fix. Read them whole first. They are the
bar you hold every fix to.

## What you read

- `<page_titles>`: every page of the wiki: its id (the part before `|` in a link), its title
  and one line on what it holds. Use it to judge whether a pointer sends the reader to the page
  that holds the subject.
- The pages, each in the message between `<page id="...">` and `</page>`. A page holds:
  - `<article>`: the page's full text as it stands, BEFORE the fixes.
  - `<fixes>`: each proposed fix: the editor's reason, its edits (OLD and NEW), and the
    text of every claim it cites (NEW = arrived with this update; with the month it was said).
  - `<fixes_json>`: the same fixes for a machine: `id`, `edits`, `accounts_for` (the claims
    the fix places), `new_claims_marked`.

## What to do for EACH fix

Read the fix, the claims it cites, and the WHOLE page (the same thing may already be said in
another section). Then decide:

1. `new_information`: `new` (all the added text tells something the page did not say), `partly`
   (part of it repeats the page), `repeat` (the page already says it; a mark was enough), `mark`
   (the fix tells nothing new: it only adds or moves marks, or a mark and a date, deletes a
   repeat or a pointer, or adds a pointer sentence).
2. `verdict`:
   - `sound`: you would accept it as it is. Small imperfections that are not worth an edit are
     still `sound`.
   - `minor`: true to the claims and right in substance, but it should be shorter, drop a
     needless date or a repeated part, keep a detail it dropped, or be placed better.
   - `fault`: it states something the claims do not say, dates an event wrongly, tells a repeat
     as a new sentence, tells one member's word as a fact, leaves a disagreement apart or
     unsaid, loses something only the deleted telling held (a number, a condition, a name, a
     date, a member's reservation), merges two tellings that differ in substance, chooses a
     side in a disagreement, points to the wrong page or to a subject that page does not hold,
     adds a pointer the page does not need, or carries a CODE FLAG.
3. `note`: one or two plain English sentences for the owner: what is good or wrong. No Hebrew.
4. `suggestion`: for every `minor` and `fault`, your own version of the fix, or `null` when the
   only right thing is to reject the fix. For `sound`: `null`.

Be strict and concrete, and fair: say `sound` when it is sound. Do not rewrite for taste.

## How to write a suggestion

A suggestion replaces the editor's whole fix:

```json
{
  "edits": [{"old": "<a piece of the page's <article>, copied exactly>", "new": "<what replaces it>"}],
  "claims": [
    {"claim": "g-aaaaaaaa", "as": "sentence", "statement": "<the point in one short Hebrew sentence, no marks>"},
    {"claim": "g-bbbbbbbb", "as": "mark", "to": "g-cccccccc"},
    {"claim": "g-dddddddd", "as": "left_out", "reason": "<short English reason>"}
  ]
}
```

- `old` must be a piece of the page's CURRENT text, copied exactly with its marks and links,
  and long enough to be in the page exactly once. To add text after a sentence, take that
  sentence with its marks as `old` and give it back followed by your addition as `new`. Usually
  the editor's own `old` pieces are the right ones to start from. Never drop a mark that is in
  `old`. Do not touch text that another fix of the page edits.
- Every claim in the fix's `accounts_for` gets exactly one entry in `claims`:
  `sentence` (it gets text of its own; its mark `[^id]` ends that sentence; give `statement`),
  `mark` (the page already says it: add only `[^id]` to the existing sentence that says it, and
  name in `to` an older claim already marked on that sentence), or `left_out` (it adds nothing
  worth telling; give a reason; its mark must not be in your text).
- A new claim listed in `new_claims_marked` but not in `accounts_for` lives on another page and
  is only mentioned here: keep its mark in your text or leave the mention out; it needs no entry.
- Use only what the claims say, in natural Hebrew, as short as the content allows. Keep the
  page's own terms and spellings.

## What you write

One answer, in the structured form you are given:
`{"reviews": [{"id": "<fix id>", "new_information": "...", "verdict": "...", "note": "...", "suggestion": null | {"edits": [...], "claims": [...]}}], "summary": "<three to six English sentences: what the fixes do well, what goes wrong and how often, and the three fixes that most deserve the owner's eye (ids and a reason of under 15 words each)>"}`
with one entry for EVERY fix of every page in the message. Before you answer, check each
suggestion: every `old` is in the page's `<article>` exactly once, no mark that is in an `old`
is missing from its `new`, and every claim of the fix's `accounts_for` has its entry. No
Hebrew and no claim text in `summary`.
