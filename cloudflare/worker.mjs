import { storageResponse } from "./storage.mjs";
import historyValidation from "../data/history-validation.json" with { type: "json" };

const BACKEND = "https://forecast-crime.onrender.com";
const CRON_PATH = "/api/internal/forecast-refresh";
const encoder = new TextEncoder();

async function scheduleSignature(secret, at, scope) {
  const key = await crypto.subtle.importKey("raw", encoder.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const signature = await crypto.subtle.sign("HMAC", key, encoder.encode(`forecast-cron-v1\n${at}\n${scope}`));
  return Array.from(new Uint8Array(signature), b => b.toString(16).padStart(2, "0")).join("");
}

function isBackendPath(path) {
  return path === "/api" || path.startsWith("/api/") ||
    path === "/world.svg";
}

// Keep the public frontend and its API same-origin. Render remains the
// authority for every mutation; the Worker never injects an admin credential.
export function createWorker(upstreamFetch = fetch) {
  return {
    async scheduled(controller, env) {
      // No HTTP request can invoke this handler or obtain its signature.
      const secret = env.FORECAST_STORAGE_TOKEN;
      if (typeof secret !== "string" || secret.length < 32) throw new Error("Forecast schedule is not configured");
      const at = Math.floor(controller.scheduledTime / 1000);
      if (!Number.isSafeInteger(at)) throw new Error("Invalid cron timestamp");
      // City forecasts hourly; slower bounded atlas sources once per UTC day.
      const scope = new Date(controller.scheduledTime).getUTCHours() === 1 ? "all" : "cities";
      const target = new URL(CRON_PATH, BACKEND);
      target.searchParams.set("scope", scope);
      const signature = await scheduleSignature(secret, at, scope);
      const response = await upstreamFetch(target, {
        method: "POST", redirect: "manual",
        headers: { authorization: "Forecast-Schedule " + signature, "x-forecast-scheduled-at": String(at) },
        signal: AbortSignal.timeout(100_000),
      });
      if (![202, 409].includes(response.status)) throw new Error("Scheduled refresh rejected (HTTP " + response.status + ")");
      // This acknowledges a started job, not a successful forecast.
      console.info("Forecast refresh trigger:", response.status);
    },
    async fetch(request, env) {
      const url = new URL(request.url);
      // Do not proxy the machine-only scheduler route through the public Worker.
      if (url.pathname.startsWith("/api/internal/")) return Response.json({ detail: "Not Found" }, { status: 404 });
      // Legacy public bookmarks must use the same built dashboard as the root.
      if (url.pathname === "/hourly" || url.pathname === "/hourly/") {
        if (!["GET", "HEAD"].includes(request.method)) return new Response(null, { status: 405, headers: { allow: "GET, HEAD" } });
        return env.ASSETS.fetch(new Request(new URL("/", url), request));
      }
      // Versioned, public research evidence: no Render wake-up or D1 writes.
      if (url.pathname === "/api/history-validation") {
        const headers = { "cache-control": "no-store", "content-type": "application/json" };
        if (!["GET", "HEAD"].includes(request.method)) return Response.json({error:"Public dashboard is read-only"}, {status:405, headers:{...headers,allow:"GET, HEAD"}});
        if (request.method === "HEAD") return new Response(null, {headers});
        return Response.json(historyValidation, {headers});
      }
      const stored = await storageResponse(request, env);
      if (stored) return stored;
      if (isBackendPath(url.pathname) && !["GET","HEAD"].includes(request.method)) return Response.json({error:"Public dashboard is read-only"},{status:405,headers:{allow:"GET, HEAD","cache-control":"no-store"}});
      if (!isBackendPath(url.pathname)) return env.ASSETS.fetch(request);

      // Assign the path and query rather than resolving an untrusted relative
      // URL, so the destination cannot be changed to another host.
      const target = new URL(BACKEND);
      target.pathname = url.pathname;
      target.search = url.search;
      const headers = new Headers();
      for (const name of ["accept", "authorization", "content-type", "if-none-match", "if-modified-since", "range", "if-range"]) {
        const value = request.headers.get(name);
        if (value !== null) headers.set(name, value);
      }
      const init = { method: request.method, headers, redirect: "manual" };
      if (request.method !== "GET" && request.method !== "HEAD") {
        init.body = request.body;
        init.duplex = "half";
      }

      try {
        const upstream = await upstreamFetch(target, init);
        const responseHeaders = new Headers(upstream.headers);
        responseHeaders.delete("set-cookie");
        responseHeaders.set("cache-control", "no-store");

        // Do not forward credentials to another origin on an upstream redirect.
        // Rewrite same-backend redirects to our public origin instead.
        const location = responseHeaders.get("location");
        if (location && upstream.status >= 300 && upstream.status < 400) {
          const destination = new URL(location, target);
          if (destination.origin !== BACKEND || !isBackendPath(destination.pathname)) {
            return unavailable();
          }
          responseHeaders.set("location", destination.pathname + destination.search + destination.hash);
        }
        return new Response(upstream.body, {
          status: upstream.status,
          statusText: upstream.statusText,
          headers: responseHeaders,
        });
      } catch {
        return unavailable();
      }
    },
  };
}

function unavailable() {
  return Response.json({ error: "Forecast backend temporarily unavailable" }, {
    status: 502,
    headers: { "cache-control": "no-store" },
  });
}

export default createWorker();
