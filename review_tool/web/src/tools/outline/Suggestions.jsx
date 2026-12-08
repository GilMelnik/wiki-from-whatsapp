import { Bidi } from "@shell";
import { suggestionCounts } from "./outline.js";

// The suggested section moves of the placement check, by group: what each item is now
// (waiting, moved, dismissed, cannot be used and why), whole sections and single paragraphs
// told apart. A waiting one opens its section in the outline; a dismissed one can be
// restored. Nothing when there is no file.

const STATE_BADGES = { waiting: "badge-amber", moved: "badge-emerald", dismissed: "badge-slate", unusable: "badge-rose" };
const STATE_LABELS = { waiting: "Waiting", moved: "Moved", dismissed: "Dismissed", unusable: "Cannot be used" };

export function SuggestionsPanel({ suggestions, onRestore, onShow }) {
  if (!suggestions || (!suggestions.exists && !suggestions.problem)) return null;
  if (suggestions.problem) return <p className="note note-danger" dir="auto">{suggestions.problem}</p>;
  return (
    <details className="card">
      <summary className="cursor-pointer text-sm font-medium">Suggested section moves · {suggestionCounts(suggestions.counts)}</summary>
      <div className="mt-2 space-y-3">
        {suggestions.groups.map((group) => (
          <section key={group.id} className="space-y-2">
            <p className="font-medium">{group.title}</p>
            <p className="text-sm text-slate-600">{group.why}</p>
            <ul className="space-y-2">
              {group.items.map((item) => (
                <li key={`${item.page_id}:${item.heading}:${item.parent}:${item.blocks ?? ""}`} className="flex flex-wrap items-center gap-2 text-sm">
                  <span className={`badge ${STATE_BADGES[item.state]}`}>{STATE_LABELS[item.state]}</span>
                  <span className="badge badge-slate">{item.blocks ? "Paragraph" : "Section"}</span>
                  {item.blocks && <span className="text-slate-500">of</span>}
                  <Bidi className="font-medium">{item.heading}</Bidi>
                  <span className="text-slate-500">
                    on <Bidi>{item.title ?? item.page_id}</Bidi> → <Bidi>{item.state === "moved" ? item.moved_to : (item.target_title ?? item.target_page_id)}</Bidi>
                  </span>
                  {item.blocks && (
                    <span className="text-slate-500">
                      as <Bidi className="font-medium text-slate-800">{item.new_heading}</Bidi>
                    </span>
                  )}
                  {item.note && <span className="text-slate-600">· {item.note}</span>}
                  {item.reason && <span className="text-rose-700">· {item.reason}</span>}
                  {item.state === "waiting" && (
                    <button type="button" className="btn btn-sm" onClick={() => onShow(item)}>
                      Show
                    </button>
                  )}
                  {item.state === "dismissed" && (
                    <button type="button" className="btn btn-sm" onClick={() => onRestore(item)}>
                      Restore
                    </button>
                  )}
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </details>
  );
}
