// Labels and small pure helpers of the Withheld page (no React, so node --test can import them).
import { changedByUpdate, countText, formatCount, quote } from "@shell";

export const TOOL_ID = "withheld";
export const VETOES_KEY = "withheld_vetoes";
export const RUN_COMMAND = "python -m step_5_same_complaint.run";
// The Conversations page, where a claim's conversation opens (`?thread=<id>`) at the first
// message the claim rests on (`&message=<id>`), with all of those marked (`&marked=<id>,<id>`).
export const THREADS_TOOL = "threads";
export const CONVERSATION_LINK_ID = "withheld-conversation-link";

export const RELEASED_VIEW = "released";
export const WITHHELD_VIEW = "withheld";
export const VIEWS = [
  { value: RELEASED_VIEW, label: "Released", key: "r" },
  { value: WITHHELD_VIEW, label: "Still withheld", key: "w" },
];
// How the "Still withheld" view orders its list: by the entity each claim is filed under (the
// most specific thing it names), or as the claims came in the chat.
export const BY_ENTITY = "entity";
export const CHAT_ORDER = "chat";
export const ORDERS = [
  { value: BY_ENTITY, label: "By entity" },
  { value: CHAT_ORDER, label: "Chat order" },
];
// The first row of the Released view's list: the claims released by the owner's hand.
export const BY_YOU_KEY = "by-you";
// Under "Changed by the last update", the row of the claims it changed that are in no released
// group and not released by hand (withheld now: new ones, and the ones withheld again).
export const ELSEWHERE_KEY = "update-elsewhere";

// Why the last update changed a claim (the server's `update`, step_5_same_complaint.changes):
// the shell's badges. A claim that leaves the wiki stands out.
export const UPDATE_BADGES = {
  new: "New",
  released: "Released by the last update",
  withheld_again: { label: "Withheld again by the last update", badge: "badge-amber" },
  withheld: { label: "Withheld by the last update", badge: "badge-amber" },
};

// Where a claim of a released group stands.
export const STATUS = {
  released: { label: "Released by the check", badge: "badge-emerald" },
  kept: { label: "Kept withheld", badge: "badge-amber" },
  by_you: { label: "Released by you", badge: "badge-sky" },
  short: { label: "Still withheld", badge: "badge-rose" },
  published: { label: "Published anyway", badge: "badge-slate" },
};

/** Whether a claim of the Released view is on the pages now (its card's button is then
 * "Withhold again", else "Release"). */
export function publishedNow(claim) {
  return ["released", "by_you", "published"].includes(claim.status);
}

/** Whether a claim can carry the "keep withheld" mark (the rule withholds it). */
export function canKeep(claim) {
  return claim.status !== "published";
}

/** "backed by 1 person" / "backed by 3 people". */
export function peopleText(count) {
  return `backed by ${countText(count, "person", formatCount, "people")}`;
}

/** A group's backing: "3 people back these claims", plus what the owner's marks took away
 * (`subject`: what "these claims" are, for a claim's own group shown under it). */
export function groupPeopleText(group, minSupporters, subject = "these claims") {
  const base = `${countText(group.people, "person", formatCount, "people")} ${group.people === 1 ? "backs" : "back"} ${subject}`;
  const marked = group.people < group.people_unmarked ? ` (${formatCount(group.people_unmarked)} before the claims you kept withheld)` : "";
  const short = group.people < minSupporters ? `: fewer than ${minSupporters}, so nothing is released` : "";
  return `${base}${marked}${short}`;
}

// ------------------------------------------------------------------ a claim's own groups
// (`groups` of a claim shown on its own: every group of the check that holds it, with its OTHER
// claims, shown under it as "Grouped with")

/** The groups of a claim that have another claim to show. */
export function partnerGroups(groups) {
  return (groups ?? []).filter((group) => group.claims.length > 0);
}

/** How many different claims a claim's groups put with it. */
export function partnerCount(groups) {
  return new Set((groups ?? []).flatMap((group) => group.claims.map((claim) => claim.short_id))).size;
}

/** "the claim below" / "the 2 claims below". */
export function claimsBelow(count) {
  return count === 1 ? "the claim below" : `the ${formatCount(count)} claims below`;
}

/** "it grouped it with the claim below, and together they are backed by 3 different people":
 * how `chosen` (the groups that release, or would release, the claim) back it, counted by `key`
 * (`people`: now; `people_unmarked`: without the "keep withheld" marks); `shown`: how many groups
 * the claim shows (more than one: the label says which). */
function groupedWith(chosen, shown, key) {
  if (chosen.length > 1) {
    const least = Math.min(...chosen.map((group) => group[key]));
    return `it grouped it with the claims below in ${formatCount(chosen.length)} groups, and in each group together they are backed by at least ${formatCount(least)} different people`;
  }
  const [group] = chosen;
  const which = shown > 1 ? ` under “${group.label || "(no label)"}”` : "";
  const kept = key === "people" && group.claims.some((claim) => claim.kept);
  return `it grouped it with ${claimsBelow(group.claims.length)}${which}, and ${kept ? "without the ones you kept withheld " : ""}together they are backed by ${formatCount(group[key])} different people`;
}

/** For a claim you kept withheld: what the check would do without the mark (null when no group
 * of it would release it). A group with another claim you kept withheld releases it only
 * without both marks. */
export function keptReleaseText(groups, minSupporters) {
  const shown = partnerGroups(groups);
  const releasing = shown.filter((group) => group.people_unmarked >= minSupporters);
  if (releasing.length === 0) return null;
  const free = releasing.filter((group) => !group.claims.some((claim) => claim.kept));
  const without = free.length > 0 ? "Without the mark" : "Without your “keep withheld” marks on it and on the claims below you kept withheld";
  return `${without}, the check would release it: ${groupedWith(free.length > 0 ? free : releasing, shown.length, "people_unmarked")}.`;
}

/** For a claim the check releases (shown on its own): which group releases it. */
export function checkReleaseText(groups, minSupporters) {
  const shown = partnerGroups(groups);
  const releasing = shown.filter((group) => group.people >= minSupporters);
  if (releasing.length === 0) return "The check releases it.";
  return `The check releases it: ${groupedWith(releasing, shown.length, "people")}.`;
}

/** On a card of the Released view: why a claim backed by fewer people than the rule asks for is
 * released (by `group`, the group the card is shown in, or by another group it is in), or null
 * when the check does not release it. */
export function releasedByGroupText(claim, group, minSupporters) {
  if (claim.status !== "released") return null;
  const own = `On its own it is backed by ${countText(claim.supporter_count, "person", formatCount, "people")}`;
  if (group.people < minSupporters) {
    return `${own}. It is released by another group it is in (about another entity it names), whose claims together are backed by at least ${formatCount(minSupporters)} different people.`;
  }
  const kept = group.claims.some((other) => other.kept);
  return `${own}. It is released because the claims of this group${kept ? " you did not keep withheld" : ""} together are backed by ${formatCount(group.people)} different people (the other claims of the group are on this screen).`;
}

/** Why a claim stays withheld, in a sentence (`groups`: the claim's own groups, shown below it). */
export function whyText(why, minSupporters = 2, groups = []) {
  const partners = partnerCount(groups);
  switch (why) {
    case "kept": {
      const without = keptReleaseText(groups, minSupporters);
      return `You marked it “keep withheld”: the check never releases it.${without ? ` ${without}` : ""}`;
    }
    case "waiting":
      return `The check has no answer yet for a list this claim is in (new or changed claims). Run the check: ${RUN_COMMAND}`;
    case "unusable":
      return "The model's answer about an entity it names was unusable, so nothing of that entity is released.";
    case "short":
      if (partners > 0) {
        return `The check grouped it with the same complaint in ${claimsBelow(partners)}, but without the claims you kept withheld (marked “Kept withheld” below) fewer than ${minSupporters} people back the group.`;
      }
      return `The check grouped it with the same complaint, but without the claims you kept withheld fewer than ${minSupporters} people back the group.`;
    case "same_person":
      if (partners > 0) {
        return `The check found the same complaint in ${claimsBelow(partners)}, but the same member made ${partners === 1 ? "both" : "them all"}: one person who says a thing twice still counts as one, and the rule asks for ${minSupporters} different people.`;
      }
      return `The check found the same complaint in another claim, but the same member made both: one person who says a thing twice still counts as one, and the rule asks for ${minSupporters} different people.`;
    case "unmatched":
      return "The check found no other claim that makes the same complaint.";
    case "alone":
      return "No other member complains about what it names.";
    default:
      return why;
  }
}

/** The short label of a reason, for the list. */
export const WHY_LABELS = {
  kept: "Kept withheld by you",
  waiting: "Waiting for the check",
  unusable: "Answer unusable",
  short: "Too few people",
  same_person: "Same person twice",
  unmatched: "No same complaint",
  alone: "Only complaint",
};

/** The toolbar's counters. */
export function countsText(counts) {
  if (!counts) return "";
  return [
    `${formatCount(counts.withheld)} withheld by the rule`,
    `${formatCount(counts.still_withheld)} withheld now`,
    `${formatCount(counts.released)} released by the check`,
    `${formatCount(counts.released_by_you)} released by you`,
    `${formatCount(counts.kept)} kept withheld by you`,
  ].join(" · ");
}

/** The warning about lists the check has not answered (or answered unusably), or null. A
 * waiting list keeps the groups of its earlier answer in force until the check answers it. */
export function listsWarning(lists) {
  if (!lists) return null;
  const one = (count, single, plural) => (count === 1 ? single : plural);
  const parts = [];
  if (lists.waiting > 0) parts.push(`${countText(lists.waiting, "entity", formatCount, "entities")} ${one(lists.waiting, "waits", "wait")} for the check (run ${RUN_COMMAND}): until it answers, only what ${one(lists.waiting, "its", "their")} earlier answer grouped is released`);
  if (lists.unusable > 0) parts.push(`the answer about ${countText(lists.unusable, "entity", formatCount, "entities")} was unusable: nothing of ${one(lists.unusable, "it", "them")} is released`);
  return parts.length > 0 ? `${parts.join("; ")}.` : null;
}

/** "2024-03" -> "2024-03-15", a date the shell's month format reads (mid-month: no time zone
 * moves it to the month before). */
export function monthDate(month) {
  return month ? `${month}-15` : null;
}

export function keepToast(keep) {
  return keep ? "Kept withheld: the check will not release this claim" : "Mark removed: the check may release this claim again";
}

export function releaseToast(release) {
  return release ? "Released: the pages may use this claim" : "Withheld again: the claim stays off every page";
}

/** Where a claim of the "Still withheld" view stands now: withheld, released by you, or
 * released by the check (after you took your "keep withheld" mark away). */
export function claimState(claim) {
  if (claim.withheld) return "withheld";
  return claim.hand_released ? "by_you" : "released";
}

/** The rows of the "Still withheld" view: the claims withheld now, and the ones released in
 * this view since it was loaded (`releasedHere`), so a card keeps its place under the cursor.
 * Under "Changed by the last update" (`updated`), only the claims it changed, released or not;
 * for a search by short ids (`byId`), every claim found. */
export function shownClaims(items, releasedHere, { updated = false, byId = false } = {}) {
  if (updated) return items.filter(changedByUpdate);
  return byId ? items : items.filter((claim) => claim.withheld || releasedHere.has(claim.short_id));
}

/** An entity of the Released view with only its groups that hold a claim the last update
 * changed (null when it has none). */
function updatedEntity(entity) {
  const groups = entity.groups.filter((group) => group.claims.some(changedByUpdate));
  return groups.length > 0 ? { ...entity, groups } : null;
}

/** The Released view's list: the claims you released by hand first, then the entities. Under
 * "Changed by the last update" (`updated`): the claims it changed that you released by hand, the
 * ones it changed that stay withheld in no group (`elsewhere`), then the entities with a group
 * that holds a changed claim; a row with no claim is left out. */
export function releasedRows(entities, byYou, elsewhere = [], updated = false) {
  if (!updated) return [{ entity_id: BY_YOU_KEY, by_you: byYou }, ...entities];
  const mine = byYou.filter(changedByUpdate);
  return [
    ...(mine.length > 0 ? [{ entity_id: BY_YOU_KEY, by_you: mine }] : []),
    ...(elsewhere.length > 0 ? [{ entity_id: ELSEWHERE_KEY, elsewhere }] : []),
    ...entities.map(updatedEntity).filter(Boolean),
  ];
}

/** The claims by the entity each is filed under: the entity the most claims of the whole chat
 * name first (a country or a public body before a small provider), then by name; the claims of
 * one entity stay in the order they came. */
export function byEntity(claims) {
  return claims
    .map((claim, position) => ({ claim, position }))
    .sort(
      (a, b) =>
        b.claim.filed_under_claims - a.claim.filed_under_claims ||
        a.claim.filed_under.localeCompare(b.claim.filed_under) ||
        a.position - b.position
    )
    .map(({ claim }) => claim);
}

/** The list's heading over each entity's claims: “entity” · 3 withheld · named by 1,464 claims
 * (how many of the listed claims are withheld now, and how many claims of the whole chat name
 * the entity). Returns the heading of a claim, for the list's `sectionOf`. */
export function entitySections(claims, format = formatCount) {
  const withheld = new Map();
  for (const claim of claims) withheld.set(claim.filed_under, (withheld.get(claim.filed_under) ?? 0) + (claim.withheld ? 1 : 0));
  return (claim) =>
    `${quote(claim.filed_under)} · ${format(withheld.get(claim.filed_under))} withheld · named by ${countText(claim.filed_under_claims, "claim", format)}`;
}

/** "No same complaint 232 · Only complaint 32": how many of the claims withheld now stay
 * withheld for each reason, the most common first. */
export function reasonCounts(claims, format = formatCount) {
  const counts = new Map();
  for (const claim of claims) if (claim.withheld) counts.set(claim.why, (counts.get(claim.why) ?? 0) + 1);
  return [...counts]
    .sort((a, b) => b[1] - a[1])
    .map(([why, count]) => `${WHY_LABELS[why] ?? why} ${format(count)}`)
    .join(" · ");
}

/** The claims that are one piece of a message the wiki tells in part: a published claim rests
 * on a message they rest on. */
export function piecesOnly(claims) {
  return claims.filter((claim) => claim.published_siblings > 0);
}

/** What the detail says about such a claim, or null. */
export function piecesNote(claim, format = formatCount) {
  const count = claim.published_siblings ?? 0;
  if (count === 0) return null;
  return `One piece of a longer message: ${countText(count, "published claim", format)} ${count === 1 ? "rests" : "rest"} on the same message. The wiki will tell the rest of what was said there without this piece.`;
}

/** The Conversations page's link parameters for a claim's conversation: opened at the first
 * message the claim rests on, with all of them marked. */
export function conversationParams(claim) {
  const ids = claim.message_ids ?? [];
  return ids.length > 0 ? { thread: claim.thread_id, message: ids[0], marked: ids.join(",") } : { thread: claim.thread_id };
}

/** The selection after the list changed: the same key while listed, else the first. */
export function keepSelection(items, getKey, key) {
  return items.some((item) => getKey(item) === key) ? key : items[0] ? getKey(items[0]) : null;
}

// ------------------------------------------------------------------ the supports of a claim
// (GET /api/withheld/supports: the messages that support or dispute it, and the line that makes
// up "backed by N people")

/** How the people of one side are made up: "1 wrote, 2 reacted 👍" (reactors by emoji). */
function madeOf(wrote, reacted) {
  const parts = [];
  if (wrote > 0) parts.push(`${formatCount(wrote)} wrote`);
  for (const { emoji, people } of reacted ?? []) parts.push(`${formatCount(people)} reacted${emoji ? ` ${emoji}` : ""}`);
  return parts.join(", ");
}

/** "Backed by 2 people: 1 wrote, 1 reacted 👍" — the same number as the card's. A claim only its
 * author backs says so plainly (not "1 wrote", which reads as somebody else). */
export function supportLine(line) {
  if (line.supporters === 1 && line.wrote === 1) return "Backed by 1 person: its author. No one else wrote or reacted in support.";
  const people = countText(line.supporters, "person", formatCount, "people");
  const made = madeOf(line.wrote, line.reacted);
  return `Backed by ${people}${made ? `: ${made}` : ""}`;
}

/** "Disputed by 1 person: 1 wrote", or null when nobody disputes it. */
export function disputeLine(line) {
  if (!line.opposers) return null;
  const made = madeOf(line.opposers_wrote, line.opposers_reacted);
  return `Disputed by ${countText(line.opposers, "person", formatCount, "people")}${made ? `: ${made}` : ""}`;
}

/** The note on messages the conversations no longer hold, or null. */
export function missingNote(missing) {
  if (!missing?.length) return null;
  return `${countText(missing.length, "message")} this claim rests on ${missing.length === 1 ? "is" : "are"} in no conversation now (the split changed after the claim was written); the numbers above still count ${missing.length === 1 ? "it" : "them"}.`;
}

/** The messages a card shows: the first `limit` until "N more" is opened. */
export function shownMessages(messages, limit, open = false) {
  if (open || messages.length <= limit + 1) return { shown: messages, more: 0 };
  return { shown: messages.slice(0, limit), more: messages.length - limit };
}

/** A long chat around cut in the middle: the first and last halves of `cut` messages, and how
 * many are hidden between them (none while `open`, or when it is short enough). */
export function cutMiddle(messages, cut, open = false) {
  if (open || messages.length <= cut + 1) return { head: messages, hidden: 0, tail: [] };
  const half = Math.ceil(cut / 2);
  return { head: messages.slice(0, half), hidden: messages.length - 2 * half, tail: messages.slice(-half) };
}

// A reaction the audit counted for this claim, told apart from the others.
export const REACTION_MARKS = {
  support: { badge: "badge-emerald ring-1 ring-emerald-500", label: "counts", title: "Counted as support for this claim" },
  oppose: { badge: "badge-rose ring-1 ring-rose-500", label: "against", title: "Counted against this claim" },
};

/** The claims shown on their own with the other claims of their groups. */
function withPartners(claims) {
  return claims.flatMap((claim) => [claim, ...(claim.groups ?? []).flatMap((group) => group.claims)]);
}

/** The short ids of the claims the main panel shows, the other claims of their groups included
 * (their supports are fetched together). */
export function shownClaimIds(view, claim, entity) {
  if (view === WITHHELD_VIEW) return claim ? [...new Set(withPartners([claim]).map((item) => item.short_id))] : [];
  if (!entity) return [];
  const claims = entity.groups ? entity.groups.flatMap((group) => group.claims) : withPartners(entity.by_you ?? entity.elsewhere ?? []);
  return [...new Set(claims.map((item) => item.short_id))];
}
