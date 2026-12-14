import { useEffect, useMemo, useRef, useState } from "react";
import {
  DETAIL_SCREEN,
  ItemList,
  kindOf,
  labelItems,
  Layout,
  LIST_SCREEN,
  nodeById,
  PanelState,
  phoneScreen,
  takeLinkParam,
  useBanner,
  useJobs,
  useNarrow,
  useResource,
  useShortcuts,
  useStoredState,
  useToast,
} from "@shell";
import { ActionsPanel } from "./ActionsPanel.jsx";
import { api } from "./api.js";
import {
  assignmentRows,
  DETAILS_TAB,
  CLAIMS_TAB,
  isAssignmentRow,
  isProposalRow,
  nextProposalRow,
  proposalOfRow,
  proposalRowId,
  PROPOSALS_ID,
  UNPLACED_ID,
  WAITING_ID,
} from "./assign.js";
import { ClaimsPanel } from "./AssignmentViews.jsx";
import { ClaimConversationProvider } from "./ConversationDialog.jsx";
import { CHANGE_SETS_ID, changeSetRows, isChangeSetRow, LINK_PARAM, linkedRow, nextPendingRow, setIdOfRow } from "./changeSets.js";
import { ChangeSetDetail, ChangeSetList } from "./ChangeSetsView.jsx";
import { DialogHost } from "./Dialogs.jsx";
import { DECISION_LABELS, ENTITY_TAGS_ID, ENTITY_TAGS_KEYS, waitingCount } from "./entityTags.js";
import { EntityTagsView } from "./EntityTagsView.jsx";
import { CategoryView, LabelView } from "./ItemViews.jsx";
import { Overview } from "./Overview.jsx";
import { PageView } from "./PageView.jsx";
import { acceptChanges, decisionPath, decisionText, SUGGESTIONS_ID, suggestionRows } from "./moveSuggestions.js";
import { MoveSuggestionsView } from "./MoveSuggestionsView.jsx";
import { listPath, REPAIRED_ID, repairedRows, REWRITTEN } from "./repairedClaims.js";
import { RepairedClaimsView } from "./RepairedClaimsView.jsx";
import { LABELS_VIEW, OVERVIEW_ID, reorderOp, TOOL_ID, TREE_VIEW, treeItems, updatedItems, WITHHELD_KEYS } from "./plan.js";
import { ProposalDetail, ProposalsView } from "./ProposalsView.jsx";
import { LabelRow, TreeRow } from "./Rows.jsx";
import { Toolbar } from "./Toolbar.jsx";

// The wiki plan: the page tree the planning model proposed, made the owner's, and (once step
// 7 has run) where the classifier put every claim. The list is the tree (phases →
// categories → pages, with the claims on no page and the step's proposals, each to decide,
// on top, then the entity tags the site will add) or the labels by kind; the main column shows
// the selected item (the overview: what there is to do; the entity tags: their numbers and a
// yes / no on each entity whose name partly matches the plan; a page: its scope next to a sample of its claims, the closest claims it did
// not get and its exact size, or all its claims; a proposal: its claims and dry run);
// the side column holds the actions, or the decision on a proposal. On top of the list, the
// proposed changes: sets of plan changes to read in full and apply one at a time
// (ChangeSetsView.jsx); `/plan?changes` opens them, `/plan?changes=<id>` one set. With the
// assignment lists, the suggested moves: claims with a suggested page, to accept or dismiss one
// by one (MoveSuggestionsView.jsx; shown only when their file has a group), and the repaired
// claims: what the claim repair rewrote or dropped, to undo or restore (RepairedClaimsView.jsx;
// shown once the repair changed a claim).
// Every plan change is one validated operation on the server, previewed in a dialog first
// when it changes the structure or a scope; claim moves pin the claims; the last changes of
// both kinds can be undone. A re-plan or an assignment run underneath shows up without a
// reload. "Changed by the last update" narrows the tree (or the labels) to the pages and labels
// that got a claim the last update brought (each with how many), the proposals to those that
// name one, and every claim list to those claims; such a claim says "New" everywhere. On a phone
// the list (with the toolbar) and the chosen item (its actions below it) are two screens, with
// "‹ List" to go back.

const ID = TOOL_ID;

function PlanTool({ tool }) {
  const toast = useToast();
  const [view, setView] = useStoredState(ID, "view", TREE_VIEW);
  const [nodeId, setNodeId] = useStoredState(ID, "node", OVERVIEW_ID);
  const [labelId, setLabelId] = useStoredState(ID, "label", null);
  const [tab, setTab] = useStoredState(ID, "itemTab", DETAILS_TAB);
  const [updated, setUpdated] = useStoredState(ID, "updated", false);
  const narrow = useNarrow();
  const [screen, setScreen] = useStoredState(ID, "screen", LIST_SCREEN);
  const [dialog, setDialog] = useState(null);
  const [saving, setSaving] = useState(false);
  const [offer, setOffer] = useState(null);
  const scopeRef = useRef(null);
  const { runningByArtifact } = useJobs();
  // The assignments are a write of the tool (an optional file): views follow them too, and the
  // optional files that decide which claims are withheld from the wiki.
  const watch = useMemo(() => [...new Set([...tool.reads, ...tool.writes, ...WITHHELD_KEYS])], [tool.reads, tool.writes]);
  // While a step rewrites a file the tool writes, the server refuses saves (423).
  const lockedBy = tool.writes.map((key) => runningByArtifact[key]).find(Boolean) ?? null;
  const locked = Boolean(lockedBy);

  const plan = useResource(() => api.get("/plan"), [], { watch });
  const overview = plan.data;
  const ready = Boolean(overview?.nodes);
  const assigned = Boolean(overview?.assignments?.exists && !overview.assignments.problem);
  const proposals = useResource(() => (assigned ? api.get("/proposals") : null), [assigned], { watch });
  const proposalItems = proposals.data?.items ?? [];
  // The entity tags follow the written pages too (they count the pages that cite an entity).
  const tagWatch = useMemo(() => [...new Set([...watch, ...ENTITY_TAGS_KEYS])], [watch]);
  const tags = useResource(() => api.get("/entity-tags"), [], { watch: tagWatch, keepPrevious: true });
  const tagsRow = { id: ENTITY_TAGS_ID, kind: "entity_tags", waiting: waitingCount(tags.data) };
  // The proposed changes: read on every visit of their rows (the file is written by hand).
  const setsOpen = isChangeSetRow(nodeId);
  const sets = useResource(() => api.get("/change-sets"), [setsOpen], { watch, keepPrevious: true });
  const setItems = sets.data?.items ?? [];
  // The suggested moves: read on every visit of their row too (the file is written by hand).
  const movesOpen = nodeId === SUGGESTIONS_ID;
  const suggestions = useResource(() => api.get("/move-suggestions"), [movesOpen], { watch, keepPrevious: true });
  const suggestionsRow = suggestionRows(suggestions.data);
  // The repaired claims: only their counts here (the view pages its lists itself).
  const repaired = useResource(() => api.get(listPath(REWRITTEN, "", 0, 1)), [], { watch, keepPrevious: true });
  const repairedRow = repairedRows(repaired.data);
  const labelsView = view === LABELS_VIEW;
  const allItems = labelsView
    ? labelItems(overview)
    : ready
      ? [treeItems(overview)[0], ...changeSetRows(sets.data, nodeId), ...assignmentRows(overview, proposalItems), ...suggestionsRow, ...repairedRow, tagsRow, ...overview.nodes]
      : [];
  const items = updated ? updatedItems(allItems, overview) : allItems;
  const selectedId = labelsView ? labelId : nodeId;
  const kind = kindOf(overview, selectedId);
  const proposal = labelsView ? null : proposalOfRow(proposalItems, selectedId);

  // A link to the proposed changes (or one set) opens them, once.
  useEffect(() => {
    const linked = takeLinkParam(LINK_PARAM);
    if (linked === null) return;
    setView(TREE_VIEW);
    setNodeId(linkedRow(linked));
  }, []);

  // Keep the selection on something that exists (after a merge, a delete or a re-plan).
  useEffect(() => {
    if (!ready) return;
    const special = nodeId === OVERVIEW_ID || nodeId === ENTITY_TAGS_ID || isAssignmentRow(nodeId) || isChangeSetRow(nodeId) || movesOpen || nodeId === REPAIRED_ID;
    if (!special && !nodeById(overview, nodeId)) setNodeId(OVERVIEW_ID);
    // The suggestions file gone (or emptied): back to the overview.
    if (movesOpen && suggestions.data && suggestionsRow.length === 0) setNodeId(OVERVIEW_ID);
    // A proposal decided elsewhere (or gone with a new run) leaves its row: back to the list.
    if (proposals.data && isProposalRow(nodeId) && !proposalOfRow(proposalItems, nodeId)) {
      setNodeId(PROPOSALS_ID);
    }
    // A set gone from the file (or the file gone): back to the list of proposed changes.
    if (sets.data && setIdOfRow(nodeId) && !setItems.some((item) => item.id === setIdOfRow(nodeId))) setNodeId(CHANGE_SETS_ID);
    if (!overview.labels[labelId]) setLabelId(labelItems(overview)[0]?.id ?? null);
  }, [overview, proposals.data, sets.data, suggestions.data]);

  const select = (id) => {
    setScreen(DETAIL_SCREEN);
    if (id && overview.labels[id]) {
      setView(LABELS_VIEW);
      setLabelId(id);
    } else {
      setView(TREE_VIEW);
      setNodeId(id ?? OVERVIEW_ID);
    }
  };

  useBanner(
    "plan.invalid",
    overview?.errors?.length
      ? {
          tone: "danger",
          text: `The file ${overview.file} is not a valid plan, so every change will be refused until the problems are fixed: ${overview.errors.join(" · ")}`,
        }
      : null
  );
  useBanner(
    "plan.assignments-unreadable",
    overview?.assignments?.problem ? { tone: "danger", text: `${overview.assignments.problem} The assignment views are unavailable until the file is fixed or written again.` } : null
  );

  const show = (result) => {
    plan.setData(result.overview);
    if (result.focus) select(result.focus);
  };
  /** Run one save; throws on failure (a dialog shows the error and stays open). */
  const saveWith = async (send) => {
    setSaving(true);
    try {
      return await send();
    } finally {
      setSaving(false);
    }
  };
  const save = (op) =>
    saveWith(async () => {
      const result = await api.post("/operations", op);
      show(result);
      toast.success(result.label);
      return result;
    });
  /** Save from the main column: report a failure as a toast, and still throw it. */
  const quick = (op) =>
    save(op).catch((error) => {
      toast.error(error);
      throw error;
    });
  const editClaims = (claimIds, changes) =>
    saveWith(async () => {
      const result = await api.post("/assignments/edit", { claims: claimIds, changes });
      plan.setData(result.overview);
      if (result.changed > 0) toast.success(result.label);
      else toast.info("Nothing to change: the claims are already like that.");
      return result;
    });
  // Accepting suggested moves is the ordinary claim move, one save per target page.
  const acceptMoves = async (saves) => {
    try {
      for (const { pageId, claims } of saves) await editClaims(claims, acceptChanges(pageId));
    } catch (error) {
      toast.error(error);
    } finally {
      suggestions.reload();
    }
  };
  const decideMove = (group, move, action) =>
    saveWith(async () => {
      suggestions.setData(await api.post(decisionPath(group.id, move.claim, action)));
      toast.success(decisionText(move.claim, action));
    }).catch((error) => toast.error(error));
  // After a decision on the shown proposal, the next one to decide is shown (else the list).
  const moveOn = (decided) => {
    if (nodeId === proposalRowId(decided.id)) setNodeId(nextProposalRow(proposalItems, decided.id));
  };
  const accept = (decided, op) =>
    saveWith(async () => {
      const result = await api.post(`/proposals/${encodeURIComponent(decided.id)}/accept`, { operation: op });
      plan.setData(result.overview);
      proposals.reload();
      toast.success(result.label);
      setOffer({ label: result.label, focus: result.focus, at: new Date().toISOString() });
      moveOn(decided);
      return result;
    });
  const decide = (decided, action) =>
    saveWith(async () => {
      const result = await api.post(`/proposals/${encodeURIComponent(decided.id)}/${action}`);
      plan.setData(result.overview);
      proposals.reload();
      toast.success(result.label);
      if (action === "reject") moveOn(decided);
    }).catch((error) => toast.error(error));
  const decideTag = (entity, decision) =>
    saveWith(async () => {
      const result = await api.post(`/entity-tags/${encodeURIComponent(entity.entity_id)}`, { decision });
      tags.setData(result);
      toast.success(decision ? `“${entity.name}”: ${DECISION_LABELS[decision].toLowerCase()}` : `“${entity.name}”: decision removed`);
    }).catch((error) => toast.error(error));
  const applySet = (set) =>
    saveWith(async () => {
      const result = await api.post(`/change-sets/${encodeURIComponent(set.id)}/apply`);
      plan.setData(result.overview);
      sets.reload();
      toast.success(result.label);
    }).catch((error) => toast.error(error));
  const decideSet = (set, action) =>
    saveWith(async () => {
      const result = await api.post(`/change-sets/${encodeURIComponent(set.id)}/${action}`);
      sets.setData(result.listing);
      toast.success(result.label);
      if (action === "skip") setNodeId(nextPendingRow(result.listing.items, set.id));
    }).catch((error) => toast.error(error));
  const undo = async () => {
    if (saving || !overview?.undo) return;
    setSaving(true);
    try {
      const undoneSet = overview.undo.change_set;
      const result = await api.post("/undo");
      // Undoing an applied proposed change keeps it in view (pending again).
      if (undoneSet) {
        plan.setData(result.overview);
        sets.reload();
      } else show(result);
      toast.success(`Undone: ${result.label}`);
      suggestions.reload();
    } catch (error) {
      toast.error(error);
      plan.reload();
    } finally {
      setSaving(false);
    }
  };

  const open = (type, itemId = null, extra = {}) => setDialog({ ...extra, type, itemId });
  const on = {
    select,
    open,
    undo,
    rename: (id, title) => quick({ op: "rename", item_id: id, title_he: title }),
    edit: (id, changes) => quick({ op: "edit", item_id: id, changes }),
    editScope: (id, scope) => open("scope", id, { scope }),
    reorder: (id, step) => {
      const op = reorderOp(nodeById(overview, id), step);
      if (op) quick(op).catch(() => {});
    },
    showTab: setTab,
    openAccept: (chosen) => open("accept", null, { proposal: chosen }),
    decide,
    dismissOffer: () => setOffer(null),
    applySet,
    decideSet,
    acceptMoves,
    moveClaim: (claim, changes) => editClaims([claim], changes).finally(suggestions.reload),
    decideMove,
  };
  const node = nodeById(overview, selectedId);
  const can = !saving && ready && !locked;
  const addNew = () => {
    if (labelsView) open("addLabel", null, { kind: overview.labels[labelId]?.kind ?? "" });
    else if (kind === "page") open("addPage", null, { parentId: node.parent_id });
    else if (kind === "category") open("addPage", null, { parentId: node.id });
    else open("addCategory", null, { parentId: null });
  };
  useShortcuts([
    { keys: "m", label: "Merge (a page or a label)", run: () => can && (kind === "page" || kind === "label") && open("merge", selectedId) },
    { keys: "s", label: "Split a new page off the page", run: () => can && kind === "page" && open("split", selectedId) },
    { keys: "t", label: "Move to another category", run: () => can && node && open("move", selectedId) },
    { keys: "alt+arrowup", label: "Move up", run: () => can && node && on.reorder(node.id, -1) },
    { keys: "alt+arrowdown", label: "Move down", run: () => can && node && on.reorder(node.id, 1) },
    { keys: "n", label: "Add (a page, label or category)", run: () => can && addNew() },
    { keys: "delete", label: "Delete", run: () => can && kind && !(kind === "category" && node.children.length) && open("delete", selectedId) },
    { keys: "e", label: "Edit the page's scope", run: () => scopeRef.current?.focus() },
    { keys: "u", label: "Undo the last change", run: undo },
    { keys: "l", label: "Switch between the page tree and the labels", run: () => setView(labelsView ? TREE_VIEW : LABELS_VIEW) },
    {
      keys: "g",
      label: "Switch between the page / label details and its claims",
      run: () => (kind === "page" || kind === "label") && setTab(tab === CLAIMS_TAB ? DETAILS_TAB : CLAIMS_TAB),
    },
  ]);
  // The decision on the shown proposal (bound only then: a and x pick and remove in a claim list).
  useShortcuts(
    [
      { keys: "a", label: "Accept the proposal (opens it to correct first)", run: () => can && proposal && !(proposal.kind === "scope" && !proposal.target.page_id) && on.openAccept(proposal) },
      { keys: "x", label: "Reject the proposal", run: () => can && proposal && decide(proposal, "reject") },
    ],
    { enabled: Boolean(proposal) }
  );

  const list = (
    <PanelState
      loading={plan.loading}
      error={plan.error}
      hasData={ready}
      onRetry={plan.reload}
      empty={ready && items.length === 0}
      emptyText={labelsView ? "No labels in the plan" : "No pages in the plan"}
    >
      <ItemList
        items={items}
        getKey={(item) => item.id}
        selectedKey={selectedId}
        onSelect={(id) => {
          (labelsView ? setLabelId : setNodeId)(id);
          setScreen(DETAIL_SCREEN);
        }}
        renderItem={(item) => (labelsView ? <LabelRow overview={overview} item={item} /> : <TreeRow overview={overview} item={item} />)}
      />
    </PanelState>
  );

  const claims = { overview, watch, locked, saving, editClaims, updated };
  let main = null;
  if (overview?.unreadable) main = <PanelState error={{ message: `The file ${overview.file} does not have the shape of a plan (C7).` }} />;
  else if (!ready) main = <PanelState loading={plan.loading} error={plan.error} onRetry={plan.reload} />;
  else if (!labelsView && selectedId === OVERVIEW_ID) main = <Overview overview={overview} reads={watch} on={on} />;
  else if (!labelsView && selectedId === CHANGE_SETS_ID) main = <ChangeSetList listing={sets} on={on} />;
  else if (!labelsView && setIdOfRow(selectedId)) {
    main = <ChangeSetDetail setId={setIdOfRow(selectedId)} overview={overview} listing={sets.data} busy={saving || locked} on={on} />;
  }
  else if (!labelsView && selectedId === SUGGESTIONS_ID) {
    main = <MoveSuggestionsView listing={suggestions} overview={overview} busy={saving || locked} locked={locked} on={on} />;
  } else if (!labelsView && selectedId === REPAIRED_ID) {
    main = <RepairedClaimsView overview={overview} watch={watch} busy={saving} onChanged={repaired.reload} />;
  } else if (!labelsView && (selectedId === UNPLACED_ID || selectedId === WAITING_ID)) {
    main = <ClaimsPanel {...claims} scope={selectedId === UNPLACED_ID ? "unplaced" : "waiting"} />;
  } else if (!labelsView && selectedId === ENTITY_TAGS_ID) {
    main = <EntityTagsView tags={tags} busy={saving} onDecide={decideTag} />;
  } else if (!labelsView && selectedId === PROPOSALS_ID) {
    main = <ProposalsView overview={overview} proposals={proposals} busy={saving || locked} offer={offer} on={on} updated={updated} />;
  } else if (proposal) {
    main = <ProposalDetail proposal={proposal} overview={overview} offer={offer} claims={claims} onMoved={proposals.reload} on={on} />;
  } else if (kind === "page") {
    main = <PageView overview={overview} pageId={selectedId} saving={saving} reads={watch} scopeRef={scopeRef} tab={tab} claims={claims} on={on} />;
  } else if (kind === "category") main = <CategoryView overview={overview} nodeId={selectedId} saving={saving} on={on} />;
  else if (kind === "label") main = <LabelView overview={overview} labelId={selectedId} saving={saving} tab={tab} claims={claims} on={on} />;
  else main = <PanelState empty emptyText="Select an item in the list" />;

  const toolbar = (
    <Toolbar
      overview={overview}
      view={view}
      onView={setView}
      onUndo={undo}
      saving={saving || locked}
      pendingSets={sets.data?.pending ?? 0}
      onChangeSets={() => select(CHANGE_SETS_ID)}
      updated={updated}
      onUpdated={setUpdated}
    />
  );
  const side = ready && (
    <ActionsPanel
      overview={overview}
      selectedId={selectedId}
      proposal={proposal}
      labelsView={labelsView}
      saving={saving || locked}
      lockedBy={lockedBy}
      tab={tab}
      on={on}
    />
  );
  let layout;
  if (!narrow) {
    layout = <Layout toolId={tool.id} toolbar={toolbar} list={list} main={main} side={side} listWidth={{ initial: 340 }} />;
  } else if (ready && phoneScreen(screen, selectedId) === DETAIL_SCREEN) {
    const phone = (
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="border-b border-slate-200 px-3 py-1">
          <button type="button" className="btn btn-sm" onClick={() => setScreen(LIST_SCREEN)}>
            ‹ List
          </button>
        </div>
        {main}
        <div className="border-t border-slate-200">{side}</div>
      </div>
    );
    layout = <Layout toolId={tool.id} main={phone} />;
  } else {
    layout = <Layout toolId={tool.id} toolbar={toolbar} main={list} />;
  }

  return (
    <ClaimConversationProvider overview={overview}>
      {layout}
      <DialogHost dialog={dialog} overview={overview} close={() => setDialog(null)} save={save} accept={accept} />
    </ClaimConversationProvider>
  );
}

export default { id: ID, title: "Wiki plan", Component: PlanTool };
