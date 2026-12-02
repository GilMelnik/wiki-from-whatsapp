import { ActionButton, Bidi, Kbd, kindOf, nodeById, Panel } from "@shell";
import { DETAILS_TAB, CLAIMS_TAB, isAssignmentRow } from "./assign.js";
import { isChangeSetRow } from "./changeSets.js";
import { ENTITY_TAGS_ID } from "./entityTags.js";
import { SUGGESTIONS_ID } from "./moveSuggestions.js";
import { REPAIRED_ID } from "./repairedClaims.js";
import { reorderOp } from "./plan.js";

// Side column: what can be done with the selected item, each with its key; for a proposal of
// the assignment step, the decision on it. Every structural change opens a dialog that shows
// its consequences first; reordering only changes the navigation order.

function Reorder({ node, saving, on }) {
  return (
    <div className="grid grid-cols-2 gap-2">
      <ActionButton label="↑ Up" keyName="Alt+↑" disabled={saving || !reorderOp(node, -1)} onClick={() => on.reorder(node.id, -1)} />
      <ActionButton label="↓ Down" keyName="Alt+↓" disabled={saving || !reorderOp(node, 1)} onClick={() => on.reorder(node.id, 1)} />
    </div>
  );
}

function PageActions({ id, saving, on }) {
  return (
    <>
      <ActionButton label="Split a new page off it…" keyName="s" disabled={saving} onClick={() => on.open("split", id)} />
      <ActionButton label="Merge with other pages…" keyName="m" disabled={saving} onClick={() => on.open("merge", id)} />
      <ActionButton label="Move to another category…" keyName="t" disabled={saving} onClick={() => on.open("move", id)} />
      <ActionButton label="Change the id…" disabled={saving} onClick={() => on.open("changeId", id)} />
      <ActionButton label="Delete the page…" keyName="Del" danger disabled={saving} onClick={() => on.open("delete", id)} />
    </>
  );
}

function CategoryActions({ node, saving, on }) {
  const empty = node.children.length === 0;
  return (
    <>
      <ActionButton label="New page in the category…" keyName="n" disabled={saving} onClick={() => on.open("addPage", null, { parentId: node.id })} />
      <ActionButton label="New subcategory…" disabled={saving} onClick={() => on.open("addCategory", null, { parentId: node.id })} />
      <ActionButton label="Move…" keyName="t" disabled={saving} onClick={() => on.open("move", node.id)} />
      <ActionButton label="Change the id…" disabled={saving} onClick={() => on.open("changeId", node.id)} />
      {empty ? (
        <ActionButton label="Delete the category…" keyName="Del" danger disabled={saving} onClick={() => on.open("delete", node.id)} />
      ) : (
        <p className="text-xs text-slate-500">Only an empty category can be deleted: first move or delete what is in it.</p>
      )}
    </>
  );
}

function LabelActions({ id, overview, saving, on }) {
  return (
    <>
      <ActionButton label="Merge with other labels…" keyName="m" disabled={saving} onClick={() => on.open("merge", id)} />
      <ActionButton label="New label of the same kind…" keyName="n" disabled={saving} onClick={() => on.open("addLabel", null, { kind: overview.labels[id].kind })} />
      <ActionButton label="Change the id…" disabled={saving} onClick={() => on.open("changeId", id)} />
      <ActionButton label="Delete the label…" keyName="Del" danger disabled={saving} onClick={() => on.open("delete", id)} />
    </>
  );
}

function ProposalActions({ proposal, saving, on }) {
  const blocked = proposal.kind === "scope" && !proposal.target.page_id;
  return (
    <>
      {!blocked && <ActionButton label="Accept…" keyName="a" primary disabled={saving} onClick={() => on.openAccept(proposal)} />}
      <ActionButton label="Reject" keyName="x" danger disabled={saving} onClick={() => on.decide(proposal, "reject")} />
      <p className="text-xs text-slate-500">
        Accepting opens the change prefilled, to correct before it is saved; the next assignment run then places its
        claims. A rejected proposal is not made again.
      </p>
    </>
  );
}

function MoveHelp() {
  return (
    <div className="space-y-1 text-xs text-slate-600">
      <p>
        Pick claims with the boxes (or <Kbd>a</Kbd> for every shown one), then:
      </p>
      <p>
        <Kbd>p</Kbd> move to a page · <Kbd>2</Kbd> second page · <Kbd>x</Kbd> remove from here · <Kbd>o</Kbd> off every page
      </p>
      <p>
        <Kbd>b</Kbd> labels · <Kbd>r</Kbd> back to automatic assignment · <Kbd>f</Kbd> search · <Kbd>u</Kbd> undo
      </p>
      <p>Every move is saved at once and marks the claim as assigned by hand: the assignment step will not decide it again.</p>
    </div>
  );
}

export function ActionsPanel({ overview, selectedId, proposal, labelsView, saving, lockedBy, tab, on }) {
  const kind = kindOf(overview, selectedId);
  const node = nodeById(overview, selectedId);
  const special = !labelsView && isAssignmentRow(selectedId) && !proposal;
  const tagsRow = !labelsView && selectedId === ENTITY_TAGS_ID;
  const setsRow = !labelsView && isChangeSetRow(selectedId);
  const suggestionsRow = !labelsView && selectedId === SUGGESTIONS_ID;
  const repairedRow = !labelsView && selectedId === REPAIRED_ID;
  const itemClaims = (kind === "page" || kind === "label") && tab === CLAIMS_TAB;
  return (
    <Panel
      title={proposal ? "Decide" : "Actions"}
      footer={
        <ActionButton
          label={labelsView ? "New label…" : "New top-level category…"}
          disabled={saving}
          onClick={() => on.open(labelsView ? "addLabel" : "addCategory", null, labelsView ? {} : { parentId: null })}
        />
      }
    >
      <div className="space-y-2 p-4 text-sm">
        {lockedBy && (
          <p className="note note-warning p-2 text-xs">
            <Bidi>{lockedBy.title}</Bidi> is running and rewriting a file this tool writes. You can read; changes open again
            when it finishes.
          </p>
        )}
        {proposal && <ProposalActions proposal={proposal} saving={saving} on={on} />}
        {(kind === "page" || kind === "label") && (
          <ActionButton label={itemClaims ? "Back to the details" : "Its claims"} keyName="g" onClick={() => on.showTab(itemClaims ? DETAILS_TAB : CLAIMS_TAB)} />
        )}
        {kind === "page" && <PageActions id={selectedId} saving={saving} on={on} />}
        {kind === "category" && <CategoryActions node={node} saving={saving} on={on} />}
        {kind === "label" && <LabelActions id={selectedId} overview={overview} saving={saving} on={on} />}
        {node && <Reorder node={node} saving={saving} on={on} />}
        {(special || itemClaims) && <MoveHelp />}
        {tagsRow && (
          <p className="text-slate-500">
            Decide on each entity in the main column. A decision is saved at once; the site uses it at its next build
            (step 11).
          </p>
        )}
        {setsRow && (
          <p className="text-slate-500">
            Each proposed change is shown in full in the main column: the menu before and after, and every text it changes,
            word by word. “Apply this change” at the bottom saves it as one change, which “Undo” (<Kbd>u</Kbd>) takes back
            whole. Each one is shown as the plan will be after the earlier pending changes, so you can read ahead; it can be
            applied once it fits the plan as it is now, and a change that waits for earlier ones names them. A change that
            does not fit even after them says why and cannot be applied; nothing is ever applied partly.
          </p>
        )}
        {suggestionsRow && (
          <p className="text-slate-500">
            Decide on each suggested move in the main column. “Move there” is an ordinary move of the claim: it is saved
            at once, and “Undo” (<Kbd>u</Kbd>) takes it back. A dismissed move can be restored from the folded list under
            its group.
          </p>
        )}
        {repairedRow && (
          <p className="text-slate-500">
            Read each repaired claim in the main column, with “Conversation” when in doubt. “Undo the repair” and “Restore”
            are saved at once and are final: the repair never touches that claim again. A rewritten claim is placed again
            by the assignment step's next run, unless you placed it by hand.
          </p>
        )}
        {!kind && !special && !proposal && !tagsRow && !setsRow && !suggestionsRow && !repairedRow && (
          <p className="text-slate-500">
            Select a page, category or label in the list (<Kbd>j</Kbd> / <Kbd>k</Kbd>). Text changes are saved at once;
            changes to the structure or a scope open a window that first shows what will disappear, what will be redirected
            and which claims will be classified again.
          </p>
        )}
      </div>
    </Panel>
  );
}
