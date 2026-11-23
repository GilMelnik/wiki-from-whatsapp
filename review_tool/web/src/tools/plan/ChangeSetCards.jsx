import { Bidi, Ltr, titleOf } from "@shell";
import { ADDED_CLASS, categoryKind, DELETED_CLASS, FIELD_LABELS, placeText } from "./changeSets.js";
import { listDiff, wordDiff } from "./wordDiff.js";

// The cards of a proposed change: one per page, category or label whose text, place or
// existence the change alters. Each field is compared word by word: deleted words struck
// through in red, added words bold in green, unchanged words plain (the strike-through and the
// bold carry the meaning too, for anyone who does not see the colours). A new item is all
// green, a removed one all red and struck through; a merged one says where it now leads.

const STATUS = {
  new: { text: "New", badge: "badge-emerald", border: "border-emerald-300" },
  removed: { text: "Removed", badge: "badge-rose", border: "border-rose-300" },
  changed: { text: "Changed", badge: "badge-sky", border: "border-slate-200" },
};
const FIELDS = { page: ["title_he", "description", "scope"], category: ["title_he", "description"], label: ["title_he", "description", "kind"] };

function Segment({ segment }) {
  if (segment.type === "add") return <ins className={ADDED_CLASS}>{segment.text}</ins>;
  if (segment.type === "del") return <del className={DELETED_CLASS}>{segment.text}</del>;
  return <span>{segment.text}</span>;
}

/** Two texts word by word (`before` null: all added; `after` null: all deleted). */
export function DiffText({ before, after, as = "p", className = "" }) {
  let segments = wordDiff(before ?? "", after ?? "");
  if (before === null || before === undefined) segments = [{ type: "add", text: after ?? "" }];
  else if (after === null || after === undefined) segments = [{ type: "del", text: before }];
  return (
    <Bidi as={as} text={after ?? before} className={`whitespace-pre-line leading-relaxed ${className}`}>
      {segments.map((segment, index) => (
        <Segment key={index} segment={segment} />
      ))}
    </Bidi>
  );
}

function AliasList({ language, before, after }) {
  const items = listDiff(before, after);
  if (items.length === 0) return null;
  return (
    <p className="flex flex-wrap items-center gap-1">
      <span className="text-xs text-slate-500">{language === "he" ? "Hebrew:" : "English:"}</span>
      {items.map((item) => (
        <Bidi key={`${item.type}:${item.text}`} className="rounded border border-slate-200 px-1.5">
          <Segment segment={item} />
        </Bidi>
      ))}
    </p>
  );
}

function Field({ label, changed, children }) {
  return (
    <div>
      <p className="text-xs text-slate-500">
        {label}
        {changed && <span className="ms-1 font-semibold">· changes</span>}
      </p>
      {children}
    </div>
  );
}

function Place({ card }) {
  const moved = card.changed.includes("place");
  if (card.status === "new") return <p className="text-xs text-slate-500">In {placeText(card.place_after)}</p>;
  if (moved) {
    return (
      <p className="text-xs">
        <span className="text-slate-500">Moves from </span>
        <del className={DELETED_CLASS}>{placeText(card.place_before)}</del>
        <span className="text-slate-500"> to </span>
        <ins className={ADDED_CLASS}>{placeText(card.place_after)}</ins>
      </p>
    );
  }
  return <p className="text-xs text-slate-500">In {placeText(card.place_before)}</p>;
}

/** One page, category or label (`kind`) as the change leaves it. */
export function ItemCard({ card, kind, overview, onSelect }) {
  const status = STATUS[card.status];
  const live = card.status !== "new" && titleOf(overview, card.id) !== card.id;
  const label = kind === "category" ? categoryKind(card) : kind === "page" ? "Page" : "Label";
  return (
    <article className={`card space-y-2 ${status.border}`}>
      <header className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-semibold text-slate-600">{label}</span>
        <span className={`badge ${status.badge}`}>{status.text}</span>
        <Ltr className="text-xs text-slate-500">{card.id}</Ltr>
        {card.redirect && (
          <span className="text-xs">
            Merged into “<Bidi>{titleOf(overview, card.redirect)}</Bidi>”: its links and claims follow it there.
          </span>
        )}
        {live && (
          <button type="button" className="btn btn-sm btn-quiet ms-auto" onClick={() => onSelect(card.id)}>
            Open it in the plan
          </button>
        )}
      </header>
      {kind !== "label" && <Place card={card} />}
      {FIELDS[kind].map((name) => (
        <Field key={name} label={FIELD_LABELS[name]} changed={card.changed.includes(name)}>
          <DiffText before={card.before?.[name]} after={card.after?.[name]} className={name === "title_he" ? "font-medium" : ""} />
        </Field>
      ))}
      {kind === "page" && (
        <Field label={FIELD_LABELS.aliases} changed={card.changed.includes("aliases")}>
          <AliasList language="he" before={card.before?.aliases.he} after={card.after?.aliases.he} />
          <AliasList language="en" before={card.before?.aliases.en} after={card.after?.aliases.en} />
        </Field>
      )}
    </article>
  );
}

/** A heading and its cards (nothing when there are none). */
export function CardSection({ title, note, cards, kind, overview, onSelect }) {
  if (!cards?.length) return null;
  return (
    <section>
      <h3 className="section-title">{title}</h3>
      {note && <p className="mb-2 text-xs text-slate-500">{note}</p>}
      <div className="space-y-3">
        {cards.map((card) => (
          <ItemCard key={card.id} card={card} kind={kind} overview={overview} onSelect={onSelect} />
        ))}
      </div>
    </section>
  );
}
