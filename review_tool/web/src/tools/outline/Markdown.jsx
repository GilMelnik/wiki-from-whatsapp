import { blocks, inline } from "./markdown.js";

// A written page's text, read comfortably on a phone: Hebrew, right to left, a large font with
// room between the lines; reference marks small and quiet (or hidden), links as their text.

const HEADING_SIZES = { 1: "text-xl", 2: "text-lg", 3: "text-base", 4: "text-base", 5: "text-sm", 6: "text-sm" };

function Inline({ text, titles, marks }) {
  return inline(text, titles).map((piece, index) => {
    if (piece.type === "mark") {
      return marks ? (
        <sup key={index} className="mx-px font-sans text-[10px] text-slate-400" title={piece.id}>
          •
        </sup>
      ) : null;
    }
    if (piece.type === "link") {
      return (
        <span key={index} className="text-blue-700 underline decoration-dotted underline-offset-4" title={piece.target}>
          {piece.text}
        </span>
      );
    }
    if (piece.type === "bold") return <strong key={index}>{piece.text}</strong>;
    if (piece.type === "italic") return <em key={index}>{piece.text}</em>;
    return <span key={index}>{piece.text}</span>;
  });
}

/** The markdown `text` rendered right to left; `marks`: show the reference marks (small);
 *  `className`: the text's colour (and any other look). */
export function Markdown({ text, titles = {}, marks = true, className = "text-slate-900" }) {
  return (
    <div dir="rtl" lang="he" className={`space-y-3 text-[17px] leading-8 ${className}`}>
      {blocks(text).map((block, index) => {
        if (block.type === "heading") {
          return (
            <p key={index} role="heading" aria-level={block.level} className={`pt-2 font-semibold ${HEADING_SIZES[block.level]}`}>
              <Inline text={block.text} titles={titles} marks={marks} />
            </p>
          );
        }
        if (block.type === "list") {
          const List = block.ordered ? "ol" : "ul";
          return (
            <List key={index} className={`space-y-1 ps-6 ${block.ordered ? "list-decimal" : "list-disc"}`}>
              {block.items.map((item, itemIndex) => (
                <li key={itemIndex}>
                  <Inline text={item} titles={titles} marks={marks} />
                </li>
              ))}
            </List>
          );
        }
        if (block.type === "quote") {
          return (
            <blockquote key={index} className="border-s-4 border-slate-300 ps-3 text-slate-700">
              <Inline text={block.text} titles={titles} marks={marks} />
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
            <Inline text={block.text} titles={titles} marks={marks} />
          </p>
        );
      })}
    </div>
  );
}
