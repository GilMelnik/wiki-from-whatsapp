import { useState } from "react";
import { Bidi, createApi, faultLabel, formatDateTime, Pager, Panel, PanelState, Select, useJobs, useResource, useStoredState, useToast } from "@shell";
import { api } from "./api.js";
import { PRIVACY_TOOL } from "./claimConversation.js";
import { ClaimRow } from "./ClaimRow.jsx";
import { ConversationButton } from "./ConversationDialog.jsx";
import { TOOL_ID } from "./plan.js";
import { ALL_FAULTS, DROPPED, faultOptions, LISTS, listPath, nameChanges, nameRemovedLabel, PAGE_SIZE, revertPath, revertText, REWRITTEN, subtitle, tabLabel, totalText } from "./repairedClaims.js";

// "Repaired claims": what the claim repair (step 3) changed, in two lists the server pages.
// "Rewritten": the claim's row as it is now, the wording step 3 wrote, the names the rewrite
// removed or added, the faults the repair found and its note, Conversation and Undo; the list can
// be narrowed to the rewrites that took a name off the claim. "Dropped": the claim's text (it is on no page and in
// no list of the tool any more), the faults and the note, Conversation and Restore. Either list
// is filtered by one fault. Undo and Restore are saved by the Privacy tool's server (the claims
// file's one writer) and are final: no later repair run touches the claim again.

const privacy = createApi(PRIVACY_TOOL);

function Faults({ item }) {
  return (
    <p className="flex flex-wrap items-center gap-1.5">
      {item.faults.length === 0 ? (
        <span className="text-slate-500">No fault named</span>
      ) : (
        item.faults.map((kind) => (
          <span key={kind} className="badge badge-amber">
            {faultLabel(kind)}
          </span>
        ))
      )}
      {item.at && <span className="text-slate-500">· {formatDateTime(item.at)}</span>}
    </p>
  );
}

function Why({ item }) {
  return (
    <>
      <Faults item={item} />
      {item.note && <p className="text-slate-600">{item.note}</p>}
    </>
  );
}

function RewrittenItem({ item, overview, busy, onRevert }) {
  return (
    <ClaimRow row={item.row} overview={overview} scope="repaired">
      <div className="mt-2 space-y-1.5 border-s-2 border-violet-300 ps-2 text-xs">
        <Why item={item} />
        <p className="text-slate-500">Step 3 wrote:</p>
        <Bidi as="p" className="leading-relaxed text-slate-600">{item.text_before}</Bidi>
        {nameChanges(item).map((change) => (
          <p key={change.label} className="flex flex-wrap items-center gap-1.5">
            <span className="text-slate-500">{change.label}:</span>
            {change.names.map((name) => (
              <span key={name} className="badge badge-slate">
                <Bidi>{name}</Bidi>
              </span>
            ))}
          </p>
        ))}
        <button type="button" className="btn btn-sm" disabled={busy} onClick={() => onRevert(item)}>
          Undo the repair
        </button>
      </div>
    </ClaimRow>
  );
}

function DroppedItem({ item, busy, onRevert }) {
  return (
    <li className="space-y-1.5 px-3 py-2" title={item.short_id}>
      <Bidi as="p" className="leading-relaxed">{item.claim_text}</Bidi>
      <div className="space-y-1.5 border-s-2 border-rose-300 ps-2 text-xs">
        <Why item={item} />
        <div className="flex flex-wrap gap-2">
          <ConversationButton shortId={item.short_id} />
          <button type="button" className="btn btn-sm" disabled={busy} onClick={() => onRevert(item)}>
            Restore
          </button>
        </div>
      </div>
    </li>
  );
}

/** Both lists of the claim repair (the main column of the "Repaired claims" row). */
export function RepairedClaimsView({ overview, watch, busy, onChanged }) {
  const toast = useToast();
  const [kind, setKind] = useStoredState(TOOL_ID, "repairedList", REWRITTEN);
  const [fault, setFault] = useState(ALL_FAULTS);
  const [nameRemoved, setNameRemoved] = useState(false);
  const [offset, setOffset] = useState(0);
  const [saving, setSaving] = useState(false);
  const listing = useResource(() => api.get(listPath(kind, fault, offset, PAGE_SIZE, nameRemoved)), [kind, fault, offset, nameRemoved], { watch, keepPrevious: true });
  const data = listing.data;
  const choose = (next) => {
    setKind(next);
    setFault(ALL_FAULTS);
    setNameRemoved(false);
    setOffset(0);
  };
  const revert = async (item) => {
    setSaving(true);
    try {
      await privacy.post(revertPath(kind, item.claim_id));
      toast.success(revertText(kind, item.short_id));
      listing.reload();
      onChanged();
    } catch (error) {
      toast.error(error);
    } finally {
      setSaving(false);
    }
  };
  // A step that rewrites the claims file refuses the Privacy tool's saves until it finishes.
  const running = useJobs().runningByArtifact?.claims;
  const off = busy || saving || Boolean(running);
  return (
    <Panel title="Repaired claims" subtitle={subtitle(data?.counts)}>
      <div className="max-w-4xl space-y-4 p-4 text-sm">
        <p className="text-slate-600">
          The claim repair read every claim next to its conversation and rewrote the claims that did not stand on their own,
          or dropped the ones that should not be in the wiki. A dropped claim stays in the claims file but leaves every page.
          “Undo the repair” puts back step 3's wording and “Restore” brings a dropped claim back; both are final: the repair
          never touches that claim again.
        </p>
        {running && (
          <p className="note note-warning">
            <Bidi>{running.title}</Bidi> is rewriting the claims file. Undo and Restore open again when it finishes.
          </p>
        )}
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex gap-1" role="tablist">
            {LISTS.map((list) => (
              <button key={list.kind} type="button" role="tab" aria-selected={kind === list.kind} className={`btn btn-sm ${kind === list.kind ? "btn-primary" : ""}`} onClick={() => choose(list.kind)}>
                {tabLabel(list, data?.counts)}
              </button>
            ))}
          </div>
          <Select
            label="Fault"
            value={fault}
            options={faultOptions(data)}
            onChange={(value) => {
              setFault(value);
              setOffset(0);
            }}
          />
          {kind === REWRITTEN && (
            <label className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={nameRemoved}
                onChange={(event) => {
                  setNameRemoved(event.target.checked);
                  setOffset(0);
                }}
              />
              {nameRemovedLabel(data)}
            </label>
          )}
          {data && <span className="text-slate-500">{totalText(data.total, fault, nameRemoved && kind === REWRITTEN)}</span>}
          <span className="ms-auto">
            <Pager offset={offset} limit={PAGE_SIZE} total={data?.total ?? 0} onChange={setOffset} />
          </span>
        </div>
        <PanelState loading={listing.loading} error={listing.error} hasData={Boolean(data)} onRetry={listing.reload} empty={data?.items.length === 0} emptyText="No claim here.">
          <ul className="divide-y divide-slate-100 rounded border border-slate-200 bg-white">
            {(data?.items ?? []).map((item) =>
              data.kind === DROPPED ? (
                <DroppedItem key={item.short_id} item={item} busy={off} onRevert={revert} />
              ) : (
                <RewrittenItem key={item.short_id} item={item} overview={overview} busy={off} onRevert={revert} />
              ),
            )}
          </ul>
        </PanelState>
      </div>
    </Panel>
  );
}
