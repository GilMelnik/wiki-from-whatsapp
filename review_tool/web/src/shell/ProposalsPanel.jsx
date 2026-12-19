import { useEffect, useRef, useState } from "react";
import { Accounting } from "./Accounting.jsx";
import { ADDED_CLASS, DELETED_CLASS } from "./changeClasses.js";
import { ChangeLegend } from "./ChangeLegend.jsx";
import { Dialog } from "./Dialog.jsx";
import { CHANGE_LOOKS, Markdown } from "./Markdown.jsx";
import { Panel } from "./Panel.jsx";
import { codeLines, CONTEXT, decisionBody, filteredSections, fixAfterDecision, fixDrawing, fixLegendCounts, pageCounts, PROPOSED, REJECT, shownFix, shownOrder, statusText, updatedSections, warningLines } from "./proposals.js";
import { UpdateBadges } from "./LastUpdate.jsx";
import { PanelState } from "./states.jsx";
import { Bidi, Ltr } from "./text.jsx";
import { useToast } from "./Toast.jsx";
import { useResource } from "./useResource.js";

// The main panel of a list of proposals: one page's proposals (the Outline's fixes, the
// Proofreading tool's language edits), under the headings its kind gives them (`kind.sections`:
// one list for the fixes; the mistakes, then the rewordings, for the language edits), each
// heading with its bulk action. Each proposal: its kind as a short chip, its status, the
// model's reason in English, and its edits IN PLACE on the page as it stands: each passage
// under a line saying which section and sub-section it stands in, the paragraphs it changes in
// full with a line at their side (what it takes out and puts in marked in the colours of the
// move preview, its legend above), for a fix the nearest unchanged paragraph before and after
// and any headings between, in grey, then the claims it tells or leaves out by short id; a
// language edit in its paragraph and, in grey, the start of what follows (the first sentence
// of the next paragraph, after any headings between), with a warning when the numbers it
// keeps stand in another order (no bulk accept takes it). A decided proposal shows its edits as they were
// proposed. "Accept" is offered only when the server finds the proposal fits the page as it is
// now, else the reason shows. Each bulk action asks first, saying how many it takes; the
// page's own bulk actions (`kind.pageActions`: the fixes' "Accept all", "Reject all"), "Undo
// the last accept" and the pages before and after stay in the footer. A decision goes with the
// digest the page was loaded with: a page that changed meanwhile is refused and shown again.
// A kind may add filters of the proposals shown (`kind.filters`, the first chosen first), notes
// above them (`kind.pageNotes`) and a block under each proposal (`kind.FixExtra`: the reviews of
// a proposal, FixReviews.jsx, with its own decisions sent through the panel); what a proposal
// is called in the legend and the reviews (`kind.noun`, "fix" when none); a heading of each proposal
// in place of its kind's chip (`kind.cardHeading(fix)`: a refined section's) and a line above
// its claim accounting (`kind.accountingTitle`). A proposal's `warnings` show as amber notes;
// the claims a page gives the texts of (`page.claims`) show those texts.

const STATUS_BADGES = { proposed: "badge-amber", accepted: "badge-emerald", rejected: "badge-slate" };
const STATUS_LABELS = { proposed: "Proposed", accepted: "Accepted", rejected: "Rejected" };

/** One passage of a proposed fix (fixes.fixDrawing): where it stands (not when the card above
 *  names it already, `where={false}`), then its parts; `looks`: how its changes are drawn (a
 *  reviewer's version draws what it puts in apart). */
export function Passage({ passage, titles, marks, looks = CHANGE_LOOKS, where = true }) {
  return (
    <div dir="rtl" lang="he" className="space-y-3 break-words rounded border border-slate-200 p-2">
      {/* Plain inline text, not a flex badge: inside a flex box Chrome does not mirror the
          "›" between the headings, and it would point back against the Hebrew. */}
      {where && (
        <p className="text-xs leading-6">
          <span className="rounded bg-slate-100 px-1.5 py-0.5 font-medium text-slate-600" title="Where on the page">
            {passage.opening ? <bdi dir="ltr">{passage.where}</bdi> : passage.where}
          </span>
        </p>
      )}
      {passage.parts.map((part, index) =>
        part.kind === CONTEXT ? (
          <Markdown key={index} text={part.text} titles={titles} marks={marks} className="text-slate-500" looks={looks} />
        ) : (
          <div key={index} className="border-s-4 border-blue-500 ps-3">
            <Markdown text={part.text} titles={titles} marks={marks} looks={looks} />
          </div>
        )
      )}
    </div>
  );
}

/** An edit shown as its old and new text: a decided fix's, or one that cannot be drawn in
 *  place (fixes.fixDrawing); `addedClass`: the look of the new text. */
export function ProposedEdit({ edit, titles, marks, addedClass = ADDED_CLASS }) {
  return (
    <div className={`space-y-1 rounded border-s-4 p-2 ${edit.decided ? "border-slate-300" : "border-rose-300"}`}>
      <p className="text-xs text-slate-500">{edit.note}</p>
      {edit.old && <Markdown text={edit.old} titles={titles} marks={marks} className={DELETED_CLASS} />}
      {edit.new && <Markdown text={edit.new} titles={titles} marks={marks} className={addedClass} />}
    </div>
  );
}

/** What code did to the page before it was asked (stored already; information only). */
function CodeNote({ code }) {
  const lines = codeLines(code);
  if (!lines.length) return null;
  return (
    <div className="note note-plain space-y-1 text-xs">
      <p className="font-semibold">Done by code before the page was asked (already on the page):</p>
      {lines.map((line) => (
        <p key={line.kind}>
          {line.text}{" "}
          {line.claims.map((claim) => (
            <Ltr key={claim} className="me-1 font-mono">
              {claim}
            </Ltr>
          ))}
        </p>
      ))}
    </div>
  );
}

/** The numbers an edit keeps but puts in another order: check each still belongs where it is. */
export function NumbersWarning({ warning }) {
  const lines = warningLines(warning);
  return (
    <div className="note note-warning space-y-1 text-xs">
      <p className="font-semibold">The numbers stand in another order: check that each still belongs to the right thing. No bulk accept takes this edit: decide it yourself.</p>
      <p>
        Before:{" "}
        <bdi dir="rtl" lang="he" className="text-sm">
          {lines.old}
        </bdi>
      </p>
      <p>
        After:{" "}
        <bdi dir="rtl" lang="he" className="text-sm">
          {lines.new}
        </bdi>
      </p>
    </div>
  );
}

/** A proposal's own heading above its chips (`kind.cardHeading`: {text, english, label}): a
 *  refined section's `##` heading in Hebrew, or a word in English ("Opening"), under a small
 *  line that names it as the server's words do ("Section 2"). */
function CardHeading({ heading }) {
  return (
    <div>
      {heading.label && <p className="text-xs text-slate-500">{heading.label}</p>}
      {heading.english ? <h3 className="text-base font-semibold">{heading.text}</h3> : <Bidi as="h3" className="text-base font-semibold">{heading.text}</Bidi>}
    </div>
  );
}

// A proposal of the last update's asks (its `update`).
const FIX_UPDATE_BADGES = { new: "New" };

function FixCard({ fix, page, kind, selected, onSelect, busy, onDecide, send, titles, marks }) {
  const ref = useRef(null);
  useEffect(() => {
    if (selected) ref.current?.scrollIntoView?.({ block: "nearest" });
  }, [selected]);
  const proposed = fix.status === PROPOSED;
  const drawing = fixDrawing(fix);
  return (
    <section ref={ref} className={`card space-y-3 ${selected ? "ring-2 ring-blue-500" : ""}`} onClick={() => onSelect(fix.id)} aria-current={selected}>
      {kind.cardHeading && <CardHeading heading={kind.cardHeading(fix)} />}
      <header className="flex flex-wrap items-center gap-2">
        {!kind.cardHeading && <span className="badge badge-sky">{kind.kindLabel(fix.kind)}</span>}
        <span className={`badge ${STATUS_BADGES[fix.status]}`}>{STATUS_LABELS[fix.status] ?? fix.status}</span>
        <UpdateBadges item={fix} labels={FIX_UPDATE_BADGES} />
        <Ltr className="text-xs text-slate-400">{fix.id}</Ltr>
        {proposed && (
          <span className="ms-auto flex gap-2">
            <button type="button" className="btn btn-sm btn-primary" disabled={busy || !fix.acceptable} onClick={() => onDecide("accept", fix.id)}>
              Accept
            </button>
            <button type="button" className="btn btn-sm" disabled={busy} onClick={() => onDecide("reject", fix.id)}>
              Reject
            </button>
          </span>
        )}
      </header>
      {fix.why && (
        <p dir="ltr" className="text-sm text-slate-700">
          {fix.why}
        </p>
      )}
      {proposed && !fix.acceptable && fix.problem && (
        <p className="note note-danger" dir="auto">
          Cannot be accepted: {fix.problem}
        </p>
      )}
      {proposed && fix.warning && <NumbersWarning warning={fix.warning} />}
      {proposed &&
        (fix.warnings ?? []).map((warning, index) => (
          <p key={index} className="note note-warning text-xs" dir="auto">
            {warning}
          </p>
        ))}
      {drawing.passages.map((passage, index) => (
        <Passage key={index} passage={passage} titles={titles} marks={marks} where={!kind.cardHeading} />
      ))}
      {drawing.edits.map((edit, index) => (
        <ProposedEdit key={index} edit={edit} titles={titles} marks={marks} />
      ))}
      {!fix.edits?.length && <p className="text-xs text-slate-500">This fix changes no text of the page.</p>}
      <Accounting fix={fix} claims={page.claims ?? null} title={kind.accountingTitle ?? null} />
      {kind.FixExtra && <kind.FixExtra fix={fix} page={page} busy={busy} send={send} titles={titles} marks={marks} noun={kind.noun} />}
    </section>
  );
}

/** The kind's filters of a page's proposals (`kind.filters`), one pressed. */
function FilterChoice({ filters, value, onChange }) {
  return (
    <div className="flex flex-wrap gap-1" role="group" aria-label="Show">
      {filters.map((item) => (
        <button key={item.id} type="button" aria-pressed={item.id === value} className={`btn btn-sm ${item.id === value ? "border-blue-500 bg-blue-50" : ""}`} onClick={() => onChange(item.id)}>
          {item.label}
        </button>
      ))}
    </div>
  );
}

/** A bulk action's button (`action`: see proposals.js); it asks first (`onAsk`). */
function BulkButton({ action, busy, onAsk, className = "" }) {
  return (
    <button type="button" className={`btn ${action.primary ? "btn-primary" : ""} ${className}`} disabled={busy || !action.count} onClick={() => onAsk(action)}>
      {action.label}
    </button>
  );
}

/** One heading of a page's proposals (`section`: kind.sections) with its bulk actions, then the
 *  proposals under it. */
function ProposalSection({ section, busy, onAsk, children }) {
  return (
    <section className="space-y-3" aria-label={section.heading ?? undefined}>
      {section.heading && (
        <header className="flex flex-wrap items-center gap-2 border-b border-slate-200 pb-2">
          <h3 className="me-auto text-base font-semibold">{section.heading}</h3>
          {section.actions.map((action) => (
            <BulkButton key={action.id} action={action} busy={busy} onAsk={onAsk} className="btn-sm" />
          ))}
        </header>
      )}
      {children}
    </section>
  );
}

/**
 * One page's proposals. `kind`: whose (see proposals.js); `api`: the tool's endpoints;
 * `toolId`: where the legend's state is remembered; `pageId`; `fixId` / `onFix(id)`: the
 * selected proposal; `list`: GET <route> (for the subtitle and the last accept); `nav`:
 * {previous, next, onPrevious, onNext} through the pages whose proposals wait;
 * `onDecided(answer)`: a decision's (or an undo's) answer, {result, list, page}; `back`: the
 * way back on a phone; `busy` / `onBusy(flag)`: a decision on its way.
 */
export function ProposalsPanel({ kind, api, toolId, pageId, title, fixId, onFix, list, nav, back, busy, onBusy, onDecided, titles, marks, updated = false }) {
  const toast = useToast();
  const loaded = useResource(() => api.get(`${kind.route}/page`, { page_id: pageId }), [kind.route, pageId]);
  const page = loaded.data ?? null;
  const filters = kind.filters ?? [];
  const [filterId, setFilterId] = useState(filters[0]?.id ?? null);
  const filter = filters.find((item) => item.id === filterId);
  const sections = page ? filteredSections(updatedSections(kind.sections(page), updated), filter?.keep ?? (() => true)) : [];
  const ordered = shownOrder(page, sections);
  const selected = shownFix(ordered, fixId);
  const lastAccept = list?.last_accept ?? null;
  // A bulk action waits for a confirmation (the action, or null).
  const [confirming, setConfirming] = useState(null);

  const settle = (answer, decided) => {
    if (answer.page) loaded.setData(answer.page);
    onFix(answer.page ? fixAfterDecision(shownOrder(answer.page, kind.sections(answer.page)), decided) : null);
    onDecided(answer);
  };
  // A decision (POST <route>/<what>, `body`) on `decidedId` (null: the selected proposal).
  const send = async (route, body, decidedId = null) => {
    onBusy(true);
    try {
      const answer = await api.post(`${kind.route}/${route}`, body);
      toast.success(kind.decisionText(route, answer.result));
      settle(answer, decidedId ?? selected);
    } catch (error) {
      toast.error(error);
      loaded.reload();
    } finally {
      onBusy(false);
    }
  };
  const decide = (route, id = null, group = null, fixIds = null) => send(route, decisionBody(page, id, group, fixIds), id);
  const undo = async () => {
    onBusy(true);
    try {
      const answer = await api.post(`${kind.route}/undo`, { id: lastAccept.id });
      toast.success("The last accept is undone");
      if (answer.result.page_id === pageId) settle(answer, null);
      else onDecided(answer);
    } catch (error) {
      toast.error(error);
    } finally {
      onBusy(false);
    }
  };

  const footer = (
    <div className="flex flex-wrap items-center gap-2">
      {page && kind.pageActions(page).map((action) => <BulkButton key={action.id} action={action} busy={busy} onAsk={setConfirming} />)}
      {lastAccept && (
        <button type="button" className="btn" disabled={busy} onClick={undo} title={`Accept ${lastAccept.id} on ${lastAccept.title ?? lastAccept.page_id}`}>
          Undo the last accept
        </button>
      )}
      <span className="ms-auto flex gap-2">
        <button type="button" className="btn" disabled={busy || !nav.previous} onClick={nav.onPrevious}>
          ‹ Previous page
        </button>
        <button type="button" className="btn" disabled={busy || !nav.next} onClick={nav.onNext}>
          Next page ›
        </button>
      </span>
    </div>
  );
  const confirm = confirming?.confirm ?? null;

  return (
    <>
      <Dialog
        open={Boolean(confirm)}
        title={confirm?.title}
        confirmLabel={confirming?.route === REJECT ? "Reject them" : "Accept them"}
        tone={confirming?.route === REJECT ? "danger" : "primary"}
        onClose={() => setConfirming(null)}
        onConfirm={() => decide(confirming.route, null, confirming.group, confirming.fixIds ?? null)}
      >
        <div className="space-y-2 text-sm">
          <p>{confirm?.text}</p>
          {confirm?.claims.length > 0 && (
            <p className="note note-warning">
              These new claims will be left off the page, with the reason that the editor decided:{" "}
              {confirm.claims.map((claim) => (
                <Ltr key={claim} className="me-1 font-mono">
                  {claim}
                </Ltr>
              ))}
            </p>
          )}
        </div>
      </Dialog>
      <Panel title={kind.title} subtitle={list ? kind.summary(list) : null} actions={back} footer={footer}>
        <PanelState loading={loaded.loading} error={loaded.error} hasData={Boolean(page)} onRetry={loaded.reload}>
          {page && (
            <div className="max-w-4xl space-y-4 p-4 text-sm">
              <p>
                On <Bidi className="font-semibold">{title ?? page.title ?? pageId}</Bidi> · {statusText(pageCounts(page))}
              </p>
              {(kind.pageNotes?.(page) ?? []).map((note, index) => (
                <p key={index} className={`note note-${note.tone}`}>
                  {note.text}
                </p>
              ))}
              <CodeNote code={page.code} />
              <ChangeLegend toolId={toolId} counts={fixLegendCounts(page)} plainNote={kind.plainNote} noun={kind.noun} />
              {filters.length > 0 && <FilterChoice filters={filters} value={filterId} onChange={setFilterId} />}
              {sections.map((section) => (
                <ProposalSection key={section.id} section={section} busy={busy} onAsk={setConfirming}>
                  {section.fixes.map((fix) => (
                    <FixCard key={fix.id} fix={fix} page={page} kind={kind} selected={fix.id === selected} onSelect={onFix} busy={busy} onDecide={decide} send={send} titles={titles} marks={marks} />
                  ))}
                  {section.fixes.length === 0 && <p className="text-slate-500">Nothing here with this filter.</p>}
                </ProposalSection>
              ))}
            </div>
          )}
        </PanelState>
      </Panel>
    </>
  );
}
