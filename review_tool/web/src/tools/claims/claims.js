// Pure helpers of the Claims page (no React, so node --test can import them). The server's
// answers: GET /api/claims/search (review_tool/tools/claims/search.py) and
// GET /api/claims/claims/<short id>/conversation, the Plan tool's claim dialog answer.
import { countText, formatCount } from "@shell";

export const TOOL_ID = "claims";
// The address of the page: `/claims?q=<search>&claim=<short id>`, so a link to a claim can be
// sent and a reload keeps it.
export const QUERY_PARAM = "q";
export const CLAIM_PARAM = "claim";
export const EMPTY_ADDRESS = { q: "", claim: null };
export const PAGE_SIZE = 50;
export const SEARCH_DEBOUNCE_MS = 350;
// What the answers also follow besides the tool's reads: where step 7 put the claims, and the
// files that decide which claims are withheld from the wiki.
export const WATCH_ALSO = ["assignments", "same_complaint", "withheld_vetoes"];

/** The search and the chosen claim of a page address's query string. */
export function readAddress(search) {
  const params = new URLSearchParams(search);
  return { q: params.get(QUERY_PARAM) ?? "", claim: params.get(CLAIM_PARAM) || null };
}

/** The page address of a search and a chosen claim (empty parts left out). */
export function addressOf({ q, claim }) {
  const params = new URLSearchParams();
  if (q) params.set(QUERY_PARAM, q);
  if (claim) params.set(CLAIM_PARAM, claim);
  const query = params.toString();
  return query ? `/${TOOL_ID}?${query}` : `/${TOOL_ID}`;
}

// Why the last update changed a claim (the server's `update`): it rests on a message it brought.
export const UPDATE_BADGES = { new: "New" };

/** The parameters of one page of a search (`updated`: only the claims of the last update). */
export function searchParams(q, offset, updated = false) {
  return { q: q.trim(), offset: String(offset), limit: String(PAGE_SIZE), ...(updated ? { updated: "true" } : {}) };
}

/**
 * The claim the page shows: the one the address names when it is among the results; else,
 * for a search by ids, the first found; else the only result. A text search with several
 * results waits for a pick (on a phone the list comes first).
 */
export function shownClaim(answer, chosen) {
  const items = answer?.items ?? [];
  if (chosen && items.some((item) => item.short_id === chosen)) return chosen;
  if (items.length === 1 || (answer?.by_id && items.length > 0)) return items[0].short_id;
  return null;
}

/** Whether the page shows the list of results (more than one claim found). */
export function showsList(answer) {
  return (answer?.items?.length ?? 0) > 1 || (answer?.total ?? 0) > (answer?.items?.length ?? 0);
}

/** The words of what the search found: "3 claims found" / "12 claims match" / "No claim matches";
 * with no query under "Changed by the last update": "445 claims of the last update". */
export function resultText(answer) {
  if (!answer?.query) {
    if (!answer?.updated) return "";
    return answer.total === 0 ? "No claim of the last update" : `${countText(answer.total, "claim", formatCount)} of the last update`;
  }
  if (answer.by_id) {
    if (answer.items.length > 0) return `${countText(answer.items.length, "claim", formatCount)} found`;
    return answer.missing.length > 1 ? "No claim has any of these ids" : "No claim has this id";
  }
  if (answer.total === 0) return "No claim matches";
  return `${countText(answer.total, "claim", formatCount)} ${answer.total === 1 ? "matches" : "match"}`;
}

/** The note on the ids no claim has, or null. */
export function missingText(missing) {
  if (!missing?.length) return null;
  const ids = missing.length === 1 ? `the id ${missing[0]}` : `the ids ${missing.join(", ")}`;
  return `No claim has ${ids}: mistyped, or no longer in the claims file.`;
}
