import { useMemo, useState } from "react";
import { Bidi, countText } from "@shell";
import { countsText, targetPages } from "./outline.js";

// The controls of a move, in the move panel: for a paragraph, the heading it gets on the
// target (typed by the owner, prefilled from a suggestion) and how many paragraphs go (a
// suggestion's run is fixed; otherwise "Take the next one too"); the target page, searchable
// by title; the place on it. Every change previews the move again (the panel does it).

/** The heading a paragraph gets on the target, and the run of paragraphs that goes. */
export function ParagraphFields({ heading, onHeading, run, total, onRun, fixed }) {
  return (
    <div className="space-y-2">
      <label className="section-title mb-0 block" htmlFor="outline-new-heading">
        Heading on the target page
      </label>
      <input
        id="outline-new-heading"
        type="text"
        dir="auto"
        lang="he"
        className="field w-full text-base"
        placeholder="Type the new section's heading…"
        value={heading}
        onChange={(event) => onHeading(event.target.value)}
      />
      <p className="text-xs text-slate-500">One line of plain text. It becomes a section heading on the target page (or a sub-section heading, by the place you choose).</p>
      <p className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
        <span>{run.count === 1 ? "One paragraph moves" : `${countText(run.count, "paragraph")} move together`}</span>
        {fixed ? (
          <span className="text-slate-500">(as suggested)</span>
        ) : (
          <>
            <button type="button" className="btn btn-sm" disabled={run.index + run.count >= total} onClick={() => onRun({ ...run, count: run.count + 1 })}>
              Take the next one too
            </button>
            {run.count > 1 && (
              <button type="button" className="btn btn-sm btn-quiet" onClick={() => onRun({ ...run, count: run.count - 1 })}>
                One fewer
              </button>
            )}
          </>
        )}
      </p>
    </div>
  );
}

function PageButton({ page, selected, onClick }) {
  return (
    <button type="button" className={`list-row ${selected ? "list-row-selected" : ""}`} aria-pressed={selected} onClick={onClick}>
      <Bidi className="block text-base">{page.title}</Bidi>
      <span className="flex flex-wrap gap-x-2 text-xs text-slate-500">
        <Bidi>{page.path.join(" › ")}</Bidi>
        <span>
          {countsText(page)}
          {page.due ? " · due for step 8" : ""}
        </span>
      </span>
    </button>
  );
}

/** The target page: the chosen one with "Change", or a search over the written pages. */
export function TargetPicker({ pages, sourceId, target, suggestedId, onTarget }) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(!target);
  const candidates = useMemo(() => targetPages(pages, sourceId, query), [pages, sourceId, query]);
  const choose = (page) => {
    onTarget(page.id);
    setOpen(false);
    setQuery("");
  };
  return (
    <div className="space-y-2">
      <p className="section-title mb-0">Target page</p>
      {target && !open && (
        <div className="flex flex-wrap items-center gap-2">
          <Bidi className="text-base font-semibold">{target.title}</Bidi>
          {target.id === suggestedId && <span className="badge badge-amber">suggested</span>}
          <button type="button" className="btn btn-sm" onClick={() => setOpen(true)}>
            Change…
          </button>
        </div>
      )}
      {open && (
        <>
          <input type="search" dir="auto" className="field w-full text-base" placeholder="Search the pages by title…" aria-label="Search the target page" value={query} onChange={(event) => setQuery(event.target.value)} />
          <ul className="max-h-60 divide-y divide-slate-100 overflow-y-auto rounded border border-slate-200 bg-white" aria-label="Pages">
            {candidates.map((page) => (
              <li key={page.id}>
                <PageButton page={page} selected={page.id === target?.id} onClick={() => choose(page)} />
              </li>
            ))}
            {candidates.length === 0 && <li className="p-3 text-sm text-slate-500">No written page matches.</li>}
          </ul>
          {target && (
            <button type="button" className="btn btn-sm btn-quiet" onClick={() => setOpen(false)}>
              Keep <Bidi>{target.title}</Bidi>
            </button>
          )}
        </>
      )}
    </div>
  );
}

/** The place on the target (`options`: outline.placeOptions). */
export function PlaceField({ target, options, option, onPlace }) {
  return (
    <div className="space-y-1">
      <label className="section-title mb-0 block" htmlFor="outline-place">
        Place on <Bidi>{target.title}</Bidi>
      </label>
      <select id="outline-place" dir="auto" className="field w-full text-base" value={option?.value ?? ""} onChange={(event) => onPlace(event.target.value)}>
        {options.map((item) => (
          <option key={item.value} value={item.value}>
            {item.label}
          </option>
        ))}
      </select>
    </div>
  );
}
