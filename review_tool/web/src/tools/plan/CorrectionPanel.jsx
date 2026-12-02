import { useState } from "react";
import { Bidi, createApi, formatDateTime, TextArea, ToolLink, useJobs } from "@shell";
import { changedText, correctionPath, formChanged, isRepair, linesFromNames, namesFromLines, nextRunLines, PRIVACY_TOOL, restorePath, undoCorrectionPath } from "./claimConversation.js";
import { faultLabel } from "./repairedClaims.js";

// Correcting a claim's wording, inside the claim dialog: "Correct the claim…" opens its text
// and the entity names it gives (one per line); Save writes only the edited claims file,
// through the Privacy tool's server (the claims file's one writer), which keeps what step 3
// wrote in `_correction` so "Undo the correction" can put it back. A corrected claim shows
// what it was before and what the next runs will do with it (worked out by the server). A
// claim the claim repair rewrote says "Repaired" with the faults and the note; "Undo the
// repair" is final. A claim the repair dropped shows why, with "Restore" (final too) instead of
// the correction.

const privacy = createApi(PRIVACY_TOOL);
const CLAIMS_KEY = "claims";

function RepairWhy({ faults, note }) {
  return (
    <p className="text-xs text-slate-600">
      {faults.length > 0 && <span>Faults: {faults.map(faultLabel).join(", ")}. </span>}
      {note}
    </p>
  );
}

function Before({ correction }) {
  return (
    <div className="space-y-1">
      {isRepair(correction) && <RepairWhy faults={correction.faults ?? []} note={correction.note} />}
      <p className="text-xs text-slate-500">{changedText(correction, formatDateTime(correction.at))} Step 3 wrote:</p>
      <Bidi as="p" className="leading-relaxed text-slate-600">{correction.text_before}</Bidi>
      <p className="text-xs text-slate-500">
        Names it gave:{" "}
        {correction.entities_before.length === 0 ? "none" : correction.entities_before.map((name, index) => <span key={name}>{index > 0 && ", "}<Bidi>{name}</Bidi></span>)}
      </p>
    </div>
  );
}

function CorrectionForm({ claim, busy, onSave, onCancel }) {
  const [text, setText] = useState(claim.claim_text);
  const [names, setNames] = useState(linesFromNames(claim.entities));
  const ready = text.trim() !== "" && formChanged(claim, text, names);
  return (
    <form
      className="space-y-3 rounded-md border border-slate-200 p-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (ready && !busy) onSave(text, namesFromLines(names));
      }}
    >
      <label className="block space-y-1">
        <span className="text-xs font-medium text-slate-600">The claim's text</span>
        <TextArea value={text} onChange={setText} rows={4} autoFocus />
      </label>
      <label className="block space-y-1">
        <span className="text-xs font-medium text-slate-600">Names of the entities it names, one per line</span>
        <TextArea value={names} onChange={setNames} rows={3} />
        <span className="block text-xs text-slate-500">
          As the claim names them. The Entities step also files a claim under any entity name its text still mentions.
        </span>
      </label>
      <div className="flex justify-end gap-2">
        <button type="button" className="btn" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
        <button type="submit" className="btn btn-primary" disabled={busy || !ready}>
          Save the correction
        </button>
      </div>
    </form>
  );
}

export function CorrectionPanel({ answer, onSaved }) {
  const { claim, next_run: nextRun } = answer;
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const running = useJobs().runningByArtifact?.[CLAIMS_KEY];
  const send = async (path, body) => {
    setBusy(true);
    setError("");
    try {
      await privacy.post(path, body);
      setEditing(false);
      onSaved();
    } catch (cause) {
      setError(cause?.message || String(cause));
    } finally {
      setBusy(false);
    }
  };
  const lines = nextRunLines(nextRun);
  if (claim.dropped) {
    return (
      <section className="space-y-2">
        <div className="note note-warning space-y-1">
          <p className="font-medium">The claim repair dropped this claim on {formatDateTime(claim.dropped.at)}: it is on no page.</p>
          <RepairWhy faults={claim.dropped.faults ?? []} note={claim.dropped.note} />
        </div>
        <button type="button" className="btn btn-sm" disabled={busy || Boolean(running)} onClick={() => send(restorePath(claim.claim_id))} title="Final: the repair never touches this claim again">
          Restore the claim
        </button>
        {error && (
          <p role="alert" dir="auto" className="text-sm text-rose-700">
            {error}
          </p>
        )}
      </section>
    );
  }
  return (
    <section className="space-y-2">
      {claim.correction && <Before correction={claim.correction} />}
      {lines.length > 0 && (
        <div className="note note-info space-y-1">
          <p className="font-medium">What happens next</p>
          {lines.map((line) => (
            <p key={line}>{line}</p>
          ))}
        </div>
      )}
      {claim.privacy_pending && (
        <p className="note note-warning">
          This claim still has contact details waiting for a decision on the{" "}
          <ToolLink toolId={PRIVACY_TOOL} newTab className="underline">Privacy page</ToolLink>. Decide there first, then correct it.
        </p>
      )}
      {running && <p className="note note-warning"><Bidi>{running.title}</Bidi> is rewriting the claims file. Correct the claim after it finishes.</p>}
      {editing ? (
        <CorrectionForm claim={claim} busy={busy} onCancel={() => setEditing(false)} onSave={(text, names) => send(correctionPath(claim.claim_id), { text, entities: names })} />
      ) : (
        <div className="flex flex-wrap gap-2">
          <button type="button" className="btn btn-sm" disabled={busy || claim.privacy_pending || Boolean(running)} onClick={() => setEditing(true)}>
            Correct the claim…
          </button>
          {claim.correction && (
            <button
              type="button"
              className="btn btn-sm"
              disabled={busy || Boolean(running)}
              onClick={() => send(undoCorrectionPath(claim.claim_id))}
              title={isRepair(claim.correction) || claim.correction.after_repair ? "Final: the repair never touches this claim again" : undefined}
            >
              {isRepair(claim.correction) ? "Undo the repair" : "Undo the correction"}
            </button>
          )}
        </div>
      )}
      {error && (
        <p role="alert" dir="auto" className="text-sm text-rose-700">
          {error}
        </p>
      )}
    </section>
  );
}
