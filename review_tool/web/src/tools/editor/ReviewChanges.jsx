import { useState } from "react";
import { ChangeLegend, Panel, PanelState } from "@shell";
import { ChangePassages, Leaving, Stopped, Warnings } from "./ChangeView.jsx";
import { BUILD_NOTE, changeLegend, saveLabel, TOOL_ID } from "./editor.js";

// "Review changes": what the owner's change does to the page, as the server checked it (POST
// /check), before anything is stored. The changed passages, each ONE text (red struck: out;
// green: in), under the legend; then what cannot be saved (refused), the warnings, the claims
// that leave the page and the waiting proposals that stop fitting; an optional note; and, in
// the footer, "Save" ("Save anyway" with warnings). A restore of an earlier save is reviewed the
// same way ("Restore"). Nothing is stored before that button.

export function ReviewChanges({ title, check, restore, busy, onBack, onSave, titles }) {
  const [note, setNote] = useState("");
  const data = check.data;
  const label = saveLabel(data, Boolean(restore));
  const warned = Boolean(data?.warnings?.length);
  const footer = (
    <div className="flex flex-wrap items-center gap-2">
      <button type="button" className="btn min-h-[2.75rem]" disabled={busy} onClick={onBack}>
        ‹ Back to editing
      </button>
      {label && (
        <button type="button" className={`btn min-h-[2.75rem] ${warned ? "btn-danger" : "btn-primary"} ms-auto`} disabled={busy || check.loading} onClick={() => onSave(note, warned)}>
          {label}
        </button>
      )}
    </div>
  );
  return (
    <Panel title={restore ? `Restore ${restore}` : "Review changes"} subtitle={title} footer={footer}>
      <PanelState loading={check.loading} error={check.error} hasData={Boolean(data)} onRetry={check.reload}>
        {data && (
          <div className="mx-auto max-w-3xl space-y-4 p-3 text-sm sm:p-4">
            {data.refused.map((reason, index) => (
              <p key={index} className="note note-danger">
                Cannot be saved: {reason}
              </p>
            ))}
            {data.edits.length > 0 && (
              <>
                <ChangeLegend toolId={TOOL_ID} counts={changeLegend(data)} noun="change" plainNote="Each changed passage is shown once, with the text around it in grey." />
                <ChangePassages change={data} titles={titles} />
              </>
            )}
            <Warnings warnings={data.warnings} />
            <Leaving leaving={data.leaving} />
            <Leaving leaving={data.returning} title="Claims that come back to the page" />
            <Stopped stopped={data.stopped} />
            {data.sentences > 0 && (
              <p className="text-xs text-slate-500">
                The sentences you typed or changed ({data.sentences}) are saved as proofread: the language editor does not send them again.
              </p>
            )}
            {label && (
              <label className="block space-y-1">
                <span className="text-slate-600">Note (optional): why this change</span>
                <textarea className="field block min-h-[3rem] w-full text-base" dir="auto" value={note} onChange={(event) => setNote(event.target.value)} disabled={busy} />
              </label>
            )}
            <p className="text-xs text-slate-500">{BUILD_NOTE}</p>
          </div>
        )}
      </PanelState>
    </Panel>
  );
}
