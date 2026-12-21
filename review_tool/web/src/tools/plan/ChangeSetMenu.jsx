import { useMemo, useState } from "react";
import { ADDED_CLASS, Bidi, DELETED_CLASS, quote } from "@shell";
import { affectedStages, visibleRows } from "./changeSets.js";

// The wiki's navigation before the change (now, or after the earlier pending changes) next to
// how the change leaves it. The stages the change
// touches are open, the others folded (a switch shows the whole menu). A new row is bold and
// green with "new", a removed one red and struck through with "removed"; a moved, renamed or
// reordered row says so, and where it came from (or, on the "now" side, where it goes).

const INDENT_REM = 1;

function Note({ children }) {
  return <span className="badge badge-amber">{children}</span>;
}

function where(title) {
  return title === null ? "the top level" : quote(title);
}

function Title({ row, after }) {
  if (row.status === "new") return <ins className={ADDED_CLASS}>{row.title_he}</ins>;
  if (row.status === "removed") return <del className={DELETED_CLASS}>{row.title_he}</del>;
  if (row.renamed && after) {
    return (
      <>
        <del className={DELETED_CLASS}>{row.renamed.from}</del> <ins className={ADDED_CLASS}>{row.renamed.to}</ins>
      </>
    );
  }
  return <span className={row.kind === "page" ? "" : "font-semibold text-slate-700"}>{row.title_he}</span>;
}

function MenuRow({ row, after }) {
  return (
    <li className="flex flex-wrap items-center gap-1.5 py-0.5" style={{ paddingInlineStart: `${(row.depth - 1) * INDENT_REM}rem` }} title={row.id}>
      <span aria-hidden className={row.kind === "page" ? "text-emerald-600" : "text-slate-400"}>
        {row.kind === "page" ? "•" : row.folded ? "▸" : "▾"}
      </span>
      <Bidi>
        <Title row={row} after={after} />
      </Bidi>
      {row.status === "new" && <span className="badge badge-emerald">new</span>}
      {row.status === "removed" && <span className="badge badge-rose">removed</span>}
      {row.moved && <Note>{after ? `moved from ${where(row.moved.from)}` : `moves to ${where(row.moved.to)}`}</Note>}
      {row.renamed && !after && <Note>renamed</Note>}
      {row.reordered && !row.moved && <Note>{after ? "new place in the order" : "changes place in the order"}</Note>}
      {row.folded > 0 && <span className="text-xs text-slate-500">({row.folded} rows, unchanged)</span>}
    </li>
  );
}

function Side({ title, rows, after }) {
  return (
    <div className="card min-w-0">
      <h4 className="mb-1 text-xs font-semibold text-slate-600">{title}</h4>
      <ul className="text-sm">
        {rows.map((row) => (
          <MenuRow key={row.id} row={row} after={after} />
        ))}
      </ul>
    </div>
  );
}

/** The menu before and after (`menu` = the server's `diff.menu`; `beforeTitle` names the first side). */
export function ChangeSetMenu({ menu, beforeTitle }) {
  const [all, setAll] = useState(false);
  const open = useMemo(() => affectedStages(menu), [menu]);
  return (
    <section>
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h3 className="section-title mb-0">The menu</h3>
        <label className="flex items-center gap-1.5 text-xs text-slate-600">
          <input type="checkbox" checked={all} onChange={(event) => setAll(event.target.checked)} />
          Show the whole menu
        </label>
      </div>
      {open.size === 0 && <p className="mb-2 text-xs text-slate-500">The menu does not change.</p>}
      <div className="grid gap-3 xl:grid-cols-2">
        <Side title={beforeTitle} rows={visibleRows(menu.before, open, all)} after={false} />
        <Side title="After the change" rows={visibleRows(menu.after, open, all)} after />
      </div>
    </section>
  );
}
