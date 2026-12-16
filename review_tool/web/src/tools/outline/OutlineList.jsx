import { Bidi, changedByUpdate, formatCount, ItemList, ProposalsList, UpdateBadges } from "@shell";
import { pageMarkCount, pageSizeText, PAGES_VIEW, SUGGESTIONS_VIEW, FIXES_VIEW, foldText, itemKind, REFINE_VIEW } from "./selection.js";
import { shownPages } from "./outline.js";
import { FIXES_KIND } from "./fixes.js";
import { REFINE_KIND } from "./refine.js";

// The list column of the Outline tool: a switch between the suggested moves, the pages, the
// proposed fixes and the refined sections at its top (remembered in the browser), then the rows
// of the chosen view in the shared ItemList. Fixes and Refining (the shell's list of proposals,
// each with its kind's words): the pages whose proposals wait for a decision, each with how
// many, the decided pages folded under one row; one line when there is nothing to decide. (The language edits step 11 proposes have a tab of
// their own, Proofreading.) Suggestions: by group in file order (the group's title and how many wait as the
// heading), the waiting ones first, the others folded under one row per group (opened with a
// click; j / k pass over it). Pages: the
// plan's pages under their categories, each with its size and how many suggestions name it.
// "Changed by the last update" (`updated`) keeps the pages it asked, its fixes and its new
// suggestions (each marked in every view).

const VIEWS = [
  { id: SUGGESTIONS_VIEW, label: "Suggestions" },
  { id: PAGES_VIEW, label: "Pages" },
  { id: FIXES_VIEW, label: FIXES_KIND.tab, kind: FIXES_KIND },
  { id: REFINE_VIEW, label: REFINE_KIND.tab, kind: REFINE_KIND },
];

const STATE_BADGES = { moved: "badge-emerald", dismissed: "badge-slate", unusable: "badge-rose" };
// What the last update did (an item's or a page's `update`).
const SUGGESTION_UPDATE_BADGES = { new: "New" };
const PAGE_UPDATE_BADGES = { asked: "Asked by the last update" };
const STATE_LABELS = { moved: "Moved", dismissed: "Dismissed", unusable: "Cannot be used" };

/** The view switch (tabs); `proposals`: the lists of proposals by view id (useProposals). */
function ViewSwitch({ view, waiting, proposals, onView }) {
  return (
    <div className="flex w-full rounded border border-slate-300" role="tablist">
      {VIEWS.map((option) => {
        const pagesWaiting = option.kind ? (proposals[option.id]?.list?.pages_waiting ?? 0) : 0;
        return (
          <button
            key={option.id}
            type="button"
            role="tab"
            aria-selected={view === option.id}
            className={`flex-1 px-1.5 py-1.5 text-sm ${view === option.id ? "bg-blue-600 text-white" : "bg-white hover:bg-slate-100"}`}
            onClick={() => onView(option.id)}
          >
            {option.label}
            {option.id === SUGGESTIONS_VIEW && waiting > 0 && <span className="badge badge-amber ms-1">{formatCount(waiting)}</span>}
            {pagesWaiting > 0 && (
              <span className="badge badge-amber ms-1" title={option.kind.waitingTitle}>
                {formatCount(pagesWaiting)}
              </span>
            )}
          </button>
        );
      })}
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
      <UpdateBadges item={item} labels={SUGGESTION_UPDATE_BADGES} />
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
        <UpdateBadges item={page} labels={PAGE_UPDATE_BADGES} className="mt-0.5" />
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

/** The list column: `view` and its rows; `onSelect(key)` for a suggestion row (or a fold
 *  row), `onPage(id)` for a page; `proposals`: the Fixes and Refining views by id
 *  (useProposals: their lists, rows and choices); `busy`: a move or a decision is on its way,
 *  nothing in the list can be chosen meanwhile. */
export function OutlineList({ view, onView, suggestions, rows, selectedKey, onSelect, pages, pageId, onPage, query, onQuery, busy, proposals, updated = false }) {
  const found = view === PAGES_VIEW ? shownPages(pages, { query }) : [];
  const shown = updated ? found.filter(changedByUpdate) : found;
  return (
    <div className={`flex min-h-0 flex-1 flex-col ${busy ? "pointer-events-none opacity-60" : ""}`} aria-busy={busy}>
      <div className="shrink-0 space-y-2 border-b border-slate-200 p-2">
        <ViewSwitch view={view} waiting={suggestions?.counts?.waiting ?? 0} proposals={proposals} onView={onView} />
        {view === PAGES_VIEW && (
          <input type="search" dir="auto" className="field w-full text-base" placeholder="Find a page or heading…" aria-label="Find a page or heading" value={query} onChange={(event) => onQuery(event.target.value)} />
        )}
      </div>
      {proposals[view] ? (
        <ProposalsList shown={proposals[view]} />
      ) : view === SUGGESTIONS_VIEW ? (
        <SuggestionsList suggestions={suggestions} rows={rows} selectedKey={selectedKey} onSelect={onSelect} />
      ) : shown.length === 0 ? (
        <p className="p-6 text-center text-sm text-slate-500">{updated ? "The last update asked no page that matches." : "No page matches."}</p>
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
