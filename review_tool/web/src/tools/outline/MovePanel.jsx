import { useEffect, useState } from "react";
import { Bidi, Panel, PanelState, useResource, useToast } from "@shell";
import { api } from "./api.js";
import { ParagraphFields, PlaceField, TargetPicker } from "./MoveControls.jsx";
import { acceptKey, AS_PARAGRAPH, headingHasText, moveBody, newProblems, optionOf, paragraphBody, paragraphRun, placeOptions, storeBody } from "./outline.js";
import { PreviewResult } from "./PreviewResult.jsx";
import { itemKind } from "./selection.js";
import { WhereItStands } from "./WhereItStands.jsx";

// The main panel of one move: a suggestion (its controls filled from it) or a section or
// paragraph the owner chose in the Pages view (empty controls). One way to move, no dialogs:
// what it is; the controls (heading, target, place); the text where it stands; what the move
// does to both pages, previewed as soon as the panel opens and again on every change. The
// action bar stays in view at the bottom: "Move" stores exactly the shown preview (its digest),
// "Dismiss" (a suggestion), "Previous" / "Next" (the waiting suggestions).

// How long the heading may rest before the move is previewed with it.
const HEADING_WAIT_MS = 400;

function useSettled(value, wait) {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), wait);
    return () => clearTimeout(timer);
  }, [value, wait]);
  return settled;
}

function Section({ title, children }) {
  return (
    <section className="space-y-2">
      <h3 className="section-title mb-0">{title}</h3>
      {children}
    </section>
  );
}

/** What the move is (the panel's first part). */
function WhatItIs({ source, page, suggestion, group, paragraph }) {
  return (
    <div className="space-y-2">
      <p className="flex flex-wrap items-center gap-2">
        <span className="badge badge-slate">{paragraph ? "Paragraph" : "Section"}</span>
        {paragraph && <span className="text-slate-500">of</span>}
        <Bidi className="text-base font-semibold">{source.heading}</Bidi>
      </p>
      <p>
        On <Bidi className="font-medium">{page?.title ?? source.page_id}</Bidi>
        {suggestion && (
          <>
            {" "}→ suggested for <Bidi className="font-medium">{suggestion.target_title ?? suggestion.target_page_id}</Bidi>
            {paragraph && (
              <>
                {" "}as <Bidi className="font-medium">{suggestion.new_heading}</Bidi>
              </>
            )}
          </>
        )}
      </p>
      {suggestion?.note && (
        <p className="note note-plain" dir="auto">
          {suggestion.note}
        </p>
      )}
      {group && (
        <details className="text-slate-600">
          <summary className="cursor-pointer text-xs">
            Why this group: <span className="font-medium">{group.title}</span>
          </summary>
          <p className="mt-1 whitespace-pre-line text-sm leading-relaxed">{group.why}</p>
        </details>
      )}
      {page?.due && <p className="note note-warning">This page is due for step 8: run step 8 first, then move.</p>}
    </div>
  );
}

/** Why "Move" cannot be pressed yet. */
function statusText({ body, typing, preview, due }) {
  if (due) return "The page is due for step 8: run step 8 first.";
  if (!body) return "Choose a target page (and, for a paragraph, type its heading).";
  if (typing || preview.loading) return "Working out the move…";
  if (preview.error) return "This move cannot be made as chosen: see why below.";
  return "New problems: tick “Move anyway” to move.";
}

/**
 * One move. `source`: {page_id, heading, parent} of the unit; `suggestion` (a list item with
 * its group) or null; `startBlock`: for a paragraph the owner chose, its block id (else null);
 * `onGone()`: that block is no longer in the section; `nav`: {previous, next, onPrevious,
 * onNext} or null; `onMoved(stored)` (awaited); `onDismiss(item)` or null; `back`: a node
 * shown in the header (the way back), or null. `busy`: a move or a dismissal is on its way
 * (`onBusy(flag)` says so for a move): nothing else can be pressed meanwhile.
 */
export function MovePanel({ source, suggestion = null, group = null, startBlock = null, onGone = null, pages, titles, marks, nav = null, back = null, busy, onBusy, onMoved, onDismiss = null }) {
  const toast = useToast();
  const unit = useResource(() => api.get("/unit", { page_id: source.page_id, heading: source.heading, parent: source.parent ?? undefined }), [source.page_id, source.heading, source.parent]);
  const paragraph = Boolean(suggestion?.blocks) || startBlock !== null;
  const [run, setRun] = useState(null);
  const [heading, setHeading] = useState(suggestion?.new_heading ?? "");
  const typed = useSettled(heading, HEADING_WAIT_MS);
  const [targetId, setTargetId] = useState(suggestion?.target_page_id ?? null);
  const [placeValue, setPlaceValue] = useState(null);
  const [acceptedFor, setAcceptedFor] = useState(null);

  const data = unit.data;
  const page = pages.find((item) => item.id === source.page_id) ?? null;
  const shownRun = paragraph && data ? (run ?? paragraphRun(data.paragraphs, startBlock, suggestion)) : null;
  const lost = paragraph && Boolean(data) && !shownRun;
  useEffect(() => {
    if (lost && onGone) onGone();
  }, [lost]);
  const target = pages.find((item) => item.id === targetId) ?? null;
  const options = target && data ? placeOptions(target, paragraph ? AS_PARAGRAPH : data) : [];
  const fallback = target && suggestion?.target_page_id === target.id ? optionOf(options, suggestion.place) : options[0];
  const option = options.find((item) => item.value === placeValue) ?? fallback;
  const moved = shownRun ? paragraphBody(data.paragraphs, shownRun.index, shownRun.count, typed) : null;
  const ready = Boolean(data && target && option && (!paragraph || (moved && headingHasText(moved.heading))));
  const body = ready ? moveBody(data, target.id, option.place, moved) : null;
  const bodyKey = body ? JSON.stringify(body) : null;
  const preview = useResource(() => (body ? api.post("/preview", body) : Promise.resolve(null)), [bodyKey]);

  // A preview that failed (also a quiet one after a refused move) leaves no plan to store.
  const plan = preview.error ? null : (preview.data ?? null);
  const typing = paragraph && heading !== typed;
  const accept = Boolean(plan) && acceptedFor === acceptKey(bodyKey, plan);
  const blocked = Boolean(plan) && newProblems(plan).length > 0 && !accept;
  const canMove = Boolean(body && plan) && !typing && !preview.loading && !blocked && !busy && !page?.due;
  const kind = paragraph ? "paragraph" : "section";

  const move = async () => {
    onBusy(true);
    try {
      await onMoved(await api.post("/move", storeBody(body, plan, accept)));
    } catch (error) {
      toast.error(error);
      preview.reload();
    } finally {
      onBusy(false);
    }
  };

  const footer = (
    <div className="flex flex-wrap items-center gap-2">
      <button type="button" className="btn btn-primary" disabled={!canMove} onClick={move}>
        {busy ? "Working…" : `Move the ${kind}`}
      </button>
      {onDismiss && suggestion && (
        <button type="button" className="btn" disabled={busy} onClick={() => onDismiss(suggestion)}>
          Dismiss
        </button>
      )}
      {nav && <NavButtons nav={nav} busy={busy} />}
      {!canMove && !busy && <p className="w-full text-xs text-slate-500">{statusText({ body, typing, preview, due: page?.due })}</p>}
    </div>
  );

  return (
    <Panel title={suggestion ? `Suggested move of a ${kind}` : `Move a ${kind}`} subtitle={group ? group.title : null} actions={back} footer={footer}>
      <PanelState loading={unit.loading} error={unit.error} hasData={Boolean(data)} onRetry={unit.reload}>
        {data && (
          <div className="max-w-4xl space-y-6 p-4 text-sm">
            <WhatItIs source={source} page={page} suggestion={suggestion} group={group} paragraph={paragraph} />
            {lost && <p className="note note-warning">The paragraph chosen is no longer in this section (a move changed it): choose it again on the page.</p>}
            <Section title="Where it goes">
              {paragraph && (
                <ParagraphFields heading={heading} onHeading={setHeading} run={shownRun} total={data.paragraphs.length} onRun={setRun} fixed={Boolean(suggestion?.blocks)} />
              )}
              <TargetPicker
                pages={pages}
                sourceId={source.page_id}
                target={target}
                suggestedId={suggestion?.target_page_id}
                onTarget={(id) => {
                  setTargetId(id);
                  setPlaceValue(null);
                }}
              />
              {target && <PlaceField target={target} options={options} option={option} onPlace={setPlaceValue} />}
            </Section>
            <Section title={`The ${kind} where it stands`}>
              <WhereItStands unit={data} run={shownRun} sections={page?.sections ?? []} titles={titles} marks={marks} />
            </Section>
            <Section title="What the move does">
              {!body && <p className="text-slate-500">Choose a target page{paragraph ? " and type a heading" : ""}: the preview of both pages shows here.</p>}
              {body && (
                <PanelState loading={preview.loading || typing} error={preview.error} hasData={Boolean(plan) && !typing} loadingText="Working out the move…" onRetry={preview.reload}>
                  {plan && (
                    <PreviewResult plan={plan} body={body} titles={titles} marks={marks} accept={accept} onAccept={(checked) => setAcceptedFor(checked ? acceptKey(bodyKey, plan) : null)} />
                  )}
                </PanelState>
              )}
            </Section>
          </div>
        )}
      </PanelState>
    </Panel>
  );
}

/** Previous and Next through the waiting suggestions (not while something is on its way). */
function NavButtons({ nav, busy }) {
  return (
    <span className="ms-auto flex gap-2">
      <button type="button" className="btn" disabled={busy || !nav.previous} onClick={nav.onPrevious}>
        ‹ Previous
      </button>
      <button type="button" className="btn" disabled={busy || !nav.next} onClick={nav.onNext}>
        Next ›
      </button>
    </span>
  );
}

const DECIDED = { moved: "Moved", dismissed: "Dismissed", unusable: "Cannot be used" };

/** A suggestion that does not wait (moved, dismissed, cannot be used): what it was and why. */
export function DecidedSuggestion({ entry, titles, nav, back = null, busy, onRestore }) {
  const { item, group } = entry;
  return (
    <Panel
      title={`Suggested move of a ${itemKind(item).toLowerCase()}`}
      subtitle={group.title}
      actions={back}
      footer={
        <div className="flex flex-wrap gap-2">
          {item.state === "dismissed" && (
            <button type="button" className="btn" disabled={busy} onClick={() => onRestore(item)}>
              Restore
            </button>
          )}
          <NavButtons nav={nav} busy={busy} />
        </div>
      }
    >
      <div className="max-w-4xl space-y-4 p-4 text-sm">
        <WhatItIs source={item} page={{ title: item.title ?? item.page_id }} suggestion={item} group={group} paragraph={Boolean(item.blocks)} />
        <p className={`note ${item.state === "unusable" ? "note-danger" : "note-plain"}`}>
          <span className="font-semibold">{DECIDED[item.state]}.</span>{" "}
          {item.state === "moved" && (
            <>
              It went to <Bidi>{titles[item.moved_to] ?? item.moved_to}</Bidi>
              {item.moved_by !== undefined && item.moved_by !== null && ` (move ${item.moved_by})`}.
            </>
          )}
          {item.state === "dismissed" && "“Restore” makes it wait again."}
          {item.reason && <span dir="auto">{item.reason}</span>}
        </p>
      </div>
    </Panel>
  );
}
