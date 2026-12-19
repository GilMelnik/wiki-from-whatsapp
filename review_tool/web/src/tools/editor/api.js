import { createApi } from "@shell";
import { TOOL_ID } from "./editor.js";

// The Editor's endpoints, under /api/editor.
export const api = createApi(TOOL_ID);
