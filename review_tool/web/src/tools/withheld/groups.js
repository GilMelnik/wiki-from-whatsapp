// The Released view, reviewed group by group (the owner's request of 2026-12-14: "I want to
// review the released in groups not in single claims"): its list's rows, and the two-way choice
// each claim of a group the rule withholds gets on the group's screen. Pure helpers (no React,
// so node --test can import them).
import { changedByUpdate, countText, formatCount, quote } from "@shell";
import { BY_YOU_KEY, keepToast, releaseToast } from "./withheld.js";

/** A row's key: a group's `key` (its entity and first claim), or "Released by you". */
export const rowKey = (row) => row.key;

/** The rows of the Released view's list: "Released by you" first, then one row per group, in
 * the server's order (the entity with the most released claims first), each carrying its
 * entity's name and released count for the section headings. Under "Changed by the last update"
 * (`updated`): only the hand releases it changed (the row goes when there is none) and the
 * groups that hold a claim it changed. */
export function releasedRows(entities, byYou, updated = false) {
  const mine = updated ? byYou.filter(changedByUpdate) : byYou;
  const groups = entities.flatMap((entity) =>
    entity.groups.map((group) => ({ ...group, entity_id: entity.entity_id, entity_name: entity.entity_name, entity_released: entity.released }))
  );
  return [
    ...(!updated || mine.length > 0 ? [{ key: BY_YOU_KEY, by_you: mine }] : []),
    ...(updated ? groups.filter((group) => group.claims.some(changedByUpdate)) : groups),
  ];
}

/** The heading over the group rows of one entity: “entity” · 3 released (null for "Released by
 * you", which has none). */
export function releasedSection(row, format = formatCount) {
  if (row.key === BY_YOU_KEY) return null;
  return `${quote(row.entity_name)} · ${format(row.entity_released)} released`;
}

/** A group row's numbers: "3 claims · 2 people", and what the owner's marks took away. */
export function groupFacts(group, format = formatCount) {
  const people = countText(group.people, "person", format, "people");
  const unmarked = group.people < group.people_unmarked ? ` (${format(group.people_unmarked)} without your marks)` : "";
  return `${countText(group.claims.length, "claim", format)} · ${people}${unmarked}`;
}

/** What the owner's marks did in a group: "1 kept withheld by you · 1 released by you", or null. */
export function groupMarksText(group, format = formatCount) {
  const count = (status) => group.claims.filter((claim) => claim.status === status).length;
  const parts = [];
  if (count("kept") > 0) parts.push(`${format(count("kept"))} kept withheld by you`);
  if (count("by_you") > 0) parts.push(`${format(count("by_you"))} released by you`);
  return parts.length > 0 ? parts.join(" · ") : null;
}

/** A group none of whose claims the rule withholds is released now: the owner's marks hold it
 * all back (it stays in the list, so the marks can be undone there). */
export function heldBack(group) {
  return !group.claims.some((claim) => claim.status === "released" || claim.status === "by_you");
}

/** The update badges of a group's claims, once each (for the shell's UpdateBadges). */
export function groupUpdate(group) {
  return { update: [...new Set(group.claims.flatMap((claim) => claim.update ?? []))] };
}

// ------------------------------------------------------------------ the two-way choice

// What each choice writes, through the routes that already set the marks:
// "Withheld" = the "keep withheld" mark (a hand release of the claim is taken away);
// "Released" = the mark taken away, and a hand release when the check would still not release it.
export const CHOICES = [
  { value: "released", label: "Released", route: "release", body: { release: true }, toast: releaseToast(true) },
  { value: "withheld", label: "Withheld", route: "keep", body: { keep: true }, toast: keepToast(true) },
];

/** The choice a claim of a group stands at now: "released", "withheld", or null for a claim the
 * rule does not withhold (nothing to decide). */
export function choiceOf(claim) {
  if (claim.status === "published") return null;
  return claim.status === "released" || claim.status === "by_you" ? "released" : "withheld";
}

/** Why a claim of a group stands where it does, in a sentence. */
export function choiceText(claim, minSupporters, format = formatCount) {
  switch (claim.status) {
    case "released":
      return "Released by the check.";
    case "by_you":
      return "Released by you: the check alone would not release it now.";
    case "kept":
      return "Withheld by you: it stays off every page, and it backs no other claim of this group.";
    case "short":
      return `Withheld: without the claims you kept withheld, fewer than ${format(minSupporters)} different people back this group. Choose “Released” to release it by hand.`;
    default:
      return `Published anyway: ${countText(claim.supporter_count, "person", format, "people")} back it on its own; nothing to decide.`;
  }
}

/** Each claim's status in a group: `{short_id: status}`. */
export function statusesOf(group) {
  return Object.fromEntries(group.claims.map((claim) => [claim.short_id, claim.status]));
}

/** The claims of a group whose status the owner's last choice changed (`before`: the statuses
 * when they chose; `chosen`: the claim they decided, left out). */
export function changedByChoice(before, group, chosen) {
  return new Set(group.claims.filter((claim) => claim.short_id !== chosen && claim.short_id in before && before[claim.short_id] !== claim.status).map((claim) => claim.short_id));
}
