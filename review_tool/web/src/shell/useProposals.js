import { DONE_FOLD, fixRows, pageAfterDecision, waitingPage } from "./proposals.js";
import { useStoredState } from "./storage.js";
import { useResource } from "./useResource.js";

// One list of proposals (the Outline's fixes: its FIXES_KIND; the Proofreading tool's language
// edits: its LANGUAGE_KIND): the list from the server, its rows, the chosen page and proposal
// (remembered in the browser under the tool's id and the kind's keys), and what a row, a
// decision and the pages before and after do. Every list of proposals is this same code with
// its own kind.

/**
 * `kind`: whose proposals; `api`: the tool's endpoints (createApi); `toolId`: where the choices
 * are remembered; `watch`: the artifact keys whose change reloads the list; `narrow`: a phone
 * (no page is chosen for the owner there); `busy`: a decision on its way (nothing can be
 * chosen); `onOpen()`: a page was chosen (a phone shows it); `onDecided()`: after every
 * decision (optional).
 */
export function useProposals(kind, { api, toolId, watch, narrow, busy, onOpen, onDecided }) {
  const resource = useResource(() => api.get(kind.route), [kind.route], { watch });
  const list = resource.data ?? null;
  const [storedPage, setPage] = useStoredState(toolId, kind.stored.page, null);
  const [itemId, setItemId] = useStoredState(toolId, kind.stored.item, null);
  const [doneOpen, setDoneOpen] = useStoredState(toolId, kind.stored.doneOpen, false);
  // On a desktop the first page whose proposals wait shows until the owner chooses one.
  const pageId = storedPage ?? (narrow ? null : waitingPage(list, null, 1));
  const page = (list?.pages ?? []).find((item) => item.page_id === pageId) ?? null;

  const showPage = (id) => {
    if (busy) return;
    setPage(id);
    setItemId(null);
    onOpen();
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
    onDecided?.();
  };
  const nav = page && {
    previous: waitingPage(list, pageId, -1),
    next: waitingPage(list, pageId, 1),
    onPrevious: () => showPage(waitingPage(list, pageId, -1)),
    onNext: () => showPage(waitingPage(list, pageId, 1)),
  };
  return { kind, api, toolId, resource, list, rows: fixRows(list, doneOpen, kind.waitingSection), pageId, page, itemId, setItemId, showPage, onRow, decided, nav };
}
