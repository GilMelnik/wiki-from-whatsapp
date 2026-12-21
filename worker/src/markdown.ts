/**
 * Plain text of a page body for indexing and snippets. Wiki links ([[page_id|text]],
 * [[label:id|text]]) keep their display text (or the id), markdown links keep their text,
 * month-and-year tags ([5/2024], [5/2024–2/2026]: when members reported a statement, not its
 * words), footnote references ([^g-1a2b], left only inside code) and URLs disappear, admonition
 * headers keep their title. The tags go before the markdown links are read, so a tag right
 * before a parenthesis is no link.
 * Not a markdown renderer: punctuation left behind is ignored by the tokenizer.
 */
import { dateTagForms } from "./settings";

/** A tag in one of the forms of config.json: each {…year} of the form four digits, any other field one or two. */
const tagPattern = (form: string): string =>
  form
    .replace(/[.*+?^$()|[\]\\/]/g, "\\$&")
    .replace(/\{(\w+)\}/g, (_m, field: string) => (field.endsWith("year") ? "\\d{4}" : "\\d{1,2}"));

const WIKI_LINK = /\[\[(?:label:)?([\w\-./]+)(?:\|((?:[^\]\n]|\](?!\]))*))?\]\]/g;
const MD_IMAGE = /!\[([^\]\n]*)\]\([^)\n]*\)/g;
const MD_LINK = /\[([^\]\n]+)\]\([^)\n]*\)/g;
const DATE_TAG = new RegExp(dateTagForms.map(tagPattern).join("|"), "g");
const FOOTNOTE_REF = /\[\^[^\]\n]+\](?!:)/g;
const FOOTNOTE_DEF = /^\[\^[^\]\n]+\]:\s*/gm;
const ADMONITION = /^\s*(?:!!!|\?\?\?\+?)\s*\w+(?:\s+"([^"\n]*)")?\s*$/gm;
const URL = /https?:\/\/\S+/g;
const MARKUP = /[#*_`>|~]+/g;
const SPACES = /[ \t]+/g;

export function toPlainText(markdown: string): string {
  return markdown
    .replace(WIKI_LINK, (_m, id: string, text: string | undefined) => text || id)
    .replace(DATE_TAG, " ")
    .replace(MD_IMAGE, "$1")
    .replace(MD_LINK, "$1")
    .replace(FOOTNOTE_DEF, "")
    .replace(FOOTNOTE_REF, "")
    .replace(ADMONITION, (_m, title: string | undefined) => title ?? "")
    .replace(URL, "")
    .replace(MARKUP, " ")
    .replace(SPACES, " ");
}
