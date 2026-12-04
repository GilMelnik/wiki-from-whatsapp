// Pure helpers of the claim dialog's correction ("Conversation" on every claim row; no React,
// so node --test can import them). What the dialog shows of the claim and its conversation is
// shared with the Claims tool (the shell's claimConversation.js); here: for a claim the owner
// corrected, `next_run` of the answer (what the next runs do with it), and the correction form.
// A correction is saved by the Privacy tool's server (POST /api/pii/corrections/<claim id>, the
// claims file's one writer).
import { quote } from "@shell";

export const PRIVACY_TOOL = "pii";

export const correctionPath = (claimId) => `/corrections/${encodeURIComponent(claimId)}`;
export const undoCorrectionPath = (claimId) => `${correctionPath(claimId)}/undo`;
export const restorePath = (claimId) => `${correctionPath(claimId)}/restore`;

/** The names field: one name per line, as step 3 lists them (blank and repeated lines dropped). */
export function namesFromLines(text) {
  return [...new Set(text.split("\n").map((line) => line.trim()).filter(Boolean))];
}

export function linesFromNames(names) {
  return (names ?? []).join("\n");
}

/** Whether the form differs from the claim as it is now (the server refuses a save that does not). */
export function formChanged(claim, text, names) {
  const now = claim.entities ?? [];
  const next = namesFromLines(names);
  return text.trim() !== claim.claim_text || next.length !== now.length || next.some((name, index) => name !== now[index]);
}

const ASSIGNMENT_LINES = {
  asked: "The assignment step (7) asks this claim again at its next run: it reads the new wording.",
  pinned: "You placed this claim by hand, so the assignment step leaves it where you put it.",
  unchanged:
    "The assignment step (7) does not ask this claim again yet: it reads the text and the entities step 4 filed the claim under, and only the names changed. It asks again after the Entities step's next run, if the claim's entities change.",
  no_assignments: "The assignment step (7) has not run yet; it reads the new wording when it runs.",
};

/** What the next runs do with a corrected claim, in plain sentences (`next_run` of the answer). */
export function nextRunLines(nextRun) {
  if (!nextRun) return [];
  const lines = [ASSIGNMENT_LINES[nextRun.assignment]];
  if (nextRun.names_changed && nextRun.entities_pending) {
    lines.push("The entity names changed: the Entities step (4) reads the new names at its next run. Until then the claim still counts under the old ones (“Filed under” above).");
    for (const name of nextRun.lonely_entities ?? []) {
      lines.push(`No other claim is filed under ${quote(name)}: if the new names leave it, the Entities step removes it at its next run, with your edits on it.`);
    }
  } else if (nextRun.names_changed) {
    lines.push("The Entities step (4) has read the new names: “Filed under” above is where the claim counts now.");
  }
  for (const name of nextRun.same_complaint ?? []) {
    lines.push(`The same-complaint check (step 5) has no answer for today's list of negative claims about ${quote(name)}, so nothing of that list is released until its next run asks about it again.`);
  }
  return lines;
}
