import { Bidi, ClaimChange, ClaimFacts, ConversationPart, Ltr, PanelState, Placement, Siblings, stanceOf, UpdateBadges } from "@shell";
import { UPDATE_BADGES } from "./claims.js";

// The chosen claim in its conversation, read only: what the Plan tool's claim dialog shows
// (the shell's ClaimConversation.jsx) without its correction form; on opening, the view scrolls
// to the first message the claim rests on. A click on another claim of the conversation opens
// it here (`onOpen`).

/** One result of the search: its text, short id, stance, where it is now, and whether the last
 * update brought it. */
export function ResultRow({ row, overview }) {
  const stance = stanceOf(row.stance);
  return (
    <span className="flex flex-col gap-1">
      <Bidi className="line-clamp-3 text-slate-800">{row.claim_text}</Bidi>
      <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-slate-500">
        <Ltr>{row.short_id}</Ltr>
        <span className={`badge ${stance.badge}`}>{stance.label}</span>
        <Placement row={row} overview={overview} />
        <UpdateBadges item={row} labels={UPDATE_BADGES} />
      </span>
    </span>
  );
}

export function ClaimView({ answer, overview, onOpen }) {
  const data = answer.data;
  return (
    <PanelState loading={answer.loading} error={answer.error} hasData={Boolean(data)} onRetry={answer.reload}>
      {data && (
        <div className="space-y-5">
          <ClaimFacts claim={data.claim} row={data.row} overview={overview} />
          <ClaimChange claim={data.claim} />
          <ConversationPart answer={data} scrollOnOpen />
          <Siblings answer={data} overview={overview} onOpen={onOpen} />
        </div>
      )}
    </PanelState>
  );
}
