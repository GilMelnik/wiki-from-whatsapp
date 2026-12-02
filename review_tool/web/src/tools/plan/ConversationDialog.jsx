import { createContext, useContext, useState } from "react";
import { Bidi, countText, Dialog, Divider, formatCount, formatSpan, Ltr, MessageRow, PanelState, stanceOf, titleOf, ToolLink, useResource, useThreadColors } from "@shell";
import { api } from "./api.js";
import { conversationLink, conversationPath, elsewhereText, evidenceOf, excerptItems, gapText, markOf, placement, THREADS_TOOL } from "./claimConversation.js";
import { CorrectionPanel } from "./CorrectionPanel.jsx";

// The claim dialog: "Conversation" on every claim row opens one claim in its conversation (the
// claim, where it is now, the messages of the conversation step 3 wrote it from with the
// ones it rests on marked, the other claims of that conversation and where they went, and a
// link into the Conversations tool), and the correction of the claim's wording
// (CorrectionPanel.jsx). It binds no key (the shell pauses the tool's shortcuts while a dialog
// is open, and Esc closes it). The provider wraps the tool once and holds the one dialog; a
// row opens it with its ConversationButton.

const Context = createContext(() => {});
// What the dialog follows: a step run or a save of the claims, the assignments or the
// conversations shows up while it is open.
const WATCH = ["claims", "entities", "assignments", "threads"];

export function ClaimConversationProvider({ overview, children }) {
  const [shortId, setShortId] = useState(null);
  return (
    <Context.Provider value={setShortId}>
      {children}
      {shortId && <ConversationDialog shortId={shortId} overview={overview} onClose={() => setShortId(null)} />}
    </Context.Provider>
  );
}

/** The button of a claim row; a click does not pick the row. */
export function ConversationButton({ shortId }) {
  const open = useContext(Context);
  return (
    <button
      type="button"
      className="btn btn-sm"
      title="The claim in the conversation it was written from, with the other claims of that conversation"
      onClick={(event) => {
        event.stopPropagation();
        open(shortId);
      }}
    >
      Conversation
    </button>
  );
}

/** The mark of a claim whose wording the owner corrected. */
export function CorrectedBadge({ className = "" }) {
  return (
    <span className={`badge bg-violet-100 text-violet-800 ${className}`} title="Its text or entity names were corrected by hand">
      Corrected
    </span>
  );
}

/** The mark of a claim whose wording the claim repair rewrote. */
export function RepairedBadge({ className = "" }) {
  return (
    <span className={`badge bg-violet-100 text-violet-800 ${className}`} title="Its text or entity names were rewritten by the claim repair, from its conversation">
      Repaired
    </span>
  );
}

function Placement({ row, overview }) {
  if (row?.repair_dropped) return <span className="badge badge-rose">Dropped by the claim repair: on no page</span>;
  const { text, pages } = placement(row);
  return (
    <span>
      {text ??
        pages.map((id, index) => (
          <span key={id}>
            {index === 0 ? "On " : " · also "}“<Bidi>{titleOf(overview, id)}</Bidi>”
          </span>
        ))}
      {row?.manual && <span className="badge badge-sky ms-2">Manual</span>}
      {row?.corrected && <CorrectedBadge className="ms-2" />}
      {row?.repaired && <RepairedBadge className="ms-2" />}
      {row?.withheld && <span className="badge badge-amber ms-2">Withheld from the wiki</span>}
    </span>
  );
}

function Names({ label, names }) {
  return (
    <p>
      <span className="text-slate-500">{label}: </span>
      {names.length === 0 ? "none" : names.map((name, index) => <span key={name}>{index > 0 && ", "}<Bidi>{name}</Bidi></span>)}
    </p>
  );
}

function ClaimFacts({ claim, row, overview }) {
  const stance = stanceOf(claim.stance);
  const dates = claim.first_date === claim.last_date ? claim.first_date : `${claim.first_date ?? "—"} – ${claim.last_date ?? "—"}`;
  return (
    <section className="space-y-1.5">
      <Bidi as="p" className="text-base leading-relaxed">{claim.claim_text}</Bidi>
      <p className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
        <span className={`badge ${stance.badge}`}>{stance.label}</span>
        <span>{countText(claim.supporter_count ?? 0, "supporter", formatCount)} · {countText(claim.opposer_count ?? 0, "opposer", formatCount)}</span>
        {dates && <Ltr>{dates}</Ltr>}
        <Ltr title="The claim's short id">{claim.short_id}</Ltr>
      </p>
      <Names label="Names it gives (step 3)" names={claim.entities} />
      <Names label="Filed under (step 4)" names={claim.entity_names} />
      <p>
        <span className="text-slate-500">Now: </span>
        <Placement row={row} overview={overview} />
      </p>
    </section>
  );
}

function Messages({ answer }) {
  const [all, setAll] = useState(false);
  const colors = useThreadColors(answer.claim.short_id);
  const block = answer.conversation;
  const evidence = evidenceOf(answer.claim);
  const items = excerptItems(block.messages, evidence, answer.excerpt, all);
  const info = colors.get(block.thread_id);
  const jump = (reply) => document.getElementById(`msg-${reply.id}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
  return (
    <div className="space-y-1.5">
      {items.map((item, index) =>
        item.kind === "gap" ? (
          <Divider key={`gap-${index}`}>
            <span>{gapText(item.count)}</span>
            <button type="button" className="btn btn-sm" onClick={() => setAll(true)}>
              Show all {formatCount(block.messages.length)}
            </button>
          </Divider>
        ) : (
          <MessageRow
            key={item.message.id}
            message={item.message}
            info={info}
            colors={colors}
            onJump={jump}
            marked={Boolean(markOf(evidence, item.message.id))}
            markedLabel={markOf(evidence, item.message.id)}
          />
        )
      )}
    </div>
  );
}

function ConversationPart({ answer }) {
  const block = answer.conversation;
  const elsewhere = elsewhereText(answer.elsewhere);
  return (
    <section className="space-y-2">
      <h3 className="flex flex-wrap items-center gap-2 font-semibold">
        Conversation
        {block && (
          <span className="text-xs font-normal text-slate-500">
            {formatSpan(block.start_time, block.last_time)} · {countText(block.size, "message", formatCount)} · {countText(block.people, "person", formatCount, "people")}
          </span>
        )}
        <ToolLink toolId={THREADS_TOOL} params={conversationLink(answer.claim)} newTab className="btn btn-sm ms-auto">
          Open in Conversations
        </ToolLink>
      </h3>
      {answer.problem && <p className="note note-warning">{answer.problem}</p>}
      {elsewhere && (
        <p className="note note-warning">
          {elsewhere}{" "}
          {answer.elsewhere.map((item) => (
            <span key={item.id} className="me-2">
              <Ltr>{item.id}</Ltr>
              {item.thread_id && <> → <Ltr>{item.thread_id}</Ltr></>}
            </span>
          ))}
        </p>
      )}
      {block && <Messages answer={answer} />}
    </section>
  );
}

function Siblings({ answer, overview }) {
  const siblings = answer.siblings;
  return (
    <section className="space-y-2">
      <h3 className="font-semibold">
        Other claims from this conversation <span className="font-normal text-slate-500">({formatCount(siblings.length)})</span>
      </h3>
      {siblings.length === 0 ? (
        <p className="text-slate-500">Step 3 wrote no other claim from it.</p>
      ) : (
        <ul className="divide-y divide-slate-200 rounded-md border border-slate-200">
          {siblings.map((row) => (
            <li key={row.short_id} className="space-y-1 px-3 py-2">
              <Bidi as="p" className="leading-relaxed">{row.claim_text}</Bidi>
              <p className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
                <span className={`badge ${stanceOf(row.stance).badge}`}>{stanceOf(row.stance).label}</span>
                <Placement row={row} overview={overview} />
              </p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function ConversationDialog({ shortId, overview, onClose }) {
  const answer = useResource(() => api.get(conversationPath(shortId)), [shortId], { watch: WATCH });
  const data = answer.data;
  return (
    <Dialog open title="The claim in its conversation" size="lg" onClose={onClose}>
      <PanelState loading={answer.loading} error={answer.error} hasData={Boolean(data)} onRetry={answer.reload}>
        {data && (
          <div className="space-y-5">
            <ClaimFacts claim={data.claim} row={data.row} overview={overview} />
            <CorrectionPanel answer={data} onSaved={answer.reload} />
            <ConversationPart answer={data} />
            <Siblings answer={data} overview={overview} />
          </div>
        )}
      </PanelState>
    </Dialog>
  );
}
