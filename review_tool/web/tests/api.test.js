import assert from "node:assert/strict";
import { afterEach, test } from "node:test";
import { ApiError, createApi, loginUrl } from "../src/shell/api.js";

const realFetch = globalThis.fetch;

function fakePage(pathname, search) {
  const visited = [];
  globalThis.window = { location: { pathname, search, assign: (url) => visited.push(url) } };
  return visited;
}

function answer(status, body) {
  globalThis.fetch = async () => new Response(JSON.stringify(body), { status });
}

afterEach(() => {
  globalThis.fetch = realFetch;
  delete globalThis.window;
});

test("the login page's address returns to the current page", () => {
  assert.equal(loginUrl({ pathname: "/plan", search: "?page=a b&x=1" }), "/login?next=%2Fplan%3Fpage%3Da%20b%26x%3D1");
});

test("a 401 sends the browser to the login page and still fails the call", async () => {
  const visited = fakePage("/pii", "?claim=c-1");
  answer(401, { detail: "Log in first", app: "review_tool" });
  await assert.rejects(createApi("pii").get("/claims"), (error) => error instanceof ApiError && error.status === 401);
  assert.deepEqual(visited, ["/login?next=%2Fpii%3Fclaim%3Dc-1"]);
});

test("other failures stay on the page", async () => {
  const visited = fakePage("/pii", "");
  answer(409, { detail: "Run the step first" });
  await assert.rejects(createApi("pii").get("/claims"), (error) => error.status === 409 && error.message === "Run the step first");
  assert.deepEqual(visited, []);
});
