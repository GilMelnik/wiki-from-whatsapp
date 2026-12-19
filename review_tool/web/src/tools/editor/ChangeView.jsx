import { Bidi, Ltr, Passage, ProposedEdit } from "@shell";
import { changeDrawing, leavingText, warningPlaces } from "./editor.js";

// A change to a page as the Editor shows it: its passages, each ONE text with what goes out
// struck in red and what comes in bold green (the shell's Passage, as the Outline draws a fix),
// a replacement that cannot be drawn in place as its old and new text; and what it does: the
// warnings (with the sections they stand in), the claims it takes off the page, the proposals
// it leaves unfit. Shown by the review of a change (POST /check) and by each save of the
// history.

/** The passages of a change (`change`: {passages, undrawn, alone}; `alone`: each replacement
 *  drawn by itself, with no place on the page to name). */
export function ChangePassages({ change, titles }) {
  const drawing = changeDrawing(change);
  return (
    <div className="space-y-3">
      {drawing.passages.map((passage, index) => (
        <Passage key={index} passage={passage} titles={titles} marks where={!change.alone} />
      ))}
      {drawing.edits.map((edit, index) => (
        <ProposedEdit key={index} edit={edit} titles={titles} marks />
      ))}
    </div>
  );
}

/** The warnings of a change: plain notes, each with the sections it names. */
export function Warnings({ warnings }) {
  if (!warnings?.length) return null;
  return (
    <div className="space-y-2">
      {warnings.map((warning, index) => {
        const places = warningPlaces(warning);
        return (
          <div key={index} className="note note-warning space-y-1 text-sm">
            <p className="break-words">{warning.text}</p>
            {places.length > 0 && (
              <p className="text-xs">
                In:{" "}
                {places.map((place, at) => (
                  <Bidi key={at} className="me-2 rounded bg-amber-100 px-1">
                    {place}
                  </Bidi>
                ))}
              </p>
            )}
          </div>
        );
      })}
    </div>
  );
}

/** The claims a change takes off the page (`leaving`), each with its short id and statement. */
export function Leaving({ leaving, title = "Claims that leave the page" }) {
  if (!leaving?.length) return null;
  return (
    <div className="space-y-2">
      <h4 className="text-sm font-semibold">{title}</h4>
      {leaving.map((move) => (
        <div key={move.claim} className="card space-y-1 text-sm">
          <p className="flex flex-wrap items-center gap-2">
            <Ltr className="text-xs text-slate-500">{move.claim}</Ltr>
            <span className="text-xs text-slate-600">{leavingText(move)}</span>
          </p>
          {move.statement && (
            <Bidi as="p" className="break-words">
              {move.statement}
            </Bidi>
          )}
        </div>
      ))}
    </div>
  );
}

/** The waiting proposals a change leaves unfit (`stopped`), each with where it is decided. */
export function Stopped({ stopped }) {
  if (!stopped?.length) return null;
  return (
    <div className="note note-warning space-y-1 text-sm">
      <p className="font-semibold">These waiting proposals would no longer fit the page:</p>
      {stopped.map((item) => (
        <p key={item.id}>
          The {item.words} <Ltr>{item.id}</Ltr> ({item.tab}): it stays proposed and cannot be accepted any more.
        </p>
      ))}
    </div>
  );
}
