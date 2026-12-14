import { Bidi, CorrectedBadge, countText, formatCount, Ltr, RepairedBadge, stanceOf, titleOf, UpdateBadges } from "@shell";
import { closestPages } from "./assign.js";
import { ConversationButton } from "./ConversationDialog.jsx";
import { CLAIM_UPDATE_BADGES, percent } from "./plan.js";

// One claim in an assignment list: its text, stance, support, last date, labels, the
// classifier's probability for this page / label, where else it is (for a claim on no page:
// the pages the classifier found closest), a mark for claims the owner pinned by hand and for
// ids the next assignment run will change. A probability under the step's own bar (its
// decision rules, from the server) is marked. Clicking the row (or its box) picks it for a
// bulk move; a claim of the last update says "New"; a row without `onToggle` has no box (its actions are its own, in `children`, shown
// under the claim). "Conversation" opens the claim in its conversation (ConversationDialog.jsx).

function Quoted({ overview, id }) {
  return <>“<Bidi>{titleOf(overview, id)}</Bidi>”</>;
}

function Where({ row, overview, scope, itemId }) {
  if (!row.record) return <span className="badge badge-amber">New: not assigned yet</span>;
  const pages = row.pages ?? [];
  if (pages.length === 0) return scope === "unplaced" ? null : <span className="badge badge-slate">On no page</span>;
  if (scope === "page") {
    if (row.role === "mention") return <span>Primary page: <Quoted overview={overview} id={pages[0]} /></span>;
    return pages[1] ? <span>Also on <Quoted overview={overview} id={pages[1]} /></span> : null;
  }
  return (
    <span>
      On <Quoted overview={overview} id={pages[0]} />
      {pages[1] && <> · also <Quoted overview={overview} id={pages[1]} /></>}
    </span>
  );
}

function Closest({ overview, pages }) {
  if (pages.length === 0) return <span>No page came close</span>;
  return (
    <span title="The pages the classifier found closest, with its probabilities">
      Closest:{" "}
      {pages.map(({ id, probability }, index) => (
        <span key={id}>
          {index > 0 && " · "}
          <Quoted overview={overview} id={id} /> {percent(probability)}
        </span>
      ))}
    </span>
  );
}

function Waiting({ row }) {
  const moved = Object.entries(row.redirected ?? {});
  const dropped = row.dropped ?? [];
  if (moved.length === 0 && dropped.length === 0) return null;
  const title = "These ids are no longer in the plan; the next assignment run will update the claim";
  return (
    <span className="badge badge-amber" title={title}>
      Waiting for the assignment run:{" "}
      {moved.map(([from, to]) => (
        <Ltr key={from} className="me-1">{`${from}→${to}`}</Ltr>
      ))}
      {dropped.map((id) => (
        <Ltr key={id} className="me-1 line-through">{id}</Ltr>
      ))}
    </span>
  );
}

export function ClaimRow({ row, overview, scope, itemId, picked, onToggle, pickable = Boolean(row.record && onToggle), children }) {
  const stance = stanceOf(row.stance);
  const thresholds = overview.assignments?.thresholds ?? {};
  const bar = scope === "label" ? thresholds.label : thresholds.page;
  const labels = (row.labels ?? []).filter((id) => !(scope === "label" && id === itemId));
  const closest = row.record && !row.missing && (row.pages ?? []).length === 0 ? closestPages(overview, row) : null;
  // In the list of claims on no page the closest pages already show the highest probability.
  const certainty = scope === "unplaced" && closest ? null : row.certainty;
  return (
    <li className={`flex gap-3 px-3 py-2 ${picked ? "bg-blue-50" : "hover:bg-slate-50"}`} title={row.short_id}>
      {onToggle && (
        <input
          type="checkbox"
          className="mt-1 shrink-0"
          checked={picked}
          disabled={!pickable}
          aria-label={`Pick claim ${row.short_id}`}
          onChange={onToggle}
        />
      )}
      <div className={`min-w-0 flex-1 ${pickable ? "cursor-pointer" : ""}`} onClick={pickable ? onToggle : undefined}>
        {row.missing ? (
          <p className="text-slate-400">The claim is no longer among the claims (deleted or re-extracted); the next assignment run will remove it.</p>
        ) : (
          <Bidi as="p" className="leading-relaxed">{row.claim_text}</Bidi>
        )}
        <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-slate-500">
          {certainty !== null && certainty !== undefined && (
            <span
              className={`badge ${certainty < bar ? "badge-amber" : "badge-slate"}`}
              title={scope === "unplaced" ? "The highest probability the classifier gave any page" : "The probability the classifier gave"}
            >
              {percent(certainty)}
            </span>
          )}
          <UpdateBadges item={row} labels={CLAIM_UPDATE_BADGES} />
          {row.stance && <span className={`badge ${stance.badge}`}>{stance.label}</span>}
          {!row.missing && (
            <span>
              {countText(row.supporter_count ?? 0, "supporter", formatCount)} · {countText(row.opposer_count ?? 0, "opposer", formatCount)}
            </span>
          )}
          {row.last_date && <span>until <Ltr>{row.last_date}</Ltr></span>}
          {row.manual && <span className="badge badge-sky" title="Assigned by hand: the assignment step will not decide it again">Manual</span>}
          {row.corrected && <CorrectedBadge />}
          {row.repaired && <RepairedBadge />}
          {row.withheld && (
            <span className="badge badge-amber" title="A negative statement that names an entity, reported by too few members: kept off every page, and not counted in the page's size">
              Withheld from the wiki
            </span>
          )}
          <Where row={row} overview={overview} scope={scope} itemId={itemId} />
          {closest && <Closest overview={overview} pages={closest} />}
          {labels.map((id) => (
            <Bidi key={id} className="badge badge-slate">{titleOf(overview, id)}</Bidi>
          ))}
          <Waiting row={row} />
          {!row.missing && <ConversationButton shortId={row.short_id} />}
        </p>
        {children}
      </div>
    </li>
  );
}
