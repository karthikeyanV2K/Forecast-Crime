import { useState } from "react";
import type { Series } from "./GlobalAnalysis";
import { upcomingHourlyRows } from "./forecastTimeline";

const format=(stamp:string,zone?:string)=>new Intl.DateTimeFormat(undefined,{month:"short",day:"numeric",hour:"numeric",minute:"2-digit",timeZone:zone,timeZoneName:"short"}).format(new Date(stamp));
const count=(n:number|null|undefined)=>n==null?"—":new Intl.NumberFormat(undefined,{maximumFractionDigits:2}).format(n);
export default function NextForecast({series,selected,onSelect,now,loading,readFailed,refresh}:{series:Series[];selected?:Series;onSelect:(key:string)=>void;now:Date;loading:boolean;readFailed:boolean;refresh:()=>void}){
  const [hours,setHours]=useState(6);
  const options=series.filter(s=>s.key.startsWith("schedule:"));
  const active=options.find(s=>s.key===selected?.key)||options.find(s=>s.state==="forecast_available"&&s.scheduleLedger?.length)||options[0];
  const rows=upcomingHourlyRows(active?.scheduleLedger||[],now,active?.timezone,hours);
  const next=rows[0];
  const available=next?.expected!=null;
  const max=Math.max(1,...rows.map(r=>r.expected??0));
  return <section className="next-forecast" id="next-forecast" aria-labelledby="next-title">
    <div className="next-top"><div><h1 id="next-title">Next hour forecast</h1><p>Expected citywide reports, based on published historical data.</p></div></div>
    <div className="next-controls"><label>Choose city<select aria-label="Forecast city" value={active?.key||""} onChange={e=>onSelect(e.target.value)}>{!options.length&&<option value="">No cities loaded</option>}{options.map(s=><option value={s.key} key={s.key}>{s.name}, {s.country}{!s.scheduleLedger?.length?" · no hourly data":""}</option>)}</select></label><span className="next-status">{options.filter(s=>s.state==="forecast_available"&&upcomingHourlyRows(s.scheduleLedger||[],now,s.timezone,1)[0]?.expected!=null).length} cities with next-hour estimates</span></div>
    <div className="next-feature">
      <div className="next-primary"><span className="next-label">{active?.name||"Choose a city"} · {active?.category||"Provider-reported incidents"}</span>
        <div className="next-number" aria-label={available?count(next.expected)+" expected reports":"No issued estimate"}>{available?count(next.expected):"—"}</div>
        <p>{available?"Expected reports in this one-hour window":loading&&!options.length?"Loading saved estimates…":"No valid estimate issued for this hour"}</p>
        {next&&<><strong>{format(next.start,active?.timezone)} – {format(next.end,active?.timezone)}</strong><small>Your device: {format(next.start)} – {format(next.end)}</small></>}
        {available&&next.interval&&Number.isFinite(next.interval.radius)&&next.interval.radius>=0&&<p>Estimated range: {count(Math.max(0,next.expected!-next.interval.radius))}–{count(next.expected!+next.interval.radius)} reports · nominal {Math.round(next.interval.nominal_coverage*100)}% model interval, not guaranteed.</p>}
        {available&&!next.interval&&<small>No calibrated prediction range available yet.</small>}
        {available&&next.issuedAt&&<small>Issued {format(next.issuedAt,"UTC")}</small>}
        {active?.through&&<small>Historical records through {active.through}</small>}
        {(readFailed||active?.state==="retained_after_error")&&<p className="monitor-warning">Showing retained saved estimates; latest refresh unavailable.</p>}
      </div>
      <div className="next-context"><h2>What this means</h2><p>These are estimated counts, not a prediction of an exact incident, person or address. The real number may differ.</p><p>{active?.prospective?.matched_periods?active.prospective.matched_periods+" published hourly outcomes matched so far.":"Actual outcomes are not yet available for independent scoring."}</p><div className="next-links"><a href="#live-map" onClick={()=>active&&onSelect(active.key)}>View forecast map</a><a href="#verification" onClick={()=>active&&onSelect(active.key)}>Compare with reported counts</a></div></div>
    </div>
    <div className="next-timeline-heading"><h2>Upcoming hours</h2><div className="next-tabs" aria-label="Forecast horizon">{[1,3,6,12,24].map(n=><button key={n} aria-pressed={hours===n} onClick={()=>setHours(n)}>{n}h</button>)}</div></div>
    {rows.length?<div className="next-hours" aria-label="Upcoming hourly estimates">{rows.map((r,i)=><div className="next-hour" key={r.start}><span>{i===0?"Next hour":format(r.start,active?.timezone)}</span><span className="next-hour-value">{r.expected==null?"Not issued":count(r.expected)}</span><div className="next-hour-track"><i style={{width:r.expected==null?"0%":Math.max(0,r.expected/max*100)+"%"}}/></div></div>)}</div>:<p className="monitor-meta">No hourly schedule available for this selection.</p>}
    <div className="next-top"><p className="next-note">Times advance automatically. Missing hours stay unknown, and counts from different providers are never combined.</p><button className="monitor-button" onClick={refresh} disabled={loading}>{loading?"Updating…":"Check for updates"}</button></div>
  </section>
}
