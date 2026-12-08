import { createApi } from "@shell";
import { TOOL_ID } from "./outline.js";

// The Outline tool's endpoints, under /api/outline.
export const api = createApi(TOOL_ID);
