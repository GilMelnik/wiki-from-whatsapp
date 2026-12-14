import { useEffect, useRef, useState } from "react";
import { conversationPath, createApi, ItemList, Layout, Pager, PanelState, UpdateFilter, usePlanOverview, useResource, useShortcuts, useStoredState } from "@shell";
import { ClaimView, ResultRow } from "./ClaimView.jsx";
import { missingText, PAGE_SIZE, resultText, SEARCH_DEBOUNCE_MS, searchParams, showsList, shownClaim, TOOL_ID, WATCH_ALSO } from "./claims.js";
import { useAddress } from "./useAddress.js";

// Claims: the owner types or pastes a claim's short id (with or without "g-", or several ids
// separated by spaces, commas or new lines, as the reports name them) and sees each claim in
// the conversation step 3 wrote it from, the view scrolled to the first message the claim rests
// on; any other text searches the claims' text and entity names. "Changed by the last update"
// lists the claims that rest on a message the last update brought (narrowed by a text search;
// a search by ids is not), each such claim badged in every list. The search and the chosen
// claim are in the page's address, so a link to a claim can be sent. Read only: corrections
// and moves are the Plan tool's. With several results the list stands beside the claim (on a
// phone, above it). The interface is English, the claims and the messages are Hebrew.

const api = createApi(TOOL_ID);
const claimKey = (row) => row.short_id;

function SearchBox({ inputRef, value, onChange, onSubmit }) {
  return (
    <form
      className="flex min-w-0 flex-1 basis-64 items-start gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        onSubmit();
      }}
    >
      <textarea
        ref={inputRef}
        dir="auto"
        rows={1}
        className="field min-w-0 flex-1 resize-y"
        aria-label="Short ids or text"
        placeholder="Claim ids (g-1a2b3c4d …) or text (f)"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            onSubmit();
          }
        }}
      />
      <button type="submit" className="btn btn-sm">
        Search
      </button>
    </form>
  );
}

function ClaimsTool({ tool }) {
  const inputRef = useRef(null);
  const [address, go] = useAddress();
  const [text, setText] = useState(address.q);
  // Only the claims of the last update.
  const [updated, setUpdated] = useStoredState(TOOL_ID, "updated", false);
  const [page, setPage] = useState({ q: address.q, updated, offset: 0 });
  const offset = page.q === address.q && page.updated === updated ? page.offset : 0;
  const watch = [...tool.reads, ...WATCH_ALSO];
  const overview = usePlanOverview().data;

  // The box follows the address (Back, a claim opened from its conversation) …
  useEffect(() => setText(address.q), [address.q]);
  // … and the address follows the box, once the owner stops typing.
  const search = (value = text) => go({ q: value.trim(), claim: null });
  useEffect(() => {
    if (text.trim() === address.q) return undefined;
    const timer = setTimeout(() => search(text), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [text]);

  const results = useResource(() => (address.q || updated ? api.get("/search", searchParams(address.q, offset, updated)) : null), [address.q, offset, updated], {
    watch,
    keepPrevious: true,
  });
  const summary = useResource(() => api.get("/summary"), [], { watch });
  const found = results.data;
  const shortId = shownClaim(found, address.claim);
  const answer = useResource(() => (shortId ? api.get(conversationPath(shortId)) : null), [shortId], { watch });
  const open = (claim) => go({ q: claim, claim: null }, { push: true });

  useShortcuts([{ keys: "f", label: "Search claims", run: () => inputRef.current?.focus() }]);

  const missing = missingText(found?.missing);
  const toolbar = (
    <>
      <SearchBox inputRef={inputRef} value={text} onChange={setText} onSubmit={() => search()} />
      <UpdateFilter checked={updated} onChange={setUpdated} lastUpdate={summary.data?.last_update} />
      <span className="text-xs text-slate-500">{resultText(found)}</span>
    </>
  );
  const list = showsList(found) && (
    <aside className="flex shrink-0 flex-col border-b border-slate-200 bg-white md:min-h-0 md:w-96 md:border-b-0 md:border-e">
      <ItemList
        items={found.items}
        getKey={claimKey}
        selectedKey={shortId}
        onSelect={(claim) => go({ q: address.q, claim })}
        total={found.total}
        header={<Pager offset={offset} limit={PAGE_SIZE} total={found.total} onChange={(next) => setPage({ q: address.q, updated, offset: next })} />}
        renderItem={(row) => <ResultRow row={row} overview={overview} />}
      />
    </aside>
  );
  const main = (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto md:flex-row md:overflow-hidden">
      {list}
      <div className="flex min-w-0 flex-1 flex-col gap-3 p-4 md:overflow-y-auto">
        {missing && <p className="note note-warning">{missing}</p>}
        <PanelState
          loading={results.loading}
          error={results.error}
          hasData={Boolean(found)}
          onRetry={results.reload}
          empty={(!address.q && !updated) || (found && !shortId)}
          emptyText={
            !address.q && !updated
              ? "Paste one or more claim ids, or search the claims' text and entity names."
              : found?.items.length
                ? "Pick a claim from the list."
                : resultText(found)
          }
        >
          <ClaimView answer={answer} overview={overview} onOpen={open} />
        </PanelState>
      </div>
    </div>
  );
  return <Layout toolId={tool.id} toolbar={toolbar} main={main} />;
}

export default { id: TOOL_ID, title: "Claims", Component: ClaimsTool };
