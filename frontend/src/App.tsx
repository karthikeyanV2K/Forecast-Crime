import { useEffect, useMemo, useRef, useState, lazy, Suspense } from "react";
import axios from "axios";

import { API, TABS, TAB_LABEL, fmtNum, shortDate, Icon, StarCard, BarList, RiskBadge, StatusPill } from "./AppParts";
import type { Summary, TrendPoint, Pred, Mappt, Report, EngineStatus, Tab } from "./AppParts";
import ForecastMonitor from "./ForecastMonitor";

const HotspotMap = lazy(() => import("./HotspotMap"));
const TrendChart = lazy(() => import("./TrendChart"));

const panel = "glass rounded-2xl p-4 md:p-5";
const field = "rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100";
const action = "rounded-lg border border-sky-400/30 bg-sky-500/15 px-4 py-2 text-sm text-sky-200 disabled:opacity-50 hover:bg-sky-500/25";
const tableCell = "px-3 py-2 border-b border-slate-800 text-left";
const top = (rows: Pred[]) => rows.map((p) => (
  <tr key={p.area + "-" + p.date}>
    <td className={tableCell}>{p.area}</td><td className={tableCell}>{p.date}</td>
    <td className={tableCell}>{p.predicted_count}</td><td className={tableCell}>{p.low} – {p.high}</td>
    <td className={tableCell}><RiskBadge risk={p.risk} /></td>
  </tr>
));
function ForecastTable({ rows }: { rows: Pred[] }) {
  if (!rows.length) return <p className="text-sm text-slate-400">No forecasts available.</p>;
  return <div className="overflow-auto"><table className="w-full text-sm"><thead><tr>
    {["Area", "Date", "Expected count", "Range", "Relative volume"].map((label) => <th key={label} className={tableCell}>{label}</th>)}
  </tr></thead><tbody>{top(rows)}</tbody></table></div>;
}

export default function App() {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [trend, setTrend] = useState<TrendPoint[]>([]);
  const [predictions, setPredictions] = useState<Pred[]>([]);
  const [futureDates, setFutureDates] = useState<string[]>([]);
  const [alerts, setAlerts] = useState<Pred[]>([]);
  const [verification, setVerification] = useState<any>(null);
  const [latestNews, setLatestNews] = useState<any[]>([]);
  const [newsCity, setNewsCity] = useState("");
  const [mapIncidents, setMapIncidents] = useState<Mappt[]>([]);
  const [report, setReport] = useState<Report | null>(null);
  const [engine, setEngine] = useState<EngineStatus | null>(null);
  const [repairSummary, setRepairSummary] = useState<any>(null);
  const [retrainInfo, setRetrainInfo] = useState<any>(null);
  const [showIncidents, setShowIncidents] = useState(true);

  const [city, setCity] = useState("");
  const [incidentType, setIncidentType] = useState("");
  const [horizon, setHorizon] = useState(7);
  const [windowDays, setWindowDays] = useState(365);
  const [maxAreas, setMaxAreas] = useState(250);
  const [minTotal, setMinTotal] = useState(3);
  const [retrainWindow, setRetrainWindow] = useState(365);
  const [retrainAreas, setRetrainAreas] = useState(250);
  const [retrainMin, setRetrainMin] = useState(3);

  const [adminToken, setAdminToken] = useState("");
  const [tokenInput, setTokenInput] = useState("");
  const activeToken = useRef("");
  const [exportOffset, setExportOffset] = useState(0);
  const [busy, setBusy] = useState<string>("");
  const [msg, setMsg] = useState("");
  const [tab, setTab] = useState<Tab>("overview");
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const lockWorkspace = () => {
    activeToken.current = "";
    setAdminToken(""); setTokenInput(""); setTab("overview");
    setSummary(null); setTrend([]); setPredictions([]); setFutureDates([]);
    setAlerts([]); setVerification(null); setLatestNews([]); setMapIncidents([]);
    setReport(null); setEngine(null); setRepairSummary(null); setRetrainInfo(null);
    setLastUpdated(null); setExportOffset(0); setMsg("");
    setCity(""); setIncidentType(""); setNewsCity("");
  };
  const unlockWorkspace = async () => {
    if (tokenInput.length < 32) { setMsg("Enter your existing Render admin token."); return; }
    const token = tokenInput;
    setBusy("unlock"); setMsg("");
    try {
      const result = await axios.get(API + "/admin/session", { headers: { Authorization: `Bearer ${token}` } });
      if (!result.data?.authorized) throw new Error("Authorization failed");
      activeToken.current = token;
      setAdminToken(token); setTokenInput(""); setMsg("Admin workspace unlocked.");
    } catch { setMsg("Could not unlock. Check your Render admin token."); }
    finally { setBusy(""); }
  };
  const adminGet = async (url: string, config: Parameters<typeof axios.get>[1] = {}) => {
    const token = activeToken.current;
    if (!token) throw new Error("Unlock the admin workspace first");
    const response = await axios.get(url, { ...config, headers: { Authorization: `Bearer ${token}` } });
    if (activeToken.current !== token) throw new Error("Workspace locked");
    return response;
  };

  const loadSummary = async () => {
    try {
      const r = await adminGet(`${API}/analytics/summary`);
      setSummary(r.data);
      setLastUpdated(new Date());
    } catch { /* keep old data */ }
  };

  const loadTrend = async () => {
    try {
      const r = await adminGet(`${API}/analytics/trends`, { params: { freq: "M" } });
      setTrend(r.data.series || []);
    } catch { /* ignore */ }
  };

  const loadMapIncidents = async () => {
    try {
      const r = await adminGet(`${API}/map/incidents`, { params: { limit: 350 } });
      setMapIncidents((r.data.incidents || []).filter((i: Mappt) => i.lat != null && i.lon != null));
    } catch { /* ignore */ }
  };

  const loadHealth = async () => {
    try {
      const r = await adminGet(`${API}/quality/report`);
      setReport(r.data);
    } catch { /* ignore */ }
  };

  const loadStatus = async () => {
    try {
      const r = await adminGet(`${API}/quality/status`);
      setEngine(r.data);
    } catch { /* ignore */ }
  };

  const loadAlerts = async () => {
    try {
      const r = await adminGet(`${API}/alerts`, { params: { threshold: 1 } });
      setAlerts(r.data.alerts || []);
    } catch { /* ignore */ }
  };

  const loadLatestNews = async (c: string = "") => {
    try {
      const r = await adminGet(`${API}/news/latest`, { params: { city: c, limit: 12 } });
      setLatestNews(r.data.articles || []);
    } catch { /* ignore */ }
  };

  const loadLatestForecasts = async (): Promise<boolean> => {
    try {
      const r = await adminGet(`${API}/forecasts/latest`);
      const rows: Pred[] = (r.data.predictions || []).map((p: any) => ({
        area: p.area, lat: p.lat, lon: p.lon, date: p.date,
        predicted_count: p.predicted_count, low: p.low, high: p.high, risk: p.risk,
      }));
      const hasCoords = rows.some((p) => p.lat != null && p.lon != null);
      setPredictions(rows);
      setFutureDates(r.data.future_dates || []);
      return rows.length > 0 && hasCoords;
    } catch {
      return false;
    }
  };

  const adminPost = async (url: string, body?: unknown) => {
    const token = activeToken.current;
    if (!token) throw new Error("Unlock the admin workspace first");
    const response = await axios.post(url, body, { headers: { Authorization: `Bearer ${token}` } });
    if (activeToken.current !== token) throw new Error("Workspace locked");
    return response;
  };

  const runForecast = async (days: number = horizon, extra?: { window_days?: number; max_areas?: number; min_total?: number }) => {
    setBusy("forecast");
    setMsg("");
    try {
      const r = await adminPost(`${API}/forecast`, {
        horizon_days: days,
        window_days: extra?.window_days ?? windowDays,
        max_areas: extra?.max_areas ?? maxAreas,
        min_total: extra?.min_total ?? minTotal,
      });
      if (r.data.error) { setMsg(r.data.error); return; }
      setPredictions(r.data.predictions || []);
      setFutureDates(r.data.future_dates || []);
      await loadAlerts();
      setMsg(`Forecast ready: ${fmtNum((r.data.predictions || []).length)} area-day predictions from ${fmtNum(r.data.rows_trained)} recent rows across ${r.data.areas} areas.`);
      await Promise.all([loadSummary(), loadStatus()]);
    } catch (e: any) {
      setMsg(e?.response?.data?.detail || e.message);
    } finally { setBusy(""); }
  };

  useEffect(() => {
    if (!adminToken) return;
    (async () => {
      await Promise.all([loadSummary(), loadTrend(), loadLatestNews(""), loadMapIncidents(), loadHealth(), loadStatus()]);
      const ok = await loadLatestForecasts();
      if (ok) {
        await loadAlerts();
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [adminToken]);

  useEffect(() => {
    if (!adminToken) return;
    const id = window.setInterval(() => {
      if (busy || !activeToken.current) return;
      loadSummary();
      loadMapIncidents();
      loadHealth();
      loadStatus();
    }, 15000);
    return () => window.clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [busy, adminToken]);

  const exportPage = async (format: "csv" | "json") => {
    setBusy("export"); setMsg("");
    try {
      const r = await adminGet(`${API}/export/${format}`, { params: { limit: 1000, offset: exportOffset }, responseType: format === "csv" ? "text" : "json" });
      const count = format === "csv" ? Number(r.headers["x-page-count"]) : r.data.incidents.length;
      const total = format === "csv" ? Number(r.headers["x-total-count"]) : r.data.total;
      const truncated = format === "csv" ? r.headers["x-truncated"] === "true" : r.data.truncated;
      const next = format === "csv" ? Number(r.headers["x-next-offset"]) : r.data.next_offset;
      const blob = new Blob([format === "csv" ? r.data : JSON.stringify(r.data, null, 2)], { type: format === "csv" ? "text/csv" : "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a"); a.href = url; a.download = `incidents-${exportOffset}.${format}`; a.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      if (truncated && Number.isSafeInteger(next) && next > exportOffset) setExportOffset(next);
      setMsg(`Exported ${count} of ${total} matching records. ${truncated ? "Next page is ready." : "Last page."}`);
    } catch { setMsg("Export failed. Check authorization or try CSV for an oversized raw record."); }
    finally { setBusy(""); }
  };

  const verifyNews = async () => {
    setBusy("news");
    setMsg("");
    try {
      const fd = new FormData();
      fd.append("city", city);
      fd.append("incident_type", incidentType);
      fd.append("use_latest", "true");
      const r = await adminPost(`${API}/news/verify`, fd);
      if (r.data.error) { setMsg(r.data.error); return; }
      setVerification(r.data.verification);
      setMsg("Verification complete.");
    } catch (e: any) {
      setMsg(e?.response?.data?.detail || e.message);
    } finally { setBusy(""); }
  };

  const uploadFile = async (f: File) => {
    setBusy("upload");
    setMsg("");
    const fd = new FormData();
    fd.append("file", f);
    try {
      const r = await adminPost(`${API}/incidents/upload`, fd);
      if (r.data.error) { setMsg(r.data.error); return; }
      setMsg(`Loaded ${r.data.loaded} incidents.`);
      await Promise.all([loadSummary(), loadTrend(), loadMapIncidents(), loadHealth()]);
    } catch (e: any) {
      setMsg(e?.response?.data?.detail || e.message);
    } finally { setBusy(""); }
  };

  const runRepair = async () => {
    setBusy("repair");
    setMsg("");
    try {
      const r = await adminPost(`${API}/quality/repair`);
      setRepairSummary(r.data);
      setReport(r.data.after);
      setMsg(`Recovery complete: ${fmtNum(r.data.fixed.resolved_total)} mismatches fixed, ${fmtNum(r.data.fixed.remaining_total)} still need manual review.`);
      await Promise.all([loadSummary(), loadStatus(), loadMapIncidents()]);
    } catch (e: any) {
      setMsg(e?.response?.data?.detail || e.message);
    } finally { setBusy(""); }
  };

  const retrain = async () => {
    setBusy("retrain");
    setMsg("");
    try {
      const r = await adminPost(`${API}/model/retrain`, {
        horizon_days: horizon, window_days: retrainWindow, max_areas: retrainAreas, min_total: retrainMin,
      });
      if (r.data.error) { setMsg(r.data.error); return; }
      setRetrainInfo(r.data);
      await loadLatestForecasts();
      await loadAlerts();
      setMsg(`Model retrained on ${fmtNum(r.data.rows_trained)} rows across ${r.data.areas} areas (window ${r.data.window_days} days).`);
      await Promise.all([loadSummary(), loadStatus()]);
    } catch (e: any) {
      setMsg(e?.response?.data?.detail || e.message);
    } finally { setBusy(""); }
  };

  const startBackfill = async (kind: string) => {
    setBusy(`backfill-${kind}`);
    setMsg("");
    try {
      const r = await adminPost(`${API}/backfill/start`, {
        kind,
        rows_per_unit: 5500,
        start_year: 1979,
        end_year: new Date().getFullYear(),
        start_month: "2010-12",
        limit_per_month: 600,
        unodc_report_limit: 3000,
        unodc_pages: 1,
        eurostat_limit: 30000,
      });
      if (r.data.started === false) setMsg(r.data.error || "Backfill already running.");
      else setMsg(`Backfill started: ${kind}. The engine will show progress and live recovery below.`);
      await loadStatus();
    } catch (e: any) {
      setMsg(e?.response?.data?.detail || e.message);
    } finally { setBusy(""); }
  };

  // ------- derived values -------
  const typeRows: [string, number][] = Object.entries(summary?.by_type || {})
    .filter(([t, n]) => t !== "null" && n > 0)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 8);
  const causeRows: [string, number][] = Object.entries(summary?.by_cause || {})
    .filter(([c, n]) => c !== "null" && n > 0)
    .sort((a, b) => b[1] - a[1]);
  const countryRows: [string, number][] = Object.entries(summary?.by_country || {})
    .filter(([c, n]) => c !== "null" && c !== "Unspecified" && n > 0)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 8);
  const topPreds = useMemo(
    () => [...predictions].sort((a, b) => b.predicted_count - a.predicted_count).slice(0, 15),
    [predictions]
  );
  const latestDate = futureDates[0];
  const nextDayHotspots = useMemo(
    () => predictions
      .filter((p) => p.date === (latestDate || p.date) && p.predicted_count > 0 && p.lat != null && p.lon != null)
      .sort((a, b) => b.predicted_count - a.predicted_count)
      .slice(0, 8),
    [predictions, latestDate]
  );
  const coverageYears = useMemo(() => {
    const a = summary?.min_datetime ? new Date(summary.min_datetime).getFullYear() : 0;
    const b = summary?.max_datetime ? new Date(summary.max_datetime).getFullYear() : 0;
    return a && b ? String(Math.max(1, b - a + 1)) : "—";
  }, [summary]);

  const numberInput = (label: string, value: number, set: (v: number) => void, min: number, max: number) => (
    <label className="flex flex-col gap-1 text-xs text-slate-400">{label}
      <input className={field} type="number" min={min} max={max} value={value}
        onChange={(e) => set(Math.min(max, Math.max(min, Number(e.target.value) || min)))} />
    </label>
  );
  return (
    <div className="app-bg min-h-screen">
      <header className="border-b border-slate-800 px-4 py-4 md:px-8">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4">
          <div><h1 className="text-2xl font-semibold text-white">Forecast-Crime</h1>
            <p className="text-sm text-slate-400">Incident analytics and forecast evaluation</p></div>
          <div className="flex flex-wrap items-center gap-3 text-sm">
            {adminToken ? <button className={action} onClick={lockWorkspace} disabled={!!busy}>Lock admin workspace</button> :
              <form className="flex flex-wrap items-center gap-2" onSubmit={e => { e.preventDefault(); void unlockWorkspace(); }}>
                <label className="text-slate-400">Admin token <input className={field} type="password" autoComplete="off" value={tokenInput} onChange={e => setTokenInput(e.target.value)} placeholder="Optional for public forecasts" /></label>
                <button className={action} type="submit" disabled={!!busy}>Unlock</button>
              </form>}
            {adminToken && <span className="text-slate-400">{lastUpdated ? "Updated " + lastUpdated.toLocaleTimeString() : "Loading private data"}</span>}
            <a className={action} href="/hourly">Hourly dashboard</a>
            <a className={action} href="/hourly#world">World atlas</a>
          </div>
        </div>
      </header>
      <main className="max-w-7xl mx-auto px-4 py-5 md:px-8 space-y-5">
        <nav aria-label="Dashboard views" className="flex gap-2 overflow-auto">
          {(adminToken ? TABS : (["overview"] as const)).map((t) => <button key={t} onClick={() => setTab(t)} aria-current={tab === t ? "page" : undefined}
            className={`flex items-center gap-2 whitespace-nowrap rounded-lg px-3 py-2 text-sm ${tab === t ? "bg-sky-500/20 text-sky-200" : "text-slate-400 hover:bg-slate-800"}`}>
            <Icon name={t} />{TAB_LABEL[t]}
          </button>)}
        </nav>
        {(msg || busy) && <div role="status" className={panel}>{busy ? `Working: ${busy}… ` : ""}{msg}</div>}

        {tab === "overview" && <>
          <ForecastMonitor adminToken={adminToken} />
          {!adminToken && <section className={panel}><h2 className="text-lg">Private incident workspace</h2><p className="text-sm text-slate-400">Public forecasts and official aggregated reports are above. Unlock with your Render admin token to view uploaded records, private analytics and exports.</p></section>}
          {adminToken && <>
          <section className={panel}><h2 className="text-lg">Uploaded incident analytics</h2><p className="text-sm text-slate-400">Separate from the public feed and D1 forecast engine. {summary?.total ? "Counts below describe this uploaded dataset." : "No incident records loaded here; the values do not represent zero crimes in the world."}</p></section>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <StarCard label="Uploaded incidents" value={summary?.total ? fmtNum(summary.total) : "No data"} />
            <StarCard label="Countries in dataset" value={summary?.total ? fmtNum(summary.countries) : "—"} />
            <StarCard label="Areas in dataset" value={summary?.total ? fmtNum(summary.areas) : "—"} />
            <StarCard label="Years covered" value={coverageYears} sub={`${shortDate(summary?.min_datetime)} – ${shortDate(summary?.max_datetime)}`} />
            <StarCard label="Sources" value={summary ? fmtNum(summary.sources) : "—"} />
            <StarCard label="Statistical records" value={summary ? fmtNum(summary.statistics) : "—"} />
            <StarCard label="Daily forecast rows" value={predictions.length ? fmtNum(predictions.length) : "Not issued"} />
            <StarCard label="Quality checks" value={report ? fmtNum(report.mismatch_checks) : "—"} sub={report?.status} />
          </div>
          <section className={panel}><h2 className="text-lg mb-3">Reported incidents over time</h2>
            <div className="h-64">{trend.length ? <Suspense fallback={<p>Loading chart…</p>}><TrendChart trend={trend} /></Suspense> : <p className="text-slate-400">No trend data available.</p>}</div>
          </section>
          <div className="grid lg:grid-cols-3 gap-4">
            <section className={panel}><h2 className="mb-3">Incident types</h2><BarList rows={typeRows} gradient="bg-sky-400" /></section>
            <section className={panel}><h2 className="mb-3">Reported causes</h2><BarList rows={causeRows.slice(0, 8)} gradient="bg-violet-400" /></section>
            <section className={panel}><h2 className="mb-3">Country coverage</h2><BarList rows={countryRows} gradient="bg-emerald-400" /></section>
          </div>
          </>}
        </>}
        {tab === "map" && <section className={panel}>
          <div className="flex items-center justify-between mb-4 gap-3"><h2 className="text-lg">Reported incidents and area forecasts</h2>
            <label className="text-sm"><input type="checkbox" checked={showIncidents} onChange={(e) => setShowIncidents(e.target.checked)} /> Show reported incidents</label></div>
          <p className="mb-3 text-sm text-slate-400">Forecast markers represent area-level expected counts and relative volume, not personal safety probabilities.</p>
          <div className="h-[32rem]"><Suspense fallback={<p>Loading map…</p>}><HotspotMap predictions={predictions} incidents={mapIncidents} showIncidents={showIncidents} /></Suspense></div>
        </section>}
        {tab === "forecast" && <>
          <section className={panel}><h2 className="text-lg mb-3">Daily count forecasting</h2>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
              {numberInput("Horizon (days)", horizon, setHorizon, 1, 30)}
              {numberInput("Training window (days; 0 = all)", windowDays, setWindowDays, 0, 10000)}
              {numberInput("Maximum areas", maxAreas, setMaxAreas, 1, 1000)}
              {numberInput("Minimum historical count", minTotal, setMinTotal, 0, 10000)}
            </div>
            <div className="flex flex-wrap gap-3 mt-4">
              <button className={action} disabled={!!busy} onClick={() => runForecast()}>Run forecast</button>
              <a className={action} href="/hourly#areas">Hourly and monthly areas</a>
              <a className={action} href="/hourly#audit">Forecast evaluation</a>
            </div>
            <p className="mt-3 text-sm text-slate-400">Expected reported counts are estimates; intervals are heuristic. They are not probabilities of individual harm.</p>
          </section>
          <section className={panel}><h2 className="mb-3">Next date: {latestDate || "Pending"}</h2><ForecastTable rows={nextDayHotspots} /></section>
          <section className={panel}><h2 className="mb-3">Forecast summary</h2><ForecastTable rows={topPreds} /></section>
        </>}
        {tab === "alerts" && <section className={panel}><h2 className="text-lg mb-3">Forecast alerts</h2>
          <p className="text-sm text-slate-400 mb-3">Model estimates above the configured count threshold, not verified events.</p>
          <button className={action} disabled={!!busy} onClick={loadAlerts}>Refresh alerts</button>
          <div className="mt-4"><ForecastTable rows={alerts.slice(0, 100)} /></div>
        </section>}
        {tab === "news" && <>
          <section className={panel}><h2 className="text-lg mb-3">News search</h2>
            <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); loadLatestNews(newsCity); }}>
              <input className={field} value={newsCity} onChange={(e) => setNewsCity(e.target.value)} placeholder="City or region" aria-label="News city" />
              <button className={action} type="submit">Search headlines</button><a className={action} href="/hourly#world">World headlines</a>
            </form>
            <ul className="mt-4 divide-y divide-slate-800">{latestNews.map((a, i) => <li key={i} className="py-3">
              <a className="text-sky-300 hover:underline" href={typeof a.link === "string" && /^https?:\/\//i.test(a.link) ? a.link : undefined} target="_blank" rel="noreferrer">{a.title || "Untitled"}</a>
              <p className="text-xs text-slate-400">{a.source} · {a.published}</p>
            </li>)}</ul>
          </section>
          <section className={panel}><h2 className="text-lg mb-3">Related news lookup</h2>
            <p className="text-sm text-slate-400 mb-3">Related reports do not establish that a forecast was correct.</p>
            <div className="flex flex-wrap gap-2"><input className={field} value={city} onChange={(e) => setCity(e.target.value)} placeholder="City" aria-label="Verification city" />
              <input className={field} value={incidentType} onChange={(e) => setIncidentType(e.target.value)} placeholder="Incident type" aria-label="Incident type" />
              <button className={action} disabled={!!busy} onClick={verifyNews}>Find related reports</button></div>
            {verification && <ul className="mt-3 text-sm">{Object.entries(verification).map(([area, raw]) => {
              const item = raw as { article_count?: number; query?: string };
              return <li key={area} className="py-2 border-b border-slate-800">{area}: {fmtNum(item.article_count)} related articles · {item.query}</li>;
            })}</ul>}
          </section>
        </>}
        {tab === "engine" && <>
          <section className={panel}><h2 className="text-lg mb-3">Engine status</h2>
            {engine ? <><div className="grid grid-cols-2 md:grid-cols-4 gap-3">
              <StarCard label="Database rows" value={fmtNum(engine.db?.total)} />
              <StarCard label="Model" value={engine.model?.model || "—"} />
              <StarCard label="Training rows" value={fmtNum(engine.model?.rows_trained)} />
              <StarCard label="Forecast rows" value={fmtNum(engine.forecast?.rows)} />
            </div><div className="mt-4 space-y-2">{(engine.sources || []).map((s) => <div key={s.name} className="flex justify-between gap-4"><span>{s.name}</span><StatusPill status={s.status} /></div>)}</div>
            <h3 className="mt-4 mb-2">Recent jobs</h3><ul className="space-y-1">{(engine.jobs || []).slice(0, 10).map((j) => <li key={j.id} className="flex justify-between text-sm">{j.type} <StatusPill status={j.status} /></li>)}</ul></> : <p className="text-slate-400">Engine status unavailable.</p>}
          </section>
          <section className={panel}><h2 className="text-lg mb-3">Data quality</h2>
            <div className="flex gap-2 mb-3"><button className={action} onClick={loadHealth} disabled={!!busy}>Refresh checks</button><button className={action} disabled={!!busy} onClick={runRepair}>Run repair</button></div>
            {report && <div className="space-y-2">{report.checks.map((c) => <div key={c.id} className="border-b border-slate-800 pb-2">
              <div className="flex gap-3 justify-between"><span>{c.label} · {fmtNum(c.count)}</span><StatusPill status={c.status} /></div><p className="text-xs text-slate-400">{c.description}</p></div>)}</div>}
            {repairSummary && <p className="mt-3 text-sm">Resolved {fmtNum(repairSummary.fixed?.resolved_total)} · Remaining {fmtNum(repairSummary.fixed?.remaining_total)}</p>}
          </section>
          <section className={panel}><h2 className="text-lg mb-3">Retrain model</h2><div className="grid md:grid-cols-3 gap-3">
            {numberInput("Window (days)", retrainWindow, setRetrainWindow, 0, 10000)}
            {numberInput("Maximum areas", retrainAreas, setRetrainAreas, 1, 1000)}
            {numberInput("Minimum count", retrainMin, setRetrainMin, 0, 10000)}
          </div><button className={action + " mt-3"} disabled={!!busy} onClick={retrain}>Retrain</button>
            {retrainInfo && <p className="mt-3 text-sm">{retrainInfo.model} · {fmtNum(retrainInfo.rows_trained)} training rows</p>}
          </section>
          <section className={panel}><h2 className="text-lg mb-3">Historical backfill</h2>
            <div className="flex flex-wrap gap-2">{["all", "gdelt", "uk_police", "open_crime", "stats"].map((kind) => <button key={kind} className={action} disabled={!!busy} onClick={() => startBackfill(kind)}>{kind}</button>)}
              <button className={action} disabled={!!busy} onClick={async () => {
                try { await adminPost(API + "/backfill/stop"); await loadStatus(); setMsg("Backfill stop requested."); }
                catch { setMsg("Could not stop backfill."); }
              }}>Stop backfill</button></div>
            <ul className="mt-4 space-y-3">{(engine?.backfills || []).map((b) => <li key={b.id} className="border-b border-slate-800 pb-2">
              <div className="flex justify-between"><span>{b.source}</span><StatusPill status={b.status} /></div>
              <p className="text-xs text-slate-400">{fmtNum(b.done_units)} / {fmtNum(b.total_units)} units · {fmtNum(b.rows_added)} rows · {b.message}</p>
            </li>)}</ul>
          </section>
        </>}
        {tab === "upload" && <section className={panel}><h2 className="text-lg mb-3">Import incident data</h2>
          <label className="block text-sm mb-3">CSV file <input className={field + " block mt-2"} type="file" accept=".csv,text/csv" disabled={!!busy} onChange={(e) => {
            const f = e.target.files?.[0]; if (f) uploadFile(f); e.target.value = "";
          }} /></label>
          <p className="text-sm text-slate-400 mb-2">Private downloads are paged and capped by response size. Next offset: {fmtNum(exportOffset)}.</p>
          <div className="flex flex-wrap gap-3"><button className={action} disabled={!!busy} onClick={() => exportPage("csv")}>Export CSV page</button><button className={action} disabled={!!busy} onClick={() => exportPage("json")}>Export JSON page</button><button className={action} disabled={!!busy} onClick={() => setExportOffset(0)}>Start from first page</button></div>
        </section>}
      </main>
    </div>
  );
}
