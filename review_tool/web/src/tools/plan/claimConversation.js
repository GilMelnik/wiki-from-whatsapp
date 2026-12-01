// Pure helpers of the claim dialog ("Conversation" on every claim row; no React, so node --test
// can import them). The server's answer is GET /api/plan/claims/<short id>/conversation
// (review_tool/tools/plan/conversation.py): the claim, its row, its conversation block, the
// messages it rests on that the conversation no longer holds, and the other claims step 3
// wrote from the same conversation.
import { countText, formatCount } from "@shell";

export const THREADS_TOOL = "threads";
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

/**
 * What the dialog shows of the conversation: `{kind: "message", message}` items and, between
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
  const first = supporting[0] ?? claim.opposing_message_ids?.[0];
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
