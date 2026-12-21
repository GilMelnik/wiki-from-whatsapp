import { useState } from "react";
import { createApi, MessageRow, PanelState, useResource } from "@shell";
import { cutMiddle, disputeLine, missingNote, REACTION_MARKS, shownMessages, supportLine, TOOL_ID } from "./withheld.js";

// What supports a claim, inside its card (the owner's request of 2026-12-14): the line that makes
// up "backed by N people", the messages its supporters wrote or reacted to, each as the
// Conversations tab shows it (time, sender, text, quote; a long text clipped with "more"), the
// one its author stated marked, the reactions as chips with the ones counted for this claim told
// apart; what disputes it, the same way; and, on a tap, the chat around them inside the card.
// Senders are shown as the Conversations tab shows them; no reactor is named.

const api = createApi(TOOL_ID);

function Reactions({ reactions }) {
  if (!reactions?.length) return null;
  return (
    <span className="mt-1 flex flex-wrap gap-1">
      {reactions.map((reaction) => {
        const mark = REACTION_MARKS[reaction.counted];
        return (
          <span key={reaction.emoji} className={`badge ${mark?.badge ?? "badge-slate"}`} title={mark?.title}>
            {reaction.emoji} {reaction.count}
            {mark && <span className="ms-1 text-[10px] font-semibold uppercase">{mark.label}</span>}
          </span>
        );
      })}
    </span>
  );
}

function Messages({ messages, limit, label }) {
  const [open, setOpen] = useState(false);
  const { shown, more } = shownMessages(messages, limit, open);
  return (
    <div className="space-y-1.5">
      {shown.map((message) => (
        <MessageRow key={message.id} message={message} marked={message.stated} markedLabel={label} clamp reactions={<Reactions reactions={message.reactions} />} />
      ))}
      {more > 0 && (
        <button type="button" className="text-xs text-blue-700 hover:underline" onClick={() => setOpen(true)}>
          {more} more
        </button>
      )}
    </div>
  );
}

const SIDE_LABELS = { support: "supports it", oppose: "disputes it" };

function ChatAround({ claim, cut }) {
  const [open, setOpen] = useState(false);
  const [whole, setWhole] = useState(false);
  const around = useResource(() => (open ? api.get(`/claims/${encodeURIComponent(claim.short_id)}/around`) : null), [open, claim.short_id]);
  if (!open) {
    return (
      <button type="button" className="btn btn-sm" onClick={() => setOpen(true)}>
        Show the chat around
      </button>
    );
  }
  const messages = around.data?.messages ?? [];
  const { head, hidden, tail } = cutMiddle(messages, cut, whole);
  const row = (message) => (
    <MessageRow key={message.id} message={message} marked={Boolean(message.side)} markedLabel={SIDE_LABELS[message.side]} clamp reactions={<Reactions reactions={message.reactions} />} />
  );
  return (
    <div className="space-y-1.5 rounded border border-slate-200 p-2">
      <div className="flex items-center justify-between gap-2 text-xs text-slate-500">
        <span>The chat around{around.data?.before ? ` (${around.data.before} earlier messages not shown)` : ""}</span>
        <button type="button" className="text-blue-700 hover:underline" onClick={() => setOpen(false)}>
          Hide
        </button>
      </div>
      <PanelState loading={around.loading} error={around.error} hasData={Boolean(around.data)} onRetry={around.reload} empty={Boolean(around.data) && messages.length === 0} emptyText="None of its messages is in a conversation now.">
        <div className="space-y-1.5">
          {head.map(row)}
          {hidden > 0 && (
            <button type="button" className="w-full rounded border border-dashed border-slate-300 py-1 text-xs text-blue-700" onClick={() => setWhole(true)}>
              {hidden} messages hidden — show them
            </button>
          )}
          {tail.map(row)}
          {around.data?.after > 0 && <p className="text-xs text-slate-500">{around.data.after} later messages not shown</p>}
        </div>
      </PanelState>
    </div>
  );
}

/** The supports of `claim` (`supports`: its answer of GET /supports, undefined while loading);
 * `config`: the page's {supports_shown, chat_cut} (GET /summary; undefined while loading);
 * `note`: a sentence shown right under the line (why a claim backed by one person is released). */
export function ClaimSupports({ claim, supports, config, note }) {
  if (!supports || !config) return <p className="text-xs text-slate-400">Loading what supports it…</p>;
  const { line } = supports;
  const disputed = disputeLine(line);
  const missing = missingNote(supports.missing);
  return (
    <div className="space-y-2 border-t border-slate-100 pt-2">
      <p className="text-xs font-medium text-slate-700">{supportLine(line)}</p>
      {note && <p className="note note-success text-xs">{note}</p>}
      {missing && <p className="note note-warning text-xs">{missing}</p>}
      <Messages messages={supports.supporting} limit={config.supports_shown} label="Wrote it" />
      {disputed && (
        <section className="space-y-1.5">
          <h4 className="text-xs font-semibold text-rose-700">{disputed}</h4>
          <Messages messages={supports.opposing} limit={config.supports_shown} label="Disputes it" />
        </section>
      )}
      <ChatAround claim={claim} cut={config.chat_cut} />
    </div>
  );
}
