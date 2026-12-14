import { formatCount, Kbd, UpdateFilter } from "@shell";
import { Tabs } from "./bits.jsx";
import { LABELS_VIEW, TREE_VIEW } from "./plan.js";

// Toolbar: the page tree or the labels, the way into the proposed changes (with how many are
// pending), "Changed by the last update" (the pages, labels, claims and proposals of the claims
// the last update brought), and the undo of the last change (named).

const VIEWS = [
  { id: TREE_VIEW, label: "Page tree" },
  { id: LABELS_VIEW, label: "Labels" },
];

export function Toolbar({ overview, view, onView, onUndo, saving, pendingSets, onChangeSets, updated, onUpdated }) {
  return (
    <>
      <Tabs tabs={VIEWS} value={view} onChange={onView} />
      <span className="text-xs text-slate-500">
        Switch <Kbd>l</Kbd>
      </span>
      <button type="button" className="btn btn-sm" onClick={onChangeSets} title="The changes to the plan proposed to you, one set at a time">
        Proposed changes
        {pendingSets > 0 && <span className="badge badge-amber">{formatCount(pendingSets)}</span>}
      </button>
      <UpdateFilter checked={updated} onChange={onUpdated} lastUpdate={overview?.last_update} count={overview?.assignments?.update?.claims} />
      <span className="flex-1" />
      {overview?.undo && (
        <span className="max-w-xs truncate text-xs text-slate-500" title={overview.undo.label}>
          Last change: {overview.undo.label}
        </span>
      )}
      <button type="button" className="btn btn-sm" disabled={saving || !overview?.undo} onClick={onUndo}>
        Undo <Kbd>u</Kbd>
      </button>
    </>
  );
}
