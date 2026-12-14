import { useState } from "react";
import { Bidi, Panel, PanelState } from "@shell";
import { ChoiceSwitch, ClaimCard, ClaimFacts, ConversationLink, EntityNames, GroupPartners, KeepSwitch, ReleaseButton } from "./ClaimCard.jsx";
import { changedByChoice, choiceText, heldBack, statusesOf } from "./groups.js";
import { ClaimSupports } from "./Supports.jsx";
import { checkReleaseText, claimState, CONVERSATION_LINK_ID, groupPeopleText, piecesNote, publishedNow, releasedByGroupText, whyText } from "./withheld.js";

// The main column. Released: one group on its screen (the owner's request of 2026-12-14: "I
// want to see the claims backing each other at the same screen, and there I could choose which
// of them to release and which to withheld"): the English label the model gave the complaint
// its claims share, how many people back them, and each claim with its two-way choice
// "Released" / "Withheld", where it stands and why; a claim another choice changed says so. Or
// the claims the owner released by hand. Still withheld: the selected claim, the entities it
// names, why nothing releases it, and the owner's "Release" (or, once released, "Withhold
// again"). Every claim shows what supports it (`supports`: short id -> GET /supports answer;
// `config`: the page's numbers). A claim shown on its own (the selected claim; a claim released
// by hand) also shows the other claims of its groups with what supports them ("Grouped with"),
// with "Review this group" to open the group's screen; a card the check releases through its
// group says so by its own supports. `back`: a phone's way back to the list, in the panel's header.

export function GroupScreen({ group, minSupporters, saving, onChoose, back, supports, config }) {
  // The owner's last choice on this screen: which claim, and every claim's status before it.
  const [last, setLast] = useState(null);
  const changed = group && last?.key === group.key ? changedByChoice(last.before, group, last.chosen) : new Set();
  const choose = (shortId, value) => {
    setLast({ key: group.key, chosen: shortId, before: statusesOf(group) });
    onChoose(shortId, value);
  };
  return (
    <Panel title={group ? <Bidi>{group.entity_name}</Bidi> : "No group selected"} subtitle={group ? group.label || "(no label)" : null} actions={back}>
      <PanelState empty={!group} emptyText="Pick a group in the list">
        {group && (
          <div className="space-y-3 p-4">
            <p className="text-xs text-slate-500">{groupPeopleText(group, minSupporters)}</p>
            {heldBack(group) && (
              <p className="note note-warning text-xs">Nothing in this group is released now: your marks keep its claims withheld. Choose “Released” on a claim to release it again.</p>
            )}
            <ul className="space-y-2">
              {group.claims.map((claim) => (
                <ClaimCard
                  key={claim.short_id}
                  claim={claim}
                  action={<ChoiceSwitch claim={claim} saving={saving} onChoose={choose} />}
                  state={
                    <p className={`text-xs ${changed.has(claim.short_id) ? "font-medium text-slate-800" : "text-slate-600"}`}>
                      {changed.has(claim.short_id) && <span className="badge badge-sky me-1">Changed by your last choice</span>}
                      {choiceText(claim, minSupporters)}
                    </p>
                  }
                  supports={supports[claim.short_id]}
                  config={config}
                  note={releasedByGroupText(claim, group, minSupporters)}
                />
              ))}
            </ul>
            <p className="text-xs text-slate-500">
              Released: the pages may use the claim. The check releases a claim when the claims of its group are backed by at least {minSupporters} different
              people; where it would not, “Released” releases it by hand. Withheld: you keep it off every page, and it no longer backs the other claims of its
              group.
            </p>
          </div>
        )}
      </PanelState>
    </Panel>
  );
}

// The row "Released by you" of the Released view: the claims the owner released by hand.
export function HandReleases({ claims, minSupporters, saving, onRelease, back, supports, config }) {
  return (
    <Panel title="Released by you" subtitle="Claims the rule withholds that you released by hand: the pages may use them" actions={back}>
      <PanelState empty={claims.length === 0} emptyText="You released no claim by hand. Release one in the “Still withheld” view.">
        <ul className="space-y-2 p-4">
          {claims.map((claim) => (
            <ClaimCard
              key={claim.short_id}
              claim={claim}
              action={<ReleaseButton claim={claim} published={publishedNow(claim)} saving={saving} onRelease={onRelease} />}
              supports={supports[claim.short_id]}
              config={config}
            >
              <GroupPartners claim={claim} minSupporters={minSupporters} supports={supports} config={config} />
            </ClaimCard>
          ))}
        </ul>
      </PanelState>
    </Panel>
  );
}

function StateNote({ claim, minSupporters }) {
  switch (claimState(claim)) {
    case "by_you":
      return <p className="note note-success">You released it by hand: the pages may use it.</p>;
    case "released":
      return <p className="note note-success">{checkReleaseText(claim.groups, minSupporters)}</p>;
    default:
      return <p className="note note-warning">{whyText(claim.why, minSupporters, claim.groups)}</p>;
  }
}

/** `onReview(groupKey)`: opens a group of the claim on its screen in the Released view (absent:
 * no "Review this group"). */
export function ClaimDetail({ claim, minSupporters, saving, onKeep, onRelease, onReview, releaseKey, back, supports, config }) {
  return (
    <Panel title="Withheld claim" actions={back}>
      <PanelState empty={!claim} emptyText="Pick a claim in the list">
        {claim && (
          <div className="space-y-4 p-4 text-sm">
            <Bidi as="p" className="leading-relaxed text-slate-900">
              {claim.text}
            </Bidi>
            <ClaimFacts claim={claim} />
            <EntityNames claim={claim} />
            <StateNote claim={claim} minSupporters={minSupporters} />
            {piecesNote(claim) && <p className="text-xs text-slate-600">{piecesNote(claim)}</p>}
            <div className="flex flex-wrap items-center gap-4">
              <ReleaseButton claim={claim} published={!claim.withheld} saving={saving} onRelease={onRelease} keyName={releaseKey} />
              {claim.kept && <KeepSwitch claim={claim} saving={saving} onKeep={onKeep} />}
              <ConversationLink claim={claim} id={CONVERSATION_LINK_ID} />
            </div>
            <ClaimSupports key={claim.short_id} claim={claim} supports={supports[claim.short_id]} config={config} />
            <GroupPartners key={`groups-${claim.short_id}`} claim={claim} minSupporters={minSupporters} supports={supports} config={config} onReview={onReview} />
          </div>
        )}
      </PanelState>
    </Panel>
  );
}
