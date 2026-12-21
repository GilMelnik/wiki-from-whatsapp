import { useState } from "react";
import { Bidi, claimCount, formatCount, Kbd, useShortcuts, useToast } from "@shell";
import { LabelsDialog, PagePickerDialog } from "./MoveDialogs.jsx";

// What can be done with the picked claims of a list (a page's, a label's, the claims on no
// page, the waiting ones, or a proposal's): the action bar while some are picked, its keys
// and its dialogs. Moves: another primary page, a second page, off the shown page / label
// (page and label lists only), off every page, labels, or back to automatic; for a proposal
// that widens a page, one click moves them to that page (`target`). Every move pins the
// claims (the assignment step never re-decides them) and can be undone. `rows` are the picked
// claims as the list showed them; `onSaved` runs after a move (the list reads them again).

const REMOVABLE = new Set(["page", "label"]);
/** Why moves are closed for now (also in the suggested moves). */
export const LOCKED_TEXT = "A step is running and updating the files: you can look around; moves open again when it finishes.";

function ActionBar({ scope, target, count, busy, locked, act, open, clear }) {
  const removeLabel = scope === "label" ? "Remove this label" : "Remove from this page";
  return (
    <div className="flex flex-wrap items-center gap-2 border-b border-blue-200 bg-blue-50 px-3 py-2 text-xs">
      <span className="font-medium text-blue-900">Picked: {claimCount(count, formatCount)}</span>
      <button type="button" className="btn btn-sm" onClick={clear}>Clear</button>
      <span className="flex-1" />
      {target && (
        <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={act.toTarget}>
          <span>
            Move to “<Bidi>{target.title_he}</Bidi>”
          </span>
        </button>
      )}
      <button type="button" className={`btn btn-sm ${target ? "" : "btn-primary"}`} disabled={busy} onClick={() => open("primary")}>
        Move to a page… <Kbd>p</Kbd>
      </button>
      <button type="button" className="btn btn-sm" disabled={busy} onClick={() => open("second")}>
        Second page… <Kbd>2</Kbd>
      </button>
      {REMOVABLE.has(scope) && (
        <button type="button" className="btn btn-sm" disabled={busy} onClick={act.removeHere}>
          {removeLabel} <Kbd>x</Kbd>
        </button>
      )}
      <button type="button" className="btn btn-sm" disabled={busy} onClick={() => act.run([{ action: "unplace" }])}>
        Off every page <Kbd>o</Kbd>
      </button>
      <button type="button" className="btn btn-sm" disabled={busy} onClick={() => open("labels")}>
        Labels… <Kbd>b</Kbd>
      </button>
      <button type="button" className="btn btn-sm" disabled={busy} onClick={() => act.run([{ action: "unpin" }])} title="The assignment step will decide them again at its next run">
        Back to automatic <Kbd>r</Kbd>
      </button>
      {locked && <span className="basis-full text-amber-800">{LOCKED_TEXT}</span>}
    </div>
  );
}

export function ClaimActions({ overview, scope, itemId = null, target = null, picking, rows, locked, saving, editClaims, onSaved }) {
  const toast = useToast();
  const [dialog, setDialog] = useState(null);
  const busy = saving || locked;
  const can = picking.count > 0 && !busy;
  const run = async (changes) => {
    const result = await editClaims(picking.picked, changes);
    picking.clear();
    onSaved();
    return result;
  };
  const act = {
    run: (changes) => run(changes).catch((error) => toast.error(error)),
    removeHere: () =>
      act.run([scope === "label" ? { action: "remove_label", label_id: itemId } : { action: "remove_page", page_id: itemId }]),
    toTarget: () => act.run([{ action: "set_primary", page_id: target.page_id }]),
  };
  const open = (kind) => can && setDialog(kind);
  useShortcuts([
    { keys: "p", label: "Move the picked claims to another page", run: () => open("primary") },
    { keys: "2", label: "Add a second page to the picked claims", run: () => open("second") },
    ...(REMOVABLE.has(scope)
      ? [{ keys: "x", label: "Remove the picked claims from the shown page / label", run: () => can && act.removeHere() }]
      : []),
    { keys: "o", label: "Take the picked claims off every page", run: () => can && act.run([{ action: "unplace" }]) },
    { keys: "b", label: "Labels of the picked claims", run: () => open("labels") },
    { keys: "r", label: "Put the picked claims back to automatic assignment", run: () => can && act.run([{ action: "unpin" }]) },
  ]);

  return (
    <>
      {picking.count > 0 && (
        <ActionBar scope={scope} target={target} count={picking.count} busy={busy} locked={locked} act={act} open={open} clear={picking.clear} />
      )}
      {(dialog === "primary" || dialog === "second") && (
        <PagePickerDialog overview={overview} rows={rows} mode={dialog} onClose={() => setDialog(null)} onConfirm={run} />
      )}
      {dialog === "labels" && <LabelsDialog overview={overview} rows={rows} onClose={() => setDialog(null)} onConfirm={run} />}
    </>
  );
}
