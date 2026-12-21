import { ADDED_CLASS, DELETED_CLASS, VERSION_ADDED_CLASS, VERSION_DELETED_CLASS, VERSION_KEPT_CLASS } from "./changeClasses.js";
import { blocks, inline } from "./markdown.js";

// A written page's text, read comfortably on a phone: Hebrew, right to left, a large font with
// room between the lines; reference marks small and quiet (or hidden), links as their text.
// In a move preview, the changes the server marked are drawn in place, each with a colour AND a
// word or a strike-through (never colour alone): a sentence that loses a reference mark, one
// left with none (stronger: it needs a hand edit), the mark that goes, a link that becomes
// plain text; in a proposed fix, the words it takes out and the words it puts in; in a
// reviewer's version drawn over the model's fix, also what it changes in the model's version.
// A reference mark inside a change shows as "ref" even when the marks are hidden, so a change
// that only puts in, takes out or moves a mark is still seen. A tool may draw the marks that are
// in no change its own way (`markView(id)`: the Editor's numbered chips).

const HEADING_SIZES = { 1: "text-xl", 2: "text-lg", 3: "text-base", 4: "text-base", 5: "text-sm", 6: "text-sm" };

// The look of the text inside a change, and the word that follows it.
export const CHANGE_LOOKS = {
  loses: { text: "rounded-sm bg-amber-100", badge: "badge-amber", label: "loses a reference" },
  bare: { text: "rounded-sm bg-rose-100 font-semibold ring-2 ring-rose-400", badge: "badge-rose", label: "no reference left: edit by hand" },
  unlinked: { text: "rounded-sm bg-sky-100 underline decoration-dashed underline-offset-4", badge: "badge-sky", label: "was a link to this page" },
  // A proposed fix: what it takes out and what it puts in (struck / bold: never colour alone).
  removed: { text: DELETED_CLASS },
  added: { text: ADDED_CLASS },
  // A reviewer's version over the model's fix: what it changes in the model's version.
  // (a little apart from the words it replaces, which stand right before it)
  versionAdded: { text: `${VERSION_ADDED_CLASS} ms-1` },
  modelLeftOut: { text: VERSION_DELETED_CLASS },
  pageLeftOut: { text: VERSION_DELETED_CLASS },
  kept: { text: VERSION_KEPT_CLASS },
};

// The changes that colour their words (a fix's and a version's): a link inside one keeps its
// dotted underline and takes the change's colour, so it reads as part of the change.
const WORD_CHANGES = new Set(["removed", "added", "versionAdded", "modelLeftOut", "pageLeftOut", "kept"]);

// A reviewer's version of a fix drawn against the page alone (the model's own fix cannot be
// drawn): everything it puts in in violet.
export const VERSION_LOOKS = { ...CHANGE_LOOKS, added: { text: VERSION_ADDED_CLASS } };

/** The word that names a change, as a small badge (English, left to right). */
export function ChangeLabel({ change }) {
  const look = CHANGE_LOOKS[change];
  return (
    <span dir="ltr" className={`badge ${look.badge} mx-1 align-middle font-sans`}>
      {look.label}
    </span>
  );
}

function Piece({ piece, marks, markView }) {
  if (piece.type === "label") return <ChangeLabel change={piece.change} />;
  if (piece.type === "mark" && markView && !piece.changes?.length) return markView(piece.id);
  if (piece.type === "mark") {
    if (piece.changes?.includes("gone")) {
      return (
        <sup dir="ltr" className={`${DELETED_CLASS} mx-0.5 font-sans text-[11px]`} title={`This reference mark goes with the move (${piece.id})`}>
          ref
        </sup>
      );
    }
    if (piece.changes?.length) {
      return (
        <sup dir="ltr" className="mx-0.5 font-sans text-[11px]" title={piece.id}>
          ref
        </sup>
      );
    }
    return marks ? (
      <sup className="mx-px font-sans text-[10px] text-slate-400" title={piece.id}>
        •
      </sup>
    ) : null;
  }
  if (piece.type === "link") {
    const coloured = piece.changes?.some((change) => WORD_CHANGES.has(change));
    return (
      <span className={`${coloured ? "" : "text-blue-700 "}underline decoration-dotted underline-offset-4`} title={piece.target}>
        {piece.text}
      </span>
    );
  }
  if (piece.type === "bold") return <strong>{piece.text}</strong>;
  if (piece.type === "italic") return <em>{piece.text}</em>;
  return <span>{piece.text}</span>;
}

function Inline({ text, titles, marks, looks, markView }) {
  return inline(text, titles).map((piece, index) => {
    const look = looks[piece.changes?.[0]];
    if (!look || piece.type === "label") return <Piece key={index} piece={piece} marks={marks} markView={markView} />;
    return (
      <span key={index} className={look.text}>
        <Piece piece={piece} marks={marks} />
      </span>
    );
  });
}

/** The markdown `text` rendered right to left; `marks`: show the reference marks (small);
 *  `className`: the text's colour (and any other look); `looks`: the look of each kind of
 *  change (default CHANGE_LOOKS; a reviewer's version of a fix draws what it puts in apart);
 *  `markView(id)`: how a mark outside every change is drawn (default: a small dot). */
export function Markdown({ text, titles = {}, marks = true, className = "text-slate-900", looks = CHANGE_LOOKS, markView = null }) {
  return (
    <div dir="rtl" lang="he" className={`space-y-3 text-[17px] leading-8 ${className}`}>
      {blocks(text).map((block, index) => {
        if (block.type === "heading") {
          return (
            <p key={index} role="heading" aria-level={block.level} className={`pt-2 font-semibold ${HEADING_SIZES[block.level]}`}>
              <Inline text={block.text} titles={titles} marks={marks} looks={looks} markView={markView} />
            </p>
          );
        }
        if (block.type === "list") {
          const List = block.ordered ? "ol" : "ul";
          return (
            <List key={index} className={`space-y-1 ps-6 ${block.ordered ? "list-decimal" : "list-disc"}`}>
              {block.items.map((item, itemIndex) => (
                <li key={itemIndex}>
                  <Inline text={item} titles={titles} marks={marks} looks={looks} markView={markView} />
                </li>
              ))}
            </List>
          );
        }
        if (block.type === "quote") {
          return (
            <blockquote key={index} className="border-s-4 border-slate-300 ps-3 text-slate-700">
              <Inline text={block.text} titles={titles} marks={marks} looks={looks} markView={markView} />
            </blockquote>
          );
        }
        if (block.type === "code") {
          return (
            <pre key={index} dir="ltr" className="overflow-x-auto rounded bg-slate-100 p-2 text-sm">
              {block.text}
            </pre>
          );
        }
        return (
          <p key={index}>
            <Inline text={block.text} titles={titles} marks={marks} looks={looks} markView={markView} />
          </p>
        );
      })}
    </div>
  );
}
