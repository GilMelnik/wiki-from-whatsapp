import { Bidi, Dialog } from "@shell";

// The one dialog of the Outline tool: undoing the last move, which puts files back.

/** Undo the last move: the files it wrote put back exactly as they were before it. */
export function UndoDialog({ open, move, onClose, onUndo }) {
  if (!move) return null;
  return (
    <Dialog open={open} title="Undo this move?" confirmLabel="Undo the move" onClose={onClose} onConfirm={onUndo}>
      <div className="space-y-2">
        {move.request.paragraph ? (
          <p>
            The paragraph <Bidi className="font-semibold">{move.request.paragraph.heading}</Bidi> goes back into <Bidi className="font-semibold">{move.request.unit.heading}</Bidi> on <Bidi>{move.title}</Bidi>, without that heading, exactly as before the move.
          </p>
        ) : (
          <p>
            <Bidi className="font-semibold">{move.request.unit.heading}</Bidi> goes back to <Bidi>{move.title}</Bidi>, exactly as before the move.
          </p>
        )}
        <p>
          Restored from the backups taken by the move: the claims&apos; assignments (the edited file), step 8&apos;s pages file and, if you have one, your edited copy of the pages. Every page the move changed reads as it did before, and its {move.claims.length} claims are back on their old pages.
        </p>
        <p className="text-slate-600">This works only while nothing has changed those files since the move; otherwise the undo is refused and says which file changed.</p>
      </div>
    </Dialog>
  );
}
