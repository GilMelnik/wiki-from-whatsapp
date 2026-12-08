import { useEffect, useMemo, useState } from "react";
import { Bidi, Dialog } from "@shell";
import { Markdown } from "./Markdown.jsx";
import { countsText, headingHasText, movedKind, moveBody, newProblems, optionOf, paragraphBody, paragraphRun, placeOptions, previewLines, sentenceLabel, storeBody, targetPages } from "./outline.js";

// Moving a section, or one paragraph of its own text, in two dialogs: first (for a paragraph)
// its new heading and how many paragraphs go, then the target page (searchable by title) and
// the place on it; then the preview of what the move does to both pages (nothing is stored
// before the owner confirms there). A suggestion prefills its heading, target and place, and
// the owner can change each.

// A paragraph arrives as a section without sub-sections: every place is open to it.
const AS_PARAGRAPH = { level: 3, subsections: 0 };

/** For a paragraph move: the heading it gets (typed by the owner, prefilled from a
 *  suggestion) and the run of paragraphs that goes (the tapped one, and the next ones when
 *  the owner adds them; a suggestion's run is fixed). */
function ParagraphFields({ paragraphs, run, onRun, heading, onHeading, fixed, titles }) {
  const chosen = paragraphs.slice(run.index, run.index + run.count);
  return (
    <div className="mb-3 space-y-2">
      <label className="section-title block" htmlFor="outline-new-heading">
        Heading on the target page
      </label>
      <input
        id="outline-new-heading"
        type="text"
        dir="auto"
        lang="he"
        className="field w-full text-base"
        placeholder="Type the new section's heading…"
        value={heading}
        onChange={(event) => onHeading(event.target.value)}
      />
      <p className="text-xs text-slate-500">One line of plain text. It becomes a section heading on the target page (or a sub-section heading, by the place you choose).</p>
      <div className="rounded border border-slate-200 p-2">
        <p className="mb-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
          <span>{run.count === 1 ? "This paragraph moves" : `These ${run.count} paragraphs move`}</span>
          {!fixed && (
            <>
              <button type="button" className="btn btn-sm" disabled={run.index + run.count >= paragraphs.length} onClick={() => onRun({ ...run, count: run.count + 1 })}>
                Take the next one too
              </button>
              {run.count > 1 && (
                <button type="button" className="btn btn-sm btn-quiet" onClick={() => onRun({ ...run, count: run.count - 1 })}>
                  One fewer
                </button>
              )}
            </>
          )}
        </p>
        <div className="max-h-48 overflow-y-auto">
          <Markdown text={chosen.map((paragraph) => paragraph.text).join("\n\n")} titles={titles} />
        </div>
      </div>
    </div>
  );
}

/** Step 1: where the section goes (`paragraph`: {index}, only that paragraph of its own text,
 *  under a new heading). `onPreview(body, target)` fetches the preview. */
export function ChooseDialog({ open, unit, pages, suggestion, paragraph = null, titles = {}, onClose, onPreview }) {
  const [query, setQuery] = useState("");
  const [targetId, setTargetId] = useState(null);
  const [placeValue, setPlaceValue] = useState(null);
  const [heading, setHeading] = useState("");
  const [run, setRun] = useState({ index: 0, count: 1 });
  useEffect(() => {
    if (!open) return;
    setQuery("");
    setTargetId(suggestion?.target_page_id ?? null);
    setPlaceValue(null);
    setHeading(suggestion?.new_heading ?? "");
    if (paragraph) setRun(paragraphRun(unit.paragraphs, paragraph.index, suggestion));
  }, [open, suggestion, paragraph, unit]);
  const candidates = useMemo(() => (unit ? targetPages(pages, unit.page_id, query) : []), [pages, unit, query]);
  const target = pages.find((page) => page.id === targetId) ?? null;
  const options = target && unit ? placeOptions(target, paragraph ? AS_PARAGRAPH : unit) : [];
  const fallback = target && suggestion?.target_page_id === target.id ? optionOf(options, suggestion.place) : options[0];
  const option = options.find((item) => item.value === placeValue) ?? fallback;
  if (!unit) return null;
  const moved = paragraph ? paragraphBody(unit.paragraphs, run.index, run.count, heading) : null;
  return (
    <Dialog
      open={open}
      title={paragraph ? "Move the paragraph to…" : "Move the section to…"}
      size="lg"
      confirmLabel="Preview the move"
      confirmDisabled={!target || !option || (moved !== null && !headingHasText(moved.heading))}
      onClose={onClose}
      onConfirm={() => onPreview(moveBody(unit, target.id, option.place, moved), target)}
    >
      <p className="mb-3">
        {paragraph && <span className="text-slate-500">From </span>}
        <Bidi className="font-semibold">{unit.heading}</Bidi> <span className="text-slate-500">({countsText(unit)})</span>
      </p>
      {paragraph && (
        <ParagraphFields paragraphs={unit.paragraphs} run={run} onRun={setRun} heading={heading} onHeading={setHeading} fixed={Boolean(suggestion?.blocks)} titles={titles} />
      )}
      <label className="section-title block" htmlFor="outline-target-search">
        Target page
      </label>
      <input
        id="outline-target-search"
        type="search"
        dir="auto"
        className="field mb-2 w-full text-base"
        placeholder="Search by title…"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <ul className="mb-3 max-h-56 overflow-y-auto rounded border border-slate-200" aria-label="Pages">
        {candidates.map((page) => (
          <li key={page.id}>
            <button
              type="button"
              className={`list-row ${page.id === targetId ? "list-row-selected" : ""}`}
              aria-pressed={page.id === targetId}
              onClick={() => {
                setTargetId(page.id);
                setPlaceValue(null);
              }}
            >
              <Bidi className="block text-base">{page.title}</Bidi>
              <span className="flex flex-wrap gap-x-2 text-xs text-slate-500">
                <Bidi>{page.path.join(" › ")}</Bidi>
                <span>
                  {countsText(page)}
                  {page.due ? " · due for step 8" : ""}
                </span>
              </span>
            </button>
          </li>
        ))}
        {candidates.length === 0 && <li className="p-3 text-slate-500">No written page matches.</li>}
      </ul>
      {target && (
        <>
          <label className="section-title block" htmlFor="outline-place">
            Place on <Bidi>{target.title}</Bidi>
          </label>
          <select id="outline-place" className="field w-full text-base" value={option?.value ?? ""} onChange={(event) => setPlaceValue(event.target.value)}>
            {options.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </>
      )}
    </Dialog>
  );
}

function Problems({ plan, accept, onAccept }) {
  const found = newProblems(plan);
  if (!found.length) return <p className="note note-success">Step 8's checks find no new problem on either page.</p>;
  return (
    <div className="note note-danger space-y-2">
      <p>Step 8's checks find new problems after the move:</p>
      {found.map(({ pageId, problems }) => (
        <div key={pageId}>
          <p className="font-medium">{pageId}</p>
          <ul className="list-disc ps-5">
            {problems.map((problem) => (
              <li key={problem} dir="auto">
                {problem}
              </li>
            ))}
          </ul>
        </div>
      ))}
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={accept} onChange={(event) => onAccept(event.target.checked)} />
        Move anyway, with these problems
      </label>
    </div>
  );
}

function PageText({ title, text, titles }) {
  return (
    <details className="card">
      <summary className="cursor-pointer text-sm text-slate-600">{title}</summary>
      <div className="mt-2">
        <Markdown text={text} titles={titles} />
      </div>
    </details>
  );
}

/** Step 2: what the move does; confirming stores it. */
export function PreviewDialog({ preview, titles, onClose, onMove }) {
  const [accept, setAccept] = useState(false);
  useEffect(() => setAccept(false), [preview]);
  if (!preview) return null;
  const { plan, body, target } = preview;
  const source = plan.pages[body.source];
  const arrived = plan.pages[body.target];
  const blocked = newProblems(plan).length > 0 && !accept;
  const kind = movedKind(body);
  return (
    <Dialog
      open
      title="Preview of the move"
      size="lg"
      confirmLabel={`Move the ${kind}`}
      confirmDisabled={blocked}
      onClose={onClose}
      onConfirm={() => onMove(storeBody(body, plan, accept))}
    >
      <div className="space-y-3">
        <p>
          From <Bidi className="font-semibold">{titles[body.source] ?? body.source}</Bidi> to <Bidi className="font-semibold">{target.title}</Bidi>
        </p>
        {body.paragraph && (
          <p>
            The paragraph leaves <Bidi className="font-semibold">{body.heading}</Bidi> and becomes a section of its own under <Bidi className="font-semibold">{body.paragraph.heading}</Bidi>.
          </p>
        )}
        <ul className="list-disc space-y-1 ps-5">
          {previewLines(plan).map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
        <Problems plan={plan} accept={accept} onAccept={setAccept} />
        <section className="card">
          <p className="section-title">{plan.cut ? "What leaves" : "What arrives"}</p>
          <Markdown text={plan.unit} titles={titles} />
        </section>
        {plan.sentences.length > 0 && (
          <section className="card space-y-2">
            <p className="section-title">Sentences outside the {kind} (every word stays)</p>
            {plan.sentences.map((change, index) => (
              <div key={index} className="space-y-1 border-t border-slate-100 pt-2 first:border-0 first:pt-0">
                <span className={`badge ${change.unreferenced ? "badge-amber" : "badge-slate"}`}>{sentenceLabel(change)}</span>
                <p className="text-xs text-slate-500">Before</p>
                <Markdown text={change.before} titles={titles} className="text-slate-500" />
                <p className="text-xs text-slate-500">After</p>
                <Markdown text={change.after} titles={titles} />
              </div>
            ))}
          </section>
        )}
        {plan.others.length > 0 && (
          <section className="card space-y-1">
            <p className="section-title">Other pages that mention a claim that moves</p>
            <ul className="list-disc ps-5">
              {plan.others.map((pageId) => (
                <li key={pageId}>
                  <Bidi>{titles[pageId] ?? pageId}</Bidi>
                </li>
              ))}
            </ul>
            <p className="text-sm text-slate-600">Their text is unchanged; they may still point to the old page for this subject.</p>
          </section>
        )}
        {plan.split_points.length > 0 && (
          <section className="card space-y-1">
            <p className="section-title">Points split between the pages</p>
            {plan.split_points.map((point) => (
              <Bidi as="p" key={point.statement}>
                {point.statement}
              </Bidi>
            ))}
          </section>
        )}
        <PageText title={`${titles[body.source] ?? body.source}: after the move`} text={source.after} titles={titles} />
        {arrived && <PageText title={`${target.title}: after the move`} text={arrived.after} titles={titles} />}
        <PageText title={`${titles[body.source] ?? body.source}: before`} text={source.before} titles={titles} />
        {arrived && <PageText title={`${target.title}: before`} text={arrived.before} titles={titles} />}
      </div>
    </Dialog>
  );
}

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
