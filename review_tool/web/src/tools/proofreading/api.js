import { createApi } from "@shell";
import { TOOL_ID } from "./proofreading.js";

// The Proofreading tool's endpoints, under /api/proofreading.
export const api = createApi(TOOL_ID);
