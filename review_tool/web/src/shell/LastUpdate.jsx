import { lastUpdateText, UPDATED_FILTER_LABEL, updateBadges } from "./lastUpdate.js";
import { formatCount } from "./format.js";

// "Changed by the last update" in a tab: the filter (a switch where the tab keeps its filters,
// with how many items it holds and, while it is on, which update it means) and the badges of an
// item (a row of their own that wraps, so a long Hebrew text above is never squeezed).

export function UpdateBadges({ item, labels, className = "" }) {
  const badges = updateBadges(item, labels);
  if (badges.length === 0) return null;
  return (
    <span className={`flex flex-wrap gap-1 ${className}`}>
      {badges.map(({ reason, label, badge }) => (
        <span key={reason} className={`badge ${badge}`}>
          {label}
        </span>
      ))}
    </span>
  );
}

/** The text that says which update the filter means, shown while a tab's filter is chosen. */
export function LastUpdateLine({ lastUpdate }) {
  return <span className="text-xs text-slate-600">{lastUpdateText(lastUpdate)}</span>;
}

export function UpdateFilter({ checked, onChange, lastUpdate, count }) {
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
      <label className="flex items-center gap-1">
        <input type="checkbox" checked={checked} onChange={(event) => onChange(event.target.checked)} />
        {UPDATED_FILTER_LABEL}
        {count !== undefined && count !== null && ` (${formatCount(count)})`}
      </label>
      {checked && <LastUpdateLine lastUpdate={lastUpdate} />}
    </span>
  );
}
