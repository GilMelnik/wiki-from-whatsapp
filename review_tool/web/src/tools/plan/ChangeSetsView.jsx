import { Bidi, Consequences, formatDateTime, formatCount, Ltr, Panel, PanelState, useResource } from "@shell";
import { api } from "./api.js";
import { CardSection, DiffText } from "./ChangeSetCards.jsx";
import { ChangeSetMenu } from "./ChangeSetMenu.jsx";
import { changeSetRowId, FIELD_LABELS, orderState, referenceText, SET_STATUS_LABELS, splitPageCards, waitsForText } from "./changeSets.js";

// "Proposed changes": sets of plan changes written for the owner to apply one at a time. The
// list shows every set in file order with its status; one set shows why it is proposed, its
// steps, the menu before and after, every page, category and label it touches word by word,
// the other pages whose text changes because they point to them, what it means downstream and
// the references it would leave pointing nowhere. All of it is computed by the server on the
// plan as the earlier pending sets leave it (sets are written as a chain), so the owner can
// read every proposal ahead. "Apply this change" saves it as one change (the tool's undo takes
// it all back), and only when it fits the plan as it is now: a set that waits for earlier ones
// says which to apply first (the list says it for every set); a set that does not fit even
// after them says why in red.

const STATUS_BADGES = { pending: "badge-amber", applied: "badge-emerald", skipped: "badge-slate" };

function StatusBadge({ status }) {
  return <span className={`badge ${STATUS_BADGES[status] ?? "badge-slate"}`}>{SET_STATUS_LABELS[status] ?? status}</span>;
}

const ORDER_BADGES = {
  ready: { className: "badge-emerald", text: () => "Ready", title: "It fits the plan as it is now: it can be applied." },
  waits: { className: "badge-sky", text: (item, short) => `${short ? "After" : "Apply first:"} ${waitsForText(item)}`, title: "It is written on the plan the earlier changes leave: apply them first." },
  conflict: { className: "badge-rose", text: () => "Does not fit", title: "It does not fit the plan, even after the earlier pending changes." },
};

/** Whether a pending set can be applied now, or which sets come first (`short`: for the narrow list column). */
export function OrderBadge({ item, short = false }) {
  const badge = ORDER_BADGES[orderState(item)];
  if (!badge) return null;
  return (
    <span className={`badge ${badge.className} shrink-0`} title={badge.title}>
      {badge.text(item, short)}
    </span>
  );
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
                  <OrderBadge item={item} />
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

/** The lead of the box that says why a set does not fit (`fits` false). */
function problemLead(detail) {
  if (detail.fits_now) {
    return "This change does not fit the plan as the earlier pending changes leave it (why below). It still fits the plan as it is now, so it can be applied now; an earlier change it conflicts with may then no longer fit.";
  }
  if (detail.shown_after.length) {
    return "This change does not fit the plan, neither as it is now nor as the earlier pending changes leave it, so it cannot be applied. Nothing will be applied partly.";
  }
  return "This change no longer fits the plan as it is now, so it cannot be applied. Nothing will be applied partly.";
}

function Problems({ detail }) {
  if (detail.fits !== false) return null;
  return (
    <div className="space-y-2">
      <div className={`note ${detail.fits_now ? "note-warning" : "note-danger"} space-y-2`}>
        <p className="font-semibold">{problemLead(detail)}</p>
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

/** A set read ahead: on the plan the earlier pending sets leave, with the ones to apply first. */
function OrderNote({ detail, onSelect }) {
  const state = orderState(detail);
  if (state === "waits") {
    return (
      <p className="note note-info">
        Shown as the plan will be after the earlier changes are applied. Apply first:{" "}
        {detail.waits_for.map((set, index) => (
          <span key={set.id}>
            {index > 0 && ", "}
            <button type="button" className="font-medium underline" onClick={() => onSelect(changeSetRowId(set.id))}>
              <Ltr>{set.id}</Ltr> “{set.title}”
            </button>
            {index === detail.waits_for.length - 1 && "."}
          </span>
        ))}
      </p>
    );
  }
  if (state !== "ready" || !detail.fits || !detail.shown_after.length) return null;
  return (
    <p className="text-xs text-slate-500">
      Shown as the plan will be after the earlier pending changes are applied (<Ltr>{detail.shown_after.map((set) => set.id).join(", ")}</Ltr>). It fits the plan as it is now too, so it can be applied now.
    </p>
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
        <button type="button" className="btn btn-primary" disabled={busy || !detail.fits_now} onClick={() => on.applySet(detail)}>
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
      {pending && !detail.fits_now && (
        <span className="text-xs text-slate-500">
          {detail.fits ? (
            <>
              Apply the earlier changes first: <Ltr>{waitsForText(detail)}</Ltr>.
            </>
          ) : (
            "It cannot be applied: see why at the top."
          )}
        </span>
      )}
    </div>
  );
}

function Effects({ detail, overview, onSelect }) {
  const diff = detail.diff;
  const { main, pointing } = splitPageCards(diff.pages);
  return (
    <>
      <ChangeSetMenu menu={diff.menu} beforeTitle={detail.shown_after.length ? "Before this change" : "Now"} />
      <CardSection title="Pages" cards={main} kind="page" overview={overview} onSelect={onSelect} />
      <CardSection
        title="Other pages whose text changes"
        note="The change also rewrites the text of these pages, usually where they point to the pages above."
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

/** One set, computed on the plan the earlier pending sets leave, with its buttons (`listing`: read again when the list changes, e.g. after a skip). */
export function ChangeSetDetail({ setId, overview, listing, busy, on }) {
  const detail = useResource(() => api.get(`/change-sets/${encodeURIComponent(setId)}`), [setId, overview, listing], { keepPrevious: true });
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
            <OrderNote detail={data} onSelect={on.select} />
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
