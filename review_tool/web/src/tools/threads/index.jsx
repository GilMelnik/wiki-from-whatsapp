import { useMemo, useState } from "react";
import {
  blockRows,
  ConversationView,
  DETAIL_SCREEN,
  ItemList,
  Layout,
  LIST_SCREEN,
  MESSAGE_VIEWS,
  MessageViewBar,
  Panel,
  PanelState,
  phoneScreen,
  selectedByThread,
  selectionRules,
  streamRows,
  TimelineView,
  useJobs,
  useMessageSelection,
  useNarrow,
  useShortcuts,
  useStoredState,
  useThreadColors,
  useToast,
} from "@shell";
import { ActionsPanel } from "./ActionsPanel.jsx";
import { MergeDialog } from "./MergeDialog.jsx";
import { ThreadRow, WindowThreadRow } from "./Rows.jsx";
import {
  CLASSIFIED_KEY,
  emptyListText,
  labelActions,
  labelDoneText,
  mergeCandidates,
  monthOf,
  moveTargets,
  restOfThread,
  THREADS_KEY,
  TOOL_ID,
  windowRows,
} from "./threads.js";
import { Toolbar } from "./Toolbar.jsx";
import { api, useThreads } from "./useThreads.js";

// Step 1's split of the chat into conversations, for the owner to check and correct. Decided
// here: does this message belong to this conversation; where does a conversation start and
// end. The list holds the conversations (all of them, searchable; or those of one gold
// window); the main column shows the messages with what the decision rests on: who replied
// to whom (and whether the quoted message sits in another conversation), the pauses, the
// conversations right before and after, and, in the timeline, where chat messages are not
// shown, with buttons to load them. The side column moves the selected messages, makes them
// a conversation of their own, merges, undoes, and sets step 2's knowledge label of the
// opened conversation: the owner's own label, on any conversation (the list can be filtered by
// it, also to the conversations that need a label and those the owner's edits made or
// changed). Every change is saved at once by the server: to step 1's edited file, a label to
// step 2's. Nothing here runs a step. On a phone the list (with its filters) and the opened
// conversation (its actions below it) are two screens, with "‹ List" to go back.

const CONVERSATION = MESSAGE_VIEWS.conversation;
// On the messages a link from the Withheld page named.
const MARKED_LABEL = "the claim rests on this";
const TIMELINE = MESSAGE_VIEWS.timeline;

function OldFormat({ summary }) {
  return (
    <Panel>
      <div className="space-y-3 p-6 text-sm">
        <p className="note note-warning">{summary.problem}</p>
        <p className="text-slate-600">Nothing in this file is changed here. After step 1 has run, the conversations show in this tool.</p>
      </div>
    </Panel>
  );
}

function ListColumn({ data, colors, rows, onSelect }) {
  const labelled = Boolean(data.knowledge.data?.ready);
  if (data.gold) {
    const { windowView, windowData } = data;
    return (
      <PanelState loading={windowView.loading || !windowData} error={windowView.error} hasData={Boolean(windowData)} onRetry={windowView.reload}
        empty={windowData && rows.length === 0} emptyText="No message of the chat lies in this window.">
        <ItemList items={rows} getKey={(row) => row.thread_id} selectedKey={data.selectedId} onSelect={onSelect}
          renderItem={(row) => <WindowThreadRow row={row} info={colors.get(row.thread_id)} />} />
      </PanelState>
    );
  }
  const { list, search } = data;
  return (
    <PanelState loading={list.loading} error={list.error} hasData={Boolean(list.data)} onRetry={list.reload}
      empty={list.data?.items.length === 0} emptyText={emptyListText(search)}>
      {list.data && (
        <ItemList items={list.data.items} total={list.data.total} getKey={(row) => row.thread_id} selectedKey={data.selectedId}
          onSelect={onSelect} sectionOf={search.sort === "time" ? monthOf : undefined}
          renderItem={(row) => <ThreadRow row={row} query={list.data.query} labelled={labelled} />} />
      )}
    </PanelState>
  );
}

function ThreadsTool({ tool }) {
  const data = useThreads(tool);
  const toast = useToast();
  const { runningByArtifact } = useJobs();
  // The write guard refuses every change while step 1 or step 2 rewrites a file this tool writes.
  const locked = runningByArtifact[THREADS_KEY] ?? runningByArtifact[CLASSIFIED_KEY] ?? null;
  const [busy, setBusy] = useState(false);
  const narrow = useNarrow();
  const [screen, setScreen] = useStoredState(TOOL_ID, "screen", LIST_SCREEN);
  const open = (threadId) => {
    data.setSelectedId(threadId);
    setScreen(DETAIL_SCREEN);
  };
  const [mergeOpen, setMergeOpen] = useState(false);
  const selection = useMessageSelection(data.subject);
  const colors = useThreadColors(data.subject);
  const summary = data.summary.data;
  const timeline = data.view === TIMELINE;

  const listRows = useMemo(() => (data.gold ? windowRows(data.windowData) : []), [data.gold, data.windowData]);
  colors.assignAll(listRows.map((row) => row.thread_id)); // window conversations: A, B, C… in speaking order
  const view = data.shownData;
  const blocks = view?.blocks ?? [];
  const rows = useMemo(() => (timeline ? streamRows(blocks) : blocks.flatMap(blockRows)), [blocks, timeline]);
  const inWindow = useMemo(() => (view?.in_window_ids ? new Set(view.in_window_ids) : null), [view]);
  const rules = selectionRules(selectedByThread(rows, selection.selected), new Map(blocks.map((b) => [b.thread_id, b.size])));
  const targets = moveTargets(blocks, rules);
  const rest = rules.count === 1 ? restOfThread(blocks, rules.keys[0]) : { reason: null };
  const currentWindow = data.gold ? data.windows[data.windowIndex] : null;

  const afterEdit = async (answer, open, undone = false) => {
    toast.success(undone ? `Undone: ${answer.label}` : answer.label);
    selection.clear();
    const reopen = (open || answer.removed?.includes(data.selectedId)) && answer.focus !== data.selectedId;
    if (reopen) data.setSelectedId(answer.focus);
    else data.keepInView(answer.focus);
    await data.reloadAll(!reopen);
  };
  const edit = async (path, body, open = false) => {
    if (locked || busy) return;
    setBusy(true);
    try {
      await afterEdit(await data.saving(() => api.post(path, body)), open, path === "/undo");
    } catch (error) {
      toast.error(error);
    } finally {
      setBusy(false);
    }
  };
  const act = {
    move: (target) => edit("/move", { message_ids: rules.keys, target_id: target }),
    newThread: () => !rules.newThread && edit("/move", { message_ids: rules.keys, target_id: null }),
    splitHere: () => rest.keys && edit("/move", { message_ids: rest.keys, target_id: null }),
    openMerge: () => data.selectedId && !locked && setMergeOpen(true),
    undo: () => summary?.undo && edit("/undo", undefined, !data.gold),
    setLabel: async (value) => {
      const threadId = data.selectedId;
      const shown = data.label.data;
      if (locked || busy || !data.knowledge.data?.ready || !threadId || shown?.thread_id !== threadId) return;
      const action = labelActions(shown.label).find((candidate) => candidate.value === value);
      if (!action) return;
      setBusy(true);
      data.keepInList(threadId); // first, so no list answer without it can arrive after the label
      try {
        const answer = await api.post(`/knowledge/${encodeURIComponent(threadId)}`, { value });
        data.label.setData(answer);
        await data.reloadLabels();
        toast.success(labelDoneText(value, shown.label));
      } catch (error) {
        toast.error(error);
      } finally {
        setBusy(false);
      }
    },
  };
  const merge = async (ids) => afterEdit(await data.saving(() => api.post("/merge", { thread_ids: ids })), !data.gold);
  const toggleDone = async () => {
    if (!currentWindow || locked) return;
    try {
      await api.post(`/windows/${currentWindow.index}/done`, { done: !currentWindow.done });
      await data.summary.reload();
      toast.success(currentWindow.done ? "The window is open again" : "The window is marked done");
    } catch (error) {
      toast.error(error);
    }
  };

  useShortcuts([
    { keys: "v", label: "Switch between the conversation view and the timeline", run: () => data.setView(timeline ? CONVERSATION : TIMELINE) },
    { keys: "escape", label: "Clear the selection", run: selection.clear },
    { keys: "n", label: "New conversation from the selected messages", run: act.newThread },
    { keys: "s", label: "New conversation from the selected message to its end", run: act.splitHere },
    { keys: "m", label: "Merge the opened conversation with another", run: act.openMerge },
    { keys: "u", label: "Undo the last change", run: act.undo },
    ...targets.slice(0, 9).map((target, index) => ({
      keys: String(index + 1),
      label: index === 0 ? "Move the selection to the conversation with that number (1–9)" : undefined,
      run: () => rules.count > 0 && !target.reason && act.move(target.threadId),
    })),
    { keys: "d", label: "Mark the gold window done, or reopen it", run: toggleDone },
    { keys: "[", label: "Previous gold window", run: () => data.gold && data.selectWindow(data.windowIndex - 1) },
    { keys: "]", label: "Next gold window", run: () => data.gold && data.selectWindow(data.windowIndex + 1) },
    { keys: "/", label: "Search the messages", run: () => document.getElementById("threads-search")?.focus() },
    { keys: "y", label: "Label the opened conversation: it carries knowledge", run: () => act.setLabel(true) },
    { keys: "x", label: "Label the opened conversation: it carries no knowledge", run: () => act.setLabel(false) },
    { keys: "o", label: "Take your label away from the opened conversation", run: () => act.setLabel(null) },
  ]);

  const ready = summary?.state === "ready";
  const viewProps = {
    blocks, colors, selection, currentId: data.selectedId, focusId: data.focusId, marked: data.marked, markedLabel: MARKED_LABEL, onSelectThread: data.setSelectedId,
    quietMinutes: summary?.quiet_minutes, inWindow, window: view?.window ?? null, highlight: data.gold ? "" : data.search.q,
  };
  const back = narrow && (
    <button type="button" className="btn btn-sm self-start" onClick={() => setScreen(LIST_SCREEN)}>
      ‹ List
    </button>
  );
  const main = !summary ? (
    <Panel>
      <PanelState loading={data.summary.loading} error={data.summary.error} onRetry={data.summary.reload} />
    </Panel>
  ) : !ready ? (
    <OldFormat summary={summary} />
  ) : (
    <section className="flex min-h-0 flex-1 flex-col">
      {back && <div className="border-b border-slate-200 px-3 py-1">{back}</div>}
      <MessageViewBar view={data.view} onView={data.setView} count={rules.count} onClear={selection.clear} />
      <PanelState loading={data.shown.loading || (Boolean(data.shown.data) && !view)} error={data.shown.error} hasData={Boolean(view)}
        onRetry={data.shown.reload} empty={!view && !data.shown.loading} emptyText="Pick a conversation in the list.">
        {view && (timeline ? (
          <TimelineView {...viewProps} chatSize={view.chat_size} onLoad={data.loadContext} step={summary.context_step} />
        ) : (
          <ConversationView {...viewProps} />
        ))}
      </PanelState>
    </section>
  );
  const toolbar = ready && <Toolbar data={data} locked={Boolean(locked)} onToggleDone={toggleDone} />;
  const list = ready && <ListColumn data={data} colors={colors} rows={listRows} onSelect={open} />;
  const actions = ready && (
    <ActionsPanel rules={rules} targets={targets} rest={rest} colors={colors} current={data.selectedId}
      undo={summary.undo} locked={locked} busy={busy} act={act} knowledge={data.knowledge.data} label={data.label.data?.label} />
  );
  let layout;
  if (!narrow) {
    layout = <Layout toolId={TOOL_ID} toolbar={toolbar} list={list} main={main} side={actions} listWidth={{ initial: 340 }} />;
  } else if (ready && phoneScreen(screen, data.selectedId) === DETAIL_SCREEN) {
    const phone = (
      <div className="flex min-h-0 flex-1 flex-col">
        {main}
        <div className="max-h-[30vh] shrink-0 overflow-y-auto border-t border-slate-200">{actions}</div>
      </div>
    );
    layout = <Layout toolId={TOOL_ID} main={phone} />;
  } else {
    layout = <Layout toolId={TOOL_ID} toolbar={toolbar} main={list || main} />;
  }
  return (
    <>
      {layout}
      <MergeDialog open={mergeOpen} currentId={data.selectedId} candidates={mergeCandidates(blocks, data.selectedId)} colors={colors}
        onClose={() => setMergeOpen(false)} onMerge={merge} />
    </>
  );
}

export default { id: TOOL_ID, title: "Conversations", Component: ThreadsTool };
