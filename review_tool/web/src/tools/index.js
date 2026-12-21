// Every tool the web app knows, in the order the header shows them. To add a tool: create
// `src/tools/<id>/index.jsx` (default export `{ id, title, Component }`, `id` equal to the
// Python `ToolSpec.name`; optional `quietStale`: artifact keys whose stale notice the tool
// words itself) and add one import line here.

import claims from "./claims/index.jsx";
import editor from "./editor/index.jsx";
import entities from "./entities/index.jsx";
import outline from "./outline/index.jsx";
import pii from "./pii/index.jsx";
import plan from "./plan/index.jsx";
import proofreading from "./proofreading/index.jsx";
import status from "./status/index.jsx";
import tagged from "./tagged/index.jsx";
import threads from "./threads/index.jsx";
import withheld from "./withheld/index.jsx";

export const TOOLS = [status, threads, tagged, pii, entities, plan, withheld, outline, proofreading, editor, claims];
