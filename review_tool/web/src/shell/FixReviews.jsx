import { Accounting, AccountingLine } from "./Accounting.jsx";
import { VERSION_ADDED_CLASS, VERSION_DELETED_CLASS } from "./changeClasses.js";
import { formatCount } from "./format.js";
import { VERSION_LOOKS } from "./Markdown.jsx";
import { fixDrawing, PROPOSED } from "./proposals.js";
import { NumbersWarning, Passage, ProposedEdit } from "./ProposalsPanel.jsx";
import { ACCEPT_VERSION, namesText, reviewerName, suggestionGroups, VERDICTS, versionDifferences } from "./reviews.js";

// The reviews of one proposal, under the model's change (GET <route>/page `reviews`; a kind
// adds this as its `FixExtra`: the Outline's fixes and refined sections, the Proofreading
// tool's language edits): a row per review (who, a verdict chip, the note), then each version
// a reviewer proposed, once with every reviewer who proposed it, drawn in the proposal's own
// paragraph view OVER THE MODEL'S CHANGE (`against_model`): the model's change in its own
// green and red, what the version changes in it in violet, a line at the box's top saying so.
// When the model's own change cannot be drawn on the page, the version is drawn against the
// page alone (all it puts in violet) and a line says so. A version whose text is the model's
// says that its difference is in the claim lines; a claim line the model's fix does not have
// is violet with a badge, and the model's lines the version drops follow, struck through in
// violet. A language edit's version that fits and whose numbers stand in another order shows the warning
// about numbers. A version that fits the page now has "Accept this version" (the proposal is
// accepted as the reviewer wrote it; undo gives back the model's); one that does not says why
// it cannot be accepted (it does not fit the page as it is now, or brings new problems). A
// decided proposal's versions are shown as they were proposed. A proposal accepted in a
// reviewer's version says whose, and shows the model's own edits. A claim whose text the page
// gives (`page.claims`, a page of refined sections) shows that text. `noun`: what a proposal
// is called ("fix", "edit").

function ReviewRow({ review }) {
  const verdict = VERDICTS[review.verdict] ?? { label: review.verdict, badge: "badge-slate" };
  return (
    <li className="space-y-1">
      <p className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{reviewerName(review.by)}</span>
        <span className={`badge ${verdict.badge}`}>{verdict.label}</span>
      </p>
      <p dir="ltr" className="text-slate-700">
        {review.note}
      </p>
    </li>
  );
}

/** A version's claim lines against the model's (reviews.versionDifferences); `claims`: the
 *  claims' texts by short id, when the page gives them. */
function VersionAccounting({ differences, claims }) {
  return (
    <>
      {differences.lines.length > 0 && (
        <ul className="space-y-1 text-xs text-slate-600">
          {differences.lines.map((line, index) => (
            <li key={index} className={line.differs ? "text-violet-700" : ""}>
              <AccountingLine line={line} claims={claims} />
              {line.differs && <span className="badge badge-violet ms-1">differs from the model's</span>}
            </li>
          ))}
        </ul>
      )}
      {differences.dropped.length > 0 && (
        <div className="space-y-1 text-xs">
          <p className="font-medium text-slate-600">The model's lines this version drops:</p>
          <ul className="space-y-1">
            {differences.dropped.map((line, index) => (
              <li key={index} className={VERSION_DELETED_CLASS}>
                <AccountingLine line={line} claims={claims} />
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  );
}

function Version({ group, fix, page, busy, send, titles, marks, noun }) {
  const { suggestion } = group;
  const proposed = fix.status === PROPOSED;
  const drawing = fixDrawing({ ...suggestion, status: fix.status });
  const drawn = drawing.passages.length + drawing.edits.length > 0;
  const differences = proposed ? versionDifferences(fix, suggestion) : null;
  const overModel = proposed && suggestion.against_model === true;
  const accept = () => send(ACCEPT_VERSION, { page_id: page.page_id, fix_id: fix.id, by: group.by[0], digest: page.digest }, fix.id);
  return (
    <div className="space-y-2 rounded border-s-4 border-violet-400 bg-violet-50 p-2">
      <p className="flex flex-wrap items-center gap-2">
        <span className="font-medium">Version of {namesText(group.by)}</span>
        {proposed && suggestion.acceptable && (
          <button type="button" className="btn btn-sm btn-primary ms-auto" disabled={busy} onClick={accept}>
            Accept this version
          </button>
        )}
      </p>
      {differences?.sameText && (
        <p className="text-xs text-slate-600">
          {differences.claimsDiffer ? `Same text as the model's ${noun}. The difference is in the claim lines below.` : `Same text and claim lines as the model's ${noun}.`}
        </p>
      )}
      {overModel && !differences.sameText && drawing.passages.length > 0 && <p className="text-xs text-slate-600">Green and red: as the model's {noun}. Violet: what this version changes in it.</p>}
      {proposed && suggestion.against_model === false && drawn && (
        <p className="text-xs text-slate-600">The model's own {noun} cannot be drawn on the page as it stands, so this version is compared with the page only.</p>
      )}
      {suggestion.why && (
        <p dir="ltr" className="text-slate-700">
          {suggestion.why}
        </p>
      )}
      {proposed && !suggestion.acceptable && (
        <p className="note note-danger" dir="auto">
          This version cannot be accepted: {suggestion.problem}
        </p>
      )}
      {proposed && suggestion.acceptable && suggestion.warning && <NumbersWarning warning={suggestion.warning} />}
      {drawing.passages.map((passage, index) => (
        <Passage key={index} passage={passage} titles={titles} marks={marks} looks={overModel ? undefined : VERSION_LOOKS} />
      ))}
      {drawing.edits.map((edit, index) => (
        <ProposedEdit key={index} edit={edit} titles={titles} marks={marks} addedClass={VERSION_ADDED_CLASS} />
      ))}
      {differences ? <VersionAccounting differences={differences} claims={page.claims ?? null} /> : <Accounting fix={suggestion} claims={page.claims ?? null} />}
    </div>
  );
}

/** The model's own edits of a proposal accepted in a reviewer's version. */
function ModelVersion({ fix, titles, marks }) {
  if (!fix.model) return null;
  const edits = fixDrawing({ ...fix.model, status: fix.status }).edits;
  return (
    <div className="space-y-2">
      <p className="text-xs text-slate-500">
        Accepted in the version of {namesText(fix.accepted_from ?? [])}. The model proposed:
      </p>
      {edits.map((edit, index) => (
        <ProposedEdit key={index} edit={edit} titles={titles} marks={marks} />
      ))}
    </div>
  );
}

/** The reviews of `fix` (an entry of GET <route>/page `fixes`, on `page`); `send(route, body,
 *  fixId)`: a decision through the panel. */
export function FixReviews({ fix, page, busy, send, titles, marks, noun = "fix" }) {
  const reviews = fix.reviews ?? { shown: [], stale: 0 };
  const groups = suggestionGroups(fix);
  return (
    <section className="space-y-3 border-t border-slate-200 pt-3" aria-label="Reviews">
      <ModelVersion fix={fix} titles={titles} marks={marks} />
      <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-500">Reviews</h4>
      {reviews.shown.length === 0 && <p className="text-slate-500">No review yet.</p>}
      {reviews.shown.length > 0 && (
        <ul className="space-y-2">
          {reviews.shown.map((review) => (
            <ReviewRow key={review.by} review={review} />
          ))}
        </ul>
      )}
      {groups.map((group) => (
        <Version key={group.key} group={group} fix={fix} page={page} busy={busy} send={send} titles={titles} marks={marks} noun={noun} />
      ))}
      {reviews.stale > 0 && (
        <p className="text-xs text-slate-500">
          {formatCount(reviews.stale)} {reviews.stale === 1 ? "review is" : "reviews are"} for an earlier version of this {noun}.
        </p>
      )}
    </section>
  );
}
