import { Bidi, UpdateBadges } from "@shell";
import { removedText, UPDATE_BADGES } from "./review.js";

/** One row of the list (its section says where it stands): the claim's text, what was removed,
 * and whether the last update brought it. */
export function ClaimRow({ claim }) {
  return (
    <span className="flex flex-col gap-0.5">
      <Bidi as="span" className="line-clamp-2 text-slate-800">
        {claim.text}
      </Bidi>
      <span className="text-xs text-slate-500">{removedText(claim.redaction_counts)}</span>
      <UpdateBadges item={claim} labels={UPDATE_BADGES} />
    </span>
  );
}
