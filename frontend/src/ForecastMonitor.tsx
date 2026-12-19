import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { fmtNum, shortDate } from "./AppParts";
import type { ObservationSnapshot } from "./ObservedMap";

const ObservedMap = lazy(() => import("./ObservedMap"));
const btn = "rounded-lg border border-sky-400/30 bg-sky-500/15 px-4 py-2 text-sm text-sky-200 disabled:opacity-50 hover:bg-sky-500/25";
const panel = "glass rounded-2xl p-4 md:p-5 space-y-4";
const card = "rounded-xl border border-slate-700 bg-slate-950/40 p-4 min-w-0";

type Chicago = { target_hour: string; issued_utc: string; expected_incidents: number; expired?: boolean; last_reported_hour: string; status: string };
type Compared = { target_hour: string; observed: number; expected_incidents: number; absolute_error: number; status: string };
type SF = { forecast: { target: string; issued: string; estimates: { with_dispatch: number; calendar: number } }; expired?: boolean; stale?: boolean; latest_dispatch: string;
  prospective?: { hours: number; comparisons?: { target: string; observed: number; with_dispatch: number }[]; mean_absolute_error?: { with_dispatch: number } | null } };
type Headlines = { fetched_at: string; feeds_ok: number; feeds_total: number; items: { title: string; url: string; published: string; edition: string; publisher: string; topic: string }[] };
type Regions = { fetched_at: string; target: string; through: string; areas: Record<string, { estimate: number; latest: number }>; withheld?: string[] };
type Views = { latest: Chicago; sf: SF; verified: Compared[]; headlines: Headlines; regions: Regions; observed: ObservationSnapshot };
type Key = keyof Views;
type Read = { [K in Key]?: { value?: Views[K]; error?: string } };
type Job = { state: string; trigger?: "scheduled" | "manual"; current?: string; sources?: Record<string, string>; cities?: Record<string, string>; error?: string; finished_at?: string };
const keys: Key[] = ["latest", "sf", "verified", "headlines", "regions", "observed"];
const names: Record<string, string> = { latest: "Chicago", sf: "San Francisco", chicago: "Chicago", verified: "Scoring", headlines: "Crime-related headlines", regions: "UK monthly areas", observed: "Official H3 map" };

async function request(path: string, init: RequestInit = {}) {
  const response = await fetch(path, { ...init, cache: "no-store", signal: AbortSignal.timeout(25_000) });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  const json = await response.json();
  if (json?.error || json?.detail) throw new Error(String(json.error || json.detail));
  return json;
}

function displayed(value: number | undefined) { return Number.isFinite(value) ? Number(value).toFixed(2) : "—"; }
function readError(entry?: { error?: string; value?: unknown }) {
  return entry?.error ? (entry.value ? "Latest read failed · showing previously loaded data" : `Unavailable (${entry.error})`) : entry?.value ? "Saved result" : "Waiting for data";
}
function stateName(state: string) { return state.replaceAll("_", " "); }

export default function ForecastMonitor({ adminToken }: { adminToken: string }) {
  const [reads, setReads] = useState<Read>({});
  const [job, setJob] = useState<Job | null>(null);
  const [jobError, setJobError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [selected, setSelected] = useState("all");
  const [notify, setNotify] = useState(false);
  const [notificationText, setNotificationText] = useState("");
  const previous = useRef<Record<string, string>>({});
  const fetching = useRef(false);
  const registration = useRef<ServiceWorkerRegistration | null>(null);
  const activeAdmin = useRef(adminToken);
  activeAdmin.current = adminToken;

  const load = useCallback(async () => {
    if (fetching.current) return;
    fetching.current = true;
    try {
      const results = await Promise.allSettled(keys.map(k => request(`/api/hourly/${k}`)));
      setReads(old => {
        const next = { ...old };
        keys.forEach((key, index) => {
          const result = results[index];
          if (result.status === "fulfilled") next[key] = { value: result.value } as never;
          else next[key] = { value: old[key]?.value, error: result.reason instanceof Error ? result.reason.message : "Read failed" } as never;
        });
        return next;
      });
    } finally { fetching.current = false; }
  }, []);

  const loadStatus = useCallback(async () => {
    try {
      setJob(await request("/api/hourly/refresh-status"));
      setJobError("");
    } catch { setJobError("Refresh status unavailable; reconnect and check saved data."); }
  }, []);

  useEffect(() => {
    void load(); void loadStatus();
    const dataTimer = window.setInterval(load, 60_000);
    const statusTimer = window.setInterval(loadStatus, 8000);
    return () => { window.clearInterval(dataTimer); window.clearInterval(statusTimer); };
  }, [load, loadStatus]);
  useEffect(() => { if (job?.finished_at) void load(); }, [job?.finished_at, load]);

  const run = async (mode: "check" | "all" | "cities" | "maintenance") => {
    if (adminToken.length < 32) { setMessage("Unlock with your existing Render admin token at the top of the page. It stays in page memory."); return; }
    setBusy(true); setMessage("");
    try {
      const headers = { Authorization: `Bearer ${adminToken}` };
      if (mode === "check") {
        const result = await request("/api/hourly/storage-check", { method: "POST", headers });
        const usage = typeof result.database_bytes === "number"
          ? ` D1 size: ${(result.database_bytes / 1_000_000).toFixed(2)} MB of 500 MB free database capacity.${result.database_bytes >= 400_000_000 ? " Storage approaching capacity." : ""}` : "";
        setMessage(`D1 initialized and connected. ${result.archives} earlier forecast issuances retained. ${result.score_revisions ?? 0} archived comparison revisions.${usage}`);
      } else if (mode === "maintenance") {
        let pruned = 0;
        for (let i = 0; i < 10; i++) {
          if (activeAdmin.current !== adminToken) break;
          const result = await request("/api/hourly/maintenance", { method: "POST", headers });
          pruned += result.pruned;
          setMessage(`Pruned ${pruned} expired cache snapshots; original issuances and comparison records retained.${result.complete ? " Maintenance complete." : " Check again for more expired snapshots."}`);
          if (result.complete) break;
        }
      } else {
        await request(`/api/hourly/refresh?scope=${mode}`, { method: "POST", headers });
        setJob({ state: "running" });
        setMessage("Refresh accepted. Sources are queried independently; saved data stays visible if a source fails.");
      }
      await loadStatus(); void load();
    } catch (error) {
      setMessage(`Request failed: ${error instanceof Error ? error.message : "Network error"}. Check your admin token and storage settings.`);
      void loadStatus();
    } finally { setBusy(false); }
  };

  const c = reads.latest?.value, s = reads.sf?.value, regions = reads.regions?.value, feed = reads.headlines?.value, atlas = reads.observed?.value;
  const comparison = reads.verified?.value?.filter(v => v.status === "compared_with_published_counts").at(-1);
  const sfComparison = s?.prospective?.comparisons?.at(-1);
  const upcoming = [
    c && { name: "Chicago", key: c.target_hour, target: `${shortDate(c.target_hour)} CT`, count: c.expected_incidents, expired: c.expired },
    s && { name: "San Francisco", key: s.forecast.target, target: `${shortDate(s.forecast.target)} PT`, count: s.forecast.estimates.with_dispatch, expired: s.expired },
  ].filter(Boolean) as { name: string; key: string; target: string; count: number; expired?: boolean }[];

  useEffect(() => {
    const next = [
      c && { name: "Chicago", key: c.target_hour, count: c.expected_incidents, zone: "CT", expired: c.expired, readFailed: !!reads.latest?.error },
      s && { name: "San Francisco", key: s.forecast.target, count: s.forecast.estimates.with_dispatch, zone: "PT", expired: s.expired, readFailed: !!reads.sf?.error },
    ];
    for (const item of next) {
      if (!item || item.readFailed || previous.current[item.name] === item.key) continue;
      const known = previous.current[item.name];
      previous.current[item.name] = item.key;
      if (!known || item.expired) continue;
      const body = `${item.name}: ${displayed(item.count)} expected reports for ${shortDate(item.key)} ${item.zone}. Model estimate, not a confirmed event.`;
      setNotificationText(body);
      if (notify && registration.current) void registration.current.showNotification("New forecast issued", { body, tag: `${item.name}-${item.key}` }).catch(() => undefined);
    }
  }, [c, s, notify, reads.latest?.error, reads.sf?.error]);

  const enableNotifications = async () => {
    if (notify) { setNotify(false); setNotificationText("Browser notifications off."); return; }
    try {
      if (!("Notification" in window) || !("serviceWorker" in navigator)) throw new Error("Browser notifications are not supported here");
      if (await Notification.requestPermission() !== "granted") throw new Error("Notification permission not granted");
      await navigator.serviceWorker.register("/forecast-notifications.js");
      registration.current = await navigator.serviceWorker.ready;
      setNotify(true); setNotificationText("Notifications enabled while this dashboard is open. No background push is configured.");
    } catch (e) { setNotificationText(e instanceof Error ? e.message : "Notifications unavailable"); }
  };

  const running = job?.state === "running";
  return <section className={panel} aria-label="Public forecast engine">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div><h2 className="text-xl font-semibold text-white">Public crime forecast engine</h2><p className="text-sm text-slate-300 mt-1">Durable forecasts, official report samples, and separate crime-related headlines.</p></div>
      <a href="/hourly#audit" className={btn}>Open forecast audit</a>
    </div>
    <div className={card}>
      <h3 className="font-semibold">Refresh and save to D1</h3>
      <p className="text-sm text-slate-300 my-2">Scheduled city refreshes use the server credential, not your browser or an upload. Public readers need no token. Unlock only for manual maintenance or refresh.</p>
      <p className="text-xs text-slate-400">Manual retention keeps the latest view, preserves official comparison revisions, and prunes eligible caches older than 7 days (news: 3 days).</p>
      <div className="flex flex-wrap gap-2">
        <button className={btn} disabled={busy || running} onClick={() => run("all")}>Refresh all public data</button>
        <button className={btn} disabled={busy || running} onClick={() => run("cities")}>Refresh cities only</button>
        <button className={btn} disabled={busy || running} onClick={() => run("check")}>Initialize / check D1</button>
        <button className={btn} disabled={busy || running || !adminToken} onClick={() => run("maintenance")}>Prune expired cache (up to 10)</button>
        <button className={btn} onClick={() => { void load(); void loadStatus(); }}>Read saved data</button>
      </div>
      <div className="mt-3 text-sm space-y-1" role="status">
        <p className="font-medium">Refresh: {job ? stateName(job.state) : "Unknown"}{job?.trigger ? ` · ${job.trigger}` : ""}{job?.current ? ` · ${names[job.current] || job.current}` : ""}</p>
        {Object.entries(job?.sources || job?.cities || {}).map(([key, value]) => <p key={key} className={value === "saved_and_verified" ? "text-emerald-300" : "text-amber-300"}>{names[key] || key}: {stateName(value)}</p>)}
        {(jobError || job?.error) && <p className="text-amber-300">{jobError || job?.error}</p>}
        {message && <p className="text-sky-200">{message}</p>}
      </div>
    </div>
    <div className="grid md:grid-cols-2 gap-3">
      <div className={card}><h3 className="font-semibold">Chicago · hourly</h3>
        <p className="text-3xl text-sky-200 font-semibold mt-2">{displayed(c?.expected_incidents)}</p>
        <p className="text-sm">Expected reported incidents · {c ? `${shortDate(c.target_hour)} CT` : "Not issued"}</p>
        <p className="text-xs text-slate-300 mt-2">{readError(reads.latest)}{c?.expired ? " · target hour started/ended" : ""}</p>
        {c && <p className="text-sm text-slate-300">Last published training hour: {shortDate(c.last_reported_hour)} CT</p>}
      </div>
      <div className={card}><h3 className="font-semibold">San Francisco · hourly</h3>
        <p className="text-3xl text-sky-200 font-semibold mt-2">{displayed(s?.forecast.estimates.with_dispatch)}</p>
        <p className="text-sm">Expected reported incidents · {s ? `${shortDate(s.forecast.target)} PT` : "Not issued"}</p>
        <p className="text-xs text-slate-300 mt-2">{readError(reads.sf)}{s?.expired ? " · target hour started/ended" : ""}{s?.stale ? " · dispatch feed delayed" : ""}</p>
        {s && <p className="text-sm text-slate-300">Latest dispatch: {shortDate(s.latest_dispatch)} PT (calls are not confirmed crimes)</p>}
      </div>
    </div>
    <div className={card}>
      <h3 className="font-semibold">Forecast versus published reports</h3>
      <p className="text-sm text-slate-300">Compare the saved forecast for an hour against later official incident counts. Missing outcomes remain pending; headlines never verify a model.</p>
      <div className="grid sm:grid-cols-2 gap-3 mt-3 text-sm">
        <div><p className="font-semibold">Chicago</p>{comparison ? <><p>{shortDate(comparison.target_hour)} CT</p><p>Expected {displayed(comparison.expected_incidents)} · Reported {fmtNum(comparison.observed)} · Absolute error {displayed(comparison.absolute_error)}</p><p>{fmtNum(reads.verified?.value?.length)} recent scored hours</p></> : <p className="text-amber-200">{reads.verified?.error ? readError(reads.verified) : "Pending published comparisons"}</p>}</div>
        <div><p className="font-semibold">San Francisco</p>{sfComparison ? <><p>{shortDate(sfComparison.target)} PT</p><p>Expected {displayed(sfComparison.with_dispatch)} · Reported {fmtNum(sfComparison.observed)}</p><p>{fmtNum(s?.prospective?.hours)} scored hours · MAE {displayed(s?.prospective?.mean_absolute_error?.with_dispatch)}</p></> : <p className="text-amber-200">Pending published comparisons</p>}</div>
      </div>
    </div>
    <div className={card}>
      <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-semibold">Forecast notifications</h3><button className={btn} onClick={enableNotifications}>{notify ? "Turn off browser notifications" : "Enable browser notifications"}</button></div>
      <p className="text-sm text-slate-300">New issuances appear here. Optional browser notifications work while Overview is open; they are not emergency alerts or background push.</p>
      <ul className="text-sm space-y-1 mt-2">{upcoming.map(item => <li key={item.name}>{item.name} · {item.target} · {displayed(item.count)} expected reports · {item.expired ? "Hour started/ended" : "Issued estimate"}</li>)}</ul>
      {!upcoming.length && <p className="text-sm text-slate-400">No issuance available yet.</p>}
      {notificationText && <p className="text-sky-200 text-sm mt-2" role="status">{notificationText}</p>}
    </div>
    <div className={card}>
      <h3 className="text-lg font-semibold">Official crime-report coverage map</h3>
      <p className="text-sm text-slate-300">H3 resolution 8 cells (~460 m edge). Recent bounded samples from official police portals only; cells with few reports are withheld. Areas without coverage are unknown, not crime-free. The map is observed data, not predicted crime locations.</p>
      {atlas ? <>
        <p className="text-sm text-slate-300 mt-2">{readError(reads.observed)} · collected {shortDate(atlas.fetched_at)} UTC · up to {atlas.row_limit.toLocaleString()} rows per source over {atlas.window_days} days</p>
        <label className="inline-flex items-center gap-2 text-sm my-3">Map coverage <select className="rounded-lg border border-slate-600 bg-slate-950 px-3 py-2" value={selected} onChange={e => setSelected(e.target.value)}><option value="all">World map</option>{Object.entries(atlas.sources).map(([key, source]) => <option key={key} value={key}>{source.city}</option>)}</select></label>
        {Object.values(atlas.sources).some(source => source.cells.length) ? <div className="h-[24rem]"><Suspense fallback={<p>Loading map…</p>}><ObservedMap data={atlas} selected={selected} /></Suspense></div> : <p className="text-sm text-amber-200">No displayable aggregate cells yet.</p>}
        <div className="mt-3 divide-y divide-slate-700">{Object.values(atlas.sources).map(source => <div className="py-2 text-sm" key={source.source}>
          <p className="font-medium">{source.city}, {source.country} · <span className={source.state === "sampled" ? "text-emerald-300" : "text-amber-300"}>{stateName(source.state)}</span></p>
          {source.state === "sampled" || source.state === "retained_after_error" ? <p>{fmtNum(source.crime_reports)} qualifying sampled reports · {fmtNum(source.displayed_cells)} displayed cells · latest report date {source.latest_report_date || "Unknown"}{source.capped ? " · sample limit reached" : ""}</p> : <p>Count unknown; no usable current sample.</p>}
          <a className="text-sky-300" href={source.source_url} target="_blank" rel="noreferrer">Official source</a>
        </div>)}</div>
      </> : <p className="text-sm text-amber-200 mt-3">{readError(reads.observed)}. Run the public data refresh to collect official samples.</p>}
    </div>
    <div className="grid lg:grid-cols-2 gap-3">
      <div className={card}><h3 className="font-semibold">England &amp; Wales · monthly estimates</h3><p className="text-sm text-slate-300">Separate unvalidated monthly model, not hourly predictions.</p>
        {regions ? <><p className="text-sm mt-2">{readError(reads.regions)} · target {regions.target} · source through {regions.through}</p><ul className="text-sm mt-2 space-y-1">{Object.entries(regions.areas).map(([name, value]) => <li key={name}>{name}: {displayed(value.estimate)} expected · {fmtNum(value.latest)} last published</li>)}</ul>{!!regions.withheld?.length && <p className="text-amber-300 text-sm">Withheld: {regions.withheld.join(", ")}</p>}</> : <p className="text-amber-200 text-sm mt-2">{readError(reads.regions)}</p>}
      </div>
      <div className={card}><div className="flex justify-between flex-wrap gap-2"><h3 className="font-semibold">Crime-related news</h3><a href="/hourly#world" className="text-sky-300 text-sm">Regional news atlas</a></div>
        <p className="text-sm text-slate-300">News is not an official incident record, a precise location, or evidence of forecast accuracy.</p>
        {feed ? <><p className="text-sm my-2">{readError(reads.headlines)} · {feed.feeds_ok}/{feed.feeds_total} sources responded · {shortDate(feed.fetched_at)} UTC</p><ul className="space-y-2 text-sm">{feed.items.filter(item => /^https:\/\//i.test(item.url) && Date.now() - Date.parse(item.published) < 72 * 3600_000).slice(0, 6).map(item => <li key={item.url}><a className="text-sky-300" href={item.url} target="_blank" rel="noreferrer">{item.title}</a><p className="text-xs text-slate-400">{item.edition} edition · {item.publisher} · {item.topic}</p></li>)}</ul></> : <p className="text-amber-200 text-sm mt-2">{readError(reads.headlines)}</p>}
      </div>
    </div>
  </section>;
}
