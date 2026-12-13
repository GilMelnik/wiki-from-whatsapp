import { useState } from "react";
import { ADDED_CLASS, ARRIVES, Bidi, countText, DELETED_CLASS, LEAVES, Markdown, shownParts } from "@shell";

// One page of a move preview as the move changes it, from the parts the server marked: the
// text that leaves (red, struck through, "Leaves this page") or arrives (green, bold, "Arrives
// here") in its place, the sentences that change in place highlighted with a word, and every
// run of unchanged text folded to its headings ("Show the whole page" opens them all). The
// legend (one folded row of samples, opened to a line each) says what each colour means; each
// highlight carries a word or a mark too (the legend is the shell's ChangeLegend).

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
