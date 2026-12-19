import { useMemo, useState } from "react";
import { FIXES_ARTIFACT, FixReviews, Layout, ProposalsList, ProposalsOverview, ProposalsPanel, UpdateFilter, useNarrow, useProposals, useStoredState } from "@shell";
import { api } from "./api.js";
import { DETAIL_SCREEN, LANGUAGE_KIND, LIST_SCREEN, phoneScreen, showsReviews, TOOL_ID } from "./proofreading.js";

// Proofreading: the language edits step 11 proposes, built as the Outline's Fixes list is (the
// shell's list of proposals): the pages whose edits wait on the left, the chosen page alone in
// the main panel. A page shows its edits in two groups, the mistakes first, each edit in its
// paragraph with its kind and the editor's reason, accepted or rejected one by one;
// "Accept all mistakes" takes the page's waiting mistakes (not those with a warning about
// numbers), "Reject all rewordings" its waiting rewordings; "Undo the last accept" puts the page
// back. After a decision the next edit that waits is chosen, then the next page whose edits
// wait. The choice is remembered in the browser. On a phone the list and the chosen page are
// two screens, with a way back. "Changed by the last update" keeps the pages step 11 asked in the
// last update and their edits of those asks, proposed and decided (each marked in every view).
// Under each edit, its reviews (the shell's FixReviews, as the Outline's fixes): who said what,
// each reviewer's version drawn over the model's change with "Accept this version"; an edit
// accepted in a version says whose and shows the model's own. Before the readers ran (no
// reviews file) an edit shows no reviews.

/** The reviews of one edit, when it shows them (proofreading.showsReviews). */
function EditReviews(props) {
  return showsReviews(props.page, props.fix) ? <FixReviews {...props} /> : null;
}

const LANGUAGE = { ...LANGUAGE_KIND, FixExtra: EditReviews };

// The proofreading record says when step 11 last read the pages: every accept changes a page,
// so its "out of date, run step 11" notice would follow each decision; this tool keeps quiet
// about it (the Status tab still shows it).
const QUIET_STALE = ["proofread"];
const NO_TITLES = {};

function ProofreadingTool({ tool }) {
  const narrow = useNarrow();
  const [screen, setScreen] = useStoredState(TOOL_ID, "screen", LIST_SCREEN);
  const [marks, setMarks] = useStoredState(TOOL_ID, "marksShown", true);
  const [updated, setUpdated] = useStoredState(TOOL_ID, "updated", false);
  const [busy, setBusy] = useState(false);
  // The fixes file holds the edits: a change to it reloads the list.
  const watch = useMemo(() => [...tool.reads, FIXES_ARTIFACT], [tool.reads]);
  const shown = useProposals(LANGUAGE, { api, toolId: TOOL_ID, watch, narrow, busy, onOpen: () => setScreen(DETAIL_SCREEN), updated });

  const back = narrow ? (
    <button type="button" className="btn btn-sm" onClick={() => setScreen(LIST_SCREEN)}>
      ‹ {LANGUAGE_KIND.tab}
    </button>
  ) : null;
  const main = shown.page ? (
    <ProposalsPanel
      key={shown.pageId}
      kind={LANGUAGE}
      api={api}
      toolId={TOOL_ID}
      pageId={shown.pageId}
      title={shown.page.title}
      fixId={shown.itemId}
      onFix={shown.setItemId}
      list={shown.list}
      nav={shown.nav}
      back={back}
      busy={busy}
      onBusy={setBusy}
      onDecided={shown.decided}
      titles={shown.list?.titles ?? NO_TITLES}
      marks={marks}
      updated={updated}
    />
  ) : (
    <ProposalsOverview shown={shown} back={back} />
  );
  const list = (
    <div className={`flex min-h-0 flex-1 flex-col ${busy ? "pointer-events-none opacity-60" : ""}`} aria-busy={busy}>
      <ProposalsList shown={shown} />
    </div>
  );
  // The two totals stay in sight on a phone's list screen too.
  const toolbar = (
    <>
      {shown.list && <span className="text-xs text-slate-500">{LANGUAGE_KIND.summary(shown.list)}</span>}
      <label className="flex items-center gap-1">
        <input type="checkbox" checked={marks} onChange={(event) => setMarks(event.target.checked)} />
        Reference marks
      </label>
      <UpdateFilter checked={updated} onChange={setUpdated} lastUpdate={shown.list?.last_update} count={shown.list?.updated} />
    </>
  );

  return narrow ? (
    <Layout toolId={tool.id} toolbar={toolbar} main={phoneScreen(screen, shown.list, shown.pageId) === DETAIL_SCREEN ? main : list} />
  ) : (
    <Layout toolId={tool.id} toolbar={toolbar} list={list} main={main} listWidth={{ initial: 340 }} />
  );
}

export default { id: TOOL_ID, title: "Proofreading", Component: ProofreadingTool, quietStale: QUIET_STALE };
