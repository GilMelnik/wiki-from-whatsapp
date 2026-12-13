import { useResource, useStoredState } from "@shell";
import { api } from "./api.js";
import { DONE_FOLD, fixRows, pageAfterDecision, waitingPage } from "./fixes.js";
import { TOOL_ID } from "./outline.js";
import { DETAIL_SCREEN } from "./selection.js";

// One list of proposals of the Outline tool (the Fixes view: FIXES_KIND, fixes.js; the Language
// view: LANGUAGE_KIND, language.js): the list from the server, its rows, the chosen page and
// proposal (remembered in the browser under the kind's keys), and what a row, a decision and
// the pages before and after do. The two views are this same code with their own kind.

/**
 * `kind`: whose proposals; `watch`: the artifact keys whose change reloads the list; `narrow`:
 * a phone (no page is chosen for the owner there); `busy`: a decision on its way (nothing can
 * be chosen); `setScreen(screen)`: the phone's screen; `onDecided()`: after every decision.
 */
export function useProposals(kind, { watch, narrow, busy, setScreen, onDecided }) {
  const resource = useResource(() => api.get(kind.route), [kind.route], { watch });
  const list = resource.data ?? null;
  const [storedPage, setPage] = useStoredState(TOOL_ID, kind.stored.page, null);
  const [itemId, setItemId] = useStoredState(TOOL_ID, kind.stored.item, null);
  const [doneOpen, setDoneOpen] = useStoredState(TOOL_ID, kind.stored.doneOpen, false);
  // On a desktop the first page whose proposals wait shows until the owner chooses one.
  const pageId = storedPage ?? (narrow ? null : waitingPage(list, null, 1));
  const page = (list?.pages ?? []).find((item) => item.page_id === pageId) ?? null;

  const showPage = (id) => {
    if (busy) return;
    setPage(id);
    setItemId(null);
    setScreen(DETAIL_SCREEN);
  };
  const onRow = (key) => {
    if (key === DONE_FOLD) setDoneOpen(!doneOpen);
    else showPage(key);
  };
  const decided = (answer) => {
    resource.setData(answer.list);
    const next = pageAfterDecision(answer.list, pageId);
    if (next !== pageId) {
      setPage(next);
      setItemId(null);
    }
    onDecided();
  };
  const nav = page && {
    previous: waitingPage(list, pageId, -1),
    next: waitingPage(list, pageId, 1),
    onPrevious: () => showPage(waitingPage(list, pageId, -1)),
    onNext: () => showPage(waitingPage(list, pageId, 1)),
  };
  return { kind, resource, list, rows: fixRows(list, doneOpen, kind.waitingSection), pageId, page, itemId, setItemId, showPage, onRow, decided, nav };
}
