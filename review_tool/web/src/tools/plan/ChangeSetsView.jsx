import { Bidi, Consequences, formatDateTime, formatCount, Ltr, Panel, PanelState, useResource } from "@shell";
import { api } from "./api.js";
import { CardSection, DiffText } from "./ChangeSetCards.jsx";
import { ChangeSetMenu } from "./ChangeSetMenu.jsx";
import { changeSetRowId, FIELD_LABELS, referenceText, SET_STATUS_LABELS, splitPageCards } from "./changeSets.js";

// "Proposed changes": sets of plan changes written for the owner to apply one at a time. The
// list shows every set in file order with its status; one set shows why it is proposed, its
// steps, the menu before and after, every page, category and label it touches word by word,
// the other pages whose text changes because they point to them, what it means downstream and
// the references it would leave pointing nowhere. All of it is computed by the server on the
// plan as it is now, so it is exactly what a click would do. "Apply this change" saves it as
// one change (the tool's undo takes it all back); a set that no longer fits says why and
// cannot be applied.

const STATUS_BADGES = { pending: "badge-amber", applied: "badge-emerald", skipped: "badge-slate" };

function StatusBadge({ status }) {
  return <span className={`badge ${STATUS_BADGES[status] ?? "badge-slate"}`}>{SET_STATUS_LABELS[status] ?? status}</span>;
}

function Section({ title, children }) {
  return (
    <section>
      <h3 className="section-title">{title}</h3>
      {children}
    </section>
  );
}

/** Every set in file order, each opening its own view. */
export function ChangeSetList({ listing, on }) {
  const data = listing.data;
  return (
    <Panel title="Proposed changes" subtitle={data?.exists ? <Ltr>{data.file}</Ltr> : "Changes to the plan, proposed to apply one at a time"}>
      <div className="max-w-4xl space-y-3 p-4 text-sm">
        <PanelState
          loading={listing.loading}
          error={listing.error}
          hasData={Boolean(data)}
          onRetry={listing.reload}
          empty={Boolean(data) && !data.problem && data.items.length === 0}
          emptyText="No proposed changes."
        >
          {data?.problem && <p className="note note-danger whitespace-pre-line">{data.problem}</p>}
          <ol className="space-y-2">
            {(data?.items ?? []).map((item) => (
              <li key={item.id}>
                <button type="button" className="card flex w-full flex-wrap items-center gap-2 text-start hover:bg-slate-100" onClick={() => on.select(changeSetRowId(item.id))}>
                  <Ltr className="text-xs text-slate-500">{item.id}</Ltr>
                  <span className="min-w-0 flex-1 font-medium">{item.title || "(no title)"}</span>
                  {item.problem && <span className="badge badge-rose">Not readable</span>}
                  <StatusBadge status={item.status} />
                </button>
              </li>
            ))}
          </ol>
        </PanelState>
      </div>
    </Panel>
  );
}

function Mismatch({ mismatch }) {
  return (
    <div className="card">
      <p className="text-xs text-slate-500">
        {FIELD_LABELS[mismatch.field]} of “<Bidi>{mismatch.title_he}</Bidi>”: the text it was written against, changed into the text now
      </p>
      <DiffText before={textOf(mismatch.expected)} after={textOf(mismatch.now)} />
    </div>
  );
}

/** A field's value as text (aliases one per line). */
function textOf(value) {
  return typeof value === "string" ? value : [...(value?.he ?? []), ...(value?.en ?? [])].join("\n");
}

function Problems({ detail }) {
  if (detail.fits !== false) return null;
  return (
    <div className="space-y-2">
      <div className="note note-danger space-y-2">
        <p className="font-semibold">This change no longer fits the plan as it is now, so it cannot be applied. Nothing will be applied partly.</p>
        {detail.problems.map((problem) => (
          <p key={problem} className="whitespace-pre-line">
            {problem}
          </p>
        ))}
      </div>
      {detail.mismatches.map((mismatch) => (
        <Mismatch key={`${mismatch.kind}:${mismatch.id}:${mismatch.field}`} mismatch={mismatch} />
      ))}
    </div>
  );
}

function StatusNote({ detail, overview }) {
  if (detail.status === "applied") {
    return (
      <p className="note note-success">
        Applied {formatDateTime(detail.applied_at)}.{" "}
        {overview.undo?.change_set === detail.id ? "It is the last change, so “Undo” takes the whole set back." : "Later changes were made since; it is no longer the change “Undo” takes back."}
      </p>
    );
  }
  if (detail.status === "skipped") return <p className="note note-plain">Skipped. “Reopen” brings it back to the pending changes. What it would do now:</p>;
  return null;
}

function Steps({ steps }) {
  if (!steps.length) return null;
  return (
    <Section title={`The steps, in order (${formatCount(steps.length)})`}>
      <ol className="list-decimal space-y-1 ps-5">
        {steps.map((step, index) => (
          <li key={index}>{step}</li>
        ))}
      </ol>
    </Section>
  );
}

function Touched({ detail, onSelect }) {
  if (!detail.touched.length) return null;
  return (
    <p className="flex flex-wrap items-center gap-1 text-xs">
      <span className="text-slate-500">Open in the plan:</span>
      {detail.touched.map((item) => (
        <button key={item.id} type="button" className="badge badge-sky hover:underline" onClick={() => onSelect(item.id)}>
          <Bidi>{item.title_he}</Bidi>
        </button>
      ))}
    </p>
  );
}

function Buttons({ detail, overview, busy, on }) {
  const pending = detail.status === "pending";
  const undoable = overview.undo?.change_set === detail.id;
  return (
    <div className="flex flex-wrap items-center gap-2">
      {pending && (
        <button type="button" className="btn btn-primary" disabled={busy || !detail.fits} onClick={() => on.applySet(detail)}>
          Apply this change
        </button>
      )}
      {pending && (
        <button type="button" className="btn" disabled={busy} onClick={() => on.decideSet(detail, "skip")}>
          Skip
        </button>
      )}
      {detail.status === "skipped" && (
        <button type="button" className="btn" disabled={busy} onClick={() => on.decideSet(detail, "reopen")}>
          Reopen
        </button>
      )}
      {undoable && (
        <button type="button" className="btn" disabled={busy} onClick={on.undo}>
          Undo
        </button>
      )}
      {pending && !detail.fits && <span className="text-xs text-slate-500">It cannot be applied: see why at the top.</span>}
    </div>
  );
}

function Effects({ detail, overview, onSelect }) {
  const diff = detail.diff;
  const { main, pointing } = splitPageCards(diff.pages);
  return (
    <>
      <ChangeSetMenu menu={diff.menu} />
      <CardSection title="Pages" cards={main} kind="page" overview={overview} onSelect={onSelect} />
      <CardSection
        title="Other pages whose text changes"
        note="These pages point to the pages above in their text; the change rewrites where they point."
        cards={pointing}
        kind="page"
        overview={overview}
        onSelect={onSelect}
      />
      <CardSection title="Categories and stages" cards={diff.categories} kind="category" overview={overview} onSelect={onSelect} />
      <CardSection title="Labels" cards={diff.labels} kind="label" overview={overview} onSelect={onSelect} />
      {main.length + pointing.length + diff.categories.length + diff.labels.length === 0 && (
        <p className="text-slate-500">No page, category or label text changes; only the menu does.</p>
      )}
      <Section title="What it means downstream">
        <Consequences preview={{ edit: detail.edit, assignments: detail.assignments }} overview={overview} />
      </Section>
      <Section title="Warnings">
        {detail.references.length === 0 ? (
          <p className="text-slate-500">No page's text is left pointing to a page name that this change removes.</p>
        ) : (
          <ul className="space-y-2">
            {detail.references.map((ref) => (
              <li key={`${ref.page_id}:${ref.field}:${ref.reference}`} className="note note-warning">
                {referenceText(ref)}
              </li>
            ))}
          </ul>
        )}
      </Section>
    </>
  );
}

/** One set, computed against the plan now, with its buttons. */
export function ChangeSetDetail({ setId, overview, busy, on }) {
  const detail = useResource(() => api.get(`/change-sets/${encodeURIComponent(setId)}`), [setId, overview], { keepPrevious: true });
  const data = detail.data?.id === setId ? detail.data : null;
  return (
    <Panel
      title={data ? data.title || "(no title)" : "Proposed change"}
      subtitle={
        data && (
          <span className="flex flex-wrap items-center gap-2">
            <StatusBadge status={data.status} />
            <Ltr>{data.id}</Ltr>
          </span>
        )
      }
      footer={data && <Buttons detail={data} overview={overview} busy={busy} on={on} />}
    >
      <PanelState loading={!data && detail.loading} error={detail.error} hasData={Boolean(data)} onRetry={detail.reload}>
        {data && (
          <div className="max-w-5xl space-y-6 p-4 text-sm">
            <StatusNote detail={data} overview={overview} />
            <Problems detail={data} />
            {data.why && (
              <Section title="Why">
                <p className="whitespace-pre-line leading-relaxed">{data.why}</p>
              </Section>
            )}
            <Steps steps={data.steps} />
            <Touched detail={data} onSelect={on.select} />
            {data.diff && <Effects detail={data} overview={overview} onSelect={on.select} />}
          </div>
        )}
      </PanelState>
    </Panel>
  );
}
