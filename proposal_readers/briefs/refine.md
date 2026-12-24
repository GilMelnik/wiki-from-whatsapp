# Reader's brief: checking tightening edits one by one

A model was asked to tighten articles of a Hebrew community wiki (surrogacy for gay men) by
small edits. Each edit replaces an exact piece of the article (OLD) with a shorter one (NEW,
or nothing). The articles were written from CLAIMS, things members said in a WhatsApp group; a
reference mark like `[^g-1a2b3c4d]` at the end of a sentence says which claims it rests on.
You check each edit independently. You are a careful, sceptical reader: your job is to find
what is wrong, not to confirm. Another two readers check the same edits without seeing your
work; an edit is kept only when the readers agree it is sound.

## What you read
- The instructions the model was given, in the message between `<editor_instructions>` and
  `</editor_instructions>`.
  Read them whole first. The wiki's owner wrote the rules in them and wants what they ask for: a
  shorter text that attributes less. The parts "What must not change" and "Leaving a
  claim out" are the ones you hold each edit to.
- The pages, each in the message between `<page id="...">` and `</page>`. A page holds
  `<article>` (the article as it is) and
  `<edits>` (every edit: its id, the model's reason, OLD, NEW, the claims behind its
  marks with their dates and how many members back or oppose each, and the claims its section's
  edits leave out).
- Read each edit in its place in the article, not only in the list of edits: an edit can be wrong
  because of what stands before or after it, and "the article says this elsewhere" must be true.

## The verdict for each edit
- `sound`: the edit does what the rules ask and breaks none of them. These ARE sound, because
  the owner asked for them: "a member in the group said" becomes fewer words while it stays one member's report;
  who said what to whom, an aside, a filler opening or a second example is dropped; two reports
  that say almost the same become one sentence with both marks; an older figure of the SAME
  thing is dropped together with its mark; a pointer to another page is shortened.
- `minor`: defensible, but a reader loses or is slightly misled by something small. Say what.
  Examples: a hedge that
  the claim has is dropped; a practical detail a reader could use is dropped; a link of cause
  ("because") is added that the claim does not state; the Hebrew becomes awkward.
- `fault`: it must not be accepted as it is. The new text says something the claims behind its
  marks do not say; a mark stays on a sentence that no longer tells its claim; a sentence that
  states something is left with no mark; a figure or a report that stays loses its date; a newer figure, or a figure
  of a different thing, is dropped as "older"; a condition, a step, a warning or one side of a
  disagreement is lost; a provider's name or contact detail is lost; one member's report or one
  couple's case becomes a general fact; a statement is moved onto the wrong subject; a claim is
  left out although no other place tells what it says and a reader needs it; broken Hebrew or
  broken markup.
Judge the edit, not the article: a weakness the article had before is not the edit's fault.
When you hesitate between two verdicts, give the stricter one.

## What you write
One answer, in the structured form you are given:
`{"reviews": [{"id": "<edit id>", "verdict": "sound" | "minor" | "fault", "note": "<one or two English sentences; empty for sound>"}], "summary": "<three to six English sentences: what the edits do well, what goes wrong and how often>"}`
with an entry for EVERY edit id of every page in the message (ids look like `page-id:7`).
In notes, refer to claims by their ids and do not quote names of private people. Before you
answer, check that no edit id of the message is missing.
