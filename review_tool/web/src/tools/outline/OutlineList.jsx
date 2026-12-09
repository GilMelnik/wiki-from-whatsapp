import { Bidi, formatCount, ItemList } from "@shell";
import { pageMarkCount, pageSizeText, PAGES_VIEW, SUGGESTIONS_VIEW, FIXES_VIEW, foldText, itemKind } from "./selection.js";
import { shownPages } from "./outline.js";
import { emptyText, statusText } from "./fixes.js";

// The list column of the Outline tool: a switch between the suggested moves, the pages and the
// proposed fixes at its top (remembered in the browser), then the rows of the chosen view in
// the shared ItemList. Fixes: the pages whose fixes wait for a decision, each with how many,
// the decided pages folded under one row; one line when there is nothing to decide. Suggestions: by group in file order (the group's title and how many wait as the
// heading), the waiting ones first, the others folded under one row per group (opened with a
// click; j / k pass over it). Pages: the
// plan's pages under their categories, each with its size and how many suggestions name it.

const VIEWS = [
  { id: SUGGESTIONS_VIEW, label: "Suggestions" },
  { id: PAGES_VIEW, label: "Pages" },
  { id: FIXES_VIEW, label: "Fixes" },
];

const STATE_BADGES = { moved: "badge-emerald", dismissed: "badge-slate", unusable: "badge-rose" };
const STATE_LABELS = { moved: "Moved", dismissed: "Dismissed", unusable: "Cannot be used" };

/** The view switch (tabs). */
function ViewSwitch({ view, waiting, fixesWaiting, onView }) {
  return (
    <div className="flex w-full rounded border border-slate-300" role="tablist">
      {VIEWS.map((option) => (
        <button
          key={option.id}
          type="button"
          role="tab"
          aria-selected={view === option.id}
          className={`flex-1 px-3 py-1.5 text-sm ${view === option.id ? "bg-blue-600 text-white" : "bg-white hover:bg-slate-100"}`}
          onClick={() => onView(option.id)}
        >
          {option.label}
          {option.id === SUGGESTIONS_VIEW && waiting > 0 && <span className="badge badge-amber ms-1.5">{formatCount(waiting)}</span>}
          {option.id === FIXES_VIEW && fixesWaiting > 0 && (
            <span className="badge badge-amber ms-1.5" title="Pages whose fixes wait for a decision">
              {formatCount(fixesWaiting)}
            </span>
          )}
        </button>
      ))}
    </div>
  );
}

function SuggestionRow({ row }) {
  if (row.kind === "fold") {
    return (
      <span className="flex items-center gap-2 text-xs text-slate-500">
        <span aria-hidden>{row.open ? "▾" : "▸"}</span>
        <span>{foldText(row.group)}</span>
      </span>
    );
  }
  const { item } = row;
  return (
    <span className="flex flex-col gap-0.5">
      <span className="flex items-start gap-2">
        <span className={`badge shrink-0 ${item.blocks ? "badge-sky" : "badge-slate"}`}>{itemKind(item)}</span>
        <Bidi className="min-w-0 flex-1 font-medium">{item.blocks ? item.new_heading : item.heading}</Bidi>
        {item.state !== "waiting" && <span className={`badge shrink-0 ${STATE_BADGES[item.state]}`}>{STATE_LABELS[item.state]}</span>}
      </span>
      {item.blocks && (
        <span className="text-xs text-slate-500">
          from <Bidi>{item.heading}</Bidi>
        </span>
      )}
      <span className="text-xs text-slate-600">
        <Bidi>{item.title ?? item.page_id}</Bidi> <span aria-label="to">→</span> <Bidi>{item.target_title ?? item.target_page_id}</Bidi>
      </span>
    </span>
  );
}

function PageRow({ page }) {
  const count = pageMarkCount(page);
  return (
    <span className="flex items-start gap-2">
      <span className="min-w-0 flex-1">
        <Bidi className="block">{page.title}</Bidi>
        <span className="text-xs text-slate-500">{pageSizeText(page)}</span>
      </span>
      {page.due && <span className="badge badge-sky shrink-0">Due</span>}
      {count > 0 && (
        <span className="badge badge-amber shrink-0" title="Waiting suggestions on this page">
          {formatCount(count)} suggested
        </span>
      )}
    </span>
  );
}

function FixRow({ row }) {
  if (row.kind === "fold") {
    return (
      <span className="flex items-center gap-2 text-xs text-slate-500">
        <span aria-hidden>{row.open ? "▾" : "▸"}</span>
        <span>{formatCount(row.count)} decided {row.count === 1 ? "page" : "pages"}</span>
      </span>
    );
  }
  const { page } = row;
  return (
    <span className="flex items-start gap-2">
      <span className="min-w-0 flex-1">
        <Bidi className="block">{page.title ?? page.page_id}</Bidi>
        <span className="text-xs text-slate-500">{statusText(page)}</span>
      </span>
      {page.proposed > 0 && (
        <span className="badge badge-amber shrink-0" title="Fixes that wait for a decision">
          {formatCount(page.proposed)}
        </span>
      )}
    </span>
  );
}

function FixesList({ fixes, rows, fixPageId, onFixRow }) {
  const empty = emptyText(fixes);
  return (
    <>
      {empty && <p className="p-4 text-center text-sm text-slate-500">{empty}</p>}
      {rows.length > 0 && (
        <ItemList items={rows} getKey={(row) => row.key} selectedKey={fixPageId} onSelect={onFixRow} sectionOf={(row) => row.section} stepsOver={(row) => row.kind === "fold"} renderItem={(row) => <FixRow row={row} />} />
      )}
    </>
  );
}

/** The list column: `view` and its rows; `onSelect(key)` for a suggestion row (or a fold
 *  row), `onPage(id)` for a page, `onFixRow(key)` for a row of the Fixes view (`fixRows`:
 *  `fixes` is GET /fixes); `busy`: a move or a decision is on its way, nothing in the list can
 *  be chosen meanwhile. */
export function OutlineList({ view, onView, suggestions, rows, selectedKey, onSelect, pages, pageId, onPage, query, onQuery, busy, fixes, fixRows, fixPageId, onFixRow }) {
  const shown = view === PAGES_VIEW ? shownPages(pages, { query }) : [];
  return (
    <div className={`flex min-h-0 flex-1 flex-col ${busy ? "pointer-events-none opacity-60" : ""}`} aria-busy={busy}>
      <div className="shrink-0 space-y-2 border-b border-slate-200 p-2">
        <ViewSwitch view={view} waiting={suggestions?.counts?.waiting ?? 0} fixesWaiting={fixes?.pages_waiting ?? 0} onView={onView} />
        {view === PAGES_VIEW && (
          <input type="search" dir="auto" className="field w-full text-base" placeholder="Find a page or heading…" aria-label="Find a page or heading" value={query} onChange={(event) => onQuery(event.target.value)} />
        )}
      </div>
      {view === FIXES_VIEW ? (
        <FixesList fixes={fixes} rows={fixRows} fixPageId={fixPageId} onFixRow={onFixRow} />
      ) : view === SUGGESTIONS_VIEW ? (
        <SuggestionsList suggestions={suggestions} rows={rows} selectedKey={selectedKey} onSelect={onSelect} />
      ) : shown.length === 0 ? (
        <p className="p-6 text-center text-sm text-slate-500">No page matches.</p>
      ) : (
        <ItemList items={shown} getKey={(page) => page.id} selectedKey={pageId} onSelect={onPage} sectionOf={(page) => page.path.join(" › ")} renderItem={(page) => <PageRow page={page} />} />
      )}
    </div>
  );
}

function SuggestionsList({ suggestions, rows, selectedKey, onSelect }) {
  if (suggestions?.problem) {
    return (
      <p className="note note-danger m-2" dir="auto">
        {suggestions.problem}
      </p>
    );
  }
  if (!suggestions?.exists) return <p className="p-6 text-center text-sm text-slate-500">No suggested moves: the file of suggestions does not exist.</p>;
  return (
    <ItemList
      items={rows}
      getKey={(row) => row.key}
      selectedKey={selectedKey}
      onSelect={onSelect}
      sectionOf={(row) => row.section}
      stepsOver={(row) => row.kind === "fold"}
      renderItem={(row) => <SuggestionRow row={row} />}
    />
  );
}
