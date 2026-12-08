import { Bidi } from "@shell";
import { Markdown } from "./Markdown.jsx";
import { neighbours } from "./outline.js";

// The text a move takes, shown where it stands on its page (the move panel's third part): a
// paragraph inside its whole section, the paragraphs that go highlighted ("This moves"); a
// section with the headings of the units before and after it. Read from GET /unit, so a
// change of the run ("Take the next one too") shows at once, before the preview.

const MOVES_BOX = "space-y-2 rounded border-s-4 border-amber-400 bg-amber-50 p-2";

function MovesBadge() {
  return <span className="badge badge-amber">This moves</span>;
}

function Around({ section, where }) {
  if (!section) return <p className="text-xs text-slate-500">{where === "before" ? "Above it: the page's lead" : "Below it: the end of the page"}</p>;
  return (
    <p className="flex flex-wrap items-baseline gap-2 text-xs text-slate-500">
      <span>{where === "before" ? "Above it:" : "Below it:"}</span>
      <Bidi className={`text-sm ${section.level === 2 ? "font-medium" : ""}`}>{section.heading}</Bidi>
    </p>
  );
}

/** `unit`: the /unit answer; `run`: the paragraphs that go ({index, count}) for a paragraph
 *  move, null for a section; `sections`: the page's outline. */
export function WhereItStands({ unit, run, sections, titles, marks }) {
  if (!run) {
    const around = neighbours(sections, unit.heading, unit.parent);
    return (
      <div className="space-y-2">
        <Around section={around.before} where="before" />
        <div className={MOVES_BOX}>
          <MovesBadge />
          <Markdown text={unit.text} titles={titles} marks={marks} />
        </div>
        <Around section={around.after} where="after" />
      </div>
    );
  }
  const last = run.index + run.count - 1;
  return (
    <div className="space-y-3">
      <Markdown text={`${"#".repeat(unit.level)} ${unit.heading}`} titles={titles} marks={marks} />
      {unit.paragraphs.map((paragraph, index) => {
        const moves = index >= run.index && index <= last;
        return (
          <div key={paragraph.id + index} className={moves ? MOVES_BOX : ""}>
            {moves && index === run.index && <MovesBadge />}
            <Markdown text={paragraph.text} titles={titles} marks={marks} className={moves ? "text-slate-900" : "text-slate-500"} />
          </div>
        );
      })}
      {unit.after && (
        <details>
          <summary className="cursor-pointer text-xs text-slate-500">The rest of the section (its sub-sections, which stay)</summary>
          <div className="mt-2">
            <Markdown text={unit.after} titles={titles} marks={marks} className="text-slate-500" />
          </div>
        </details>
      )}
    </div>
  );
}
