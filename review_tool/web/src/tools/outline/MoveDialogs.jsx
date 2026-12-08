import { useEffect, useMemo, useState } from "react";
import { Bidi, Dialog } from "@shell";
import { Markdown } from "./Markdown.jsx";
import { countsText, moveBody, newProblems, optionOf, placeOptions, previewLines, targetPages } from "./outline.js";

// Moving a section, in two dialogs: first the target page (searchable by title) and the place
// on it; then the preview of what the move does to both pages (nothing is stored before the
// owner confirms there). A suggestion preselects its target and place.

/** Step 1: where the section goes. `onPreview(body, target)` fetches the preview. */
export function ChooseDialog({ open, unit, pages, suggestion, onClose, onPreview }) {
  const [query, setQuery] = useState("");
  const [targetId, setTargetId] = useState(null);
  const [placeValue, setPlaceValue] = useState(null);
  useEffect(() => {
    if (!open) return;
    setQuery("");
    setTargetId(suggestion?.target_page_id ?? null);
    setPlaceValue(null);
  }, [open, suggestion]);
  const candidates = useMemo(() => (unit ? targetPages(pages, unit.page_id, query) : []), [pages, unit, query]);
  const target = pages.find((page) => page.id === targetId) ?? null;
  const options = target && unit ? placeOptions(target, unit) : [];
  const fallback = target && suggestion?.target_page_id === target.id ? optionOf(options, suggestion.place) : options[0];
  const option = options.find((item) => item.value === placeValue) ?? fallback;
  if (!unit) return null;
  return (
    <Dialog
      open={open}
      title="Move the section to…"
      size="lg"
      confirmLabel="Preview the move"
      confirmDisabled={!target || !option}
      onClose={onClose}
      onConfirm={() => onPreview(moveBody(unit, target.id, option.place), target)}
    >
      <p className="mb-3">
        <Bidi className="font-semibold">{unit.heading}</Bidi> <span className="text-slate-500">({countsText(unit)})</span>
      </p>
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
  return (
    <Dialog
      open
      title="Preview of the move"
      size="lg"
      confirmLabel="Move the section"
      confirmDisabled={blocked}
      onClose={onClose}
      onConfirm={() => onMove({ ...body, accept_problems: accept })}
    >
      <div className="space-y-3">
        <p>
          From <Bidi className="font-semibold">{titles[body.source] ?? body.source}</Bidi> to <Bidi className="font-semibold">{target.title}</Bidi>
        </p>
        <ul className="list-disc space-y-1 ps-5">
          {previewLines(plan, titles).map((line) => (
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
            <p className="section-title">Sentences outside the section</p>
            {plan.sentences.map((change) => (
              <div key={change.before} className="space-y-1">
                <Markdown text={change.before} titles={titles} className="text-rose-700 line-through decoration-rose-400" />
                {change.after !== null ? (
                  <Markdown text={change.after} titles={titles} className="text-emerald-700" />
                ) : (
                  <p className="text-xs text-slate-500">dropped</p>
                )}
              </div>
            ))}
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
