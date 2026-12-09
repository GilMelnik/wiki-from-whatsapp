import { useState } from "react";
import { ADDED_CLASS, Bidi, countText, DELETED_CLASS, useStoredState } from "@shell";
import { ARRIVES, LEAVES, shownParts } from "./changes.js";
import { CHANGE_LOOKS, ChangeLabel, Markdown } from "./Markdown.jsx";
import { TOOL_ID } from "./outline.js";

// One page of a move preview as the move changes it, from the parts the server marked: the
// text that leaves (red, struck through, "Leaves this page") or arrives (green, bold, "Arrives
// here") in its place, the sentences that change in place highlighted with a word, and every
// run of unchanged text folded to its headings ("Show the whole page" opens them all). The
// legend (one folded row of samples, opened to a line each) says what each colour means; each
// highlight carries a word or a mark too.

// Text longer than this is cut to a few lines until the owner opens it.
const LONG_TEXT = 700;

const BLOCK_LOOKS = {
  [LEAVES]: { box: "border-rose-400 bg-rose-50", badge: "badge-rose", label: "− Leaves this page", text: DELETED_CLASS },
  [ARRIVES]: { box: "border-emerald-400 bg-emerald-50", badge: "badge-emerald", label: "+ Arrives here", text: ADDED_CLASS },
};

function Fold({ fold, titles, marks, open }) {
  const [shown, setShown] = useState(false);
  if (open || shown) {
    return (
      <div className="space-y-3">
        {fold.parts.map((part, index) => (
          <Markdown key={index} text={part.text} titles={titles} marks={marks} />
        ))}
        {!open && (
          <button type="button" className="btn btn-sm btn-quiet" onClick={() => setShown(false)}>
            Fold the unchanged text
          </button>
        )}
      </div>
    );
  }
  return (
    <button type="button" className="block w-full rounded border border-dashed border-slate-300 px-3 py-2 text-start text-xs text-slate-500 hover:bg-slate-100" onClick={() => setShown(true)}>
      <span className="font-medium">Unchanged: {countText(fold.parts.length, "block")} · show</span>
      {fold.headings.length > 0 && (
        <span dir="rtl" lang="he" className="mt-1 block space-y-0.5 text-sm text-slate-600">
          {fold.headings.map((heading, index) => (
            <span key={index} className={`block ${heading.level > 2 ? "ps-4" : "font-medium"}`}>
              {heading.text}
            </span>
          ))}
        </span>
      )}
    </button>
  );
}

function Block({ part, titles, marks }) {
  const look = BLOCK_LOOKS[part.kind];
  const long = part.text.length > LONG_TEXT;
  const [open, setOpen] = useState(false);
  return (
    <div className={`space-y-2 rounded border-s-4 p-2 ${look.box}`}>
      <span className={`badge ${look.badge}`}>{look.label}</span>
      <div className={long && !open ? "max-h-56 overflow-hidden" : ""}>
        <Markdown text={part.text} titles={titles} marks={marks} className={look.text} />
      </div>
      {long && (
        <button type="button" className="btn btn-sm btn-quiet" onClick={() => setOpen(!open)}>
          {open ? "Show less" : "Show all of it"}
        </button>
      )}
    </div>
  );
}

/** One page's parts (`parts`: the preview's `highlights[pageId]`), under `title`. */
export function ChangedPage({ title, role, parts, titles, marks }) {
  const [whole, setWhole] = useState(false);
  return (
    <section className="card space-y-3">
      <header className="flex flex-wrap items-baseline justify-between gap-2">
        <h4 className="text-sm font-semibold">
          {role}: <Bidi>{title}</Bidi>
        </h4>
        <label className="flex items-center gap-1.5 text-xs text-slate-600">
          <input type="checkbox" checked={whole} onChange={(event) => setWhole(event.target.checked)} />
          Show the whole page
        </label>
      </header>
      {shownParts(parts).map((item) => {
        if (item.kind === "fold") return <Fold key={item.key} fold={item} titles={titles} marks={marks} open={whole} />;
        if (BLOCK_LOOKS[item.kind]) return <Block key={item.key} part={item} titles={titles} marks={marks} />;
        return <Markdown key={item.key} text={item.text} titles={titles} marks={marks} />;
      })}
    </section>
  );
}

function Sample({ className, children }) {
  return (
    <span dir="rtl" lang="he" className={`shrink-0 px-1 ${className}`}>
      {children}
    </span>
  );
}

/** What each colour of the preview means (`counts`: changes.legendCounts; a line per kind
 *  shown; `plainNote`: what the plain text is). Folded to one row of samples with a word or two each; opened, a line per kind. Open
 *  or folded is remembered in the browser. */
export function Legend({ counts, plainNote = "Plain text does not change; runs of it are folded to their headings." }) {
  const [open, setOpen] = useStoredState(TOOL_ID, "legendOpen", false);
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
    counts.removed > 0 && { key: "removed", short: "taken out", sample: <Sample className={DELETED_CLASS}>מילים</Sample>, text: "Struck through in red: the words the fix takes out of the page." },
    counts.added > 0 && { key: "added", short: "put in", sample: <Sample className={ADDED_CLASS}>מילים</Sample>, text: "Bold in green: the words the fix puts in, where they go." },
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
          <p>{plainNote}</p>
        </>
      )}
    </div>
  );
}
