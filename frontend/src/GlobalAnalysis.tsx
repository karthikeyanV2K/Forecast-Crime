import { useEffect, useState } from "react";
import { countryCodes, matchesCountry } from "./countryCatalog";
import { fmtNum, shortDate } from "./AppParts";
import ForecastCharts from "./ForecastCharts";
import { recentHourlyRows, upcomingHourlyRows } from "./forecastTimeline";
import { comparison } from "./verificationRows";
import { periodLabel, targetTiming } from "./savedFreshness";
export type Interval = {radius:number;nominal_coverage:number;calibration_days?:number;calibration_months?:number;method:string};
export type Score = { target: string; expected: number; observed: number | null; error?: number | null; correction?: number; raw_expected?: number; issued_at?: string; interval?:Interval };
export type DailyModel = { selected?:string; benchmark?:{state?:string;selected?:string;validation_mae?:Record<string,number>;holdout_mae?:Record<string,number>;validation_days?:number;holdout_days?:number}; model: string; raw_expected: number; correction: number; expected: number; training_days?: number; backtest_days?: number; training_months?:number; backtest_months?:number; training_years?: number; backtest_periods?: number; horizon_years?: number; baseline_mae: number; candidate_mae: number; recent_backtest: Score[]; comparison_kind: string };
export type Prospective = {state:string; matched_periods:number; matched_days?:number; matched_months?:number; complete_days?:number; partial_days?:number; minimum_complete_days?:number; skill_state?:string; paired_baseline_complete_days?:number; interval_state?:string; pending_periods:number; paired_baseline_periods:number; mae?:number; rmse?:number; mean_signed_error?:number; poisson_deviance?:number|null; paired_baseline_mae?:number; paired_model_mae?:number; paired_improvement_pct?:number|null; interval_matched_periods?:number; interval_covered_periods?:number; interval_coverage?:number; interval_matched_days?:number; interval_day_coverage?:number|null; interval_matched_months?:number; interval_month_coverage?:number|null; unit?:string; unique_issued_cells?:number};
export type LocationForecast = { name: string; category?:string; region_code?:string; publisher?:string; source_history_start?:string; source_history_end?:string; source_observations?:number; source_note?:string; assumed_reporting_lag_days?:number; source_release_frequency?:string; country: string; frequency?: string; country_code?:string; timezone?: string; state: string; reason?: string; source_url?: string; count_unit?: string; through?: string; trained_at?: string; target?: string; forecast?: Score; metrics?: DailyModel; prospective?:Prospective; issued?: Score[] };
export type GlobalSnapshot = { fetched_at: string; model: string; locations: Record<string, LocationForecast>; disclaimer: string };
export type NationalSeries = Omit<LocationForecast,"name"> & { country_code: string; territory_code?:string; name?:string; region_code?:string; level?:string; category: string; history: [number,number][] };
export type NationalSnapshot = { fetched_at:string; report:string; publisher:string; locations:Record<string,NationalSeries>; source_rows:number };
export const NATIONAL_VIEWS = ["national-homicide","national-violent","national-property","national-corruption","national-trafficking","national-environment","national-rate"] as const;
export const REGIONAL_VIEWS = ["regional-europe","regional-europe-assault","regional-europe-robbery","regional-europe-burglary","regional-europe-residential-burglary","regional-europe-theft","regional-europe-motor-theft","regional-colombia-homicide","regional-colombia-injury"] as const;
export type RegionalKey=typeof REGIONAL_VIEWS[number];
export type NationalKey = typeof NATIONAL_VIEWS[number] | RegionalKey;
type HourlyDay = {day:string;expected:number[];observed?:number[];issued_at:string;interval?:Interval};
export type Series = {scheduleLedger?:HourlyDay[];  key: string; name: string; frequency: string; country: string; countryCode?: string; territoryCode?:string; regionCode?:string; category?: string; observations?: [number,number][]; state: string; unit: string; forecast?: Score; history: Score[]; retrospective?: Score[]; model?: DailyModel; prospective?:Prospective; trained_at?: string; through?: string; url?: string; reason?: string; dataNote?: string; schedule?: {day:string; expected:number[]; issued_at:string;interval?:Interval}; timezone?:string };
const number = (v?: number | null) => typeof v === "number" && Number.isFinite(v) ? v.toFixed(2) : "—";
const errorText = (v?: number | null) => typeof v === "number" && Number.isFinite(v) ? (v > 0 ? "+" : "") + v.toFixed(2) : "Pending";
const observed = (r: Score) => comparison(r.expected,r.observed)?.actual!=null;
const timing=(series:Series|undefined,now:Date)=>targetTiming(series?.schedule?.day||series?.forecast?.target,series?.frequency,series?.timezone,now);
const isIssuedCalibration=(i:Interval)=>i.method==="hourly_daily_max_abs_issued_residual";
function historyNote(l:LocationForecast) {
 const parts=[l.source_release_frequency?"Release: "+l.source_release_frequency:undefined,l.assumed_reporting_lag_days!==undefined?"Assumed reporting lag: "+l.assumed_reporting_lag_days+" days":undefined,l.source_history_start&&l.source_history_end?"Source history: "+l.source_history_start+" to "+l.source_history_end:undefined,l.source_observations!==undefined?fmtNum(l.source_observations)+" source periods":undefined,l.source_note];
 return parts.filter(Boolean).join(" · ");
}
export function dailySeries(data?: GlobalSnapshot): Series[] {
  return Object.entries(data?.locations || {}).map(([key, l]) => ({
    key: "daily:"+key, name:l.name, country:l.country, countryCode:l.country_code, category:l.category, regionCode:l.region_code, frequency:l.frequency || "unknown",
    state:l.state, unit:l.count_unit || "Official records", forecast:l.forecast, history:l.issued || [],
    retrospective:l.metrics?.recent_backtest, model:l.metrics, prospective:l.prospective, trained_at:l.trained_at, through:l.through,
    url:l.source_url, reason:l.reason, timezone:l.timezone, dataNote:historyNote(l)||undefined
  }));
}
export type HourlyLocation = LocationForecast & {history_archive_status?:{state:string;days:number;first?:string;last?:string;partition_state?:string};h3_geometry?:Record<string,{boundary:[number,number][];center:[number,number]}>;issued_days?:HourlyDay[];forecast_day?:{day:string;expected:number[];issued_at:string;interval?:Interval}; source_rows?:number; geocoded_rows?:number; h3_prospective?:Prospective; h3_hourly_prospective?:Prospective; h3_hourly_issued?:{day:string;expected:Record<string,number[]>;observed?:Record<string,number[]>;issued_at:string}[]; h3?:{target:string;state:string;cells:Record<string,{expected:number;hourly_expected?:number[];boundary:[number,number][];center:[number,number]}>}};
export type HourlySnapshot = {fetched_at:string; locations:Record<string,HourlyLocation>;unsupported:Record<string,string>};
export function hourlySeries(data?:HourlySnapshot):Series[] {
 return Object.entries(data?.locations||{}).map(([key,l])=>({key:"schedule:"+key,name:l.name,country:l.country,countryCode:l.country_code,category:l.category,frequency:"hourly",state:l.state,unit:l.count_unit||"Provider records",forecast:l.forecast,history:l.issued||[],retrospective:l.metrics?.recent_backtest,model:l.metrics,prospective:l.prospective,trained_at:l.trained_at,through:l.through,url:l.source_url,reason:l.reason,schedule:l.forecast_day,scheduleLedger:l.issued_days,timezone:l.timezone,dataNote:"24-hour schedule issued in advance; "+(l.assumed_reporting_lag_days!==undefined?("assumed reporting lag "+l.assumed_reporting_lag_days+" days; "):"reporting lag applies; ")+(l.source_release_frequency?l.source_release_frequency+". ":"")+"Not a live dispatch feed."+(l.history_archive_status?" · "+l.history_archive_status.days+" validated city-count days; oldest "+(l.history_archive_status.first||"—")+" · history "+l.history_archive_status.state.replaceAll("_"," ")+(l.history_archive_status.partition_state?" · archive "+l.history_archive_status.partition_state.replaceAll("_"," "):""):"")}));
}
export function nationalSeries(view: NationalKey, data?: NationalSnapshot): Series[] {
  return Object.entries(data?.locations || {}).map(([key,l])=>({
    key:view+":"+key,name:l.name||l.country,country:l.country,countryCode:l.country_code,territoryCode:l.territory_code,regionCode:l.region_code,category:l.category,
    frequency:"annual",state:l.state,unit:l.count_unit || "Official records",forecast:l.forecast,
    history:l.issued || [],observations:l.history,retrospective:l.metrics?.recent_backtest,model:l.metrics,
    trained_at:l.trained_at,through:l.through,url:l.source_url,reason:l.reason,prospective:l.prospective,timezone:l.timezone,
    dataNote:(l.publisher || data?.publisher || "Official source")+" · "+(l.region_code ? (l.level||"Region")+" "+l.region_code+" · overlapping annual geography; do not add overlapping totals; not hourly or H3" : "annual national/territory series, not local or live")
  }));
}
export function ForecastList({ series, selected, onSelect, onFilterSelect, country, onCountry, now }: {series: Series[]; selected: string; onSelect:(key:string)=>void;onFilterSelect:(key:string)=>void;country:string;onCountry:(code:string)=>void;now:Date}) {
  const [query,setQuery] = useState("");
  const [frequency,setFrequency] = useState("");
  const [limit,setLimit] = useState(40);
  const [availability,setAvailability]=useState("all");
  const displayNames = new Intl.DisplayNames(["en"], {type:"region"});
  const shown = series.filter(l=>matchesCountry(l,country) && (!frequency||l.frequency===frequency) && (availability==="all"||(availability==="forecast"?!!l.forecast:availability==="historical"?!!l.observations?.length&&!l.forecast:!l.forecast)) && (!query.trim()||[l.name,l.country,l.category,l.unit,l.regionCode].some(v=>v?.toLowerCase().includes(query.trim().toLowerCase()))));
  const first=shown.find(l=>l.key.startsWith("schedule:")&&l.forecast)?.key||shown[0]?.key;
  const selectionVisible=shown.some(l=>l.key===selected);
  useEffect(()=>{
    if(!selectionVisible&&first&&(query||frequency||availability!=="all"||country))onFilterSelect(first);
    else if(!first&&selected&&(query||frequency||availability!=="all"||country))onFilterSelect("filtered-empty");
  },[first,selectionVisible,selected,onFilterSelect,query,frequency,availability,country]);
  return <section className="monitor-card" id="city-forecasts">
    <div className="monitor-heading"><div><h2>Forecasts by location</h2><p>Choose a location, crime category and reporting interval. Annual records are not hourly predictions.</p></div></div>
    <label className="map-filter">Country or territory<select value={country} onChange={e=>{const code=e.target.value;onCountry(code);setLimit(40);setQuery("");setFrequency("");setAvailability("all");const first=series.find(l=>matchesCountry(l,code));onSelect(code ? first?.key || "unsupported:"+code : "");}}><option value="">All connected locations</option>{countryCodes.map(code=>({code,name:displayNames.of(code)||code})).sort((a,b)=>a.name.localeCompare(b.name)).map(o=><option key={o.code} value={o.code}>{o.name}</option>)}</select></label>
    <div className="news-filters"><label>Interval<select value={frequency} onChange={e=>{setFrequency(e.target.value);setLimit(40)}}><option value="">All intervals</option><option value="hourly">Hourly</option><option value="day">Daily</option><option value="monthly">Monthly</option><option value="annual">Annual</option></select></label><label>Crime category or place<input type="search" value={query} placeholder="Search source records" onChange={e=>{setQuery(e.target.value);setLimit(40)}}/></label></div>
    <label className="map-filter">Availability<select value={availability} onChange={e=>{setAvailability(e.target.value);setLimit(40)}}><option value="all">All loaded series</option><option value="forecast">Saved estimates</option><option value="historical">Published history without estimate</option><option value="missing">No estimate</option></select></label>
    <p className="monitor-meta">{shown.length.toLocaleString()} matching series · {shown.filter(l=>l.forecast).length.toLocaleString()} issued estimates · national counts and rates are not combined.</p>
    {selected&&<div className="monitor-actions"><a href="#verification" className="monitor-button">View comparison</a><a href="#calculation" className="monitor-button">View charts</a></div>}
    <div className="location-list">
      {shown.slice(0,limit).map(l => {const next=l.schedule?upcomingHourlyRows(l.scheduleLedger||[],now,l.timezone,1)[0]:undefined;return <button type="button" className={"location-row"+(selected===l.key?" active":"")} key={l.key} onClick={()=>onSelect(l.key)} aria-pressed={selected===l.key}>
        <span><strong>{l.name}</strong><small>{l.country}{l.category?" · "+l.category:""} · {l.frequency}</small><small>{l.schedule?(next?.start?new Intl.DateTimeFormat(undefined,{month:"short",day:"numeric",hour:"numeric",minute:"2-digit",timeZone:l.timezone,timeZoneName:"short"}).format(new Date(next.start)):"No valid hourly target"):(l.forecast?.target || "No issued target")}{l.schedule?" · next hour":l.forecast?" · "+periodLabel(timing(l,now)):""}</small></span>
        <span><b>{number(l.schedule?next?.expected:l.forecast?.expected)}</b><small>{l.schedule?(next?.expected!=null?"Expected reports":"Not issued"):l.state.replaceAll("_"," ")}</small></span>
      </button>})}
      {!shown.length && <p className="monitor-warning">No loaded official forecasting series for this selection. Choose a regional source or another interval. Counts unknown.</p>}
    </div>{shown.length>limit && <button className="monitor-button" onClick={()=>setLimit(n=>n+40)}>Show more ({shown.length-limit})</button>}
  </section>;
}
export function CalculationChart({ series,now }: {series?: Series;now:Date}) {
  const actuals=series?.history.filter(observed)||[];
  const replay=actuals.length===0;
  const compared=(replay?series?.retrospective||[]:actuals).slice(-24).map(r=>({label:r.target,expected:r.expected,observed:r.observed,error:observed(r)?Number(r.observed)-r.expected:null}));
  const years=new Map(series?.observations||[]);
  const first=series?.observations?.[0]?.[0],last=series?.observations?.at(-1)?.[0];
  const history=first!==undefined&&last!==undefined&&last-first<=150?Array.from({length:last-first+1},(_,i)=>({label:String(first+i),observed:years.get(first+i)??null})):[];
  const interval=series?.schedule?.interval||series?.forecast?.interval;
  const radius=interval?.radius;
  const bounds=(n:number)=>radius!==undefined&&Number.isFinite(radius)&&radius>=0?{lower:Math.max(0,n-radius),upper:n+radius}:{};
  const schedule=series?.schedule?.expected.map((n,h)=>({label:String(h).padStart(2,"0")+":00",expected:n,...bounds(n)}))||[];
  const single=series?.forecast?[{label:series.forecast.target,expected:series.forecast.expected,...bounds(series.forecast.expected)}]:[];
  return <section className="monitor-card" id="calculation">
    <div className="monitor-heading"><div><h2>Forecast history and calculations</h2><p>{series?.name || "Select a location"} · {series?.frequency || "—"}</p></div></div>
    {history.length>0&&<><h3>Published history</h3><ForecastCharts rows={history} fields={[{key:"observed",name:"Published records"}]} label="Published historical observations"/></>}
    <h3>{schedule.length?"24-hour forecast":single.length?"Issued forecast":"Forecast"}</h3>
    {series?.forecast&&<p className={timing(series,now)==="elapsed"?"monitor-warning":"monitor-meta"}>{periodLabel(timing(series,now))}. {series.forecast.issued_at?"Issued "+series.forecast.issued_at:""}</p>}
    <ForecastCharts rows={schedule.length?schedule:single} fields={[{key:"expected",name:"Expected records"}]} label="Issued forecast" kind="bar" empty="No forecast issued for this location."/>
    {interval&&<><p className="monitor-meta">Nominal {Math.round(interval.nominal_coverage*100)}% {isIssuedCalibration(interval)?"issued-outcome residual band":"retrospective residual band"} · {interval.calibration_months!=null?interval.calibration_months+" calibration months":(interval.calibration_days??"—")+" calibration days"}. {isIssuedCalibration(interval)?"Calibrated on previous immutable issued outcomes; future coverage not guaranteed.":"Not verified live coverage."}</p>{schedule.length>0?<ForecastCharts rows={schedule} fields={[{key:"lower",name:"Lower estimate"},{key:"expected",name:"Expected"},{key:"upper",name:"Upper estimate"}]} label={isIssuedCalibration(interval)?"Hourly issued-outcome residual bands":"Hourly retrospective residual bands"}/>:series?.forecast&&<p className="monitor-meta">Estimated range: {number(Math.max(0,series.forecast.expected-interval.radius))}–{number(series.forecast.expected+interval.radius)} records.</p>}</>}
    <h3>{replay?"Retrospective evaluation":"Prospective comparison"}</h3>
    <ForecastCharts rows={compared} fields={[{key:"expected",name:"Expected"},{key:"observed",name:"Published"}]} label={replay?"Retrospective rolling evaluation":"Saved forecast versus published outcomes"}/>
    {compared.length>0&&<><h3>Signed error (actual − forecast)</h3><ForecastCharts rows={compared} fields={[{key:"error",name:"Signed error"}]} label="Forecast residuals" kind="bar"/></>}
    <p className="monitor-meta">Source-specific units; missing periods stay unknown. Retrospective evaluation is not prospective accuracy.</p>
  </section>;
}
export function ComparisonPanel({ series,now }: {series?: Series;now:Date}) {
  const comparable = series?.history.filter(observed) || [];
  const last = comparable.at(-1), forecast=series?.forecast;
  const recent=series?.scheduleLedger?recentHourlyRows(series.scheduleLedger,now,series.timezone):[];
  const next=series?.scheduleLedger?upcomingHourlyRows(series.scheduleLedger,now,series.timezone,1)[0]:undefined;
  const outcomes=[...(series?.history||[])];
  if(forecast&&!outcomes.some(r=>r.target===forecast.target))outcomes.push(forecast);
  return <section className="monitor-card" id="verification">
    <div className="monitor-heading"><div><h2>Forecast vs actual reports</h2><p>{series?.name || "Select a location"} · {series?.unit || "Unknown unit"}</p></div></div>
    {series?.dataNote && <p className="monitor-meta">{series.dataNote}</p>}{series?.category && <p className="monitor-meta">{series.category} · last reported {series.through||"—"}</p>}{series?.reason && <p className="monitor-warning">{series.reason}</p>}
    <div className="comparison-grid"><div><small>{series?.schedule?"Next hour estimate":"Expected saved target"}</small><strong>{number(series?.schedule?next?.expected:forecast?.expected)}</strong></div><div><small>Most recent scored actual</small><strong>{number(last?.observed)}</strong></div></div>
    <p className={timing(series,now)==="elapsed"?"monitor-warning":"monitor-meta"}>Target {series?.schedule?(next?.start?new Intl.DateTimeFormat(undefined,{dateStyle:"medium",timeStyle:"short",timeZone:series.timezone}).format(new Date(next.start))+" ("+series.timezone+")":"Not issued"):forecast?.target || "Not issued"} · {series?.state.replaceAll("_"," ") || "No data"}{series?.schedule?(next?.expected!=null?" · upcoming issued estimate":" · no valid issuance"):forecast?" · "+periodLabel(timing(series,now)):""}</p>
    {series?.schedule && <p className="monitor-meta">24-hour forecast · {series.schedule.day} ({series.timezone}) · see upcoming hours above.</p>}
    {last ? <div className="comparison-result"><p>Matched target: {last.target}</p><p>Forecast <b>{number(last.expected)}</b> · Observed <b>{number(last.observed)}</b></p><p>Signed error (actual − predicted) <b>{errorText(last.error ?? (last.observed! - last.expected))}</b></p><p>Mean absolute error · {number(comparable.reduce((sum,r)=>sum+Math.abs(r.observed! - r.expected),0)/comparable.length)} over {comparable.length} matched periods.</p></div> : <p className="monitor-warning">Prospective scoring pending. No claim of live forecast accuracy yet.</p>}
    {series?.prospective && <><h3>Prospective accuracy</h3><p className="monitor-meta">{series.prospective.state==="scored"?"Minimum observation window reached; not a guarantee of accuracy.":"Insufficient independently issued observation days."} · {series.prospective.matched_months!==undefined?series.prospective.matched_months+" matched months":series.prospective.complete_days!==undefined?series.prospective.complete_days+" complete days · "+(series.prospective.partial_days??0)+" partial days":series.prospective.matched_days!==undefined?series.prospective.matched_days+" matched days":"Matched periods"} · {series.prospective.matched_periods} scored periods · {series.prospective.pending_periods} pending.</p><div className="comparison-grid"><div><small>MAE (matched)</small><strong>{number(series.prospective.mae)}</strong></div><div><small>RMSE (matched)</small><strong>{number(series.prospective.rmse)}</strong></div><div><small>Frozen baseline MAE</small><strong>{number(series.prospective.paired_baseline_mae)}</strong></div><div><small>Model MAE (same periods)</small><strong>{number(series.prospective.paired_model_mae)}</strong></div></div><p className="monitor-meta">{series.prospective.paired_baseline_periods} baseline-matched periods · improvement {number(series.prospective.paired_improvement_pct)}% (undefined if baseline error is zero). Provider records may be revised; historical replay excluded. {series.prospective.skill_state?"Skill: "+series.prospective.skill_state.replaceAll("_"," ")+".":""}{series.prospective.paired_baseline_complete_days!==undefined?" Paired complete days: "+series.prospective.paired_baseline_complete_days+".":""}</p></>}
    {series?.prospective?.interval_matched_periods!==undefined&&<p className="monitor-meta">Frozen band coverage: {series.prospective.interval_coverage==null?"Pending":number(series.prospective.interval_coverage*100)+"%"} over {series.prospective.interval_matched_periods} matched periods. {series.prospective.interval_matched_months!==undefined?"Complete-month coverage: "+(series.prospective.interval_month_coverage==null?"Pending":number(series.prospective.interval_month_coverage*100)+"%")+" ("+series.prospective.interval_matched_months+" months).":"All-period coverage on complete days: "+(series.prospective.interval_day_coverage==null?"Pending":number(series.prospective.interval_day_coverage*100)+"%")+" ("+(series.prospective.interval_matched_days??"—")+" days)."} {series.prospective.interval_state?series.prospective.interval_state.replaceAll("_"," "):""}</p>}
    {recent.length>0&&<><h3>Last 12 completed hours · {series?.timezone}</h3>
    <p className="monitor-meta">Original scheduled estimates only. {recent.filter(r=>r.expected!==null).length}/12 issued · {recent.filter(r=>r.observed!==null).length}/12 matched published counts. Missing publication is pending, not zero.</p>
    <ForecastCharts rows={recent} fields={[{key:"expected",name:"Issued estimate"},{key:"observed",name:"Published count"}]} label="Last 12 completed hours"/>
    <div className="audit-table"><table><thead><tr><th>Local target</th><th>Expected</th><th>Reported</th><th>Error</th></tr></thead><tbody>{recent.map((r,i)=><tr key={r.target+"-"+i}><td>{r.target}</td><td>{r.expected===null?"Not issued":number(r.expected)}</td><td>{r.observed??"Pending"}</td><td>{errorText(r.error)}</td></tr>)}</tbody></table></div></>}
    <h3>Saved forecast outcomes</h3>
    <div className="audit-table"><table><thead><tr><th>Target</th><th>Expected</th><th>Reported</th><th>Error</th><th>Status</th></tr></thead><tbody>{outcomes.slice().reverse().slice(0,48).map((r,i)=>{const v=comparison(r.expected,r.observed);return v?<tr key={r.target+"-"+i}><td>{r.target}</td><td>{number(v.expected)}</td><td>{v.actual??"Pending"}</td><td>{errorText(v.error)}</td><td>{v.status}</td></tr>:null})}</tbody></table></div>
    {!comparable.length&&<p className="monitor-meta">No matched saved outcomes. Pending does not mean that nothing happened.</p>}
    {series?.url && <a className="text-sky-300 text-sm" href={series.url} target="_blank" rel="noreferrer">Official source</a>}
  </section>;
}
export function RetrainPanel({ series, jobState }: {series?: Series; jobState: string}) {
  const m=series?.model;
  return <section className="monitor-card" id="retraining"><div className="monitor-heading"><div><h2>Model performance and retraining</h2><p>Recorded model state and correction</p></div><span className="monitor-tag">{jobState}</span></div>
    {m ? <><div className="comparison-grid"><div><small>Original estimate</small><strong>{number(series?.forecast?.raw_expected ?? m.raw_expected)}</strong></div><div><small>Applied correction</small><strong>{errorText(series?.forecast?.correction ?? m.correction)}</strong></div><div><small>Baseline MAE</small><strong>{number(m.baseline_mae)}</strong></div><div><small>Candidate MAE</small><strong>{number(m.candidate_mae)}</strong></div></div>
    <p className="monitor-meta">{fmtNum(m.training_years??m.training_months??m.training_days)} training {m.training_years!==undefined?"years":m.training_months!==undefined?"months":"days"} · {fmtNum(m.backtest_periods??m.backtest_months??m.backtest_days)} evaluation periods · data through {series?.through || "—"}</p><p className="monitor-meta">Last fit: {shortDate(series?.trained_at)} UTC. Rolling evaluation uses later published counts; historical revision timing is unverified.</p>
    {m.benchmark?.state==="retrospective_holdout"&&<><h3>City model selection and separate holdout</h3><p className="monitor-meta">Issued model: {m.selected||"—"} · latest evaluation selection: {m.benchmark.selected||"—"}. Retrospective, not live accuracy.</p><div className="audit-table"><table><thead><tr><th>Candidate</th><th>Selection MAE</th><th>Holdout MAE</th></tr></thead><tbody>{Object.entries(m.benchmark.validation_mae||{}).map(([k,v])=><tr key={k}><td>{k.replaceAll("_"," ")}</td><td>{number(v)}</td><td>{number(m.benchmark?.holdout_mae?.[k])}</td></tr>)}</tbody></table></div></>}
    {m.benchmark?.state==="legacy_fallback"&&<p className="monitor-warning">Advanced city benchmark unavailable; legacy baseline selection retained.</p>}</> : <p className="monitor-meta">No saved retraining metrics for this selection. No accuracy is implied.</p>}
  </section>;
}
