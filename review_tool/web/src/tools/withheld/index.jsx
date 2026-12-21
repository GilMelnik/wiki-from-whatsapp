import { useEffect, useRef, useState } from "react";
import {
  Bidi,
  changedByUpdate,
  countText,
  createApi,
  formatCount,
  formatDateTime,
  ItemList,
  Kbd,
  Layout,
  PanelState,
  UpdateBadges,
  UpdateFilter,
  useBanner,
  useNarrow,
  useResource,
  useShortcuts,
  useStoredState,
  useToast,
  DETAIL_SCREEN,
  LIST_SCREEN,
  phoneScreen,
} from "@shell";
import { ClaimDetail, GroupScreen, HandReleases } from "./Details.jsx";
import { CHOICES, groupFacts, groupMarksText, groupUpdate, heldBack, releasedRows, releasedSection, rowKey } from "./groups.js";
import {
  BY_ENTITY,
  BY_YOU_KEY,
  byEntity,
  claimState,
  CONVERSATION_LINK_ID,
  countsText,
  entitySections,
  keepSelection,
  keepToast,
  listsWarning,
  ORDERS,
  piecesOnly,
  reasonCounts,
  releaseToast,
  RELEASED_VIEW,
  shownClaimIds,
  shownClaims,
  STATUS,
  tabCounts,
  THREADS_TOOL,
  TOOL_ID,
  UPDATE_BADGES,
  VETOES_KEY,
  VIEWS,
  WHY_LABELS,
  WITHHELD_VIEW,
} from "./withheld.js";

// Withheld: the wiki publishes a negative claim about a named provider, place or public body
// only when at least two different members back it. The same-complaint check releases a lone
// one when a model found a second person making the same complaint. Here the owner reviews what
// the check released before the pages are written GROUP BY GROUP (the owner's request of
// 2026-12-14): the Released list's rows are the groups, under their entity's name, and a group's
// screen shows its claims together, each claim the rule withholds with one two-way choice,
// "Released" / "Withheld" (the other choice is the undo); the owner goes through what stays
// withheld and why, and releases any claim by hand (one decision per claim; "Withhold again" is
// the undo); and sees their own releases in one place ("Released by you", the list's first row).
// Each list holds one kind only: Released, the groups that release a claim (or would without the
// owner's marks) and the hand releases; Still withheld, the claims withheld now. The tabs say how
// many claims are in each. The withheld claims are listed by entity (each under the most
// specific thing it names, the most talked-about entity first, with how many are withheld per
// entity and per reason), or in the order of the chat. "Changed by the last update" narrows both
// views to the claims the last update brought and the older ones whose state it changed (a badge
// says which, in every view), each still in its own list, and the tabs then count those; the
// "Still withheld" search also takes short ids. The interface is
// English, the claims and names are Hebrew. Each claim card shows what supports it: the
// messages and reactions behind "backed by N people", with their senders as the Conversations
// tab shows them (the owner's request of 2026-12-14; until then no person was shown), and on a
// tap the chat around them. A claim shown on its own also shows the other claims of its groups
// with what supports them ("Grouped with"), so it is plain how a group releases it. On a phone the list (with
// the view tabs and filters) and the chosen item are two screens, with "‹ List" to go back.

const api = createApi(TOOL_ID);
const NO_SUPPORTS = {};
const claimKey = (claim) => claim.short_id;

function ViewTabs({ view, onView, counts }) {
  return (
    <div role="tablist" className="flex gap-1">
      {VIEWS.map((option) => (
        <button
          key={option.value}
          type="button"
          role="tab"
          aria-selected={view === option.value}
          title={option.title}
          className={`btn btn-sm ${view === option.value ? "btn-primary" : ""}`}
          onClick={() => onView(option.value)}
        >
          {option.label}
          {counts[option.value] !== undefined && <span className="font-semibold tabular-nums">{formatCount(counts[option.value])}</span>}
          <Kbd>{option.key}</Kbd>
        </button>
      ))}
    </div>
  );
}

function GroupRow({ row, updated }) {
  if (row.key === BY_YOU_KEY) {
    return (
      <span className="flex flex-col gap-0.5">
        <span className="font-medium text-slate-900">Released by you</span>
        <span className="text-xs text-slate-500">{countText(row.by_you.length, "claim")} released by hand</span>
      </span>
    );
  }
  const marks = groupMarksText(row);
  return (
    <span className="flex flex-col gap-0.5">
      <span className="font-medium text-slate-900">{row.label || "(no label)"}</span>
      <span className="text-xs text-slate-500">{groupFacts(row)}</span>
      {(marks || heldBack(row)) && (
        <span className="flex flex-wrap items-center gap-1 text-xs text-slate-500">
          {heldBack(row) && <span className="badge badge-amber">Withheld by your marks</span>}
          {marks}
        </span>
      )}
      {updated && <UpdateBadges item={groupUpdate(row)} labels={UPDATE_BADGES} />}
    </span>
  );
}

function ClaimRow({ claim }) {
  return (
    <span className="flex flex-col gap-0.5">
      <Bidi as="span" className="line-clamp-2 text-slate-800">
        {claim.text}
      </Bidi>
      <span className="text-xs text-slate-500">
        <Bidi>{claim.entity_names.join(", ")}</Bidi> ·{" "}
        {claim.withheld ? (
          (WHY_LABELS[claim.why] ?? claim.why)
        ) : (
          <span className={`badge ${STATUS[claimState(claim)].badge}`}>{STATUS[claimState(claim)].label}</span>
        )}
      </span>
      <UpdateBadges item={claim} labels={UPDATE_BADGES} />
    </span>
  );
}

function WithheldTool({ tool }) {
  const toast = useToast();
  const searchRef = useRef(null);
  const [view, setView] = useStoredState(TOOL_ID, "view", RELEASED_VIEW);
  const [groupKey, setGroupKey] = useStoredState(TOOL_ID, "group", null);
  const [claimId, setClaimId] = useStoredState(TOOL_ID, "claim", null);
  const [order, setOrder] = useStoredState(TOOL_ID, "order", BY_ENTITY);
  // Only the claims that are one piece of a message the wiki tells in part.
  const [pieces, setPieces] = useStoredState(TOOL_ID, "pieces", false);
  // Only the claims the last update changed (both views).
  const [updated, setUpdated] = useStoredState(TOOL_ID, "updated", false);
  const [query, setQuery] = useState("");
  const [saving, setSaving] = useState(false);
  const narrow = useNarrow();
  const [screen, setScreen] = useStoredState(TOOL_ID, "screen", LIST_SCREEN);
  // The claims released (or unmarked) in the "Still withheld" view since it was loaded: they
  // keep their place in its list, marked, until the view is opened again.
  const [releasedHere, setReleasedHere] = useState(() => new Set());
  useEffect(() => setReleasedHere(new Set()), [view]);
  const watch = [...tool.reads, VETOES_KEY];

  const summary = useResource(() => api.get("/summary"), [], { watch });
  const released = useResource(() => (view === RELEASED_VIEW ? api.get("/released") : null), [view], { watch });
  const withheld = useResource(() => (view === WITHHELD_VIEW ? api.get("/withheld", { q: query }) : null), [view, query], {
    watch,
    keepPrevious: true,
  });

  const entities = released.data?.entities ?? [];
  const rows = releasedRows(entities, released.data?.by_you ?? [], updated);
  const all = shownClaims(withheld.data?.items ?? [], releasedHere, { updated, byId: withheld.data?.by_id });
  const shown = pieces ? piecesOnly(all) : all;
  const claims = order === BY_ENTITY ? byEntity(shown) : shown;
  const pieceCount = piecesOnly(all).filter((item) => item.withheld).length;
  const row = rows.find((item) => item.key === groupKey) ?? null;
  const claim = claims.find((item) => item.short_id === claimId) ?? null;
  const minSupporters = summary.data?.min_supporters ?? 2;
  // What supports each claim the main panel shows, fetched together (the conversations too
  // decide them: a change to the threads reloads them).
  const supportIds = shownClaimIds(view, claim, row);
  const supportsKey = supportIds.join(" ");
  const supportsFound = useResource(() => (supportIds.length ? api.get("/supports", { ids: supportIds }) : null), [supportsKey], {
    watch: [...watch, THREADS_TOOL],
    keepPrevious: true,
  });
  const supports = supportsFound.data ?? NO_SUPPORTS;
  const cards = { supports, config: summary.data?.config };
  useEffect(() => {
    if (released.data) setGroupKey(keepSelection(rows, rowKey, groupKey));
  }, [released.data, updated]);
  useEffect(() => {
    if (withheld.data) setClaimId(keepSelection(claims, claimKey, claimId));
  }, [withheld.data, updated, pieces]);

  const warning = listsWarning(summary.data?.lists);
  useBanner("withheld.lists", warning ? { tone: "warning", text: warning } : null);

  // One mark of one claim ("keep" or "release"), stored at once; the answer is the new summary.
  const mark = async (shortId, route, body, done) => {
    if (saving) return;
    setSaving(true);
    try {
      const answer = await api.post(`/claims/${encodeURIComponent(shortId)}/${route}`, body);
      summary.setData(answer.summary);
      if (view === RELEASED_VIEW) released.reload();
      else {
        setReleasedHere((before) => new Set(before).add(shortId));
        withheld.reload();
      }
      toast.success(done);
    } catch (error) {
      toast.error(error);
    } finally {
      setSaving(false);
    }
  };
  const onKeep = (shortId, keep) => mark(shortId, "keep", { keep }, keepToast(keep));
  const onRelease = (shortId, release) => mark(shortId, "release", { release }, releaseToast(release));
  // A group's two-way choice: "Released" or "Withheld" (groups.js, `CHOICES`).
  const onChoose = (shortId, value) => {
    const choice = CHOICES.find((option) => option.value === value);
    mark(shortId, choice.route, choice.body, choice.toast);
  };
  // "Review this group" under a withheld claim: the group's screen in the Released view.
  const onReview = (key) => {
    setGroupKey(key);
    setView(RELEASED_VIEW);
    setScreen(DETAIL_SCREEN);
  };

  useShortcuts([
    ...VIEWS.map((option) => ({ keys: option.key, label: `Show: ${option.label.toLowerCase()}`, run: () => setView(option.value) })),
    { keys: "f", label: "Search the withheld claims", run: () => (view === WITHHELD_VIEW ? searchRef.current?.focus() : setView(WITHHELD_VIEW)) },
  ]);
  useShortcuts(
    [
      { keys: " ", label: "Release the selected claim, or withhold it again (Space)", run: () => claim && onRelease(claim.short_id, claim.withheld) },
      { keys: "c", label: "Open the selected claim's conversation (new tab)", run: () => claim && document.getElementById(CONVERSATION_LINK_ID)?.click() },
    ],
    { enabled: view === WITHHELD_VIEW }
  );

  const toolbar = (
    <>
      <ViewTabs view={view} onView={setView} counts={tabCounts(summary.data?.tabs, updated)} />
      {view === WITHHELD_VIEW && (
        <input
          ref={searchRef}
          type="search"
          dir="auto"
          className="field w-56"
          placeholder="Search text, entities, ids… (f)"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      )}
      <span className="text-xs text-slate-500">{countsText(summary.data?.counts)}</span>
      {summary.data?.answered_at && <span className="text-xs text-slate-500">Check answered {formatDateTime(summary.data.answered_at)}</span>}
    </>
  );

  const updateFilter = <UpdateFilter checked={updated} onChange={setUpdated} lastUpdate={summary.data?.last_update} count={summary.data?.counts?.updated} />;
  const list =
    view === RELEASED_VIEW ? (
      <PanelState
        loading={released.loading}
        error={released.error}
        hasData={Boolean(released.data)}
        onRetry={released.reload}
      >
        <ItemList
          items={rows}
          getKey={rowKey}
          selectedKey={groupKey}
          onSelect={(key) => {
            setGroupKey(key);
            setScreen(DETAIL_SCREEN);
          }}
          renderItem={(item) => <GroupRow row={item} updated={updated} />}
          sectionOf={releasedSection}
          header={
            <span className="flex flex-wrap items-center justify-end gap-2">
              {updateFilter}
              {rows.length === 0 && <span className="w-full text-slate-500">The last update changed no claim of this view.</span>}
            </span>
          }
        />
      </PanelState>
    ) : (
      <PanelState
        loading={withheld.loading}
        error={withheld.error}
        hasData={Boolean(withheld.data)}
        onRetry={withheld.reload}
        empty={claims.length === 0 && !updated && !pieces}
        emptyText={query ? "No withheld claim matches the search." : "Nothing is withheld."}
      >
        <ItemList
          items={claims}
          getKey={claimKey}
          selectedKey={claimId}
          onSelect={(id) => {
            setClaimId(id);
            setScreen(DETAIL_SCREEN);
          }}
          renderItem={(item) => <ClaimRow claim={item} />}
          sectionOf={order === BY_ENTITY ? entitySections(claims) : undefined}
          header={
            <span className="flex flex-wrap items-center justify-end gap-2">
              <span>{reasonCounts(claims)}</span>
              {updateFilter}
              {claims.length === 0 && (
                <span className="w-full text-slate-500">
                  {updated ? "No claim the last update changed is withheld now and matches." : "No withheld claim is a piece of a published message."}
                </span>
              )}
              <label className="flex items-center gap-1" title="Claims that share a message with a published claim: the wiki tells the rest of that message without them">
                <input type="checkbox" checked={pieces} onChange={(event) => setPieces(event.target.checked)} />
                Pieces of a published message ({formatCount(pieceCount)})
              </label>
              <select className="field" aria-label="Order of the list" value={order} onChange={(event) => setOrder(event.target.value)}>
                {ORDERS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </span>
          }
        />
      </PanelState>
    );

  const main = (back) =>
    view === WITHHELD_VIEW ? (
      <ClaimDetail
        claim={claim}
        minSupporters={minSupporters}
        saving={saving}
        onKeep={onKeep}
        onRelease={onRelease}
        onReview={claim && (!updated || changedByUpdate(claim)) ? onReview : null}
        releaseKey="Space"
        back={back}
        {...cards}
      />
    ) : groupKey === BY_YOU_KEY ? (
      <HandReleases claims={row?.by_you ?? []} minSupporters={minSupporters} saving={saving} onRelease={onRelease} back={back} {...cards} />
    ) : (
      <GroupScreen group={row} minSupporters={minSupporters} saving={saving} onChoose={onChoose} back={back} {...cards} />
    );

  if (!narrow) return <Layout toolId={tool.id} toolbar={toolbar} list={list} main={main(null)} listWidth={{ initial: 360 }} />;
  if (phoneScreen(screen, view === WITHHELD_VIEW ? claimId : groupKey) === DETAIL_SCREEN) {
    const back = (
      <button type="button" className="btn btn-sm" onClick={() => setScreen(LIST_SCREEN)}>
        ‹ List
      </button>
    );
    return <Layout toolId={tool.id} main={main(back)} />;
  }
  return <Layout toolId={tool.id} toolbar={toolbar} main={list} />;
}

export default { id: TOOL_ID, title: "Withheld", Component: WithheldTool };
