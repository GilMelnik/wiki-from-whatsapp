/** Typed view of the `mcp` and `site` sections of the project's `config.json`. */
import config from "../../config.json";

export type SearchField =
  | "title"
  | "aliases"
  | "entities"
  | "questions"
  | "summary"
  | "description"
  | "labels"
  | "body";

export type MatchKind = "exact" | "text_prefix" | "wildcard" | "query_prefix";

export interface SearchSettings {
  default_limit: number;
  max_limit: number;
  snippet_chars: number;
  min_stem_length: number;
  min_wildcard_length: number;
  hebrew_prefixes: string[];
  field_weights: Record<SearchField, number>;
  match_weights: Record<MatchKind, number>;
}

export interface McpSettings {
  route: string;
  index_file: string;
  index_version: number;
  search_file: string;
  search_version: number;
  assets_origin: string;
  allowed_origin_hostnames: string[];
  server: { name: string; title: string; version: string; instructions: string };
  search: SearchSettings;
}

export const mcpSettings: McpSettings = config.mcp as McpSettings;
export const siteUrl: string = config.site.url;
/** The forms of the month-and-year tags in a page's text (`[5/2024]`, `[5/2024–2/2026]`). */
export const dateTagForms: string[] = [config.site.agent_markdown.date_tag, config.site.agent_markdown.date_span_tag];
/** What the tags say, the line the markdown twins of the wiki pages carry in their header. */
export const datesLine: string = config.site.agent_markdown.dates_line;
