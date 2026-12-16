// How an added and a removed piece of text look in every tool that shows a change (the plan's
// proposed changes, the outline's moves): bold green, red struck through. Never colour alone:
// the bold and the strike-through carry the meaning too, in both themes. A reviewer's version
// of a fix draws what it changes in the model's version in violet, each look apart from the
// model's by more than its colour: what it puts in bold and underlined; what it leaves out (the
// model's words or the page's) struck through with a dashed line (the words stay readable); the page's words the model
// takes out and it keeps underlined with a wavy line, at normal weight (a link is underlined in
// dots).

export const ADDED_CLASS = "font-bold text-emerald-700 no-underline";
export const DELETED_CLASS = "text-rose-700 line-through decoration-2";
export const VERSION_ADDED_CLASS = "font-bold text-violet-700 underline decoration-violet-400 decoration-2 underline-offset-4";
export const VERSION_DELETED_CLASS = "text-violet-700 line-through decoration-dashed decoration-violet-500 decoration-2";
export const VERSION_KEPT_CLASS = "text-violet-700 underline decoration-wavy decoration-violet-500 underline-offset-4";
