import { Bidi } from "@shell";
import { ChangedPage, Legend } from "./ChangedPage.jsx";
import { legendCounts } from "./changes.js";
import { Markdown } from "./Markdown.jsx";
import { newProblems, previewLines } from "./outline.js";

// What a previewed move does, under the controls of the move panel: what moves with it, step
// 8's new problems with the "move anyway" tick, the legend, then both pages as the move
// changes them (ChangedPage), the other pages that mention a claim that moves and the points
// split between the pages. Nothing is stored here: the panel's "Move" stores this preview.

function Problems({ plan, titles, accept, onAccept }) {
  const found = newProblems(plan);
  if (!found.length) return <p className="note note-success">Step 8&apos;s checks find no new problem on either page.</p>;
  return (
    <div className="note note-danger space-y-2">
      <p className="font-semibold">Step 8&apos;s checks find new problems after the move:</p>
      {found.map(({ pageId, problems }) => (
        <div key={pageId}>
          <Bidi as="p" className="font-medium">
            {titles[pageId] ?? pageId}
          </Bidi>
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

/** A page's text after the move, when the highlights could not be worked out. */
function PlainPage({ title, text, titles, marks }) {
  return (
    <details className="card">
      <summary className="cursor-pointer text-sm text-slate-600">
        <Bidi>{title}</Bidi>: after the move
      </summary>
      <div className="mt-2">
        <Markdown text={text} titles={titles} marks={marks} />
      </div>
    </details>
  );
}

function Pages({ plan, body, titles, marks }) {
  const roles = [
    [body.source, "The page it leaves"],
    [body.target, "The page it goes to"],
  ].filter(([pageId]) => plan.pages[pageId]);
  if (!plan.highlights) {
    return (
      <>
        <p className="note note-warning">The changes cannot be highlighted for this move (the server logged why); here is each page after the move.</p>
        {roles.map(([pageId]) => (
          <PlainPage key={pageId} title={titles[pageId] ?? pageId} text={plan.pages[pageId].after} titles={titles} marks={marks} />
        ))}
      </>
    );
  }
  return (
    <>
      <Legend counts={legendCounts(plan.highlights)} />
      {roles.map(([pageId, role]) => (
        <ChangedPage key={pageId} title={titles[pageId] ?? pageId} role={role} parts={plan.highlights[pageId]} titles={titles} marks={marks} />
      ))}
    </>
  );
}

/** The preview of the move `body` (`plan`: the answer of POST /preview). */
export function PreviewResult({ plan, body, titles, marks, accept, onAccept }) {
  return (
    <div className="space-y-3">
      <ul className="list-disc space-y-1 ps-5">
        {previewLines(plan).map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
      <Problems plan={plan} titles={titles} accept={accept} onAccept={onAccept} />
      <Pages plan={plan} body={body} titles={titles} marks={marks} />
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
          <p className="section-title">Points split between the pages (each page keeps its own share)</p>
          {plan.split_points.map((point) => (
            <Bidi as="p" key={point.statement}>
              {point.statement}
            </Bidi>
          ))}
        </section>
      )}
    </div>
  );
}
