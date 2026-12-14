// "Changed by the last update", the same in every tab: the filter's name, the line that says
// which update it means, and the badges of what the update changed in an item. The server tells
// which update it is (a summary's `last_update: {chat_until}`) and why it changed an item (the
// item's `update`: a list of reasons); the page never works that out itself.
//
//   updateBadges(item, { new: "New", name: "New name" })  ->  [{ reason, label, badge }]

import { formatDate } from "./format.js";

export const UPDATED_FILTER_LABEL = "Changed by the last update";
const UPDATE_BADGE = "badge-sky";

/** Which update "Changed by the last update" means: "The update of the chat until 11 Dec 2026";
 * or, when the server cannot read it, its `problem` ("The last update's list of messages is
 * missing: …"). */
export function lastUpdateText(lastUpdate) {
  if (lastUpdate?.problem) return lastUpdate.problem;
  return lastUpdate?.chat_until ? `The update of the chat until ${formatDate(lastUpdate.chat_until)}` : "No update recorded yet";
}

/** The badges of the item's reasons that `labels` knows (a label, or `{ label, badge }` for a
 * badge of another colour), in the server's order; none when the update did not change it. */
export function updateBadges(item, labels) {
  return (item?.update ?? [])
    .filter((reason) => reason in labels)
    .map((reason) => {
      const known = labels[reason];
      return typeof known === "string" ? { reason, label: known, badge: UPDATE_BADGE } : { reason, badge: UPDATE_BADGE, ...known };
    });
}

/** Whether the last update changed the item (it has a reason). */
export function changedByUpdate(item) {
  return (item?.update ?? []).length > 0;
}
