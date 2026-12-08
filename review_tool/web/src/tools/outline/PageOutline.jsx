import { useState } from "react";
import { Bidi, Panel, PanelState, useResource } from "@shell";
import { api } from "./api.js";
import { Markdown } from "./Markdown.jsx";
import { countsText, LEAD, paragraphRuns, readsByParagraph, splitMarks, unitKey } from "./outline.js";

// The Pages view's main panel: one page's outline alone (its lead and its ## / ### sections
// with their words and claims). A section that holds a waiting suggestion is marked, with a
// button that opens the suggestion. Tap a section to read it: its paragraphs, a suggested one
// highlighted where it stands; "Move this paragraph…" (the paragraph named by its block id, so
// a reload finds the same one) or "Move the whole section…" opens the move panel with empty
// controls (the same panel as a suggestion's).

function MarkButtons({ marks, onOpen }) {
  return marks.map((mark) => (
    <button
      key={mark.group_id + mark.target_page_id + (mark.blocks ?? []).join()}
      type="button"
      className="badge badge-amber whitespace-normal text-start hover:underline"
      onClick={() => onOpen(mark)}
      title="Open this suggestion"
    >
      <span>
        {mark.blocks ? "Suggested: move a paragraph to " : "Suggested: move to "}
        <Bidi>{mark.target_title ?? mark.target_page_id}</Bidi>
        {mark.blocks && (
          <>
            {" "}as <Bidi>{mark.new_heading}</Bidi>
          </>
        )}
        {" "}›
      </span>
    </button>
  ));
}

function Paragraphs({ unit, page, titles, marks, suggested, onMove, onOpen }) {
  return (
    <div className="space-y-3">
      <Markdown text={`${"#".repeat(unit.level)} ${unit.heading}`} titles={titles} marks={marks} />
      {paragraphRuns(unit.paragraphs, suggested).map(({ mark, rows }) => (
        <div key={rows[0].paragraph.id + rows[0].index} className={mark ? "space-y-2 rounded border-s-4 border-amber-400 bg-amber-50 p-2" : "space-y-2"}>
          {mark && <span className="badge badge-amber">Suggested to move</span>}
          {rows.map(({ paragraph, index }) => (
            <div key={paragraph.id + index}>
              <Markdown text={paragraph.text} titles={titles} marks={marks} />
              <button type="button" className="btn btn-sm btn-quiet mt-1" disabled={page.due} onClick={() => onMove(paragraph.id)}>
                Move this paragraph…
              </button>
            </div>
          ))}
          {mark && (
            <p className="flex flex-wrap gap-1">
              <MarkButtons marks={[mark]} onOpen={onOpen} />
            </p>
          )}
        </div>
      ))}
      {unit.after && <Markdown text={unit.after} titles={titles} marks={marks} />}
    </div>
  );
}

function Reader({ page, unit, section, titles, marks, onMove, onOpen }) {
  const text = useResource(
    () => api.get("/unit", { page_id: page.id, heading: unit.heading ?? undefined, parent: unit.parent ?? undefined }),
    [page.id, unit.heading, unit.parent]
  );
  const split = splitMarks(section?.marks);
  const byParagraph = Boolean(section) && readsByParagraph(text.data);
  const source = { page_id: page.id, heading: unit.heading, parent: unit.parent ?? null };
  return (
    <div className="border-t border-slate-200 bg-slate-50 px-4 py-3">
      <PanelState loading={text.loading} error={text.error} hasData={Boolean(text.data)} onRetry={text.reload}>
        {text.data &&
          (byParagraph ? (
            <Paragraphs unit={text.data} page={page} titles={titles} marks={marks} suggested={split.paragraph} onMove={(blockId) => onMove({ ...source, paragraph: blockId })} onOpen={onOpen} />
          ) : (
            <Markdown text={text.data.text} titles={titles} marks={marks} />
          ))}
      </PanelState>
      {section && (
        <div className="mt-3 flex flex-wrap gap-2">
          <button type="button" className="btn" disabled={!text.data || page.due} onClick={() => onMove({ ...source, paragraph: null })}>
            {byParagraph ? "Move the whole section…" : "Move this section…"}
          </button>
          {page.due && <span className="text-xs text-slate-500">Run step 8 first: this page is due for it.</span>}
        </div>
      )}
    </div>
  );
}

function UnitRow({ label, counts, level = 2, marks = [], open, onToggle, onOpen }) {
  return (
    <div className={marks.length ? "border-s-4 border-amber-400" : ""}>
      <button type="button" className={`list-row py-3 ${open ? "list-row-selected" : ""}`} aria-expanded={open} onClick={onToggle}>
        <span className={`flex items-baseline justify-between gap-3 ${level === 3 ? "ps-5" : ""}`}>
          {label}
          <span className="shrink-0 text-xs text-slate-500">{countsText(counts)}</span>
        </span>
      </button>
      {marks.length > 0 && (
        <p className={`flex flex-wrap gap-1 px-3 pb-2 ${level === 3 ? "ps-8" : ""}`}>
          <MarkButtons marks={marks} onOpen={onOpen} />
        </p>
      )}
    </div>
  );
}

/** One page's outline (`page`: an entry of GET /outline's pages). */
export function PageOutline({ page, titles, marks, back, onMove, onOpen }) {
  const [openKey, setOpenKey] = useState(null);
  const toggle = (key) => setOpenKey((current) => (current === key ? null : key));
  const leadKey = unitKey(page.id, LEAD);
  const reader = (unit, section) => <Reader page={page} unit={unit} section={section} titles={titles} marks={marks} onMove={onMove} onOpen={onOpen} />;
  return (
    <Panel
      title={<Bidi>{page.title}</Bidi>}
      subtitle={
        <>
          <Bidi>{page.path.join(" › ")}</Bidi>
          {page.written && <> · {countsText(page)}</>}
          {page.due && <span className="badge badge-sky ms-2">Due for step 8</span>}
        </>
      }
      actions={back}
    >
      {!page.written ? (
        <PanelState empty emptyText="This page is not written yet." />
      ) : (
        <ul className="max-w-4xl divide-y divide-slate-100 bg-white">
          <li>
            <UnitRow label={<span className="text-sm italic text-slate-600">Lead</span>} counts={page.lead} open={openKey === leadKey} onToggle={() => toggle(leadKey)} onOpen={onOpen} />
            {openKey === leadKey && reader({ heading: null, parent: null }, null)}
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
                  onToggle={() => toggle(key)}
                  onOpen={onOpen}
                />
                {openKey === key && reader(section, section)}
              </li>
            );
          })}
        </ul>
      )}
    </Panel>
  );
}
