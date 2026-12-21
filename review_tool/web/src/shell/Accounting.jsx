import { accountingLines } from "./proposals.js";
import { Bidi, Ltr } from "./text.jsx";

// A proposal's claim accounting (proposals.accountingLines): the claims a fix joins to a point,
// the new points it makes, the claims it leaves out. A claim is shown by its short id; when the
// page gives the claims' own texts (`claims`: {short id: text}, a page of refined sections), a
// claim left out shows its text in Hebrew first, its id small, the reason and the model's words
// on it (`why`), so the owner can judge it without looking it up.

/** A left-out claim whose text the page gives: the text, then the id, the reason and why. */
function LeftOutClaim({ line, text }) {
  return (
    <span className="block space-y-0.5">
      <Bidi as="span" className="block text-sm text-slate-800">
        {text}
      </Bidi>
      <span className="block">
        Left out: {line.reason} · <Ltr className="text-slate-500">{line.claim}</Ltr>
      </span>
      {line.why && (
        <span dir="auto" className="block text-slate-600">
          {line.why}
        </span>
      )}
    </span>
  );
}

/** One line of a fix's claim accounting (proposals.accountingLines), in words; `claims`: the
 *  claims' texts by short id, when the page gives them. */
export function AccountingLine({ line, claims = null }) {
  if (line.kind === "join") {
    return (
      <>
        Claim <Ltr className="font-mono">{line.claim}</Ltr> joins the point of <Ltr className="font-mono">{line.to}</Ltr>
      </>
    );
  }
  if (line.kind === "point") {
    return (
      <>
        New point ({line.pointKind}): <Bidi className="text-sm text-slate-800">{line.statement}</Bidi> · claims{" "}
        {line.claims.map((claim) => (
          <Ltr key={claim} className="me-1 font-mono">
            {claim}
          </Ltr>
        ))}
      </>
    );
  }
  const text = claims?.[line.claim];
  if (text) return <LeftOutClaim line={line} text={text} />;
  return (
    <>
      Claim <Ltr className="font-mono">{line.claim}</Ltr> is left out: {line.reason}
      {line.why && <span dir="auto"> ({line.why})</span>}
    </>
  );
}

/** A proposal's claim accounting as a list (nothing when it has none); `title`: a line above
 *  it; `claims`: the claims' texts by short id, when the page gives them. */
export function Accounting({ fix, claims = null, title = null }) {
  const lines = accountingLines(fix);
  if (!lines.length) return null;
  return (
    <div className="space-y-1 text-xs text-slate-600">
      {title && <p className="font-medium text-slate-500">{title}</p>}
      <ul className={claims ? "space-y-2" : "space-y-1"}>
        {lines.map((line, index) => (
          <li key={index}>
            <AccountingLine line={line} claims={claims} />
          </li>
        ))}
      </ul>
    </div>
  );
}
