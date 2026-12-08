import { useMemo, useState } from "react";
import { Bidi, countText, createApi, formatCount, Layout, PanelState, useResource, useStoredState, useToast } from "@shell";
import { Markdown } from "./Markdown.jsx";
import { ChooseDialog, PreviewDialog, UndoDialog } from "./MoveDialogs.jsx";
import { countsText, isMarked, LEAD, outlineRows, shownPages, TOOL_ID, unitKey } from "./outline.js";
import { SuggestionsPanel } from "./Suggestions.jsx";

// Outline: the written wiki as every page's headings, in the plan's order under its
// categories, with the words and claims of each section. The owner taps a heading to read the
// section (Hebrew, right to left, sized for a phone) and moves it to another page with
// "Move…": a target page, a place on it, a preview of both pages, then the move. Code does the
// move (no model, no rewriting); "Undo this move" puts the files back exactly as they were
// before the last move, while nothing has changed them since. Sections the placement check
// suggests moving carry a mark with its note; the owner moves them as suggested, to another
// page, or dismisses the suggestion.

const api = createApi(TOOL_ID);

function MarkBadges({ marks }) {
  return marks.map((mark) => (
    <span key={mark.group_id + mark.target_page_id} className="badge badge-amber whitespace-normal text-start">
      Suggested: move to&nbsp;<Bidi>{mark.target_title ?? mark.target_page_id}</Bidi>
      {mark.note && <span>&nbsp;· {mark.note}</span>}
    </span>
  ));
}

function Reader({ page, unit, section, titles, marksShown, onMove, onDismiss }) {
  const text = useResource(
    () => api.get("/unit", { page_id: page.id, heading: unit.heading ?? undefined, parent: unit.parent ?? undefined }),
    [page.id, unit.heading, unit.parent]
  );
  return (
    <div className="border-t border-slate-200 bg-slate-50 px-4 py-3">
      <PanelState loading={text.loading} error={text.error} hasData={Boolean(text.data)} onRetry={text.reload}>
        {text.data && <Markdown text={text.data.text} titles={titles} marks={marksShown} />}
      </PanelState>
      {section && (
        <div className="mt-3 flex flex-wrap gap-2">
          {section.marks.map((mark) => (
            <span key={mark.group_id} className="flex flex-wrap gap-2">
              <button type="button" className="btn btn-primary" disabled={page.due} onClick={() => onMove(text.data, mark)}>
                Move as suggested…
              </button>
              <button type="button" className="btn" onClick={() => onDismiss(mark)}>
                Dismiss the suggestion
              </button>
            </span>
          ))}
          <button type="button" className={`btn ${section.marks.length ? "" : "btn-primary"}`} disabled={!text.data || page.due} onClick={() => onMove(text.data, null)}>
            Move…
          </button>
          {page.due && <span className="text-xs text-slate-500">Run step 8 first: this page is due for it.</span>}
        </div>
      )}
    </div>
  );
}

function UnitRow({ label, counts, level = 2, marks = [], open, onToggle }) {
  return (
    <button type="button" className={`list-row py-3 ${open ? "list-row-selected" : ""}`} aria-expanded={open} onClick={onToggle}>
      <span className={`flex flex-col gap-1 ${level === 3 ? "ps-5" : ""}`}>
        <span className="flex items-baseline justify-between gap-3">
          {label}
          <span className="shrink-0 text-xs text-slate-500">{countsText(counts)}</span>
        </span>
        {marks.length > 0 && (
          <span className="flex flex-wrap gap-1">
            <MarkBadges marks={marks} />
          </span>
        )}
      </span>
    </button>
  );
}

function PageCard({ page, openKey, onOpen, children }) {
  const leadKey = unitKey(page.id, LEAD);
  return (
    <article className="card overflow-hidden p-0" id={`outline-${page.id}`}>
      <header className="flex flex-wrap items-baseline justify-between gap-2 px-3 py-2">
        <Bidi as="h2" className="text-lg font-semibold">
          {page.title}
        </Bidi>
        <span className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
          {page.written ? countsText(page) : <span className="badge badge-slate">Not written yet</span>}
          {page.due && <span className="badge badge-sky">Due for step 8</span>}
        </span>
      </header>
      {page.written && (
        <ul className="divide-y divide-slate-100 border-t border-slate-100">
          <li>
            <UnitRow label={<span className="text-sm italic text-slate-600">Lead</span>} counts={page.lead} open={openKey === leadKey} onToggle={() => onOpen(leadKey)} />
            {openKey === leadKey && children({ heading: null, parent: null }, null)}
          </li>
          {page.sections.map((section) => {
            const key = unitKey(page.id, section.heading, section.parent);
            return (
              <li key={key}>
                <UnitRow
                  label={<Bidi className={section.level === 2 ? "font-medium" : ""}>{section.heading}</Bidi>}
                  counts={section}
                  level={section.level}
                  marks={section.marks}
                  open={openKey === key}
                  onToggle={() => onOpen(key)}
                />
                {openKey === key && children(section, section)}
              </li>
            );
          })}
        </ul>
      )}
    </article>
  );
}

function OutlineTool({ tool }) {
  const toast = useToast();
  const [query, setQuery] = useState("");
  const [markedOnly, setMarkedOnly] = useStoredState(TOOL_ID, "markedOnly", false);
  const [marksShown, setMarksShown] = useStoredState(TOOL_ID, "marksShown", true);
  const [openKey, setOpenKey] = useState(null);
  const [choosing, setChoosing] = useState(null);
  const [preview, setPreview] = useState(null);
  const [hiddenMove, setHiddenMove] = useState(null);
  const [undoing, setUndoing] = useState(false);
  const outline = useResource(() => api.get("/outline"), [], { watch: tool.reads });

  const pages = outline.data?.pages ?? [];
  const titles = useMemo(() => Object.fromEntries(pages.map((page) => [page.id, page.title])), [pages]);
  const rows = outlineRows(shownPages(pages, { markedOnly, query }));
  const marked = pages.filter(isMarked).length;
  const lastMove = outline.data?.last_move ?? null;

  const onOpen = (key) => setOpenKey((current) => (current === key ? null : key));
  const onPreview = async (body, target) => {
    const plan = await api.post("/preview", body);
    setPreview({ plan, body, target });
  };
  const onMove = async (body) => {
    await api.post("/move", body);
    setPreview(null);
    setOpenKey(null);
    setHiddenMove(null);
    toast.success("Moved");
    outline.reload();
  };
  const onUndo = async () => {
    await api.post("/undo", { id: lastMove.id });
    toast.success("Move undone");
    outline.reload();
  };
  const onDecide = async (route, item) => {
    try {
      outline.setData(await api.post(`/suggestions/${route}`, { page_id: item.page_id, heading: item.heading, parent: item.parent ?? null }));
      toast.success(route === "dismiss" ? "Suggestion dismissed" : "Suggestion restored");
    } catch (error) {
      toast.error(error);
    }
  };

  const toolbar = (
    <>
      <input type="search" dir="auto" className="field w-48 text-base" placeholder="Find a page or heading…" value={query} onChange={(event) => setQuery(event.target.value)} />
      <label className="flex items-center gap-1">
        <input type="checkbox" checked={markedOnly} onChange={(event) => setMarkedOnly(event.target.checked)} />
        Only marked ({formatCount(marked)})
      </label>
      <label className="flex items-center gap-1">
        <input type="checkbox" checked={marksShown} onChange={(event) => setMarksShown(event.target.checked)} />
        Reference marks
      </label>
      <span className="text-xs text-slate-500">
        {countText(pages.length, "page")} · {countText(outline.data?.moves ?? 0, "move")} stored
      </span>
    </>
  );

  const main = (
    <PanelState loading={outline.loading} error={outline.error} hasData={Boolean(outline.data)} onRetry={outline.reload} empty={pages.length === 0} emptyText="No page in the plan.">
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-3xl space-y-3 p-3">
          {lastMove && lastMove.id !== hiddenMove && (
            <div className="note note-success flex flex-wrap items-center justify-between gap-2">
              <span>
                Last move: <Bidi className="font-semibold">{lastMove.request.unit.heading}</Bidi> from <Bidi>{lastMove.title}</Bidi> to <Bidi>{lastMove.target_title}</Bidi>
                {lastMove.cut ? " (cut)" : ""}.
              </span>
              <span className="flex gap-2">
                <button type="button" className="btn btn-sm" onClick={() => setUndoing(true)}>
                  Undo this move
                </button>
                <button type="button" className="btn btn-sm btn-quiet" onClick={() => setHiddenMove(lastMove.id)}>
                  Close
                </button>
              </span>
            </div>
          )}
          <SuggestionsPanel suggestions={outline.data?.suggestions} onRestore={(item) => onDecide("restore", item)} onShow={(item) => {
              setOpenKey(unitKey(item.page_id, item.heading, item.parent ?? null));
              document.getElementById(`outline-${item.page_id}`)?.scrollIntoView({ block: "start" });
            }} />
          {rows.map((row) =>
            row.kind === "divider" ? (
              <Bidi as="p" key={row.key} className="list-section rounded">
                {row.path.join(" › ")}
              </Bidi>
            ) : (
              <PageCard key={row.key} page={row.page} openKey={openKey} onOpen={onOpen}>
                {(unit, section) => (
                  <Reader
                    page={row.page}
                    unit={unit}
                    section={section}
                    titles={titles}
                    marksShown={marksShown}
                    onMove={(text, mark) => setChoosing({ unit: { ...text, page_id: row.page.id }, suggestion: mark })}
                    onDismiss={(mark) => onDecide("dismiss", mark)}
                  />
                )}
              </PageCard>
            )
          )}
          {rows.length === 0 && <p className="p-6 text-center text-sm text-slate-500">No page matches.</p>}
        </div>
      </div>
    </PanelState>
  );

  return (
    <>
      <Layout toolId={tool.id} toolbar={toolbar} main={main} />
      <ChooseDialog open={Boolean(choosing)} unit={choosing?.unit} pages={pages} suggestion={choosing?.suggestion} onClose={() => setChoosing(null)} onPreview={onPreview} />
      <PreviewDialog preview={preview} titles={titles} onClose={() => setPreview(null)} onMove={onMove} />
      <UndoDialog open={undoing} move={lastMove} onClose={() => setUndoing(false)} onUndo={onUndo} />
    </>
  );
}

export default { id: TOOL_ID, title: "Outline", Component: OutlineTool };
