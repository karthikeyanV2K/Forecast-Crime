import { useState } from "react";
import { countryCodes } from "./countryCatalog";
import { fmtNum, shortDate } from "./AppParts";
export type Score = { target: string; expected: number; observed: number | null; error?: number | null; correction?: number; raw_expected?: number; issued_at?: string };
export type DailyModel = { model: string; raw_expected: number; correction: number; expected: number; training_days: number; backtest_days: number; baseline_mae: number; candidate_mae: number; recent_backtest: Score[]; comparison_kind: string };
export type LocationForecast = { name: string; country: string; frequency?: string; timezone?: string; state: string; reason?: string; source_url?: string; count_unit?: string; through?: string; trained_at?: string; target?: string; forecast?: Score; metrics?: DailyModel; issued?: Score[] };
export type GlobalSnapshot = { fetched_at: string; model: string; locations: Record<string, LocationForecast>; disclaimer: string };
export type Series = { key: string; name: string; frequency: string; country: string; state: string; unit: string; forecast?: Score; history: Score[]; retrospective?: Score[]; model?: DailyModel; trained_at?: string; through?: string; url?: string; reason?: string; dataNote?: string };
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
export function ForecastList({ series, selected, onSelect }: {series: Series[]; selected: string; onSelect:(key:string)=>void}) {
  const [country,setCountry] = useState("");
  const displayNames = new Intl.DisplayNames(["en"], {type:"region"});
  const selectedCountry = country ? displayNames.of(country) : "";
  const shown = series.filter(l=>!country || l.country===selectedCountry || (country==="US"&&l.country==="United States") || (country==="GB"&&l.country==="United Kingdom"));
  return <section className="monitor-card" id="city-forecasts">
    <div className="monitor-heading"><div><h2>Forecasts by location</h2><p>Each provider and time interval is separate.</p></div></div>
    <label className="map-filter">Country or territory<select value={country} onChange={e=>{setCountry(e.target.value); const name=displayNames.of(e.target.value || "US"); const first=series.find(l=>l.country===name); if(e.target.value) onSelect(first?.key || "unsupported:"+e.target.value); else onSelect("");}}><option value="">All connected locations</option>{countryCodes.map(code=>({code,name:displayNames.of(code)||code})).sort((a,b)=>a.name.localeCompare(b.name)).map(o=><option key={o.code} value={o.code}>{o.name}</option>)}</select></label>
    <div className="location-list">
      {shown.map(l => <button type="button" className={"location-row"+(selected===l.key?" active":"")} key={l.key} onClick={()=>onSelect(l.key)} aria-pressed={selected===l.key}>
        <span><strong>{l.name}</strong><small>{l.country} · {l.frequency}</small></span>
        <span><b>{number(l.forecast?.expected)}</b><small>{l.state.replaceAll("_"," ")}</small></span>
      </button>)}
      {!shown.length && <p className="monitor-warning">No connected official forecasting series for this country or territory. Counts unknown.</p>}
    </div>
  </section>;
}
export function CalculationChart({ series }: {series?: Series}) {
  const actuals = series?.history.filter(observed) || [];
  const replay = !actuals.length;
  const data = (replay ? series?.retrospective || [] : actuals).slice(-10);
  const max = Math.max(1,...data.flatMap(r=>[r.expected,r.observed || 0]));
  return <section className="monitor-card" id="calculation">
    <div className="monitor-heading"><div><h2>Prediction calculation</h2><p>{series?.name || "Select a location"} · {series?.frequency || "—"}</p></div></div>
    <div className="chart-legend"><span><i className="expected-key"/>Expected</span><span><i className="actual-key"/>Published records</span></div>
    {!data.length ? <p className="monitor-meta">No comparable records available yet. Missing outcomes are not zeros.</p> : <>
    <p className="monitor-meta">{replay ? "Retrospective rolling evaluation (not issued live predictions)." : "Saved prospective forecasts matched to published records."}</p>
    <div className="calculation-chart" aria-label="Expected versus published counts">
      {data.map(r=><div className="calc-column" key={r.target} title={`${r.target}: predicted ${number(r.expected)}, observed ${number(r.observed)}`}><div className="calc-bars"><i style={{height:`${r.expected/max*100}%`}}/><i style={{height:`${(r.observed || 0)/max*100}%`}}/></div><small>{r.target.slice(5,10)}</small></div>)}
    </div><p className="monitor-meta">Counts use the selected source's own record unit. Hover or tap to inspect values.</p></>}
  </section>;
}
export function ComparisonPanel({ series }: {series?: Series}) {
  const comparable = series?.history.filter(observed) || [];
  const last = comparable.at(-1), forecast=series?.forecast;
  return <section className="monitor-card" id="verification">
    <div className="monitor-heading"><div><h2>Prediction vs reported</h2><p>{series?.name || "Select a location"} · {series?.unit || "Unknown unit"}</p></div></div>
    {series?.reason && <p className="monitor-warning">{series.reason}</p>}
    <div className="comparison-grid"><div><small>Expected next period</small><strong>{number(forecast?.expected)}</strong></div><div><small>Most recent scored actual</small><strong>{number(last?.observed)}</strong></div></div>
    <p className="monitor-meta">Target {forecast?.target || "Not issued"} · {series?.state.replaceAll("_"," ") || "No data"}</p>
    {last ? <div className="comparison-result"><p>Matched target: {last.target}</p><p>Forecast <b>{number(last.expected)}</b> · Observed <b>{number(last.observed)}</b></p><p>Signed error (actual − predicted) <b>{errorText(last.error ?? (last.observed! - last.expected))}</b></p><p>Mean absolute error · {number(comparable.reduce((sum,r)=>sum+Math.abs(r.observed! - r.expected),0)/comparable.length)} over {comparable.length} matched periods.</p></div> : <p className="monitor-warning">Prospective scoring pending. No claim of live forecast accuracy yet.</p>}
    {series?.url && <a className="text-sky-300 text-sm" href={series.url} target="_blank" rel="noreferrer">Official source</a>}
  </section>;
}
export function RetrainPanel({ series, jobState }: {series?: Series; jobState: string}) {
  const m=series?.model;
  return <section className="monitor-card" id="retraining"><div className="monitor-heading"><div><h2>Model retraining</h2><p>Recorded model state and correction</p></div><span className="monitor-tag">{jobState}</span></div>
    {m ? <><div className="comparison-grid"><div><small>Original estimate</small><strong>{number(series?.forecast?.raw_expected ?? m.raw_expected)}</strong></div><div><small>Applied correction</small><strong>{errorText(series?.forecast?.correction ?? m.correction)}</strong></div><div><small>Baseline MAE</small><strong>{number(m.baseline_mae)}</strong></div><div><small>Candidate MAE</small><strong>{number(m.candidate_mae)}</strong></div></div>
    <p className="monitor-meta">{fmtNum(m.training_days)} training days · {fmtNum(m.backtest_days)} evaluation days · data through {series?.through || "—"}</p><p className="monitor-meta">Last fit: {shortDate(series?.trained_at)} UTC. Rolling evaluation uses later published counts; historical revision timing is unverified.</p></> : <p className="monitor-meta">No saved daily retraining metrics for this selection. Hourly/monthly models remain separate.</p>}
  </section>;
}
