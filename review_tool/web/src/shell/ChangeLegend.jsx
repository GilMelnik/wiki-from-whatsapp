import { ADDED_CLASS, DELETED_CLASS, VERSION_ADDED_CLASS, VERSION_DELETED_CLASS, VERSION_KEPT_CLASS } from "./changeClasses.js";
import { CHANGE_LOOKS, ChangeLabel } from "./Markdown.jsx";
import { useStoredState } from "./storage.js";

// The legend of the changes drawn in a page's text (a move preview of the Outline tool, a
// proposed fix, a proposed language edit): what each colour and mark means.

function Sample({ className, children }) {
  return (
    <span dir="rtl" lang="he" className={`shrink-0 px-1 ${className}`}>
      {children}
    </span>
  );
}

/** What each colour of the preview means (`counts`: changes.legendCounts, or for the fixes
 *  proposals.fixLegendCounts; a line per kind shown; `plainNote`: what the plain text is;
 *  `noun`: what a proposal is called). Folded to one row of samples with a word or two
 *  each; opened, a line per kind. Open or folded is remembered in the browser, per tool
 *  (`toolId`). */
export function ChangeLegend({ toolId, counts, plainNote = "Plain text does not change; runs of it are folded to their headings.", noun = "fix" }) {
  const [open, setOpen] = useStoredState(toolId, "legendOpen", false);
  const rows = [
    counts.leaves > 0 && { key: "leaves", short: "leaves", sample: <Sample className={DELETED_CLASS}>טקסט</Sample>, text: "Struck through in red, “Leaves this page”: the text that leaves the page it is on." },
    counts.arrives > 0 && { key: "arrives", short: "arrives", sample: <Sample className={ADDED_CLASS}>טקסט</Sample>, text: "Bold in green, “Arrives here”: the text as it arrives on the target page, under its heading." },
    counts.loses > 0 && {
      key: "loses",
      short: "loses a ref",
      sample: <Sample className={CHANGE_LOOKS.loses.text}>משפט</Sample>,
      text: (
        <>
          <ChangeLabel change="loses" />A sentence that stays, every word kept, but loses a reference mark; the mark that goes is struck through (
          <del className={DELETED_CLASS}>ref</del>).
        </>
      ),
    },
    counts.bare > 0 && {
      key: "bare",
      short: "no ref left",
      sample: <Sample className={CHANGE_LOOKS.bare.text}>משפט</Sample>,
      text: (
        <>
          <ChangeLabel change="bare" />A sentence left with no reference at all: edit it by hand after the move.
        </>
      ),
    },
    counts.unlinked > 0 && {
      key: "unlinked",
      short: "link → text",
      sample: <Sample className={CHANGE_LOOKS.unlinked.text}>קישור</Sample>,
      text: (
        <>
          <ChangeLabel change="unlinked" />A link to the target page that becomes plain text there.
        </>
      ),
    },
    counts.removed > 0 && { key: "removed", short: "taken out", sample: <Sample className={DELETED_CLASS}>מילים</Sample>, text: `Struck through in red: the words the ${noun} takes out of the page.` },
    counts.added > 0 && { key: "added", short: "put in", sample: <Sample className={ADDED_CLASS}>מילים</Sample>, text: `Bold in green: the words the ${noun} puts in, where they go.` },
    counts.versionAdded > 0 && { key: "versionAdded", short: "a reviewer's", sample: <Sample className={VERSION_ADDED_CLASS}>מילים</Sample>, text: "Bold in violet, underlined: words only the reviewer's version puts in." },
    counts.versionLeftOut > 0 && {
      key: "versionLeftOut",
      short: "a reviewer leaves out",
      sample: <Sample className={VERSION_DELETED_CLASS}>מילים</Sample>,
      text: "Struck through in violet with a dashed line: words of the model's version that the reviewer's version leaves out.",
    },
    counts.versionKept > 0 && {
      key: "versionKept",
      short: "a reviewer keeps",
      sample: <Sample className={VERSION_KEPT_CLASS}>מילים</Sample>,
      text: "Underlined in violet with a wavy line: words of the page that the model takes out and the reviewer's version keeps.",
    },
  ].filter(Boolean);
  return (
    <div className="card space-y-1.5 p-2 text-xs text-slate-600">
      <button type="button" className="flex w-full flex-wrap items-center gap-x-3 gap-y-1 text-start" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="font-semibold text-slate-500">
          <span aria-hidden>{open ? "▾" : "▸"}</span> Colours
        </span>
        {rows.map((row) => (
          <span key={row.key} className="flex items-center gap-1">
            {row.sample}
            <span>{row.short}</span>
          </span>
        ))}
      </button>
      {open && (
        <>
          {rows.map((row) => (
            <p key={row.key} className="flex items-start gap-2">
              {row.sample}
              <span>{row.text}</span>
            </p>
          ))}
          {counts.versionsOverModel > 0 && <p>Inside a reviewer's version, green and red keep their meaning: the same as the model's {noun}.</p>}
          <p>{plainNote}</p>
        </>
      )}
    </div>
  );
}
