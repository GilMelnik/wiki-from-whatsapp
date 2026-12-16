import { useMemo, useState } from "react";
import { Bidi, countText, FIXES_ARTIFACT, formatCount, Layout, Panel, PanelState, ProposalsOverview, ProposalsPanel, UpdateFilter, useNarrow, useProposals, useResource, useStoredState, useToast } from "@shell";
import { api } from "./api.js";
import { FIXES_KIND } from "./fixes.js";
import { FixReviews } from "./FixReviews.jsx";
import { REFINE_KIND } from "./refine.js";
import { DecidedSuggestion, MovePanel } from "./MovePanel.jsx";
import { OutlineList } from "./OutlineList.jsx";
import { suggestionCounts, TOOL_ID, updatedCount } from "./outline.js";
import { PageOutline } from "./PageOutline.jsx";
import {
  DETAIL_SCREEN,
  FIXES_VIEW,
  findItem,
  foldOf,
  initialView,
  itemKey,
  LIST_SCREEN,
  nextAfterDecision,
  REFINE_VIEW,
  shownScreen,
  SUGGESTIONS_VIEW,
  suggestionRows,
  toggledFolds,
  updatedSuggestions,
  VIEWS,
  waitingCount,
  waitingNeighbour,
} from "./selection.js";
import { UndoDialog } from "./UndoDialog.jsx";

// The Fixes and Refining views' kinds, with the reviews drawn under each proposal.
const FIXES = { ...FIXES_KIND, FixExtra: FixReviews };
const REFINE = { ...REFINE_KIND, FixExtra: FixReviews };

// Outline: the written wiki as every page's headings, and the suggested moves of its sections
// and paragraphs, built as the Plan tool is: the shared Layout with a list on the left and the
// chosen item alone in the main panel. The list has three views (a switch at its top): the
// suggestions (the default while any waits), by group, the pages, by category, and the fixes
// step 8 or step 9 proposed, by page (the shell's ProposalsPanel: each fix in place on the
// page with the reviews the orchestrator and the readers wrote of it and their versions,
// accepted (as the model wrote it or in a reviewer's version) or rejected one by one, the fixes
// every reviewer called sound accepted at once, the last accept undone; "Needs a look" keeps
// the others; after a decision the next fix that waits is chosen, then the next page whose
// fixes wait). Refining: the sections step 10 shortened, by page, drawn and decided by the same
// code with their own words (refine.js): each section whole as one text with the step's change
// in it, the claims it leaves out with their texts, and its reviews. The
// language edits step 11 proposes have a tool of their own (Proofreading), drawn and decided by
// the same shell code. A suggestion opens its move panel (MovePanel.jsx: what it is, the move's controls filled from
// it, the text where it stands, and the preview of both pages with the changes in colour, then
// "Move", "Dismiss", "Previous", "Next"); after a move or a dismissal the next waiting one
// shows. A page shows its outline (PageOutline.jsx); moving a section or a paragraph from there
// opens the same panel with empty controls. Code does every move (no model, no rewriting);
// "Undo this move" puts the files back exactly as they were before the last move. The view and
// the choice are remembered in the browser. On a phone (the Layout has no narrow form) the
// list and the chosen item are two screens, with a way back.

function LastMove({ move, busy, onUndo, onClose }) {
  return (
    <div className="note note-success m-2 flex shrink-0 flex-wrap items-center justify-between gap-2">
      <span>
        Last move: {move.request.paragraph && <>a paragraph of </>}
        <Bidi className="font-semibold">{move.request.unit.heading}</Bidi>
        {move.request.paragraph && (
          <>
            {" "}as <Bidi className="font-semibold">{move.request.paragraph.heading}</Bidi>
          </>
        )}{" "}
        from <Bidi>{move.title}</Bidi> to <Bidi>{move.target_title}</Bidi>
        {move.cut ? " (cut)" : ""}.
      </span>
      <span className="flex gap-2">
        <button type="button" className="btn btn-sm" disabled={busy} onClick={onUndo}>
          Undo this move
        </button>
        <button type="button" className="btn btn-sm btn-quiet" onClick={onClose}>
          Close
        </button>
      </span>
    </div>
  );
}

/** The main panel of the Suggestions view when no suggestion is chosen. */
function SuggestionsOverview({ suggestions, back, onOpen }) {
  const first = waitingNeighbour(suggestions, null, 1);
  return (
    <Panel title="Suggested moves" subtitle={suggestions?.exists ? suggestionCounts(suggestions.counts) : null} actions={back}>
      <div className="max-w-4xl space-y-4 p-4 text-sm">
        {suggestions?.problem && <p className="note note-danger">{suggestions.problem}</p>}
        {!suggestions?.exists && !suggestions?.problem && <p className="text-slate-500">There is no file of suggested moves; move sections from the Pages view.</p>}
        {suggestions?.exists && !first && <p className="note note-success">No suggestion waits: every one is moved, dismissed or cannot be used.</p>}
        {first && (
          <button type="button" className="btn btn-primary" onClick={() => onOpen(first)}>
            Open the first waiting suggestion
          </button>
        )}
        {(suggestions?.groups ?? []).map((group) => (
          <section key={group.id} className="card space-y-1">
            <p className="font-semibold">
              {group.title} <span className="font-normal text-slate-500">· {formatCount(waitingCount(group))} waiting</span>
            </p>
            <p className="whitespace-pre-line text-slate-600">{group.why}</p>
          </section>
        ))}
      </div>
    </Panel>
  );
}

function OutlineTool({ tool }) {
  const toast = useToast();
  const narrow = useNarrow();
  const outline = useResource(() => api.get("/outline"), [], { watch: tool.reads });
  const data = outline.data;
  const pages = useMemo(() => data?.pages ?? [], [data]);
  const allSuggestions = data?.suggestions ?? null;
  const titles = useMemo(() => Object.fromEntries(pages.map((page) => [page.id, page.title])), [pages]);
  const [storedView, setView] = useStoredState(TOOL_ID, "view", null);
  const [storedKey, setSelectedKey] = useStoredState(TOOL_ID, "item", null);
  const [pageId, setPageId] = useStoredState(TOOL_ID, "page", null);
  const [freeMove, setFreeMove] = useStoredState(TOOL_ID, "freeMove", null);
  const [openFolds, setOpenFolds] = useStoredState(TOOL_ID, "openFolds", []);
  const [screen, setScreen] = useStoredState(TOOL_ID, "screen", LIST_SCREEN);
  const [marks, setMarks] = useStoredState(TOOL_ID, "marksShown", true);
  // Only what the last update asked: its pages, fixes and new suggestions.
  const [updated, setUpdated] = useStoredState(TOOL_ID, "updated", false);
  const only = (listed) => (updated ? updatedSuggestions(listed) : listed);
  const suggestions = only(allSuggestions);
  const [query, setQuery] = useState("");
  const [hiddenMove, setHiddenMove] = useState(null);
  const [undoing, setUndoing] = useState(false);
  // A move or a dismissal on its way: the owner stays where they pressed it until it is done.
  const [busy, setBusy] = useState(false);
  // The fixes file is no read of the tool's (a wiki without it is whole), but a change to it
  // reloads the Fixes list.
  const fixesWatch = useMemo(() => [...tool.reads, FIXES_ARTIFACT], [tool.reads]);
  const proposalOptions = { api, toolId: TOOL_ID, watch: fixesWatch, narrow, busy, onOpen: () => setScreen(DETAIL_SCREEN), onDecided: () => outline.reload() };
  const fixes = useProposals(FIXES, { ...proposalOptions, updated });
  // Step 10 keeps no record of an update's asks: "Changed by the last update" does not apply.
  const refine = useProposals(REFINE, proposalOptions);
  const proposals = { [FIXES_VIEW]: fixes, [REFINE_VIEW]: refine };

  const view = (VIEWS.includes(storedView) ? storedView : null) ?? (data ? initialView(suggestions) : SUGGESTIONS_VIEW);
  // On a desktop the first waiting suggestion shows until the owner chooses one.
  const selectedKey = storedKey ?? (narrow ? null : waitingNeighbour(suggestions, null, 1));
  const entry = findItem(suggestions, selectedKey);
  const lastMove = data?.last_move ?? null;

  const showItem = (key) => {
    if (busy) return;
    setSelectedKey(key);
    setScreen(DETAIL_SCREEN);
  };
  const onSelectRow = (key) => {
    const group = foldOf(key);
    if (group) setOpenFolds(toggledFolds(openFolds, group));
    else showItem(key);
  };
  const onPage = (id) => {
    if (busy) return;
    setPageId(id);
    setFreeMove(null);
    setScreen(DETAIL_SCREEN);
  };
  const onView = (next) => {
    if (!busy) setView(next);
  };
  const openSuggestion = (item) => {
    if (busy) return;
    setView(SUGGESTIONS_VIEW);
    showItem(itemKey(item));
  };
  const onMoved = async () => {
    toast.success("Moved");
    setHiddenMove(null);
    const fresh = await api.get("/outline");
    outline.setData(fresh);
    if (view === SUGGESTIONS_VIEW) setSelectedKey(nextAfterDecision(only(fresh.suggestions), selectedKey));
    else setFreeMove(null);
  };
  const onDecide = async (route, item) => {
    setBusy(true);
    try {
      const fresh = await api.post(`/suggestions/${route}`, { page_id: item.page_id, heading: item.heading, parent: item.parent ?? null, blocks: item.blocks ?? null });
      outline.setData(fresh);
      toast.success(route === "dismiss" ? "Suggestion dismissed" : "Suggestion restored");
      if (route === "dismiss") setSelectedKey(nextAfterDecision(only(fresh.suggestions), itemKey(item)));
    } catch (error) {
      toast.error(error);
    } finally {
      setBusy(false);
    }
  };
  const onUndo = async () => {
    await api.post("/undo", { id: lastMove.id });
    toast.success("Move undone");
    outline.reload();
  };

  const listNames = { [SUGGESTIONS_VIEW]: "Suggestions", [FIXES_VIEW]: FIXES_KIND.tab, [REFINE_VIEW]: REFINE_KIND.tab };
  const toList = narrow ? (
    <button type="button" className="btn btn-sm" onClick={() => setScreen(LIST_SCREEN)}>
      ‹ {listNames[view] ?? "Pages"}
    </button>
  ) : null;
  const nav = entry && {
    previous: waitingNeighbour(suggestions, entry.key, -1),
    next: waitingNeighbour(suggestions, entry.key, 1),
    onPrevious: () => showItem(waitingNeighbour(suggestions, entry.key, -1)),
    onNext: () => showItem(waitingNeighbour(suggestions, entry.key, 1)),
  };
  const shared = { pages, titles, marks, onMoved, busy, onBusy: setBusy };

  let main;
  const page = pages.find((item) => item.id === pageId) ?? null;
  if (!data) {
    main = (
      <Panel title="Outline" actions={toList}>
        <PanelState loading={outline.loading} error={outline.error} onRetry={outline.reload} />
      </Panel>
    );
  }
  else if (proposals[view]) {
    const shownList = proposals[view];
    if (shownList.page) {
      main = (
        <ProposalsPanel
          key={`${view}:${shownList.pageId}`}
          kind={shownList.kind}
          api={api}
          toolId={TOOL_ID}
          pageId={shownList.pageId}
          title={shownList.page.title}
          fixId={shownList.itemId}
          onFix={shownList.setItemId}
          list={shownList.list}
          nav={shownList.nav}
          back={toList}
          busy={busy}
          onBusy={setBusy}
          onDecided={shownList.decided}
          titles={titles}
          marks={marks}
          updated={shownList.updated}
        />
      );
    } else {
      main = <ProposalsOverview shown={shownList} back={toList} />;
    }
  } else if (view === SUGGESTIONS_VIEW) {
    if (!entry) main = <SuggestionsOverview suggestions={suggestions} back={toList} onOpen={showItem} />;
    else if (entry.item.state === "waiting") {
      main = <MovePanel key={entry.key} source={entry.item} suggestion={entry.item} group={entry.group} nav={nav} back={toList} onDismiss={(item) => onDecide("dismiss", item)} {...shared} />;
    } else main = <DecidedSuggestion entry={entry} titles={titles} nav={nav} back={toList} busy={busy} onRestore={(item) => onDecide("restore", item)} />;
  } else if (page && freeMove?.page_id === page.id) {
    const back = (
      <button type="button" className="btn btn-sm" onClick={() => setFreeMove(null)}>
        ‹ The page
      </button>
    );
    const gone = () => {
      setFreeMove(null);
      toast.info("That paragraph is no longer in its section: choose it again on the page.");
    };
    main = <MovePanel key={JSON.stringify(freeMove)} source={freeMove} startBlock={freeMove.paragraph ?? null} onGone={gone} back={back} {...shared} />;
  } else if (page) {
    main = <PageOutline page={page} titles={titles} marks={marks} back={toList} onMove={setFreeMove} onOpen={openSuggestion} />;
  } else {
    main = (
      <Panel title="Pages" actions={toList}>
        <PanelState empty emptyText="Choose a page in the list." />
      </Panel>
    );
  }

  const list = (
    <PanelState loading={outline.loading} error={outline.error} hasData={Boolean(data)} onRetry={outline.reload}>
      <OutlineList
        view={view}
        onView={onView}
        busy={busy}
        suggestions={suggestions}
        rows={suggestionRows(suggestions, openFolds)}
        selectedKey={selectedKey}
        onSelect={onSelectRow}
        pages={pages}
        pageId={pageId}
        onPage={onPage}
        query={query}
        onQuery={setQuery}
        proposals={proposals}
        updated={updated}
      />
    </PanelState>
  );
  const shown = (
    <div className="flex min-h-0 flex-1 flex-col">
      {lastMove && lastMove.id !== hiddenMove && <LastMove move={lastMove} busy={busy} onUndo={() => setUndoing(true)} onClose={() => setHiddenMove(lastMove.id)} />}
      {main}
    </div>
  );
  const toolbar = (
    <>
      {suggestions?.exists && !narrow && <span className="text-xs text-slate-500">Suggestions: {suggestionCounts(suggestions.counts)}</span>}
      <span className="text-xs text-slate-500">
        {countText(pages.length, "page")} · {countText(data?.moves ?? 0, "move")} stored
      </span>
      <label className="flex items-center gap-1">
        <input type="checkbox" checked={marks} onChange={(event) => setMarks(event.target.checked)} />
        Reference marks
      </label>
      <UpdateFilter checked={updated} onChange={setUpdated} lastUpdate={data?.last_update} count={updatedCount(data, fixes.resource.data)} />
    </>
  );

  return (
    <>
      {narrow ? (
        <Layout toolId={tool.id} toolbar={toolbar} main={shownScreen({ screen, view, suggestions, selectedKey, pages, pageId, fixes: proposals[view]?.list, fixPageId: proposals[view]?.pageId }) === DETAIL_SCREEN ? shown : list} />
      ) : (
        <Layout toolId={tool.id} toolbar={toolbar} list={list} main={shown} listWidth={{ initial: 340 }} />
      )}
      <UndoDialog open={undoing} move={lastMove} onClose={() => setUndoing(false)} onUndo={onUndo} />
    </>
  );
}

export default { id: TOOL_ID, title: "Outline", Component: OutlineTool };
