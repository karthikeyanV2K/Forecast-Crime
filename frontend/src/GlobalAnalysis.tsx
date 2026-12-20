import { useState } from "react";
import { countryCodes } from "./countryCatalog";
import { fmtNum, shortDate } from "./AppParts";
export type Score = { target: string; expected: number; observed: number | null; error?: number | null; correction?: number; raw_expected?: number; issued_at?: string };
export type DailyModel = { model: string; raw_expected: number; correction: number; expected: number; training_days?: number; backtest_days?: number; training_years?: number; backtest_periods?: number; horizon_years?: number; baseline_mae: number; candidate_mae: number; recent_backtest: Score[]; comparison_kind: string };
export type LocationForecast = { name: string; country: string; frequency?: string; timezone?: string; state: string; reason?: string; source_url?: string; count_unit?: string; through?: string; trained_at?: string; target?: string; forecast?: Score; metrics?: DailyModel; issued?: Score[] };
export type GlobalSnapshot = { fetched_at: string; model: string; locations: Record<string, LocationForecast>; disclaimer: string };
export type NationalSeries = Omit<LocationForecast,"name"> & { country_code: string; category: string; history: [number,number][] };
export type NationalSnapshot = { fetched_at:string; report:string; publisher:string; locations:Record<string,NationalSeries>; source_rows:number };
export const NATIONAL_VIEWS = ["national-homicide","national-violent","national-property","national-corruption","national-trafficking","national-environment","national-rate"] as const;
export type NationalKey = typeof NATIONAL_VIEWS[number];
export type Series = { key: string; name: string; frequency: string; country: string; countryCode?: string; category?: string; observations?: [number,number][]; state: string; unit: string; forecast?: Score; history: Score[]; retrospective?: Score[]; model?: DailyModel; trained_at?: string; through?: string; url?: string; reason?: string; dataNote?: string; schedule?: {day:string; expected:number[]; issued_at:string}; timezone?:string };
const number = (v?: number | null) => typeof v === "number" && Number.isFinite(v) ? v.toFixed(2) : "—";
const errorText = (v?: number | null) => typeof v === "number" && Number.isFinite(v) ? (v > 0 ? "+" : "") + v.toFixed(2) : "Pending";
const observed = (r: Score) => typeof r.observed === "number" && Number.isFinite(r.observed);
export function dailySeries(data?: GlobalSnapshot): Series[] {
  return Object.entries(data?.locations || {}).map(([key, l]) => ({
    key: "daily:"+key, name:l.name, country:l.country, frequency:l.frequency || "unknown",
    state:l.state, unit:l.count_unit || "Official records", forecast:l.forecast, history:l.issued || [],
    retrospective:l.metrics?.recent_backtest, model:l.metrics, trained_at:l.trained_at, through:l.through,
    url:l.source_url, reason:l.reason
  }));
}
export type HourlyLocation = LocationForecast & {forecast_day?:{day:string;expected:number[];issued_at:string}; source_rows?:number; geocoded_rows?:number; h3?:{target:string;state:string;cells:Record<string,{expected:number;boundary:[number,number][];center:[number,number]}>}};
export type HourlySnapshot = {fetched_at:string; locations:Record<string,HourlyLocation>;unsupported:Record<string,string>};
export function hourlySeries(data?:HourlySnapshot):Series[] {
 return Object.entries(data?.locations||{}).map(([key,l])=>({key:"schedule:"+key,name:l.name,country:l.country,frequency:"hourly",state:l.state,unit:l.count_unit||"Provider records",forecast:l.forecast,history:l.issued||[],retrospective:l.metrics?.recent_backtest,model:l.metrics,trained_at:l.trained_at,through:l.through,url:l.source_url,reason:l.reason,schedule:l.forecast_day,timezone:l.timezone,dataNote:"24-hour schedule issued in advance; reporting lag applies. Not a live dispatch feed."}));
}
export function nationalSeries(view: NationalKey, data?: NationalSnapshot): Series[] {
  return Object.entries(data?.locations || {}).map(([key,l])=>({
    key:view+":"+key,name:l.country,country:l.country,countryCode:l.country_code,category:l.category,
    frequency:"annual",state:l.state,unit:l.count_unit || "Official records",forecast:l.forecast,
    history:l.issued || [],observations:l.history,retrospective:l.metrics?.recent_backtest,model:l.metrics,
    trained_at:l.trained_at,through:l.through,url:l.source_url,reason:l.reason,
    dataNote:(data?.publisher || "Official source")+" · annual national/territory series, not local or live"
  }));
}
export function ForecastList({ series, selected, onSelect }: {series: Series[]; selected: string; onSelect:(key:string)=>void}) {
  const [country,setCountry] = useState("");
  const [query,setQuery] = useState("");
  const [frequency,setFrequency] = useState("");
  const [limit,setLimit] = useState(40);
  const displayNames = new Intl.DisplayNames(["en"], {type:"region"});
  const matchesCountry = (l:Series,code:string) => !code || l.countryCode===code || (!l.countryCode && (l.country===displayNames.of(code) || (code==="US"&&l.country==="United States") || (code==="GB"&&l.country==="United Kingdom")));
  const shown = series.filter(l=>matchesCountry(l,country) && (!frequency||l.frequency===frequency) && (!query.trim()||[l.name,l.country,l.category,l.unit].some(v=>v?.toLowerCase().includes(query.trim().toLowerCase()))));
  return <section className="monitor-card" id="city-forecasts">
    <div className="monitor-heading"><div><h2>Forecasts by location</h2><p>Each provider and time interval is separate.</p></div></div>
    <label className="map-filter">Country or territory<select value={country} onChange={e=>{const code=e.target.value;setCountry(code);setLimit(40);const first=series.find(l=>matchesCountry(l,code));onSelect(code ? first?.key || "unsupported:"+code : "");}}><option value="">All connected locations</option>{countryCodes.map(code=>({code,name:displayNames.of(code)||code})).sort((a,b)=>a.name.localeCompare(b.name)).map(o=><option key={o.code} value={o.code}>{o.name}</option>)}</select></label>
    <div className="news-filters"><label>Interval<select value={frequency} onChange={e=>{setFrequency(e.target.value);setLimit(40)}}><option value="">All intervals</option><option value="hourly">Hourly</option><option value="day">Daily</option><option value="monthly">Monthly</option><option value="annual">Annual</option></select></label><label>Crime category or place<input type="search" value={query} placeholder="Search source records" onChange={e=>{setQuery(e.target.value);setLimit(40)}}/></label></div>
    <p className="monitor-meta">{shown.length.toLocaleString()} matching series · national counts and rates are not combined.</p>
    <div className="location-list">
      {shown.slice(0,limit).map(l => <button type="button" className={"location-row"+(selected===l.key?" active":"")} key={l.key} onClick={()=>onSelect(l.key)} aria-pressed={selected===l.key}>
        <span><strong>{l.name}</strong><small>{l.category || l.country} · {l.frequency}</small></span>
        <span><b>{number(l.forecast?.expected)}</b><small>{l.state.replaceAll("_"," ")}</small></span>
      </button>)}
      {!shown.length && <p className="monitor-warning">No connected official forecasting series for this country or territory. Counts unknown.</p>}
    </div>{shown.length>limit && <button className="monitor-button" onClick={()=>setLimit(n=>n+40)}>Show more ({shown.length-limit})</button>}
  </section>;
}
export function CalculationChart({ series }: {series?: Series}) {
  const actuals = series?.history.filter(observed) || [];
  const replay = !actuals.length;
  const comparative = (replay ? series?.retrospective || [] : actuals).slice(-10);
  const historical = !comparative.length && !!series?.observations?.length;
  const data = historical ? (series?.observations||[]).slice(-16).map(([year,n])=>({target:String(year),expected:0,observed:n})) : comparative;
  const max = Math.max(1,...data.flatMap(r=>[r.expected,r.observed || 0]));
  return <section className="monitor-card" id="calculation">
    <div className="monitor-heading"><div><h2>Prediction calculation</h2><p>{series?.name || "Select a location"} · {series?.frequency || "—"}</p></div></div>
    <div className="chart-legend">{!historical && <span><i className="expected-key"/>Expected</span>}<span><i className="actual-key"/>Published records</span></div>
    {!data.length ? <p className="monitor-meta">No comparable records available yet. Missing outcomes are not zeros.</p> : <>
    <p className="monitor-meta">{historical ? "Published historical observations only (not forecasts)." : replay ? "Retrospective rolling evaluation (not issued live predictions)." : "Saved prospective forecasts matched to published records."}</p>
    <div className="calculation-chart" aria-label="Expected versus published counts">
      {data.map(r=><div className="calc-column" key={r.target} title={`${r.target}: predicted ${historical?"—":number(r.expected)}, observed ${number(r.observed)}`}><div className="calc-bars">{!historical&&<i style={{height:`${r.expected/max*100}%`}}/>}<i style={{height:`${(r.observed || 0)/max*100}%`}}/></div><small>{r.target.length===4?r.target:r.target.includes("T")?r.target.slice(11,16):r.target.slice(5,10)}</small></div>)}
    </div><p className="monitor-meta">Counts use the selected source's own record unit. Hover or tap to inspect values.</p></>}
  </section>;
}
export function ComparisonPanel({ series }: {series?: Series}) {
  const comparable = series?.history.filter(observed) || [];
  const last = comparable.at(-1), forecast=series?.forecast;
  return <section className="monitor-card" id="verification">
    <div className="monitor-heading"><div><h2>Prediction vs reported</h2><p>{series?.name || "Select a location"} · {series?.unit || "Unknown unit"}</p></div></div>
    {series?.dataNote && <p className="monitor-meta">{series.dataNote}</p>}{series?.category && <p className="monitor-meta">{series.category} · last reported {series.through||"—"}</p>}{series?.reason && <p className="monitor-warning">{series.reason}</p>}
    <div className="comparison-grid"><div><small>{series?.schedule?"Expected first scheduled hour":"Expected next period"}</small><strong>{number(forecast?.expected)}</strong></div><div><small>Most recent scored actual</small><strong>{number(last?.observed)}</strong></div></div>
    <p className="monitor-meta">Target {forecast?.target || "Not issued"} · {series?.state.replaceAll("_"," ") || "No data"}</p>
    {series?.schedule && <details open><summary className="monitor-summary">24-hour forecast · {series.schedule.day} ({series.timezone})</summary><div className="location-list">{series.schedule.expected.map((value,h)=><div className="location-row" key={h}><span>{String(h).padStart(2,"0")}:00</span><b>{number(value)}</b></div>)}</div></details>}
    {last ? <div className="comparison-result"><p>Matched target: {last.target}</p><p>Forecast <b>{number(last.expected)}</b> · Observed <b>{number(last.observed)}</b></p><p>Signed error (actual − predicted) <b>{errorText(last.error ?? (last.observed! - last.expected))}</b></p><p>Mean absolute error · {number(comparable.reduce((sum,r)=>sum+Math.abs(r.observed! - r.expected),0)/comparable.length)} over {comparable.length} matched periods.</p></div> : <p className="monitor-warning">Prospective scoring pending. No claim of live forecast accuracy yet.</p>}
    {series?.url && <a className="text-sky-300 text-sm" href={series.url} target="_blank" rel="noreferrer">Official source</a>}
  </section>;
}
export function RetrainPanel({ series, jobState }: {series?: Series; jobState: string}) {
  const m=series?.model;
  return <section className="monitor-card" id="retraining"><div className="monitor-heading"><div><h2>Model retraining</h2><p>Recorded model state and correction</p></div><span className="monitor-tag">{jobState}</span></div>
    {m ? <><div className="comparison-grid"><div><small>Original estimate</small><strong>{number(series?.forecast?.raw_expected ?? m.raw_expected)}</strong></div><div><small>Applied correction</small><strong>{errorText(series?.forecast?.correction ?? m.correction)}</strong></div><div><small>Baseline MAE</small><strong>{number(m.baseline_mae)}</strong></div><div><small>Candidate MAE</small><strong>{number(m.candidate_mae)}</strong></div></div>
    <p className="monitor-meta">{fmtNum(m.training_years??m.training_days)} training {m.training_years!==undefined?"years":"days"} · {fmtNum(m.backtest_periods??m.backtest_days)} evaluation periods · data through {series?.through || "—"}</p><p className="monitor-meta">Last fit: {shortDate(series?.trained_at)} UTC. Rolling evaluation uses later published counts; historical revision timing is unverified.</p></> : <p className="monitor-meta">No saved retraining metrics for this selection. No accuracy is implied.</p>}
  </section>;
}
