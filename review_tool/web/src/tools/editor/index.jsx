import { useMemo, useState } from "react";
import { Bidi, DETAIL_SCREEN, FIXES_ARTIFACT, ItemList, Layout, LIST_SCREEN, Panel, PanelState, phoneScreen, useNarrow, useResource, useStoredState } from "@shell";
import { api } from "./api.js";
import { BUILD_NOTE, matchingPages, pageLine, TOOL_ID } from "./editor.js";
import { PageEditor } from "./PageEditor.jsx";

// The Editor: the owner edits the text of the wiki's pages and deletes references, from a
// browser, a phone first. On the left (on a phone: its own screen) every written page, with a
// search box; the chosen page opens as its sections (PageEditor.jsx). Each save is stored as
// the owner's own edit (checked, backed up, undoable, with its differences kept to restore).

const NO_TITLES = {};

function PageRow({ page }) {
  return (
    <span className="block min-w-0">
      <Bidi className="block break-words font-medium">{page.title ?? page.page_id}</Bidi>
      {page.path?.length > 0 && <Bidi className="block truncate text-xs text-slate-500">{page.path.join(" › ")}</Bidi>}
      <span className="block text-xs text-slate-500">{pageLine(page)}</span>
    </span>
  );
}

function EditorTool({ tool }) {
  const narrow = useNarrow();
  const [screen, setScreen] = useStoredState(TOOL_ID, "screen", LIST_SCREEN);
  const [pageId, setPageId] = useStoredState(TOOL_ID, "page", null);
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  // A save writes the pages and the fixes file: a change to either reloads the list.
  const watch = useMemo(() => [...tool.reads, FIXES_ARTIFACT], [tool.reads]);
  const list = useResource(() => api.get("/pages"), [], { watch, keepPrevious: true });
  const pages = matchingPages(list.data?.pages, query);
  const titles = list.data?.titles ?? NO_TITLES;
  const open = (id) => {
    setPageId(id);
    setScreen(DETAIL_SCREEN);
  };

  const back = narrow ? (
    <button type="button" className="btn btn-sm min-h-[2.5rem]" onClick={() => setScreen(LIST_SCREEN)}>
      ‹ Pages
    </button>
  ) : null;
  const known = (list.data?.pages ?? []).some((page) => page.page_id === pageId);
  const main = known ? (
    <PageEditor key={pageId} pageId={pageId} list={list.data} back={back} busy={busy} onBusy={setBusy} onSaved={(answer) => list.setData(answer.list)} titles={titles} />
  ) : (
    <Panel title="Editor" actions={back}>
      <div className="max-w-3xl space-y-3 p-4 text-sm text-slate-600">
        <p>Choose a page to edit its text. Touch a reference's number to see its claim and to remove it. Each save is checked, backed up and can be undone or restored.</p>
        <p className="text-xs text-slate-500">{BUILD_NOTE}</p>
      </div>
    </Panel>
  );
  const listColumn = (
    <div className={`flex min-h-0 flex-1 flex-col ${busy ? "pointer-events-none opacity-60" : ""}`} aria-busy={busy}>
      <div className="shrink-0 border-b border-slate-200 p-2">
        <input type="search" className="field w-full text-base" placeholder="Search the pages" value={query} onChange={(event) => setQuery(event.target.value)} aria-label="Search the pages" />
      </div>
      <PanelState loading={list.loading} error={list.error} hasData={Boolean(list.data)} empty={pages.length === 0} emptyText="No page matches." onRetry={list.reload}>
        <ItemList items={pages} getKey={(page) => page.page_id} selectedKey={pageId} onSelect={open} renderItem={(page) => <PageRow page={page} />} />
      </PanelState>
    </div>
  );

  return narrow ? (
    <Layout toolId={tool.id} main={phoneScreen(screen, known ? pageId : null) === DETAIL_SCREEN ? main : listColumn} />
  ) : (
    <Layout toolId={tool.id} list={listColumn} main={main} listWidth={{ initial: 320 }} />
  );
}

export default { id: TOOL_ID, title: "Editor", Component: EditorTool };
