import test from "node:test";
import assert from "node:assert/strict";
import { apiFetch } from "../lib/api.ts";

const API_BASE = process.env.FINSIGHT_API_BASE_URL ?? "http://127.0.0.1:8100";

test("decoded dynamic IDs reach the backend without double encoding", async (context) => {
  const originalFetch = globalThis.fetch;
  const urls = [];
  context.after(() => {
    globalThis.fetch = originalFetch;
  });
  globalThis.fetch = async (input) => {
    urls.push(String(input));
    return new Response("{}", {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  };

  for (const kind of ["news", "event"]) {
    for (const left of "0123456789abcdef") {
      for (const right of "0123456789abcdef") {
        const id = `${kind}:${left}${right}${"a".repeat(22)}`;
        const routeParam = decodeURIComponent(encodeURIComponent(id));
        await apiFetch(`/api/finsight/${kind === "news" ? "news" : "events"}/${routeParam}`);
        assert.equal(
          urls.at(-1),
          `${API_BASE}/api/finsight/${kind === "news" ? "news" : "events"}/${id}`,
        );
        assert.ok(!urls.at(-1).includes("%3A"));
      }
    }
  }
  assert.equal(urls.length, 512);
});
