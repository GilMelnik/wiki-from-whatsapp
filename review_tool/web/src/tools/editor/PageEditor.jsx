import { useState } from "react";
import { Bidi, Panel, PanelState, useResource, useStoredState, useToast } from "@shell";
import { api } from "./api.js";
import { BUILD_NOTE, changedSections, changedText, draftsFor, editedBody, savedText, TOOL_ID, withoutMark } from "./editor.js";
import { History } from "./History.jsx";
import { ReviewChanges } from "./ReviewChanges.jsx";
import { ClaimDialog, SectionCard } from "./SectionCard.jsx";

// One page in the Editor: its sections, each with "Edit" and its reference chips; several
// sections and several removed references may change before one save. "Review changes" asks
// the server what the change does (nothing stored) and shows it (ReviewChanges.jsx), where
// "Save" stores it. "History" lists every save, with "Restore this", reviewed the same way. The
// changes not saved yet are kept in the browser with the page's digest: they come back after a
// reload, and are set aside when the page changed meanwhile. "Undo the last save" puts the last
// save of any page back (the store's undo), while it is the last accept of the store.

export function PageEditor({ pageId, list, back, busy, onBusy, onSaved, titles }) {
  const toast = useToast();
  const loaded = useResource(() => api.get("/page", { page_id: pageId }), [pageId]);
  const page = loaded.data ?? null;
  const [stored, setStored] = useStoredState(TOOL_ID, "drafts", {});
  const drafts = page ? draftsFor(stored, page) : {};
  const setDrafts = (next) => setStored((previous) => ({ ...previous, [pageId]: { digest: page.digest, drafts: next } }));
  const [editing, setEditing] = useState(null);
  const [chip, setChip] = useState(null);
  // The change under review: {body} or {restores}; null while editing.
  const [review, setReview] = useState(null);
  const check = useResource(() => (review && page ? api.post("/check", { page_id: pageId, digest: page.digest, ...review }) : null), [review]);
  const changed = page ? changedSections(page.sections, drafts) : [];
  const setAside = Boolean(page && stored[pageId] && stored[pageId].digest !== page.digest && Object.keys(stored[pageId].drafts ?? {}).length);
  const lastAccept = list?.last_accept ?? null;

  const textOf = (section) => drafts[section.index] ?? section.text;
  const draft = (index, text) => setDrafts({ ...drafts, [index]: text });
  const discard = (index) => {
    const { [index]: dropped, ...rest } = drafts;
    setDrafts(rest);
  };
  const settle = (answer) => {
    if (answer.page?.page_id === pageId) loaded.setData(answer.page);
    onSaved(answer);
  };
  const save = async (note) => {
    onBusy(true);
    try {
      const answer = await api.post("/save", { page_id: pageId, digest: page.digest, ...review, note, warnings_digest: check.data?.warnings_digest ?? null });
      toast.success(savedText(answer.result));
      setStored((previous) => {
        const { [pageId]: dropped, ...rest } = previous;
        return rest;
      });
      setReview(null);
      setEditing(null);
      settle(answer);
    } catch (error) {
      toast.error(error);
      if (error.status === 409) check.reload();
    } finally {
      onBusy(false);
    }
  };
  const undo = async () => {
    onBusy(true);
    try {
      const answer = await api.post("/undo", { id: lastAccept.id });
      toast.success(`Save ${answer.result.fixes.join(", ")} is undone`);
      if (answer.result.page_id === pageId) settle(answer);
      else onSaved(answer);
    } catch (error) {
      toast.error(error);
    } finally {
      onBusy(false);
    }
  };

  if (review && page) {
    return <ReviewChanges title={page.title} check={check} restore={review.restores ?? null} busy={busy} onBack={() => setReview(null)} onSave={save} titles={titles} />;
  }

  const footer = page && (
    <div className="flex flex-wrap items-center gap-2">
      {changed.length > 0 && (
        <>
          <span className="text-sm text-slate-600">{changedText(changed.length)}</span>
          <button type="button" className="btn btn-primary min-h-[2.75rem]" disabled={busy} onClick={() => setReview({ body: editedBody(page.sections, drafts) })}>
            Review changes
          </button>
          <button type="button" className="btn min-h-[2.75rem]" disabled={busy} onClick={() => setDrafts({})}>
            Discard all
          </button>
        </>
      )}
      {lastAccept && (
        <button type="button" className="btn ms-auto min-h-[2.75rem]" disabled={busy} onClick={undo} title={`Save ${lastAccept.fixes.join(", ")} on ${lastAccept.title ?? lastAccept.page_id}`}>
          Undo the last save
        </button>
      )}
    </div>
  );

  return (
    <>
      <ClaimDialog
        chip={chip}
        claims={page?.claims ?? {}}
        editable={Boolean(page?.editable)}
        onClose={() => setChip(null)}
        onRemove={() => {
          const section = page.sections.find((item) => item.index === chip.section);
          draft(section.index, withoutMark(textOf(section), chip.index));
          setChip(null);
        }}
      />
      <Panel title={page?.title ? <Bidi>{page.title}</Bidi> : pageId} actions={back} footer={footer || null}>
        <PanelState loading={loaded.loading} error={loaded.error} hasData={Boolean(page)} onRetry={loaded.reload}>
          {page && (
            <div className="mx-auto max-w-3xl space-y-3 p-3 sm:p-4">
              {!page.editable && <p className="note note-warning text-sm">{page.why_not}</p>}
              {setAside && <p className="note note-info text-sm">Changes you had not saved were made on an older text of this page; they are set aside.</p>}
              {page.waiting > 0 && (
                <p className="note note-plain text-xs">
                  {page.waiting} {page.waiting === 1 ? "proposal waits" : "proposals wait"} for a decision on this page (Outline, Proofreading). A change of the text they stand in leaves them unfit; the review says which.
                </p>
              )}
              {page.sections.map((section) => (
                <SectionCard
                  key={section.index}
                  section={section}
                  text={textOf(section)}
                  changed={changed.includes(section.index)}
                  editing={editing === section.index}
                  editable={page.editable}
                  busy={busy}
                  claims={page.claims}
                  titles={titles}
                  onEdit={() => setEditing(section.index)}
                  onDraft={(text) => draft(section.index, text)}
                  onDone={() => setEditing(null)}
                  onDiscard={() => {
                    discard(section.index);
                    setEditing(null);
                  }}
                  onChip={(mark) => setChip({ ...mark, section: section.index })}
                />
              ))}
              <details className="card" open={page.history.length > 0 && page.history.length <= 3}>
                <summary className="cursor-pointer py-1 text-sm font-semibold">History ({page.history.length})</summary>
                <div className="mt-3">
                  <History history={page.history} busy={busy} onRestore={(id) => setReview({ restores: id })} titles={titles} claims={page.claims} />
                </div>
              </details>
              <p className="text-xs text-slate-500">{BUILD_NOTE}</p>
            </div>
          )}
        </PanelState>
      </Panel>
    </>
  );
}
