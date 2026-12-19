import { storageResponse } from "./storage.mjs";

const BACKEND = "https://forecast-crime.onrender.com";

function isBackendPath(path) {
  return path === "/api" || path.startsWith("/api/") ||
    path === "/hourly" || path === "/hourly/" || path === "/world.svg";
}

// Keep the public frontend and its API same-origin. Render remains the
// authority for every mutation; the Worker never injects an admin credential.
export function createWorker(upstreamFetch = fetch) {
  return {
    async fetch(request, env) {
      const url = new URL(request.url);
      const stored = await storageResponse(request, env);
      if (stored) return stored;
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
