import { useRef, useState } from "react";
import { formatCount, claimCount, Kbd, Pager, PanelState, Select, usePicking, useResource, useShortcuts, useStoredState } from "@shell";
import { api } from "./api.js";
import { DEFAULT_CLAIM_VIEW, claimsQuery, ROLE_OPTIONS, SORT_OPTIONS } from "./assign.js";
import { ClaimActions } from "./ClaimActions.jsx";
import { ClaimRow } from "./ClaimRow.jsx";
import { TOOL_ID } from "./plan.js";

// The claims on a page / with a label / on no page / waiting for the assignment run,
// least certain first, with a text filter and server paging. Claims are picked (one or many,
// across pages; "a" picks or drops every visible one) and moved together (`ClaimActions`).
// Under "Changed by the last update" (`updated`) only the claims of the last update.
// Render it with `key` = the list (scope + id), so a new list starts on page one, unpicked.

const EMPTY_TEXTS = {
  page: "No claims on this page.",
  label: "No claims with this label.",
  unplaced: "Every claim is placed on a page.",
  waiting: "No claims are waiting for the assignment run.",
};

export function ClaimTable({ overview, scope, itemId = null, watch, locked, saving, editClaims, updated = false }) {
  const [view, setView] = useStoredState(TOOL_ID, "claimView", DEFAULT_CLAIM_VIEW);
  const [offset, setOffset] = useState(0);
  const searchRef = useRef(null);
  const seen = useRef(new Map());
  const picking = usePicking(`${scope}:${itemId}`);
  const list = useResource(
    () => api.get("/assignments/claims", claimsQuery(scope, itemId, view, offset, updated)),
    [scope, itemId, view.sort, view.role, view.q, offset, updated],
    { watch, keepPrevious: true }
  );
  const data = list.data;
  const rows = data?.items ?? [];
  for (const row of rows) seen.current.set(row.short_id, row);
  const visible = rows.filter((row) => row.record).map((row) => row.short_id);
  const shown = picking.stateOf(visible);
  const pickedRows = picking.picked.map((id) => seen.current.get(id)).filter(Boolean);

  const changeView = (patch) => {
    setView((previous) => ({ ...previous, ...patch }));
    setOffset(0);
  };
  useShortcuts([
    { keys: "a", label: "Pick every shown claim, or unpick them", run: () => picking.setMany(visible, shown !== "all") },
    { keys: "f", label: "Search the claims", run: () => searchRef.current?.focus() },
  ]);

  return (
    <div className="flex min-h-0 flex-col rounded border border-slate-200 bg-white">
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 px-3 py-2 text-xs text-slate-600">
        <label className="flex items-center gap-1" title="Pick every shown claim (a)">
          <input
            type="checkbox"
            checked={shown === "all"}
            ref={(box) => box && (box.indeterminate = shown === "some")}
            disabled={visible.length === 0}
            onChange={() => picking.setMany(visible, shown !== "all")}
          />
          All shown <Kbd>a</Kbd>
        </label>
        <input
          ref={searchRef}
          dir="auto"
          className="field min-w-40 flex-1"
          placeholder="Filter by text, entity or id (f)"
          value={view.q}
          onChange={(event) => changeView({ q: event.target.value })}
        />
        <Select label="Order" value={view.sort} options={SORT_OPTIONS} onChange={(sort) => changeView({ sort })} />
        {scope === "page" && (
          <Select
            label="Show"
            value={view.role}
            options={ROLE_OPTIONS.map((option) => ({ ...option, label: `${option.label} (${formatCount(data?.counts?.[option.value] ?? 0)})` }))}
            onChange={(role) => changeView({ role })}
          />
        )}
        <span>
          {claimCount(data?.total ?? 0, formatCount)}{data?.manual ? ` · ${formatCount(data.manual)} manual` : ""}
        </span>
        {data && <Pager offset={data.offset} limit={data.limit} total={data.total} onChange={setOffset} />}
      </div>
      <ClaimActions
        overview={overview}
        scope={scope}
        itemId={itemId}
        picking={picking}
        rows={pickedRows}
        locked={locked}
        saving={saving}
        editClaims={editClaims}
        onSaved={list.reload}
      />
      <PanelState
        loading={list.loading}
        error={list.error}
        hasData={Boolean(data)}
        onRetry={list.reload}
        empty={Boolean(data) && rows.length === 0}
        emptyText={view.q.trim() ? "No claims match the filter." : updated ? "No claim of the last update here." : EMPTY_TEXTS[scope]}
      >
        <ul className={`divide-y divide-slate-100 ${list.loading ? "opacity-60" : ""}`}>
          {rows.map((row) => (
            <ClaimRow
              key={row.short_id}
              row={row}
              overview={overview}
              scope={scope}
              itemId={itemId}
              picked={picking.has(row.short_id)}
              onToggle={() => picking.toggle(row.short_id)}
            />
          ))}
        </ul>
      </PanelState>
    </div>
  );
}
