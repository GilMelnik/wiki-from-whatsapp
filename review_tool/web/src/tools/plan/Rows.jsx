import { Bidi, countText, formatCount, Ltr, UpdateBadges } from "@shell";
import { PROPOSAL_KINDS } from "./assign.js";
import { ChangeBadge } from "./bits.jsx";
import { SET_STATUS_LABELS } from "./changeSets.js";
import { OrderBadge } from "./ChangeSetsView.jsx";
import { PROPOSAL_UPDATE_BADGES, updateCount, warningsFor } from "./plan.js";

// Rows of the list column: the tree (indented by depth, with the proposed changes on top (every
// set under them while one is open), the assignment lists and, under the proposals, each
// proposal still to decide, the suggested moves, the repaired claims, then the entity tags) and the labels (grouped by kind). A row
// carries only what calls for a look: "New" / "Edited", a mark when a warning names it, the
// size of a to-do list, how many claims of the last update a page, a label or a list holds.
// Ids are in the tooltip.

const ASSIGNMENT_ROWS = {
  unplaced: { title: "Claims on no page", count: (summary) => summary.counts.unplaced, updated: (update) => update?.unplaced },
  waiting: { title: "Waiting for the assignment run", count: (summary) => summary.counts.waiting, updated: (update) => update?.waiting },
  proposals: { title: "Proposals to change the plan", count: (summary) => summary.proposals.pending, updated: (update) => update?.proposals },
};

/** "3 new": how many of the row's claims (or proposals) are of the last update. */
function NewCount({ count, title = "Claims of the last update" }) {
  if (!count) return null;
  return (
    <span className="badge badge-sky shrink-0" title={title}>
      {formatCount(count)} new
    </span>
  );
}

function AssignmentRow({ overview, item }) {
  const row = ASSIGNMENT_ROWS[item.kind];
  const summary = overview.assignments;
  const count = summary?.exists && !summary.problem ? row.count(summary) : null;
  return (
    <span className="flex flex-wrap items-center gap-2 text-slate-700">
      <span>{row.title}</span>
      {count !== null && <NewCount count={row.updated(summary.update)} title={item.kind === "proposals" ? "Pending proposals that name a claim of the last update" : "Claims of the last update"} />}
      {count === null ? (
        <span className="ms-auto text-xs text-slate-500">Step 7 has not run</span>
      ) : (
        count > 0 && (
          <span className="badge badge-amber ms-auto" title={item.kind === "proposals" ? "Waiting for a decision" : "Claims"}>
            {formatCount(count)}
          </span>
        )
      )}
    </span>
  );
}

function ProposalRow({ item }) {
  return (
    <span className="flex items-start gap-2 ps-4" title={item.proposal.id}>
      <span className="badge badge-slate shrink-0">{PROPOSAL_KINDS[item.proposal.kind] ?? item.proposal.kind}</span>
      <Bidi className="min-w-0">{item.proposal.title_he}</Bidi>
      <NewCount count={item.proposal.update_count} />
    </span>
  );
}

const INDENT_REM = 1;

/** A mark when a warning names the item (worth-a-look notes only in the tooltip). */
function WarningMark({ overview, id }) {
  const warnings = warningsFor(overview, id);
  if (warnings.length === 0) return null;
  const strong = warnings.some((warning) => (warning.tone ?? "warning") === "warning");
  return (
    <span className={`badge ${strong ? "badge-amber" : "badge-slate"}`} title={warnings.map((warning) => warning.text).join("\n")}>
      {strong ? "!" : "?"}
    </span>
  );
}

function EntityTagsRow({ item }) {
  return (
    <span className="flex items-center gap-2 text-slate-700">
      <span>Entity tags</span>
      {item.waiting > 0 && (
        <span className="badge badge-amber ms-auto" title="Entities waiting for a decision">
          {formatCount(item.waiting)}
        </span>
      )}
    </span>
  );
}

function ChangeSetsRow({ item }) {
  return (
    <span className="flex items-center gap-2 text-slate-700">
      <span>Proposed changes</span>
      {item.pending > 0 && (
        <span className="badge badge-amber ms-auto" title="Waiting to be applied or skipped">
          {formatCount(item.pending)}
        </span>
      )}
    </span>
  );
}

function SuggestionsRow({ item }) {
  return (
    <span className="flex items-center gap-2 text-slate-700">
      <span>Suggested moves</span>
      {item.problem ? (
        <span className="badge badge-rose ms-auto">Cannot be read</span>
      ) : (
        item.waiting > 0 && (
          <span className="badge badge-amber ms-auto" title="Suggested moves waiting for a decision">
            {formatCount(item.waiting)}
          </span>
        )
      )}
    </span>
  );
}

function RepairedRow({ item }) {
  return (
    <span className="flex items-center gap-2 text-slate-700">
      <span>Repaired claims</span>
      <span className="ms-auto text-xs text-slate-500" title="Claims the claim repair rewrote · dropped">
        {formatCount(item.rewritten)} · {formatCount(item.dropped)}
      </span>
    </span>
  );
}

function ChangeSetRow({ item }) {
  const { status } = item.item;
  return (
    <span className="flex items-start gap-2 ps-4" title={item.item.id}>
      <span className={`min-w-0 flex-1 ${status === "pending" ? "" : "text-slate-500"}`}>{item.item.title || item.item.id}</span>
      {status !== "pending" && <span className="badge badge-slate shrink-0">{SET_STATUS_LABELS[status] ?? status}</span>}
      <OrderBadge item={item.item} short />
    </span>
  );
}

export function TreeRow({ overview, item }) {
  if (item.kind === "change_sets") return <ChangeSetsRow item={item} />;
  if (item.kind === "change_set") return <ChangeSetRow item={item} />;
  if (ASSIGNMENT_ROWS[item.kind]) return <AssignmentRow overview={overview} item={item} />;
  if (item.kind === "entity_tags") return <EntityTagsRow item={item} />;
  if (item.kind === "move_suggestions") return <SuggestionsRow item={item} />;
  if (item.kind === "repaired_claims") return <RepairedRow item={item} />;
  if (item.kind === "proposal") return <ProposalRow item={item} />;
  if (item.kind === "overview") return <span className="font-semibold">Plan overview</span>;
  const isPage = item.kind === "page";
  return (
    <span className="flex items-center gap-1.5" style={{ paddingInlineStart: `${(item.depth - 1) * INDENT_REM}rem` }} title={item.id}>
      <span aria-hidden className={isPage ? "text-emerald-600" : "text-slate-400"}>
        {isPage ? "•" : "▾"}
      </span>
      <Bidi className={isPage ? "" : "font-semibold text-slate-700"}>{item.title_he}</Bidi>
      <ChangeBadge overview={overview} id={item.id} />
      <WarningMark overview={overview} id={item.id} />
      {isPage && <NewCount count={updateCount(overview, item.id)} />}
    </span>
  );
}

export function LabelRow({ overview, item }) {
  const finding = overview.assignments?.label_findings?.find((found) => found.label_id === item.id);
  return (
    <span className="block" title={item.id}>
      {item.first && (
        <span className="mb-1 block text-xs font-semibold text-slate-500">
          <Ltr>{item.labelKind}</Ltr>
        </span>
      )}
      <span className="flex items-center gap-1.5 ps-2">
        <Bidi>{item.title_he}</Bidi>
        <ChangeBadge overview={overview} id={item.id} />
        <WarningMark overview={overview} id={item.id} />
        <NewCount count={updateCount(overview, item.id)} />
        {finding && (
          <span className="badge badge-amber" title={finding.finding === "large" ? "On a very large share of the claims" : "On very few claims"}>
            {finding.finding === "large" ? "Very common" : countText(finding.count, "claim", formatCount)}
          </span>
        )}
      </span>
    </span>
  );
}
