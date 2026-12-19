import { Bidi, Dialog, formatDate, Ltr, Markdown } from "@shell";
import { markAt, numberedMarks } from "./editor.js";

// One section of a page in the Editor: its text right to left, each reference mark a small chip
// numbered by its claim (touch it: the claim, and "Remove this reference"), and "Edit", which
// opens the section's markdown (heading line and text, marks as they are stored) in a text box.
// A section the owner changed and has not saved yet says so.

const ROLES = { main: "A claim of this page.", mention: "A claim of another page, mentioned here." };

/** A mark as a chip: its claim's number on the page, big enough for a thumb. */
function MarkChip({ tagged, claims, onOpen }) {
  const { id, index } = markAt(tagged);
  const number = claims[id]?.number;
  return (
    <button
      type="button"
      dir="ltr"
      className="mx-0.5 inline-flex min-h-[1.75rem] min-w-[1.75rem] items-center justify-center rounded-full border border-sky-300 bg-sky-50 px-1.5 align-middle font-sans text-xs font-semibold text-sky-800 hover:bg-sky-100"
      title={`Reference ${number ?? "?"}: ${id}`}
      aria-label={`Reference ${number ?? ""} (${id})`}
      onClick={() => onOpen({ id, index })}
    >
      {number ?? "?"}
    </button>
  );
}

/** What a chip opens: the claim, and its removal when the page can be edited. */
export function ClaimDialog({ chip, claims, editable, onClose, onRemove }) {
  const claim = chip ? claims[chip.id] : null;
  return (
    <Dialog
      open={Boolean(chip)}
      title={chip ? `Reference ${claim?.number ?? ""}` : ""}
      onClose={onClose}
      onConfirm={editable ? onRemove : undefined}
      confirmLabel="Remove this reference"
      tone="danger"
    >
      {chip && (
        <div className="space-y-2 text-sm">
          <p className="flex flex-wrap items-center gap-2">
            <Ltr className="text-xs text-slate-500">{chip.id}</Ltr>
            {claim?.role && <span className="text-xs text-slate-500">{ROLES[claim.role]}</span>}
          </p>
          {claim?.statement ? (
            <Bidi as="p" className="break-words text-base leading-7">
              {claim.statement}
            </Bidi>
          ) : (
            <p className="text-slate-500">This claim is not one of the wiki's claims any more.</p>
          )}
          {claim?.last && (
            <p className="text-xs text-slate-500">
              Said {claim.first && claim.first !== claim.last ? `from ${formatDate(claim.first)} to ` : "on "}
              {formatDate(claim.last)}
            </p>
          )}
          {editable && <p className="text-xs text-slate-500">Removing it changes only this section, until you review and save the page.</p>}
        </div>
      )}
    </Dialog>
  );
}

/** A section (`section`: GET /page; `text`: its text now, with the owner's draft). */
export function SectionCard({ section, text, changed, editing, editable, busy, claims, titles, onEdit, onDraft, onDone, onDiscard, onChip }) {
  const lines = text.split("\n").length;
  return (
    <section className={`card space-y-2 ${changed ? "border-amber-400" : ""}`} aria-label={section.heading || "Opening"}>
      <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
        {section.index === 0 && !section.heading && <span>Opening</span>}
        {changed && <span className="badge badge-amber">Changed, not saved</span>}
        {editable && !editing && (
          <button type="button" className="btn btn-sm ms-auto min-h-[2.5rem] min-w-[4rem]" disabled={busy} onClick={onEdit}>
            Edit
          </button>
        )}
      </div>
      {editing ? (
        <div className="space-y-2">
          <textarea
            dir="rtl"
            lang="he"
            className="field block w-full font-hebrew text-base leading-7"
            rows={Math.min(Math.max(lines + 1, 6), 24)}
            value={text}
            onChange={(event) => onDraft(event.target.value)}
            aria-label={`Markdown of ${section.heading || "the opening"}`}
          />
          <div className="flex flex-wrap gap-2">
            <button type="button" className="btn btn-primary min-h-[2.5rem]" onClick={onDone}>
              Done
            </button>
            {changed && (
              <button type="button" className="btn min-h-[2.5rem]" onClick={onDiscard}>
                Discard this section's changes
              </button>
            )}
          </div>
        </div>
      ) : (
        <Markdown text={numberedMarks(text)} titles={titles} markView={(tagged) => <MarkChip tagged={tagged} claims={claims} onOpen={onChip} />} />
      )}
    </section>
  );
}
