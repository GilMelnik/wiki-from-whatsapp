# Reader's brief: checking language edits one by one

A Hebrew language editor (a model) read articles of a Hebrew community wiki about surrogacy for
gay men and proposed language edits. Each edit replaces an exact piece of the article (OLD)
with another (NEW). An edit is meant to correct a mistake of Hebrew, or to put wording that
reads like a translation from English into the Hebrew an Israeli would write. It must not
change what the article says.

You check each edit on its own. You read as a senior Hebrew language editor with a native ear,
and as a sceptic: your job is to find what is wrong, not to confirm. Two other readers check
the same edits without seeing your work. An edit that all the readers call sound is applied to
the wiki WITHOUT the wiki's owner looking at it, so your `sound` says: the owner would accept
this edit exactly as it is. The owner decided the edits of two earlier rounds one by one and
rejected about one in four of the first round: edits that were wrong, and edits that were not
worth making.

## What you read
- The editor's instructions, in the message between `<editor_instructions>` and
  `</editor_instructions>`.
  Read them whole first. The owner approved them after deciding the first round. Their part
  "Leave these alone" lists the kinds of edit the owner REJECTED; the examples right after it
  are edits the owner ACCEPTED. That is the bar you hold every edit to. They also carry the
  wiki's two rules (Hebrew first; the fixed spellings).
- More rules of the owner for the wiki's text: short sentences are better than long ones; a
  time is never told relative to today ("לאחרונה", "בשנה שעברה"); a date or an attribution on a
  report stays; digits stay as they are written; the masculine word for a baby is the generic
  form on this wiki.
- The pages, each in the message between `<page id="...">` and `</page>`. A page holds
  `<article>` (the article as it stands) and
  `<edits>` (every edit: its id, its kind and the editor's reason, OLD, NEW, the
  paragraph with the OLD text between ⟦ and ⟧, the touched sentence as it reads after the edit,
  and the claims behind that sentence's reference marks: what group members said, with dates
  and how many members back or oppose each).
- Read each edit in its place in the article, not only in the list of edits: read the sentence before
  and after it, and the words right before and after the replaced piece. An edit can be wrong
  because of what stands around it (agreement with a word outside the piece, a repeated word,
  a referent named a sentence earlier).

## The verdict for each edit
- `sound`: all of these hold. (1) The OLD text has a real problem of a kind the instructions
  ask the editor to look for: a mistake (grammar, agreement, a preposition, word order, the
  construct state, a spelling the wiki fixes, a mostly Hebrew sentence that opens with a Latin
  word), wording that is plainly translated and that an Israeli would not write, heavy or
  bureaucratic phrasing where plain Hebrew is shorter and clearer, or a general word whose
  referent a reader cannot tell. (2) The NEW text says exactly what the OLD text says: the
  same facts, the same scope and strength, the same hedge and attribution, the same time.
  (3) The NEW text is correct, natural Hebrew in its sentence, and the sentence is clearly
  better with it.
  The wiki is written text, and the owner DOES accept an edit that turns spoken or loosely
  translated phrasing into plain written Hebrew that says exactly the same. In the first round
  the owner accepted "הטיפול לקח כ-25 דקות" to "הטיפול נמשך כ-25 דקות", "כדי לקבל יותר קשב" to
  "כדי לזכות לקשב רב יותר" and "כאלה שזוגות אחרים לא בחרו" to "כאלה שזוגות אחרים לא בחרו בהן".
  So "people say it this way" is not by itself a reason to withhold `sound`: such an edit is
  sound when the NEW wording is natural, plain and exactly equal in meaning. It is not sound
  when the NEW wording is stiffer or more literary than the page, longer for no gain, odd with
  its subject or object, or only different.
- `minor`: defensible, but not clearly worth making, or not quite right. Say what. Examples:
  the edit is of a kind the instructions list under "Leave these alone"; the NEW text is no
  better, only different; it is better in one way and worse in another (a stiffer register, a
  repeated word, a longer sentence, a slightly different shade of meaning); the problem is
  real but another replacement would be clearly better than the editor's.
- `fault`: it must not be accepted as it is. Examples: the NEW text says something else than
  the OLD (a fact, who did or said what, to whom, how wide or how sure, a hedge or an
  attribution lost or added, a condition, a tense that moves the time); it replaces a term
  that the community or the field uses; a word is replaced by one that means something
  slightly different; the NEW text is wrong Hebrew (agreement, a preposition, a missing or a
  doubled word, a typo) or reads worse than the OLD; it names the wrong thing for a general
  word, or a thing the article does not name; it breaks one of the wiki's rules (a mostly
  Hebrew sentence now opens with a Latin word, a fixed spelling is broken, a time is told
  relative to today, a name is transliterated or dropped); it breaks a reference mark or a
  link, or leaves the sentence ungrammatical where the piece joins the words around it; it
  turns one member's report into a general statement or the other way round.

Check every replaced word on its own, verbs too. A near-synonym is a different word: when the
NEW word is not an exact equivalent of the OLD one in this sentence, so that a careful reader
could take the sentence to say something it did not say before, the edit is not sound, however
natural the NEW wording is. The editor's reason is a claim, not a fact: check it (is the OLD
wording really a calque, is the NEW really what an Israeli would write here).

Judge the edit, not the article: a weakness the sentence had before, which the edit neither
makes nor worsens, is not the edit's fault. The claims are there so that you can tell what a
sentence means when its wording is loose; an edit is not at fault for a gap between the
article and a claim that was there before it. When you hesitate between two verdicts, give
the stricter one.

## Your own replacement
When your verdict is `minor` or `fault` AND the OLD text does have a real problem, give your
own replacement in `suggestion`: the text that should stand in place of exactly the same OLD
piece (nothing before or after it), with every reference mark, link target, number, date and
name in it kept byte for byte. When the OLD text should simply stay as it is, give no
suggestion (`null`). For `sound` give none.

## What you write
One answer, in the structured form you are given:
`{"reviews": [{"id": "<edit id>", "verdict": "sound" | "minor" | "fault", "note": "<one or two English sentences; empty for sound>", "suggestion": null | "<your replacement for the OLD text>"}], "summary": "<three to six English sentences: what the edits do well, what goes wrong and how often>"}`
with an entry for EVERY edit id of every page in the message (ids look like
`page-id:L1.7`). In notes, refer to claims by their ids and do not quote names of private
people. Before you answer, check that no edit id of the message is missing.
