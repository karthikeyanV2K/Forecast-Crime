import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import CellVerification from "./CellVerification";
import { forecastAtlas } from "./forecastTimeline";
import { fmtNum, shortDate } from "./AppParts";
import type { CountryStatus, PlaceReference, ObservationSnapshot } from "./ObservedMap";
import NewsFeed, { type Headlines } from "./NewsFeed";
import { matchesCountry, countryCodes } from "./countryCatalog";
import CoverageExplorer from "./CoverageExplorer";
import { REGIONAL_VIEWS, type RegionalKey, NATIONAL_VIEWS, nationalSeries, hourlySeries, type HourlySnapshot, type NationalKey, type NationalSnapshot, dailySeries, ForecastList, ComparisonPanel, CalculationChart, RetrainPanel, type GlobalSnapshot, type Series } from "./GlobalAnalysis";

const ObservedMap = lazy(() => import("./ObservedMap"));
const btn = "monitor-button";
const panel = "public-monitor";
const card = "monitor-card";

type Chicago = { target_hour: string; issued_utc: string; expected_incidents: number; expired?: boolean; last_reported_hour: string; status: string };
type Compared = { target_hour: string; observed: number; expected_incidents: number; absolute_error: number; status: string };
type SF = { forecast: { target: string; issued: string; estimates: { with_dispatch: number; calendar: number } }; expired?: boolean; stale?: boolean; latest_dispatch: string;
  prospective?: { hours: number; comparisons?: { target: string; observed: number; with_dispatch: number }[]; mean_absolute_error?: { with_dispatch: number } | null } };
type Regions = { fetched_at: string; target: string; through: string; areas: Record<string, { estimate: number; latest: number }>; withheld?: string[] };
type Views = { latest: Chicago; sf: SF; verified: Compared[]; headlines: Headlines; regions: Regions; observed: ObservationSnapshot; global: GlobalSnapshot; "global-hourly": HourlySnapshot } & Record<NationalKey,NationalSnapshot>;
type Key = keyof Views;
type Read = { [K in Key]?: { value?: Views[K]; error?: string } };
type Job = { state: string; trigger?: "scheduled" | "manual"; current?: string; sources?: Record<string, string>; cities?: Record<string, string>; error?: string; finished_at?: string };
const keys: Key[] = ["latest", "sf", "verified", "headlines", "regions", "observed", "global", "global-hourly"];

async function request(path: string) {
  const response = await fetch(path, { method: "GET", cache: "no-store", signal: AbortSignal.timeout(25_000) });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  const json = await response.json();
  if (json?.error || json?.detail) throw new Error(String(json.error || json.detail));
  return json;
}

function displayed(value: number | undefined) { return Number.isFinite(value) ? Number(value).toFixed(2) : "—"; }
function readError(entry?: { error?: string; value?: unknown }) {
  return entry?.error ? (entry.value ? "Latest read failed · showing previously loaded data" : `Unavailable (${entry.error})`) : entry?.value ? "Saved result" : "Waiting for data";
}
function LiveClock({zone}: {zone?:string}) {
  const [now,setNow]=useState(()=>new Date());
  useEffect(()=>{const timer=window.setInterval(()=>setNow(new Date()),1000);return()=>window.clearInterval(timer)},[]);
  const fmt=(timezone?:string)=>new Intl.DateTimeFormat("en-GB",{dateStyle:"medium",timeStyle:"medium",timeZone:timezone}).format(now);
  return <div className="forecast-clock" aria-label="Current clock"><strong>{fmt("UTC")} UTC</strong><span>{zone?fmt(zone)+" · "+zone:fmt()+" · device time"}</span></div>
}
function stateName(state: string) { return state.replaceAll("_", " "); }

export default function ForecastMonitor() {
  const [reads, setReads] = useState<Read>({});
  const [job, setJob] = useState<Job | null>(null);
  const [selected, setSelected] = useState("all");
  const [mapHour,setMapHour]=useState<number|null>(null);
  const [followClock,setFollowClock]=useState(false);
  const [minute,setMinute]=useState(()=>Math.floor(Date.now()/60000));
  useEffect(()=>{const timer=window.setInterval(()=>setMinute(Math.floor(Date.now()/60000)),1000);return()=>window.clearInterval(timer)},[]);
  const [d1Status,setD1Status]=useState<{state:string;cities:Record<string,{state:string;target?:string}>}|null>(null);
  const [d1Error,setD1Error]=useState("");
  const [mapMode,setMapMode]=useState<"observed"|"forecast"|"coverage">("coverage");
  const [country,setCountry]=useState("");
  const [point,setPoint]=useState<PlaceReference>();
  const [places,setPlaces]=useState<PlaceReference[]>([]);
  const [regional,setRegional]=useState<RegionalKey|"">("");
  const [regionalPending,setRegionalPending]=useState<RegionalKey[]>([]);
  const regionalLoading=!!regional&&regionalPending.includes(regional);
  const [analysisKey, setAnalysisKey] = useState("");
  const [notify, setNotify] = useState(false);
  const [notificationText, setNotificationText] = useState("");
  const previous = useRef<Record<string, string>>({});
  const fetching = useRef(false);
  const registration = useRef<ServiceWorkerRegistration | null>(null);

  const loadD1=useCallback(async()=>{try{const v=await request("/api/hourly/d1-status");if(v.storage!=="D1"||!v.cities)throw Error("No D1 receipt");setD1Status(v);setD1Error("")}catch(e){setD1Status(null);setD1Error(e instanceof Error?e.message:"Unavailable")}},[]);
  useEffect(()=>{void loadD1();const timer=window.setInterval(()=>void loadD1(),60000);return()=>window.clearInterval(timer)},[loadD1]);
  const load = useCallback(async () => {
    if (fetching.current) return;
    fetching.current = true;
    try {
      await Promise.allSettled(keys.map(async key => {
        try { const value=await request(`/api/hourly/${key}`); setReads(old=>({...old,[key]:{value}})); }
        catch(e){setReads(old=>({...old,[key]:{value:old[key]?.value,error:e instanceof Error?e.message:"Read failed"}}));}
      }));
    } finally { fetching.current = false; }
  }, []);

  const loadAnnual = useCallback(async () => {
    await Promise.allSettled(NATIONAL_VIEWS.map(async key=>{
      try {const value=await request("/api/hourly/"+key);setReads(old=>({...old,[key]:{value}}))}
      catch(e){setReads(old=>({...old,[key]:{value:old[key]?.value,error:e instanceof Error?e.message:"Read failed"}}))}
    }));
  }, []);
  const loadRegional=useCallback(async (key:RegionalKey)=>{
    setRegionalPending(old=>[...old,key]);
    try {const value=await request("/api/hourly/"+key);setReads(old=>({...old,[key]:{value}}))}
    catch(e){setReads(old=>({...old,[key]:{value:old[key]?.value,error:e instanceof Error?e.message:"Read failed"}}))}
    finally{setRegionalPending(old=>{const i=old.indexOf(key);return i<0?old:old.filter((_,j)=>j!==i)})}
  },[]);
  useEffect(()=>{if(regional&&!reads[regional]?.value)void loadRegional(regional)},[regional,loadRegional]);
  const loadStatus = useCallback(async () => {
    try {
      setJob(await request("/api/hourly/refresh-status"));
    } catch { setJob(null); }
  }, []);

  useEffect(() => {
    void load(); void loadStatus(); void loadAnnual();
    const dataTimer = window.setInterval(load, 60_000);
    const statusTimer = window.setInterval(loadStatus, 8000);
    return () => { window.clearInterval(dataTimer); window.clearInterval(statusTimer); };
  }, [load, loadStatus, loadAnnual]);
  useEffect(() => { if (job?.finished_at) {void load();void loadAnnual();if(regional)void loadRegional(regional)} }, [job?.finished_at, load, loadAnnual]);

  const c = reads.latest?.value, s = reads.sf?.value, regions = reads.regions?.value, feed = reads.headlines?.value, atlas = reads.observed?.value;
  const global = reads.global?.value;
  const daily = dailySeries(global);
  const hourly=reads["global-hourly"]?.value;
  const predictedAtlas=useMemo(()=>forecastAtlas(hourly,new Date(minute*60000),followClock?"follow":"manual",mapHour),[hourly,minute,followClock,mapHour]);
  const mapData=mapMode==="forecast"?predictedAtlas:atlas;
  const series: Series[] = [
    ...daily,
    ...hourlySeries(hourly),
    ...NATIONAL_VIEWS.flatMap(view=>nationalSeries(view, reads[view]?.value)),
    ...(regional?nationalSeries(regional,reads[regional]?.value):[]),
    ...(c ? [{key:"hourly:chicago",name:"Chicago",country:"United States",frequency:"hourly",state:c.expired?"expired":"issued",unit:"Reported incidents",
      forecast:{target:c.target_hour,expected:c.expected_incidents,observed:null},
      history:(reads.verified?.value || []).filter(r=>r.status==="compared_with_published_counts").map(r=>({target:r.target_hour,expected:r.expected_incidents,observed:r.observed,error:r.observed-r.expected_incidents}))}] : []),
    ...(s ? [{key:"hourly:sanfrancisco",name:"San Francisco",country:"United States",frequency:"hourly",state:s.expired||s.stale?"expired or stale":"issued",unit:"Dispatch-based expected reports",
      forecast:{target:s.forecast.target,expected:s.forecast.estimates.with_dispatch,observed:null},
      history:(s.prospective?.comparisons || []).map(r=>({target:r.target,expected:r.with_dispatch,observed:r.observed,error:r.observed-r.with_dispatch}))}] : []),
    ...Object.entries(regions?.areas || {}).map(([name,r])=>({key:"monthly:"+name,name,country:"United Kingdom",frequency:"monthly",state:"unvalidated estimate",unit:"Police reports",forecast:{target:regions!.target,expected:r.estimate,observed:null},history:[],dataNote:"Monthly model, not hourly"})),
    ...Object.entries(atlas?.sources || {}).filter(([key])=>!daily.some(d=>d.key==="daily:"+key)).map(([key,l])=>({key:"coverage:"+key,name:l.city,country:l.country,frequency:"observation only",state:l.state,unit:"Official sample reports",history:[],reason:"No published daily forecast",url:l.source_url})),
  ];
  const selectedSeries=series.find(l=>l.key===analysisKey&&matchesCountry(l,country));
  const active=analysisKey==="filtered-empty"?undefined:selectedSeries||series.find(l=>matchesCountry(l,country)&&l.frequency==="hourly"&&l.forecast)||series.find(l=>matchesCountry(l,country)&&l.forecast)||series.find(l=>matchesCountry(l,country));
  const changeCountry=(code:string)=>{setCountry(code);setPlaces([]);setSelected("all");setAnalysisKey("");setPoint(undefined)};
  const countryStatus:CountryStatus={};
  for(const l of series){
    const state=l.forecast&&l.state!=="retained_after_error"?"forecast":l.state==="historical_only"&&l.observations?.length?"history":l.state==="retained_after_error"?"retained":"unverified";
    for(const code of new Set(l.countryCode||l.territoryCode?[l.countryCode,l.territoryCode].filter(Boolean) as string[]:countryCodes.filter(code=>matchesCountry(l,code)))){
      const order=["unverified","retained","history","forecast"];
      if(order.indexOf(state)>order.indexOf(countryStatus[code]||"unverified"))countryStatus[code]=state;
    }
  }
  const selectSeries = (key:string) => { setAnalysisKey(key); const mapKey=key.split(":")[1]; if (key.startsWith("schedule:")&&hourly?.locations[mapKey]) {setMapMode("forecast");setSelected(mapKey)} else if (atlas?.sources[mapKey]) {setMapMode("observed");setSelected(mapKey)} else if (key.startsWith("unsupported:")) setSelected("all"); };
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

  return <section className={panel} aria-label="Public forecast engine">
    <div className="monitor-intro" id="public-overview">
      <div><h2>Global forecast operations</h2><p>Official reports, forecast errors and model retraining by location.</p></div>
      <LiveClock zone={selected==="all"?undefined:hourly?.locations[selected]?.timezone}/><div className="monitor-actions"><button className={btn} onClick={() => { void load(); void loadStatus();void loadAnnual();if(regional)void loadRegional(regional); }}>Read saved data</button><a href="#verification" className={btn}>Forecast audit</a></div>
    </div>
    <div className="command-grid">
    <div className="command-left">
    <section className={card} id="live-map">
      <div className="monitor-heading"><div><h2>Official report map</h2><p>{mapMode==="forecast"?"Daily / hourly aggregate forecast coverage":mapMode==="coverage"?"Country and territory data availability":"Observed aggregate coverage"}</p></div><span className="monitor-tag">H3 cells</span></div>
      <p className="text-sm text-slate-300">Approx. 460 m cell edge. Zoom to inspect aggregate counts. Uncovered areas are unknown; cells never identify individual incidents.</p>
      {mapMode!=="coverage"&&<label className="map-filter">Map coverage<select value={selected} onChange={e => {setSelected(e.target.value);setCountry("");setPoint(undefined); const key=(mapMode==="forecast"?"schedule:":"daily:")+e.target.value; if (series.some(l=>l.key===key)) setAnalysisKey(key);}}><option value="all">World map</option>{Object.entries(mapData?.sources || {}).map(([key, source]) => <option key={key} value={key}>{source.city}</option>)}</select></label>}
      <label className="map-filter">Map layer<select value={mapMode} onChange={e=>{setMapMode(e.target.value as "observed"|"forecast"|"coverage");setSelected("all");setMapHour(null);setFollowClock(false)}}><option value="coverage">Global data coverage</option><option value="observed">Published observations</option><option value="forecast">H3 aggregate estimates</option></select></label>
      {mapMode==="forecast"&&<label className="map-filter">Forecast interval<select value={followClock?"follow":mapHour===null?"daily":String(mapHour)} onChange={e=>{setFollowClock(e.target.value==="follow");setMapHour(e.target.value==="daily"||e.target.value==="follow"?null:Number(e.target.value))}}><option value="follow">Follow each location’s current local hour</option><option value="daily">Latest issued daily total</option>{Array.from({length:24},(_,h)=><option key={h} value={h}>{String(h).padStart(2,"0")}:00 local hour</option>)}</select></label>}
      {mapMode==="forecast"&&<div className="forecast-timeline" aria-label="Forecast issuance timeline">
        <p className="monitor-meta">{followClock?"Following current local date and hour; only earlier saved issuances for that hour are shown.":"Browsing the latest saved target date, not current incidents."}</p>
        {Object.entries(predictedAtlas?.sources||{}).filter(([key])=>selected==="all"||selected===key).map(([key,v])=><div className="timeline-row" key={key}><strong>{v.city}</strong><span>{v.since||"No target"} {v.forecastHour!=null?String(v.forecastHour).padStart(2,"0")+":00":"daily"} · {v.timezone||"zone unknown"}</span><span>{v.cells.length?`${v.cells.length} issued cells`:"No issued cells for this interval"}</span></div>)}
      </div>}
      <div className="observed-map-frame"><Suspense fallback={<p>Loading map…</p>}><ObservedMap data={mapData} selected={selected} forecast={mapMode==="forecast"} forecastHour={mapHour} coverage={mapMode==="coverage"} country={country} countryStatus={countryStatus} onCountry={changeCountry} point={point} places={places} /></Suspense></div>
      <div className="map-legend">{mapMode==="coverage"?<><span><i style={{background:"#24af9c"}}/>Issued estimate</span><span><i style={{background:"#6791d1"}}/>History</span><span><i style={{background:"#af8b65"}}/>Retained</span><span><i style={{background:"#43586b"}}/>Unverified / not loaded</span></>:<span><i />{mapMode==="forecast"?"Estimated aggregate counts":"Official sampled area"}</span>}<span>Zoom using + / −</span></div>
      {mapMode==="coverage"&&<CoverageExplorer country={country} onCountry={changeCountry} onPlace={setPoint} onPlaces={setPlaces}/>}
      {mapMode==="forecast" && <p className="monitor-meta">Estimated provider counts for eligible resolution-8 cells only. Hourly selections show only cells with separately benchmarked hourly schedules; missing cells remain unknown. No exact event or individual prediction. {readError(reads["global-hourly"])}</p>}
      {mapMode==="observed" && (atlas ? <>
        <p className="text-sm text-slate-300 mt-2">{readError(reads.observed)} · collected {shortDate(atlas.fetched_at)} UTC · up to {atlas.row_limit.toLocaleString()} rows per source over {atlas.window_days} days</p>

        {!Object.values(atlas.sources).some(source => source.cells.length) && <p className="text-sm text-amber-200">No displayable aggregate cells yet.</p>}
        <details className="coverage-details"><summary className="monitor-summary">Official sources and coverage details</summary><div className="mt-3 divide-y divide-slate-700">{Object.values(atlas.sources).map(source => <div className="py-2 text-sm" key={source.source}>
          <p className="font-medium">{source.city}, {source.country} · <span className={source.state === "sampled" ? "text-emerald-300" : "text-amber-300"}>{stateName(source.state)}</span></p>
          {source.state === "sampled" || source.state === "retained_after_error" ? <p>{fmtNum(source.crime_reports)} qualifying sampled reports · {fmtNum(source.displayed_cells)} displayed cells · latest report date {source.latest_report_date || "Unknown"}{source.capped ? " · sample limit reached" : ""}</p> : <p>Count unknown; no usable current sample.</p>}
          <a className="text-sky-300" href={source.source_url} target="_blank" rel="noreferrer">Official source</a>
        </div>)}</div></details>
      </> : <p className="text-sm text-amber-200 mt-3">{readError(reads.observed)}. Waiting for the next successful server refresh.</p>)}
    </section>
      <ForecastList series={series} selected={active?.key || ""} onSelect={selectSeries} onFilterSelect={setAnalysisKey} country={country} onCountry={changeCountry} />
      <NewsFeed feed={feed} status={readError(reads.headlines)} />
      <CalculationChart series={active} />
    </div>
    <aside className="command-right">
      <section className={card}><h2>Durable D1 synchronization</h2><p className="monitor-meta">{d1Status?"D1 receipt: "+stateName(d1Status.state):"Not verified"+(d1Error?" ("+d1Error+")":"")}</p>{Object.entries(d1Status?.cities||{}).map(([city,v])=><p key={city} className="monitor-meta">{city} · {stateName(v.state)} · {v.target||"No target"}</p>)}<button className={btn} onClick={()=>void loadD1()}>Verify saved receipts</button></section>
      <section className={card}><h2>Regional official reports</h2><label className="map-filter">Regional dataset<select value={regional} onChange={e=>{setRegional(e.target.value as RegionalKey|"");setAnalysisKey("")}}><option value="">Choose a report</option>{REGIONAL_VIEWS.map(v=><option value={v} key={v}>{v.replace("regional-","").replaceAll("-"," ")}</option>)}</select></label>{regional&&<><p className="monitor-meta">{regionalLoading?"Loading regional report…":readError(reads[regional])} · only selected report is loaded; annual geographic levels overlap.</p><button className={btn} onClick={()=>void loadRegional(regional)} disabled={regionalLoading}>Read regional report</button></>}</section>

      <section className={card}><h2>Saved source health</h2><p className="monitor-meta">Read-only checks. An unavailable dataset is not a zero incident count.</p>{[...keys,...NATIONAL_VIEWS,...REGIONAL_VIEWS].map(view=><div className="audit-row" key={view}><strong>{view}</strong><span>{reads[view]?readError(reads[view]):REGIONAL_VIEWS.includes(view as RegionalKey)?"Select regional report to check":"Checking…"}</span>{job?.sources?.[view==="latest"?"chicago":view]&&<small>Last job: {stateName(job.sources[view==="latest"?"chicago":view])}</small>}</div>)}</section>
      <ComparisonPanel series={active} />
      <CellVerification location={active?.key.startsWith("schedule:")?hourly?.locations[active.key.slice(9)]:undefined} />
      <RetrainPanel series={active} jobState={job ? stateName(job.state) : "Unknown"} />
      <details className={card}><summary className="monitor-summary">Hourly and H3 source coverage</summary><p className="monitor-meta">{readError(reads["global-hourly"])}. All other locations require verified timestamped records.</p>{Object.entries(hourly?.locations||{}).map(([key,l])=><p key={key} className="monitor-meta">{l.name} · {l.state.replaceAll("_"," ")} · {fmtNum(l.source_rows)} source rows · {l.h3?Object.keys(l.h3.cells).length:"—"} eligible H3 cells</p>)}{Object.entries(hourly?.unsupported||{}).map(([key,reason])=><p className="monitor-meta" key={key}>{key} · {reason}</p>)}</details>
      <details className={card}><summary className="monitor-summary">International source coverage</summary>{NATIONAL_VIEWS.map(view=>{const report=reads[view]?.value;return <p key={view} className="monitor-meta">{view.replace("national-","")} · {readError(reads[view])}{report ? ` · ${fmtNum(report.source_rows)} provider rows · ${fmtNum(Object.keys(report.locations).length)} series`:""}</p>})}</details>
      <p className="monitor-meta">{readError(reads.global)}{global ? ` · daily data saved ${shortDate(global.fetched_at)} UTC` : " · Global daily models await server refresh."} · National reports are annual; locations without official data remain unknown.</p>
    <div className={card}>
      <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-semibold">Forecast notifications</h3><button className={btn} onClick={enableNotifications}>{notify ? "Turn off browser notifications" : "Enable browser notifications"}</button></div>
      <p className="text-sm text-slate-300">New issuances appear here. Optional browser notifications work while Overview is open; they are not emergency alerts or background push.</p>
      <ul className="text-sm space-y-1 mt-2">{upcoming.map(item => <li key={item.name}>{item.name} · {item.target} · {displayed(item.count)} expected reports · {item.expired ? "Hour started/ended" : "Issued estimate"}</li>)}</ul>
      {!upcoming.length && <p className="text-sm text-slate-400">No issuance available yet.</p>}
      {notificationText && <p className="text-sky-200 text-sm mt-2" role="status">{notificationText}</p>}
    </div>
    </aside>
    </div>
    <p className="monitor-meta" role="status">Refresh: {job ? stateName(job.state) : "Status unavailable"}{job?.finished_at ? ` · ${shortDate(job.finished_at)} UTC` : ""}</p>
  </section>;
}
