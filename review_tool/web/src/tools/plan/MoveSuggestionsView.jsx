import { useState } from "react";
import { Bidi, claimCount, formatCount, Ltr, Panel, PanelState, useStoredState } from "@shell";
import { LOCKED_TEXT } from "./ClaimActions.jsx";
import { ClaimRow } from "./ClaimRow.jsx";
import { PagePickerDialog } from "./MoveDialogs.jsx";
import { canMoveThere, leaveOutCount, movesByState, openMoves, savedClaimCount, savesByPage } from "./moveSuggestions.js";
import { TOOL_ID } from "./plan.js";

// "Suggested moves": claims for which a page is suggested (a file written outside the
// pipeline, `move_suggestions.json`), in groups, each with its title and why. A waiting move is
// the claim's row (where it is now, the pages the classifier found closest) with the suggestion
// under it and its buttons: "Move there" (the tool's ordinary claim move, so the toast and the
// undo are the ones of every move), "Another page…" (the page dialog of the claim lists) and
// "Dismiss". Moves that are done or dismissed fold away under the group, and so does the move of
// a claim the owner placed by hand another way; a move that cannot be used says why. A
// suggestion to leave a claim on no page asks for no click, so one button hides them all (the
// choice is remembered in the browser). Nothing moves until the owner clicks.

function Suggested({ move }) {
  if (!move.page_id) return <span>Suggested: leave it on no page</span>;
  if (!move.page) {
    return (
      <span>
        Suggested: the page <Ltr>{move.page_id}</Ltr>
      </span>
    );
  }
  return (
    <span>
      Suggested: “<Bidi>{move.page.title_he}</Bidi>”
      {move.page.id !== move.page_id && (
        <span className="font-normal text-slate-500">
          {" "}
          (suggested as <Ltr>{move.page_id}</Ltr>, since merged into it)
        </span>
      )}
    </span>
  );
}

function MoveItem({ group, move, overview, busy, on, onOtherPage }) {
  const { status } = move;
  const open = status === "waiting" || status === "unusable";
  const movable = open && Boolean(move.row.record) && !move.row.missing;
  return (
    <ClaimRow row={move.row} overview={overview} scope="suggestion">
      <div className="mt-2 space-y-1.5 border-s-2 border-blue-300 ps-2 text-xs">
        <p className="font-medium text-slate-800">
          <Suggested move={move} />
        </p>
        {move.note && (
          <Bidi as="p" className="text-slate-600">
            {move.note}
          </Bidi>
        )}
        {status === "unusable" && <p className="text-rose-700">{move.reason}</p>}
        <div className="flex flex-wrap gap-2">
          {canMoveThere(move) && (
            <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={() => on.acceptMoves([{ pageId: move.page.id, claims: [move.claim] }])}>
              Move there
            </button>
          )}
          {movable && (
            <button type="button" className="btn btn-sm" disabled={busy} onClick={() => onOtherPage(move)}>
              Another page…
            </button>
          )}
          {open && (
            <button type="button" className="btn btn-sm" disabled={busy} onClick={() => on.decideMove(group, move, "dismiss")}>
              Dismiss
            </button>
          )}
          {status === "dismissed" && (
            <button type="button" className="btn btn-sm" disabled={busy} onClick={() => on.decideMove(group, move, "restore")}>
              Restore
            </button>
          )}
        </div>
      </div>
    </ClaimRow>
  );
}

function MoveList({ moves, ...props }) {
  return (
    <ul className="divide-y divide-slate-100 rounded border border-slate-200 bg-white">
      {moves.map((move) => (
        <MoveItem key={move.claim} move={move} {...props} />
      ))}
    </ul>
  );
}

function Folded({ title, moves, ...props }) {
  if (moves.length === 0) return null;
  return (
    <details>
      <summary className="cursor-pointer text-slate-600">
        {title} ({formatCount(moves.length)})
      </summary>
      <div className="mt-2">
        <MoveList moves={moves} {...props} />
      </div>
    </details>
  );
}

function Group({ group, busy, on, hideLeaveOut, ...props }) {
  const by = movesByState(group);
  const saves = savesByPage(group);
  const count = savedClaimCount(saves);
  const open = openMoves(group, hideLeaveOut);
  const shared = { group, busy, on, ...props };
  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <h3 className="flex flex-wrap items-baseline gap-2 text-base font-semibold">
            <span>{group.title}</span>
            <Ltr className="text-xs font-normal text-slate-400">{group.id}</Ltr>
          </h3>
          <p className="mt-1 whitespace-pre-line leading-relaxed text-slate-600">{group.why}</p>
        </div>
        <button type="button" className="btn btn-sm btn-primary" disabled={busy || count === 0} onClick={() => on.acceptMoves(saves)}>
          Move all {formatCount(count)} as suggested
        </button>
      </div>
      {open.shown.length === 0 && open.hidden === 0 && <p className="text-slate-500">Nothing left to decide in this group.</p>}
      {open.shown.length > 0 && <MoveList moves={open.shown} {...shared} />}
      {open.hidden > 0 && (
        <p className="text-slate-500">
          {formatCount(open.hidden)} {open.hidden === 1 ? "suggestion" : "suggestions"} to leave a claim on no page{" "}
          {open.hidden === 1 ? "is" : "are"} hidden here.
        </p>
      )}
      <Folded title="Moved" moves={by.moved} {...shared} />
      <Folded title="Placed by hand another way" moves={by.placed} {...shared} />
      <Folded title="Dismissed" moves={by.dismissed} {...shared} />
    </section>
  );
}

/** Every group of suggested moves (the main column of the "Suggested moves" row). */
export function MoveSuggestionsView({ listing, overview, busy, locked, on }) {
  const [picking, setPicking] = useState(null);
  const [hideLeaveOut, setHideLeaveOut] = useStoredState(TOOL_ID, "hideLeaveOut", false);
  const data = listing.data;
  const leaveOut = leaveOutCount(data);
  return (
    <Panel title="Suggested moves" subtitle={data && !data.problem ? `${claimCount(data.waiting, formatCount)} waiting` : null}>
      <div className="max-w-4xl space-y-6 p-4 text-sm">
        <p className="text-slate-600">
          Claims for which a page is suggested. Read each claim before you decide. “Move there” makes the suggested page
          the claim's primary page and marks it as assigned by hand, so the assignment step will not move it again (undo
          takes it back); “Dismiss” leaves the claim where it is. A claim you place by hand on another page counts as
          decided and folds away too.
        </p>
        {leaveOut > 0 && (
          <div className="flex flex-wrap items-center gap-3">
            <button type="button" className="btn btn-sm" aria-pressed={hideLeaveOut} onClick={() => setHideLeaveOut(!hideLeaveOut)}>
              {hideLeaveOut ? "Show" : "Hide"} the {formatCount(leaveOut)} {leaveOut === 1 ? "suggestion" : "suggestions"} to leave a claim on
              no page
            </button>
            <span className="text-slate-500">These claims are on no page now; they need a click only if you disagree.</span>
          </div>
        )}
        {locked && <p className="note note-warning">{LOCKED_TEXT}</p>}
        <PanelState loading={listing.loading} error={listing.error} hasData={Boolean(data)} onRetry={listing.reload}>
          {data?.problem ? (
            <p className="note note-danger">{data.problem}</p>
          ) : (
            (data?.groups ?? []).map((group) => (
              <Group key={group.id} group={group} overview={overview} busy={busy} on={on} hideLeaveOut={hideLeaveOut} onOtherPage={setPicking} />
            ))
          )}
        </PanelState>
      </div>
      {picking && (
        <PagePickerDialog
          overview={overview}
          rows={[picking.row]}
          mode="primary"
          onClose={() => setPicking(null)}
          onConfirm={(changes) => on.moveClaim(picking.claim, changes)}
        />
      )}
    </Panel>
  );
}
