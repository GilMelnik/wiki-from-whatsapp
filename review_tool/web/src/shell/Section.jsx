// A titled part of a detail view: its title in the section-title style, then its content.
// `spaced` puts space between the children; `flush` drops the title's own margin under it, so
// the spacing alone separates it from what follows.
//
//   <Section title="The claim, as saved" spaced>…</Section>

export function Section({ title, spaced = false, flush = false, children }) {
  return (
    <section className={spaced ? "space-y-2" : undefined}>
      <h3 className={flush ? "section-title mb-0" : "section-title"}>{title}</h3>
      {children}
    </section>
  );
}
