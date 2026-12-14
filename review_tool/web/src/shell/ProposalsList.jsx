import { formatCount } from "./format.js";
import { ItemList } from "./ItemList.jsx";
import { Panel } from "./Panel.jsx";
import { statusText, waitingPage } from "./proposals.js";
import { PanelState } from "./states.jsx";
import { Bidi } from "./text.jsx";
import { UpdateBadges } from "./LastUpdate.jsx";

// A page the last update asked, and how many of its proposals are of those asks.
const PAGE_UPDATE_BADGES = { asked: "Asked by the last update" };

// The list of a kind of proposal (`shown`: its useProposals) and the main panel while no page
// of it is chosen. The rows: the pages whose proposals wait for a decision, each with its counts
// and the badges its kind gives (`kind.rowBadges`: how many fixes wait; how many mistakes and
// rewordings), the decided pages folded under one row; one line when there is nothing to decide.
// A page the last update asked says so.

function ProposalRow({ row, kind }) {
  if (row.kind === "fold") {
    return (
      <span className="flex items-center gap-2 text-xs text-slate-500">
        <span aria-hidden>{row.open ? "▾" : "▸"}</span>
        <span>
          {formatCount(row.count)} decided {row.count === 1 ? "page" : "pages"}
        </span>
      </span>
    );
  }
  const { page } = row;
  const badges = kind.rowBadges(page);
  return (
    <span className="flex flex-wrap items-start gap-x-2 gap-y-1">
      <span className="min-w-0 flex-1">
        <Bidi className="block">{page.title ?? page.page_id}</Bidi>
        <span className="text-xs text-slate-500">{statusText(page)}</span>
        <UpdateBadges item={page} labels={PAGE_UPDATE_BADGES} className="mt-0.5" />
      </span>
      {badges.length > 0 && (
        <span className="flex shrink-0 flex-wrap gap-1">
          {badges.map((badge) => (
            <span key={badge.key} className={`badge ${badge.tone}`} title={badge.title}>
              {badge.text}
            </span>
          ))}
        </span>
      )}
    </span>
  );
}

/** The rows of a list of proposals (`shown`: its useProposals). */
export function ProposalsList({ shown }) {
  const empty = shown.kind.emptyText(shown.list);
  return (
    <>
      {empty && <p className="p-4 text-center text-sm text-slate-500">{empty}</p>}
      {shown.rows.length > 0 && (
        <ItemList items={shown.rows} getKey={(row) => row.key} selectedKey={shown.pageId} onSelect={shown.onRow} sectionOf={(row) => row.section} stepsOver={(row) => row.kind === "fold"} renderItem={(row) => <ProposalRow row={row} kind={shown.kind} />} />
      )}
    </>
  );
}

/** The main panel of a list of proposals when no page is chosen (`shown`: its useProposals;
 *  `back`: the way back on a phone). */
export function ProposalsOverview({ shown, back }) {
  const { kind, list, resource } = shown;
  const first = waitingPage(list, null, 1);
  const empty = kind.emptyText(list);
  return (
    <Panel title={kind.title} subtitle={list ? kind.summary(list) : null} actions={back}>
      <PanelState loading={resource.loading} error={resource.error} hasData={Boolean(list)} onRetry={resource.reload}>
        <div className="max-w-4xl space-y-4 p-4 text-sm">
          <p className="text-slate-600">{kind.overview}</p>
          {empty && <p className="note note-plain">{empty}</p>}
          {first && (
            <button type="button" className="btn btn-primary" onClick={() => shown.showPage(first)}>
              {kind.openLabel}
            </button>
          )}
        </div>
      </PanelState>
    </Panel>
  );
}
