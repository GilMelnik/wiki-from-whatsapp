// Pure helpers of one claim in its conversation (no React), shared by every tool that shows it:
// the Plan tool's claim dialog and the Claims tool. The server's answer is
// GET /api/<plan | claims>/claims/<short id>/conversation (review_tool/tools/plan/conversation.py):
// the claim, its row, its conversation block, the messages it rests on that the conversation
// no longer holds, and the other claims step 3 wrote from the same conversation; for a claim
// whose wording changed, `claim.correction` (by hand or by the claim repair); for a claim the
// repair dropped, `claim.dropped`.
import { countText } from "./planText.js";
import { formatCount } from "./format.js";

// The Conversations tool, where a claim's conversation opens (`?thread=<id>`) at the first
// message the claim rests on (`&message=<id>`), with all of those marked (`&marked=<id>,<id>`).
export const CONVERSATIONS_TOOL = "threads";
export const RESTS_ON_LABEL = "the claim rests on this";
export const OPPOSES_LABEL = "this opposes the claim";

export const conversationPath = (shortId) => `/claims/${encodeURIComponent(shortId)}/conversation`;

/** The ids of the messages the claim rests on and of those that oppose it, as Sets. */
export function evidenceOf(claim) {
  return {
    supporting: new Set(claim?.supporting_message_ids ?? []),
    opposing: new Set(claim?.opposing_message_ids ?? []),
  };
}

/** The mark a message of the conversation carries, or null. */
export function markOf(evidence, messageId) {
  if (evidence.supporting.has(messageId)) return RESTS_ON_LABEL;
  if (evidence.opposing.has(messageId)) return OPPOSES_LABEL;
  return null;
}

/** The message a view of the claim opens on: the first it rests on, else the first that
 * opposes it; null when it names none. */
export function firstMessageOf(claim) {
  return claim?.supporting_message_ids?.[0] ?? claim?.opposing_message_ids?.[0] ?? null;
}

/**
 * What a view shows of the conversation: `{kind: "message", message}` items and, between
 * them, `{kind: "gap", count}` for messages left out. A conversation longer than
 * `excerpt.long_messages` opens on the messages the claim rests on (and those that oppose
 * it) with `excerpt.around_messages` before and after each; `all` shows every message, and so
 * does a conversation that holds none of the claim's messages.
 */
export function excerptItems(messages, evidence, excerpt, all = false) {
  const marked = messages.flatMap((message, index) => (markOf(evidence, message.id) ? [index] : []));
  const whole = all || messages.length <= excerpt.long_messages || marked.length === 0;
  const around = excerpt.around_messages;
  const shown = (index) => whole || marked.some((at) => Math.abs(at - index) <= around);
  const items = [];
  let skipped = 0;
  messages.forEach((message, index) => {
    if (!shown(index)) {
      skipped += 1;
      return;
    }
    if (skipped) items.push({ kind: "gap", count: skipped });
    skipped = 0;
    items.push({ kind: "message", message });
  });
  if (skipped) items.push({ kind: "gap", count: skipped });
  return items;
}

/** The words of a gap: "12 messages of this conversation not shown". */
export function gapText(count) {
  return `${countText(count, "message", formatCount)} of this conversation not shown`;
}

/** Where a claim is now: "On no page", "Not assigned yet", or the page ids (primary first). */
export function placement(row) {
  if (!row?.record) return { text: "Not assigned yet", pages: [] };
  const pages = row.pages ?? [];
  return pages.length === 0 ? { text: "On no page", pages } : { text: null, pages };
}

/**
 * The link into the Conversations tool (a new tab): the conversation, opened at the first
 * message the claim rests on (else the first that opposes it), with the messages it rests on
 * marked there.
 */
export function conversationLink(claim) {
  const supporting = claim.supporting_message_ids ?? [];
  const first = firstMessageOf(claim);
  const params = { thread: claim.thread_id };
  if (first) params.message = first;
  if (supporting.length > 0) params.marked = supporting.join(",");
  return params;
}

/** The note on the claim's messages the conversation no longer holds, or null. */
export function elsewhereText(elsewhere) {
  if (!elsewhere?.length) return null;
  const moved = elsewhere.filter((item) => item.thread_id).length;
  const gone = elsewhere.length - moved;
  const parts = [];
  if (moved) parts.push(`${countText(moved, "is", formatCount, "are")} in another conversation now`);
  if (gone) parts.push(`${countText(gone, "is", formatCount, "are")} in no conversation`);
  const total = countText(elsewhere.length, "message", formatCount);
  return `${total} of this claim ${elsewhere.length === 1 ? "is" : "are"} not in this conversation: ${parts.join(", ")}. The split was changed after step 3 wrote the claim.`;
}

/** Whether the claim's wording is the claim repair's rewrite (not a hand correction). */
export function isRepair(correction) {
  return correction?.by === "repair";
}

/** The first words over the wording before: who changed the claim, and when. */
export function changedText(correction, when) {
  if (isRepair(correction)) return `Rewritten by the claim repair on ${when}.`;
  if (correction?.after_repair) return `Corrected by hand on ${when}, over the claim repair's rewrite.`;
  return `Corrected by hand on ${when}.`;
}

// The fault kinds of the claim repair's prompt (step_3_extract/repair_prompt.py), in its order.
export const FAULT_LABELS = {
  context_missing: "Context missing",
  provider_name_dropped: "Provider's name dropped",
  not_faithful: "Not faithful",
  dated: "Dated",
  irrelevant: "Irrelevant",
  empty: "Empty",
  thin: "Thin but true",
};

/** The words of a fault kind (an unknown one as it is). */
export function faultLabel(kind) {
  return FAULT_LABELS[kind] ?? kind;
}
