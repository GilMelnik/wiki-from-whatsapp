import { ADDED_CLASS, Bidi, changedByUpdate, claimCount, DELETED_CLASS, DryRun, formatCount, formatDateTime, JOB_STATE_LABELS, Ltr, Panel, PanelState, Section, titleOf, UpdateBadges, useJobs, usePicking } from "@shell";
import { ASSIGNMENTS_KEY, placedCount, PROPOSAL_KINDS, proposalOperation, proposalRowId, STATUS_LABELS } from "./assign.js";
import { DiffText } from "./ChangeSetCards.jsx";
import { NotRunYet, RunAssignButton } from "./AssignmentViews.jsx";
import { ClaimActions } from "./ClaimActions.jsx";
import { ClaimRow } from "./ClaimRow.jsx";
import { PROPOSAL_UPDATE_BADGES } from "./plan.js";

// The proposals of the assignment step for claims that fit no page: a new page, a new label
// or a wider scope. The list column holds every proposal still to decide; one proposal shows,
// in the order the owner decides: why the step proposes it, what it would add or change, the
// claims it is for (each with where it is now and the pages closest to it; picked claims can
// be moved by hand as in the claim lists), and the dry run of the plan change (what accepting
// it does downstream). The decision is in the side column. Accepting opens the plan's own dialog prefilled (the
// owner fixes the id, the category or the text) and saves the plan change and the decision
// together; the claims are then placed by the next assignment run, which is offered here (the
// frame asks before a paid run). Rejected proposals are never made again; they can be put
// back to pending from the list of all proposals. A proposal that names a claim of the last update
// says so; "Changed by the last update" (`updated`) keeps only those.

const KIND_BADGES = { page: "badge-emerald", label: "badge-sky", scope: "badge-amber" };
const STATUS_BADGES = { pending: "badge-amber", accepted: "badge-emerald", rejected: "badge-slate" };

/** The scope a proposal asks for. A wider scope is compared word by word with the page's
 * scope now, as the "Proposed changes" cards do: added words bold in green, deleted words
 * struck through in red. Once the page has that scope (the proposal was accepted as it is),
 * and for a new page, the text is shown plain. */
function Scope({ proposal }) {
  const now = proposal.kind === "scope" ? proposal.target.scope : null;
  if (now && now !== proposal.scope) {
    return (
      <div>
        <p className="text-xs text-slate-500">
          The page's scope with the change: <ins className={ADDED_CLASS}>added</ins>,{" "}
          <del className={DELETED_CLASS}>deleted</del>
        </p>
        <DiffText before={now} after={proposal.scope} />
      </div>
    );
  }
  return (
    <div>
      <p className="text-xs text-slate-500">
        {proposal.kind !== "scope" ? "The page's scope" : now ? "The wider scope (the page has it now)" : "The wider scope"}
      </p>
      <Bidi as="p" className="whitespace-pre-line leading-relaxed">
        {proposal.scope}
      </Bidi>
    </div>
  );
}

/** Every claim of the proposal, to read and to move by hand (as in the claim lists). */
function ProposalClaims({ proposal, overview, claims, onMoved }) {
  const rows = proposal.claim_rows;
  const picking = usePicking(proposal.id);
  const canPick = (row) => Boolean(row.record) && !row.missing;
  const pickable = rows.filter(canPick).map((row) => row.short_id);
  const shown = picking.stateOf(pickable);
  const placed = placedCount(rows);
  const target = proposal.kind === "scope" && proposal.target.page_id ? proposal.target : null;
  return (
    <div className="rounded border border-slate-200 bg-white">
      <div className="flex flex-wrap items-center gap-3 border-b border-slate-200 px-3 py-2 text-xs text-slate-600">
        <label className="flex items-center gap-1">
          <input
            type="checkbox"
            checked={shown === "all"}
            ref={(box) => box && (box.indeterminate = shown === "some")}
            disabled={pickable.length === 0}
            onChange={() => picking.setMany(pickable, shown !== "all")}
          />
          All of them
        </label>
        {placed > 0 && (
          <span>
            {formatCount(placed)} of {formatCount(rows.length)} {placed === 1 ? "is" : "are"} on a page now
          </span>
        )}
      </div>
      <ClaimActions
        overview={overview}
        scope="proposal"
        target={target}
        picking={picking}
        rows={rows.filter((row) => picking.has(row.short_id))}
        locked={claims.locked}
        saving={claims.saving}
        editClaims={claims.editClaims}
        onSaved={onMoved}
      />
      <ul className="divide-y divide-slate-100">
        {rows.map((row) => (
          <ClaimRow
            key={row.short_id}
            row={row}
            overview={overview}
            scope="proposal"
            picked={picking.has(row.short_id)}
            pickable={canPick(row)}
            onToggle={() => picking.toggle(row.short_id)}
          />
        ))}
      </ul>
    </div>
  );
}

function Target({ proposal, overview }) {
  const { target } = proposal;
  if (proposal.kind === "scope") {
    return target.page_id ? (
      <p>
        Widen the scope of “<Bidi className="font-medium">{target.title_he}</Bidi>”.
      </p>
    ) : (
      <p className="note note-danger">
        The page <Ltr>{proposal.target_id}</Ltr> is no longer in the plan; the proposal can only be rejected.
      </p>
    );
  }
  const check = target.id_check;
  return (
    <p className="flex flex-wrap items-center gap-2">
      <span>Proposed id:</span>
      {proposal.target_id ? <Ltr>{proposal.target_id}</Ltr> : <span className="text-slate-500">none</span>}
      {check && !check.ok && <span className="text-xs text-amber-800">({check.problem} Fix it when accepting.)</span>}
      {proposal.kind === "page" && (
        <span>
          · in the category{" "}
          {target.parent_ok ? (
            <>
              “<Bidi>{titleOf(overview, proposal.parent_id)}</Bidi>”
            </>
          ) : (
            <span className="text-amber-800">that does not exist (choose one when accepting)</span>
          )}
        </span>
      )}
      {proposal.kind === "label" && (
        <span>
          · kind <Ltr>{proposal.label_kind || "—"}</Ltr>
          {!target.kind_known && " (a new kind)"}
        </span>
      )}
    </p>
  );
}

/** One proposal, everything needed to decide on it (after an accept, the run it needs on top). */
export function ProposalDetail({ proposal, overview, offer, claims, onMoved, on }) {
  const pending = proposal.status === "pending";
  return (
    <Panel
      title={<Bidi>{proposal.title_he}</Bidi>}
      subtitle={
        <span className="flex flex-wrap items-center gap-2">
          <span className={`badge ${KIND_BADGES[proposal.kind] ?? "badge-slate"}`}>{PROPOSAL_KINDS[proposal.kind] ?? proposal.kind}</span>
          <span className={`badge ${STATUS_BADGES[proposal.status]}`}>{STATUS_LABELS[proposal.status] ?? proposal.status}</span>
          <UpdateBadges item={proposal} labels={PROPOSAL_UPDATE_BADGES} />
          <span>Proposed by the assignment step</span>
        </span>
      }
    >
      <div className="max-w-4xl space-y-6 p-4 text-sm">
        {offer && <RunOffer offer={offer} onDismiss={on.dismissOffer} />}
        {proposal.reason && (
          <Section title="Why the step proposes it">
            <Bidi as="p" className="leading-relaxed">
              {proposal.reason}
            </Bidi>
          </Section>
        )}
        <Section title="What it would add or change">
          <div className="card space-y-2">
            {proposal.description && <Bidi as="p">{proposal.description}</Bidi>}
            <Target proposal={proposal} overview={overview} />
            {proposal.scope && <Scope proposal={proposal} />}
          </div>
        </Section>
        <Section title={`The claims it is for: ${claimCount(proposal.claims.length, formatCount)}`}>
          <p className="mb-2 text-slate-600">
            Claims you move by hand stay where you put them, and the assignment step will not move them again; the
            proposal itself still needs your decision, and rejecting it only means that the plan does not change.
          </p>
          <ProposalClaims proposal={proposal} overview={overview} claims={claims} onMoved={onMoved} />
        </Section>
        {pending && <DryRun op={proposalOperation(proposal, overview)} overview={overview} title="What accepting it as proposed does to the plan" />}
      </div>
    </Panel>
  );
}

function RunOffer({ offer, onDismiss }) {
  const { stepsByArtifact, latestByStep } = useJobs();
  const step = stepsByArtifact[ASSIGNMENTS_KEY];
  const latest = step ? latestByStep[step.key] : null;
  const ranSince = latest && Date.parse(latest.started_at) >= Date.parse(offer.at);
  return (
    <div className="note note-success space-y-2">
      <p>
        {offer.label}: saved.{" "}
        {ranSince
          ? `The assignment step has run since (${JOB_STATE_LABELS[latest.state] ?? latest.state}); the proposal's claims now show as it placed them.`
          : "The proposal's claims are placed only at the next run of the assignment step; the window you confirmed listed what it will ask again (paid)."}
      </p>
      <div className="flex flex-wrap gap-2">
        {!ranSince && <RunAssignButton />}
        <button type="button" className="btn btn-sm" onClick={onDismiss}>
          {ranSince ? "Close" : "Not now"}
        </button>
      </div>
    </div>
  );
}

function ProposalLine({ proposal, busy, on }) {
  const placed = placedCount(proposal.claim_rows);
  return (
    <li className="card flex flex-wrap items-center gap-2">
      <span className={`badge ${KIND_BADGES[proposal.kind] ?? "badge-slate"}`}>{PROPOSAL_KINDS[proposal.kind] ?? proposal.kind}</span>
      <Bidi className="min-w-[10rem] flex-1">{proposal.title_he}</Bidi>
      <UpdateBadges item={proposal} labels={PROPOSAL_UPDATE_BADGES} />
      <span className="text-xs text-slate-500">
        {claimCount(proposal.claims.length, formatCount)}
        {placed > 0 && ` · ${formatCount(placed)} on a page`}
      </span>
      {proposal.status === "pending" ? (
        <button type="button" className="btn btn-sm" onClick={() => on.select(proposalRowId(proposal.id))}>
          Open
        </button>
      ) : (
        <>
          <span className={`badge ${STATUS_BADGES[proposal.status]}`}>{STATUS_LABELS[proposal.status]}</span>
          {proposal.status === "rejected" && (
            <button type="button" className="btn btn-sm" disabled={busy} onClick={() => on.decide(proposal, "reopen")}>
              Back to pending
            </button>
          )}
        </>
      )}
    </li>
  );
}

/** Every proposal: those to decide (each opens), then the decided ones, folded. */
export function ProposalsView({ overview, proposals, busy, offer, on, updated = false }) {
  const summary = overview.assignments;
  const all = proposals.data?.items ?? [];
  const items = updated ? all.filter(changedByUpdate) : all;
  const pending = items.filter((item) => item.status === "pending");
  const decided = items.filter((item) => item.status !== "pending");
  return (
    <Panel title="Proposals to change the plan" subtitle={summary?.exists ? `From the assignment step, ${formatDateTime(summary.generated_at)}` : "From the assignment step (7)"}>
      <div className="max-w-4xl space-y-4 p-4 text-sm">
        {offer && <RunOffer offer={offer} onDismiss={on.dismissOffer} />}
        {!summary?.exists ? (
          <NotRunYet />
        ) : (
          <PanelState
            loading={proposals.loading}
            error={proposals.error}
            hasData={Boolean(proposals.data)}
            onRetry={proposals.reload}
            empty={Boolean(proposals.data) && items.length === 0}
            emptyText={updated ? "No proposal names a claim of the last update." : "The assignment step proposed no changes: it found no shared subject among the claims it did not place."}
          >
            <section>
              <h3 className="section-title">To decide</h3>
              {pending.length === 0 ? (
                <p className="text-slate-500">No proposal is waiting for a decision.</p>
              ) : (
                <ul className="space-y-2">
                  {pending.map((proposal) => (
                    <ProposalLine key={proposal.id} proposal={proposal} busy={busy} on={on} />
                  ))}
                </ul>
              )}
            </section>
            {decided.length > 0 && (
              <details className="mt-4">
                <summary className="cursor-pointer text-slate-600">Decided ({formatCount(decided.length)})</summary>
                <ul className="mt-2 space-y-2">
                  {decided.map((proposal) => (
                    <ProposalLine key={proposal.id} proposal={proposal} busy={busy} on={on} />
                  ))}
                </ul>
              </details>
            )}
          </PanelState>
        )}
      </div>
    </Panel>
  );
}
