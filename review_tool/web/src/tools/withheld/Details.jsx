import { Bidi, Panel, PanelState } from "@shell";
import { ClaimCard, ClaimFacts, ConversationLink, EntityNames, GroupPartners, KeepSwitch, ReleaseButton } from "./ClaimCard.jsx";
import { ClaimSupports } from "./Supports.jsx";
import { checkReleaseText, claimState, CONVERSATION_LINK_ID, groupPeopleText, piecesNote, releasedByGroupText, whyText } from "./withheld.js";

// The main column. Released: the selected entity's groups, each with the English label the
// model gave the complaint they share and its claims; or the claims the owner released by
// hand. Still withheld: the selected claim, the entities it names, why nothing releases it,
// and the owner's "Release" (or, once released, "Withhold again"). Every claim shows what supports
// it (`supports`: short id -> GET /supports answer; `config`: the page's numbers). A claim shown
// on its own (the selected claim; a claim released by hand, or withheld in no released group)
// also shows the other claims of its groups with what supports them ("Grouped with"), and a card
// the check releases through its group says so by its own supports. `back`: a phone's way back
// to the list, in the panel's header.

export function EntityGroups({ entity, minSupporters, saving, onKeep, back, supports, config }) {
  return (
    <Panel title={entity ? <Bidi>{entity.entity_name}</Bidi> : "No entity selected"} subtitle="The groups the check found: claims that make the same complaint" actions={back}>
      <PanelState empty={!entity} emptyText="Pick an entity in the list">
        {entity && (
          <div className="space-y-6 p-4">
            {entity.groups.map((group) => (
              <section key={group.claims.map((claim) => claim.short_id).join(" ")} className="space-y-2">
                <h3 className="section-title">{group.label || "(no label)"}</h3>
                <p className="text-xs text-slate-500">{groupPeopleText(group, minSupporters)}</p>
                <ul className="space-y-2">
                  {group.claims.map((claim) => (
                    <ClaimCard
                      key={claim.short_id}
                      claim={claim}
                      saving={saving}
                      onKeep={onKeep}
                      supports={supports[claim.short_id]}
                      config={config}
                      note={releasedByGroupText(claim, group, minSupporters)}
                    />
                  ))}
                </ul>
              </section>
            ))}
            <p className="text-xs text-slate-500">
              A claim is released when the claims of its group are backed by at least {minSupporters} different people. “Keep withheld” keeps it off every
              page, and it no longer backs the other claims of its group.
            </p>
          </div>
        )}
      </PanelState>
    </Panel>
  );
}

// The claims of one row of the Released view that is no entity: the ones you released by hand,
// or (under "Changed by the last update") the ones it changed that stay withheld in no group.
const CLAIM_ROWS = {
  by_you: {
    title: "Released by you",
    subtitle: "Claims the rule withholds that you released by hand: the pages may use them",
    emptyText: "You released no claim by hand. Release one in the “Still withheld” view.",
  },
  elsewhere: {
    title: "Withheld, in no released group",
    subtitle: "Claims the last update brought or withheld again that the check does not release",
    emptyText: "Every claim the last update changed is in a released group.",
  },
};

export function ClaimsOfRow({ kind, claims, minSupporters, saving, onRelease, back, supports, config }) {
  const { title, subtitle, emptyText } = CLAIM_ROWS[kind];
  return (
    <Panel title={title} subtitle={subtitle} actions={back}>
      <PanelState empty={claims.length === 0} emptyText={emptyText}>
        <ul className="space-y-2 p-4">
          {claims.map((claim) => (
            <ClaimCard key={claim.short_id} claim={claim} saving={saving} onRelease={onRelease} supports={supports[claim.short_id]} config={config}>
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

export function ClaimDetail({ claim, minSupporters, saving, onKeep, onRelease, releaseKey, back, supports, config }) {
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
            <GroupPartners key={`groups-${claim.short_id}`} claim={claim} minSupporters={minSupporters} supports={supports} config={config} />
          </div>
        )}
      </PanelState>
    </Panel>
  );
}
