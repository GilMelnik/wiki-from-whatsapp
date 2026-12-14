import { Bidi, Kbd, ToolLink, UpdateBadges, formatMonth, stanceOf } from "@shell";
import { ClaimSupports } from "./Supports.jsx";
import { CHOICES, choiceOf } from "./groups.js";
import { claimsBelow, conversationParams, groupPeopleText, monthDate, partnerGroups, peopleText, STATUS, THREADS_TOOL, UPDATE_BADGES } from "./withheld.js";

// One claim as the owner judges it: the Hebrew text, its stance, how many people back it, its
// month, where it stands, what the last update changed in it, the entities it names (one
// decision covers it in every entity's list), a link to its conversation, the "Keep withheld"
// switch (on: the check never releases it; switching it off again is the undo), the
// "Release" / "Withhold again" button (the owner's hand release and its undo), the two-way
// choice "Released" / "Withheld" of a claim on its group's screen, and what supports
// it: the messages and reactions behind "backed by N people" (Supports.jsx; senders as the
// Conversations tab shows them, at the owner's request of 2026-12-14). A claim shown on its own
// shows, under "Grouped with", the other claims the check grouped it with, each with what
// supports it (task 113: the owner could not tell how a claim backed by one person had been
// released); those cards are for reading: the owner decides a claim on its own card.

export function KeepSwitch({ claim, saving, onKeep }) {
  return (
    <label className="flex items-center gap-1 text-xs text-slate-700">
      <input type="checkbox" checked={claim.kept} disabled={saving} onChange={(event) => onKeep(claim.short_id, event.target.checked)} />
      Keep withheld
    </label>
  );
}

/** A claim of a group: "Released" or "Withheld", the one it stands at now marked (none for a
 * claim the rule does not withhold); choosing the other is the undo (groups.js, `CHOICES`). */
export function ChoiceSwitch({ claim, saving, onChoose }) {
  const now = choiceOf(claim);
  if (!now) return null;
  const picked = { released: "border-emerald-600 bg-emerald-600 text-white", withheld: "border-amber-600 bg-amber-600 text-white" };
  return (
    <span role="radiogroup" aria-label="Released or withheld" className="inline-flex gap-0.5 rounded-md border border-slate-300 p-0.5 text-xs">
      {CHOICES.map((choice) => (
        <button
          key={choice.value}
          type="button"
          role="radio"
          aria-checked={now === choice.value}
          disabled={saving}
          className={`rounded border px-3 py-1 font-medium disabled:opacity-50 ${now === choice.value ? picked[choice.value] : "border-transparent text-slate-600 hover:bg-slate-100"}`}
          onClick={() => now !== choice.value && onChoose(claim.short_id, choice.value)}
        >
          {choice.label}
        </button>
      ))}
    </span>
  );
}

/** "Release" while the claim is withheld, "Withhold again" once it is published. */
export function ReleaseButton({ claim, published, saving, onRelease, keyName }) {
  return (
    <button type="button" className={`btn btn-sm ${published ? "" : "btn-primary"}`} disabled={saving} onClick={() => onRelease(claim.short_id, !published)}>
      {published ? "Withhold again" : "Release"}
      {keyName && <Kbd>{keyName}</Kbd>}
    </button>
  );
}

export function EntityNames({ claim }) {
  return (
    <p className="text-xs text-slate-500">
      Names{" "}
      {claim.entity_names.map((name, index) => (
        <span key={name}>
          {index > 0 && ", "}“<Bidi>{name}</Bidi>”
        </span>
      ))}
    </p>
  );
}

export function ConversationLink({ claim, id }) {
  return (
    <ToolLink
      toolId={THREADS_TOOL}
      params={conversationParams(claim)}
      newTab
      id={id}
      className="text-xs text-blue-700 hover:underline"
      title="Opens the claim's conversation in the Conversations page, in a new tab, at the first message the claim rests on; those messages are marked there"
    >
      Open the conversation
    </ToolLink>
  );
}

export function ClaimFacts({ claim }) {
  const stance = stanceOf(claim.stance);
  return (
    <span className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
      <span className={`badge ${stance.badge}`}>{stance.label}</span>
      {claim.status && <span className={`badge ${STATUS[claim.status].badge}`}>{STATUS[claim.status].label}</span>}
      <span>{peopleText(claim.supporter_count)}</span>
      <span>{formatMonth(monthDate(claim.month))}</span>
      <UpdateBadges item={claim} labels={UPDATE_BADGES} />
    </span>
  );
}

/** The other claims of a claim's groups (`claim.groups`), per group: the entity and the
 * complaint they share (the model's English label), how many people back the group together,
 * and each claim as a card with no switch or button; `supports`: short id -> GET /supports. */
export function GroupPartners({ claim, minSupporters, supports, config, onReview }) {
  const groups = partnerGroups(claim.groups);
  if (groups.length === 0) return null;
  return (
    <section className="space-y-3 border-t border-slate-200 pt-3">
      <h3 className="section-title">Grouped with</h3>
      {groups.map((group) => (
        <div key={group.entity_id} className="space-y-2">
          <p className="text-xs text-slate-700">
            The same complaint about “<Bidi>{group.entity_name}</Bidi>”: <span className="font-medium">{group.label || "(no label)"}</span>
          </p>
          <p className="text-xs text-slate-500">{groupPeopleText(group, minSupporters, `this claim and ${claimsBelow(group.claims.length)}`)}</p>
          {onReview && group.people_unmarked >= minSupporters && (
            <button type="button" className="btn btn-sm" onClick={() => onReview(group.key)}>
              Review this group
            </button>
          )}
          <ul className="space-y-2">
            {group.claims.map((partner) => (
              <ClaimCard key={partner.short_id} claim={partner} supports={supports[partner.short_id]} config={config} />
            ))}
          </ul>
        </div>
      ))}
    </section>
  );
}

/** A card of a claim: `action`, what the owner can do with it beside its facts (a group's
 * two-way choice, or the "Withhold again" button of a hand release; none: a card for reading, a
 * claim of another claim's group); `state`: where it stands and why, under the facts;
 * `supports`: what supports it (GET /supports), `config`: the page's numbers; `note`: what the
 * card says by its supports; `children`: shown at the card's end (its own groups). */
export function ClaimCard({ claim, action, state, supports, config, note, children }) {
  return (
    <li className="space-y-2 rounded border border-slate-200 bg-white p-3">
      <Bidi as="p" className="leading-relaxed text-slate-900">
        {claim.text}
      </Bidi>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <ClaimFacts claim={claim} />
        {action}
      </div>
      {state}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <EntityNames claim={claim} />
        <ConversationLink claim={claim} />
      </div>
      <ClaimSupports claim={claim} supports={supports} config={config} note={note} />
      {children}
    </li>
  );
}
