import { useEffect, useRef, useState } from "react";
import { ADDED_CLASS, Bidi, DELETED_CLASS, Dialog, Ltr, Panel, PanelState, useResource, useToast } from "@shell";
import { api } from "./api.js";
import { Legend } from "./ChangedPage.jsx";
import { accountingLines, codeLines, CONTEXT, decisionBody, fixAfterDecision, fixDrawing, FIXES_KIND, fixLegendCounts, listSummary, pageCounts, PROPOSED, shownFix, statusText } from "./fixes.js";
import { warningLines } from "./language.js";
import { Markdown } from "./Markdown.jsx";

// The main panel of the Fixes view: the fixes the update call proposed for one page, in
// order. Each fix: its kind as a short chip, its status, the model's reason in English, and
// its edits IN PLACE on the page as it stands: each passage under a line saying which section
// and sub-section it stands in, the paragraphs the fix changes in full with a line at their
// side (what the fix takes out and puts in marked in the colours of the move preview, its
// legend above), the nearest unchanged paragraph before and after, and any headings between,
// in grey; then the claims it tells or leaves out by short id. A decided fix shows its edits
// as they were proposed. "Accept" is offered only when the server finds the fix fits the page
// as it is now, else the reason shows. "Accept all", "Reject all", "Undo the last accept" and
// the pages before and after stay in the footer. A decision goes with the digest the page was
// loaded with: a page that changed meanwhile is refused and shown again. The Language view's
// edits (`kind` LANGUAGE_KIND, language.js) are drawn by this same panel: each in its paragraph
// alone, with its kind and the editor's reason, and a warning when the numbers it keeps stand
// in another order ("Accept all" leaves those for the owner).

const STATUS_BADGES = { proposed: "badge-amber", accepted: "badge-emerald", rejected: "badge-slate" };
const STATUS_LABELS = { proposed: "Proposed", accepted: "Accepted", rejected: "Rejected" };

/** One passage of a proposed fix (fixes.fixDrawing): where it stands, then its parts. */
function Passage({ passage, titles, marks }) {
  return (
    <div dir="rtl" lang="he" className="space-y-3 rounded border border-slate-200 p-2">
      {/* Plain inline text, not a flex badge: inside a flex box Chrome does not mirror the
          "›" between the headings, and it would point back against the Hebrew. */}
      <p className="text-xs leading-6">
        <span className="rounded bg-slate-100 px-1.5 py-0.5 font-medium text-slate-600" title="Where on the page">
          {passage.opening ? <bdi dir="ltr">{passage.where}</bdi> : passage.where}
        </span>
      </p>
      {passage.parts.map((part, index) =>
        part.kind === CONTEXT ? (
          <Markdown key={index} text={part.text} titles={titles} marks={marks} className="text-slate-500" />
        ) : (
          <div key={index} className="border-s-4 border-blue-500 ps-3">
            <Markdown text={part.text} titles={titles} marks={marks} />
          </div>
        )
      )}
    </div>
  );
}

/** An edit shown as its old and new text: a decided fix's, or one that cannot be drawn in
 *  place (fixes.fixDrawing). */
function ProposedEdit({ edit, titles, marks }) {
  return (
    <div className={`space-y-1 rounded border-s-4 p-2 ${edit.decided ? "border-slate-300" : "border-rose-300"}`}>
      <p className="text-xs text-slate-500">{edit.note}</p>
      {edit.old && <Markdown text={edit.old} titles={titles} marks={marks} className={DELETED_CLASS} />}
      {edit.new && <Markdown text={edit.new} titles={titles} marks={marks} className={ADDED_CLASS} />}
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

function Accounting({ fix }) {
  const lines = accountingLines(fix);
  if (!lines.length) return null;
  return (
    <ul className="space-y-1 text-xs text-slate-600">
      {lines.map((line, index) => (
        <li key={index}>
          {line.kind === "join" && (
            <>
              Claim <Ltr className="font-mono">{line.claim}</Ltr> joins the point of <Ltr className="font-mono">{line.to}</Ltr>
            </>
          )}
          {line.kind === "point" && (
            <>
              New point ({line.pointKind}): <Bidi className="text-sm text-slate-800">{line.statement}</Bidi> · claims{" "}
              {line.claims.map((claim) => (
                <Ltr key={claim} className="me-1 font-mono">
                  {claim}
                </Ltr>
              ))}
            </>
          )}
          {line.kind === "left_out" && (
            <>
              Claim <Ltr className="font-mono">{line.claim}</Ltr> is left out: {line.reason}
            </>
          )}
        </li>
      ))}
    </ul>
  );
}

/** The numbers an edit keeps but puts in another order: check each still belongs where it is. */
function NumbersWarning({ warning }) {
  const lines = warningLines(warning);
  return (
    <div className="note note-warning space-y-1 text-xs">
      <p className="font-semibold">The numbers stand in another order: check that each still belongs to the right thing. &quot;Accept all&quot; leaves this edit for you.</p>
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

function FixCard({ fix, kind, selected, onSelect, busy, onDecide, titles, marks }) {
  const ref = useRef(null);
  useEffect(() => {
    if (selected) ref.current?.scrollIntoView?.({ block: "nearest" });
  }, [selected]);
  const proposed = fix.status === PROPOSED;
  const drawing = fixDrawing(fix);
  return (
    <section ref={ref} className={`card space-y-3 ${selected ? "ring-2 ring-blue-500" : ""}`} onClick={() => onSelect(fix.id)} aria-current={selected}>
      <header className="flex flex-wrap items-center gap-2">
        <span className="badge badge-sky">{kind.kindLabel(fix.kind)}</span>
        <span className={`badge ${STATUS_BADGES[fix.status]}`}>{STATUS_LABELS[fix.status] ?? fix.status}</span>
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
      {drawing.passages.map((passage, index) => (
        <Passage key={index} passage={passage} titles={titles} marks={marks} />
      ))}
      {drawing.edits.map((edit, index) => (
        <ProposedEdit key={index} edit={edit} titles={titles} marks={marks} />
      ))}
      {!fix.edits?.length && <p className="text-xs text-slate-500">This fix changes no text of the page.</p>}
      <Accounting fix={fix} />
    </section>
  );
}

/**
 * One page's fixes. `pageId`; `fixId` / `onFix(id)`: the selected fix; `list`: GET /fixes (for
 * the subtitle and the last accept); `nav`: {previous, next, onPrevious, onNext} through the
 * pages whose fixes wait; `onDecided(answer)`: a decision's (or an undo's) answer, {result,
 * list, page}; `back`: the way back on a phone; `busy` / `onBusy(flag)`: a decision on its way;
 * `kind`: whose proposals (FIXES_KIND, or the Language view's LANGUAGE_KIND).
 */
export function FixesPanel({ pageId, title, fixId, onFix, list, nav, back, busy, onBusy, onDecided, titles, marks, kind = FIXES_KIND }) {
  const toast = useToast();
  const loaded = useResource(() => api.get(`${kind.route}/page`, { page_id: pageId }), [kind.route, pageId]);
  const page = loaded.data ?? null;
  const selected = shownFix(page, fixId);
  const waiting = (page?.fixes ?? []).filter((fix) => fix.status === PROPOSED).length;
  const acceptable = page ? kind.acceptAllCount(page) : 0;
  const lastAccept = list?.last_accept ?? null;
  // "Accept all" / "Reject all" wait for a confirmation (the route, or null).
  const [confirming, setConfirming] = useState(null);
  const confirm = confirming && page ? kind.confirmText(confirming, page) : null;

  const settle = (answer, decided) => {
    if (answer.page) loaded.setData(answer.page);
    onFix(answer.page ? fixAfterDecision(answer.page, decided) : null);
    onDecided(answer);
  };
  const decide = async (route, id = null) => {
    onBusy(true);
    try {
      const answer = await api.post(`${kind.route}/${route}`, decisionBody(page, id));
      toast.success(kind.decisionText(route, answer.result));
      settle(answer, id ?? selected);
    } catch (error) {
      toast.error(error);
      loaded.reload();
    } finally {
      onBusy(false);
    }
  };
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
      <button type="button" className="btn btn-primary" disabled={busy || !acceptable} onClick={() => setConfirming("accept")}>
        Accept all
      </button>
      <button type="button" className="btn" disabled={busy || !waiting} onClick={() => setConfirming("reject")}>
        Reject all
      </button>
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

  return (
    <>
      <Dialog
        open={Boolean(confirm)}
        title={confirm?.title}
        confirmLabel={confirming === "reject" ? "Reject them" : "Accept them"}
        tone={confirming === "reject" ? "danger" : "primary"}
        onClose={() => setConfirming(null)}
        onConfirm={() => decide(confirming)}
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
      <Panel title={kind.title} subtitle={list ? listSummary(list) : null} actions={back} footer={footer}>
        <PanelState loading={loaded.loading} error={loaded.error} hasData={Boolean(page)} onRetry={loaded.reload}>
          {page && (
            <div className="max-w-4xl space-y-4 p-4 text-sm">
              <p>
                On <Bidi className="font-semibold">{title ?? page.title ?? pageId}</Bidi> · {statusText(pageCounts(page))}
              </p>
              <CodeNote code={page.code} />
              <Legend counts={fixLegendCounts(page)} plainNote={kind.plainNote} />
              {page.fixes.map((fix) => (
                <FixCard key={fix.id} fix={fix} kind={kind} selected={fix.id === selected} onSelect={onFix} busy={busy} onDecide={decide} titles={titles} marks={marks} />
              ))}
            </div>
          )}
        </PanelState>
      </Panel>
    </>
  );
}

