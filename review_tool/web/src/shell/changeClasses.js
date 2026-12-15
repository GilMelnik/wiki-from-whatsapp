// How an added and a removed piece of text look in every tool that shows a change (the plan's
// proposed changes, the outline's moves): bold green, red struck through. Never colour alone:
// the bold and the strike-through carry the meaning too, in both themes. A reviewer's version
// of a fix puts its words in bold violet, underlined, so it never reads as the model's.

export const ADDED_CLASS = "font-bold text-emerald-700 no-underline";
export const DELETED_CLASS = "text-rose-700 line-through decoration-2";
export const VERSION_ADDED_CLASS = "font-bold text-violet-700 underline decoration-violet-400 decoration-2 underline-offset-4";
