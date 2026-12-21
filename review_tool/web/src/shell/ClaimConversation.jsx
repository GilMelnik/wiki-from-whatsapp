import { useEffect, useState } from "react";
import {
  changedText,
  conversationLink,
  CONVERSATIONS_TOOL,
  elsewhereText,
  evidenceOf,
  excerptItems,
  faultLabel,
  firstMessageOf,
  gapText,
  isRepair,
  markOf,
  placement,
} from "./claimConversation.js";
import { formatCount, formatDateTime, formatSpan } from "./format.js";
import { useThreadColors } from "./messageHooks.js";
import { Divider, FOCUS_RING_MS, MessageRow, scrollToMessage } from "./MessageRow.jsx";
import { ToolLink } from "./navigation.jsx";
import { countText, titleOf } from "./planText.js";
import { stanceOf } from "./stance.js";
import { Bidi, Ltr } from "./text.jsx";

// One claim in its conversation, read only: the parts every tool that shows it puts together
// (the Plan tool's claim dialog, the Claims tool). `answer` is the server's answer
// (claimConversation.js); `overview` the plan as GET /api/plan/plan answers it, for the titles
// of the pages a claim is on (`usePlanOverview`).
//
//   <ClaimFacts claim={answer.claim} row={answer.row} overview={overview} />
//   <ClaimChange claim={answer.claim} />        // the wording before a correction, or the drop
//   <ConversationPart answer={answer} scrollOnOpen />
//   <Siblings answer={answer} overview={overview} onOpen={(shortId) => …} />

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

/** Where the claim is now: its pages (titles), or why it is on none, with its marks. */
export function Placement({ row, overview }) {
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

function NameList({ names }) {
  if (names.length === 0) return "none";
  return names.map((name, index) => (
    <span key={name}>
      {index > 0 && ", "}
      <Bidi>{name}</Bidi>
    </span>
  ));
}

function Names({ label, names }) {
  return (
    <p>
      <span className="text-slate-500">{label}: </span>
      <NameList names={names} />
    </p>
  );
}

/** The claim: its text, stance, counts, dates, short id, names and where it is now. */
export function ClaimFacts({ claim, row, overview }) {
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

/** Why the claim repair rewrote or dropped a claim: its faults and its note. */
export function RepairWhy({ faults, note }) {
  return (
    <p className="text-xs text-slate-600">
      {faults.length > 0 && <span>Faults: {faults.map(faultLabel).join(", ")}. </span>}
      {note}
    </p>
  );
}

/** A changed claim's wording before: who changed it and when, and what step 3 wrote. */
export function CorrectionBefore({ correction }) {
  return (
    <div className="space-y-1">
      {isRepair(correction) && <RepairWhy faults={correction.faults ?? []} note={correction.note} />}
      <p className="text-xs text-slate-500">{changedText(correction, formatDateTime(correction.at))} Step 3 wrote:</p>
      <Bidi as="p" className="leading-relaxed text-slate-600">{correction.text_before}</Bidi>
      <p className="text-xs text-slate-500">
        Names it gave: <NameList names={correction.entities_before} />
      </p>
    </div>
  );
}

/** The note on a claim the claim repair dropped: when, and why. */
export function DroppedNote({ dropped }) {
  return (
    <div className="note note-warning space-y-1">
      <p className="font-medium">The claim repair dropped this claim on {formatDateTime(dropped.at)}: it is on no page.</p>
      <RepairWhy faults={dropped.faults ?? []} note={dropped.note} />
    </div>
  );
}

/** What changed the claim, read only: the drop, or the wording before a correction (nothing
 * for a claim as step 3 wrote it). */
export function ClaimChange({ claim }) {
  if (claim.dropped) return <DroppedNote dropped={claim.dropped} />;
  return claim.correction ? <CorrectionBefore correction={claim.correction} /> : null;
}

function ClaimMessages({ answer, scrollOnOpen }) {
  const [all, setAll] = useState(false);
  const colors = useThreadColors(answer.claim.short_id);
  const block = answer.conversation;
  const evidence = evidenceOf(answer.claim);
  const items = excerptItems(block.messages, evidence, answer.excerpt, all);
  const info = colors.get(block.thread_id);
  const jump = (reply) => document.getElementById(`msg-${reply.id}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
  useEffect(() => {
    const first = firstMessageOf(answer.claim);
    if (scrollOnOpen && first) scrollToMessage(first, FOCUS_RING_MS);
  }, [answer.claim.short_id]);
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

/** The conversation step 3 wrote the claim from, the messages it rests on (and those that
 * oppose it) marked, with "Open in Conversations"; `scrollOnOpen`: scroll to the first message
 * the claim rests on when a claim opens. */
export function ConversationPart({ answer, scrollOnOpen = false }) {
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
        <ToolLink toolId={CONVERSATIONS_TOOL} params={conversationLink(answer.claim)} newTab className="btn btn-sm ms-auto">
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
      {block && <ClaimMessages answer={answer} scrollOnOpen={scrollOnOpen} />}
    </section>
  );
}

function SiblingRow({ row, overview }) {
  const stance = stanceOf(row.stance);
  return (
    <>
      <Bidi className="block leading-relaxed">{row.claim_text}</Bidi>
      <span className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
        <span className={`badge ${stance.badge}`}>{stance.label}</span>
        <Placement row={row} overview={overview} />
      </span>
    </>
  );
}

/** The other claims step 3 wrote from the same conversation and where they are; with
 * `onOpen(shortId)` a click on one opens it. */
export function Siblings({ answer, overview, onOpen }) {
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
            <li key={row.short_id}>
              {onOpen ? (
                <button type="button" className="block w-full space-y-1 px-3 py-2 text-start hover:bg-slate-100" title="Open this claim" onClick={() => onOpen(row.short_id)}>
                  <SiblingRow row={row} overview={overview} />
                </button>
              ) : (
                <div className="space-y-1 px-3 py-2">
                  <SiblingRow row={row} overview={overview} />
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
