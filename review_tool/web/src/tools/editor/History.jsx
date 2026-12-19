import { Bidi, formatDateTime, Ltr } from "@shell";
import { ChangePassages, Leaving } from "./ChangeView.jsx";
import { historyLine, tookOff } from "./editor.js";

// "History": every save of the page, the newest first: when, the note, the differences drawn as
// ONE text each (red struck: out; green: in), the claims it took off the page, and "Restore
// this" where every text it put in still stands on the page; else why not (the text changed
// since: what the save changed is shown, to be typed again by hand; or it was undone).

const STATUS_BADGES = { accepted: null, undone: { tone: "badge-slate", text: "Undone" } };

function Entry({ entry, busy, onRestore, titles, claims }) {
  const badge = STATUS_BADGES[entry.status];
  return (
    <section className="card space-y-3">
      <header className="flex flex-wrap items-center gap-2">
        <Ltr className="text-xs text-slate-500">{entry.id}</Ltr>
        {entry.kind === "restore" && <span className="badge badge-sky">Restore</span>}
        {badge && <span className={`badge ${badge.tone}`}>{badge.text}</span>}
        <span className="text-xs text-slate-500">{historyLine(entry, formatDateTime(entry.decided_at))}</span>
        {entry.restorable && (
          <button type="button" className="btn btn-sm ms-auto min-h-[2.5rem]" disabled={busy} onClick={() => onRestore(entry.id)}>
            Restore this
          </button>
        )}
      </header>
      {entry.note && (
        <Bidi as="p" className="break-words text-sm">
          {entry.note}
        </Bidi>
      )}
      {!entry.restorable && entry.why_not && <p className="note note-plain text-xs">{entry.why_not}</p>}
      <ChangePassages change={entry} titles={titles} />
      <Leaving leaving={tookOff(entry, claims)} title="Claims it took off the page" />
      {entry.warnings.length > 0 && <p className="text-xs text-slate-500">Saved with warnings: {entry.warnings.join(" / ")}</p>}
    </section>
  );
}

/** The page's history (GET /page `history`; `claims`: GET /page `claims`). */
export function History({ history, busy, onRestore, titles, claims }) {
  if (!history?.length) return <p className="text-sm text-slate-500">No save of this page yet.</p>;
  return (
    <div className="space-y-3">
      {history.map((entry) => (
        <Entry key={entry.id} entry={entry} busy={busy} onRestore={onRestore} titles={titles} claims={claims} />
      ))}
    </div>
  );
}
