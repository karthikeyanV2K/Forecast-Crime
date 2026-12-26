import assert from "node:assert/strict";
import { test } from "node:test";
import { createWorker } from "./worker.mjs";

const SITE = "https://forecast-crime.mr-v2k.workers.dev";
const env = { ASSETS: { fetch: () => new Response("frontend") } };

test("serves frontend assets and SPA navigation without calling Render", async () => {
  const worker = createWorker(() => { throw new Error("unexpected backend request"); });
  for (const path of ["/", "/assets/index.js", "/dashboard", "/hourly", "/hourly/"]) {
    const res = await worker.fetch(new Request(SITE + path), env);
    assert.equal(await res.text(), "frontend");
  }
});

test("proxies map and API routes to the fixed Render origin", async () => {
  for (const path of ["/api/health?x=1", "/api/export/csv", "/world.svg"]) {
    const worker = createWorker(async (target, init) => {
      assert.equal(target.href, "https://forecast-crime.onrender.com" + path);
      assert.equal(init.method, "GET");
      assert.equal(init.headers.has("authorization"), false);
      assert.equal(init.headers.has("cookie"), false);
      assert.equal(init.redirect, "manual");
      return new Response("backend", { headers: { "set-cookie": "private=1" } });
    });
    const res = await worker.fetch(new Request(SITE + path, { headers: { cookie: "example=1" } }), env);
    assert.equal(await res.text(), "backend");
    assert.equal(res.headers.get("cache-control"), "no-store");
    assert.equal(res.headers.has("set-cookie"), false);
  }
});

test("public API denies all mutation requests even with caller authorization", async () => {
  const worker = createWorker(() => { throw new Error("must not reach backend"); });
  for(const path of ["/api/forecast","/api/incidents/add","/api/incidents/upload","/api/incidents/clear","/api/hourly/refresh","/api/model/retrain"]) {
    for(const method of ["POST","PUT","PATCH","DELETE"]) {
      const response = await worker.fetch(new Request(SITE+path,{method,headers:{authorization:"Bearer fixture-only"}}),env);
      assert.equal(response.status,405);
    }
  }
});

test("rewrites internal redirects and rejects external redirects", async () => {
  const internal = createWorker(async () => new Response(null, { status: 307,
    headers: { location: "https://forecast-crime.onrender.com/api/health" } }));
  assert.equal((await internal.fetch(new Request(SITE + "/api/health/"), env)).headers.get("location"), "/api/health");
  const external = createWorker(async () => new Response(null, { status: 307,
    headers: { location: "https://example.com/api/health" } }));
  assert.equal((await external.fetch(new Request(SITE + "/api/health"), env)).status, 502);
});

test("returns a controlled error when Render is unavailable", async () => {
  const worker = createWorker(async () => { throw new Error("unavailable"); });
  const response = await worker.fetch(new Request(SITE + "/api/health"), env);
  assert.equal(response.status, 502);
  assert.deepEqual(await response.json(), { error: "Forecast backend temporarily unavailable" });
});

test("cron signs only the fixed Render schedule route; no public invocation", async () => {
  const { createHmac } = await import("node:crypto");
  const secret = "fixture".repeat(6);
  const at = Date.parse("2026-12-19T01:07:00Z");
  let calls = 0;
  const worker = createWorker(async (target, init) => {
    calls++;
    const scope = target.searchParams.get("scope");
    assert.equal(target.href, "https://forecast-crime.onrender.com/api/internal/forecast-refresh?scope=" + scope);
    assert.equal(init.method, "POST");
    assert.equal(init.redirect, "manual");
    const stamp = init.headers["x-forecast-scheduled-at"];
    assert.equal(init.headers.authorization, "Forecast-Schedule " + createHmac("sha256", secret)
      .update(`forecast-cron-v1\n${stamp}\n${scope}`).digest("hex"));
    assert.notEqual(init.headers.authorization.includes(secret), true);
    assert.equal(scope, calls === 1 ? "all" : "cities");
    return new Response(null, { status: calls === 1 ? 202 : 409 });
  });
  assert.equal((await worker.fetch(new Request(SITE + "/api/internal/forecast-refresh", { method: "POST" }), env)).status, 404);
  await assert.rejects(worker.scheduled({ scheduledTime: at }, env), /not configured/);
  await worker.scheduled({ scheduledTime: at }, { FORECAST_STORAGE_TOKEN: secret });
  await worker.scheduled({ scheduledTime: at + 3600000 }, { FORECAST_STORAGE_TOKEN: secret });
  assert.equal(calls, 2);
  const failure = createWorker(async () => new Response(null, { status: 503 }));
  await assert.rejects(failure.scheduled({scheduledTime: at}, {FORECAST_STORAGE_TOKEN: secret}), /503/);
});

test("legacy hourly bookmarks serve the built index, never old Render HTML", async () => {
  const worker = createWorker(() => { throw new Error("unexpected Render access"); });
  const assets = { ASSETS: { fetch: request => {
    assert.equal(new URL(request.url).pathname, "/");
    return new Response("<html>Forecast-Crime</html>");
  }}};
  for (const path of ["/hourly", "/hourly/"]) {
    assert.match(await (await worker.fetch(new Request(SITE + path), assets)).text(), /Forecast-Crime/);
  }
  assert.equal((await worker.fetch(new Request(SITE + "/hourly", {method:"POST"}),assets)).status,405);
});

test("historical research evidence remains readable without Render or D1", async () => {
  const worker = createWorker(() => { throw new Error("unexpected Render request"); });
  const url = SITE + "/api/history-validation";
  const { default: expected } = await import("../data/history-validation.json", { with: { type: "json" } });
  const response = await worker.fetch(new Request(url), {});
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), expected);
  assert.equal(expected.state, "retrospective_only");
  assert.equal(await (await worker.fetch(new Request(url, {method:"HEAD"}), {})).text(), "");
  for (const method of ["POST", "PUT", "PATCH", "DELETE"]) {
    assert.equal((await worker.fetch(new Request(url, {method}), {})).status, 405);
  }
});
