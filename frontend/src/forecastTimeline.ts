import type { HourlyLocation, HourlySnapshot } from "./GlobalAnalysis";
import type { ObservationSnapshot } from "./ObservedMap";

export function localHour(at: Date, zone?: string) {
  if (!zone) return undefined;
  try {
    const parts = Object.fromEntries(new Intl.DateTimeFormat("en-CA", {
      timeZone: zone, year:"numeric", month:"2-digit", day:"2-digit", hour:"2-digit", hourCycle:"h23"
    }).formatToParts(at).map(p => [p.type,p.value]));
    return { day: `${parts.year}-${parts.month}-${parts.day}`, hour:Number(parts.hour) };
  } catch { return undefined; }
}
// UTC instant at the beginning of this source-local hour (also half-hour zones).
export function localHourStart(at:Date,zone?:string) {
  if(!zone||!Number.isFinite(at.getTime()))return undefined;
  try {
    const parts=Object.fromEntries(new Intl.DateTimeFormat("en-CA",{timeZone:zone,minute:"2-digit",second:"2-digit"}).formatToParts(at).map(p=>[p.type,p.value]));
    const offset=(Number(parts.minute)*60+Number(parts.second))*1000+at.getUTCMilliseconds();
    return Number.isFinite(offset)?new Date(at.getTime()-offset):undefined;
  } catch{return undefined;}
}
function uniqueLocalHour(at:Date,zone?:string) {
  const key=(t:Date)=>JSON.stringify(localHour(t,zone));
  return key(at)!==key(new Date(at.getTime()-3600000)) && key(at)!==key(new Date(at.getTime()+3600000));
}
function validIssue(stamp:string|undefined,deadline:Date|undefined){
  return !!stamp&&!!deadline&&/(?:Z|[+-]\d{2}:?\d{2})$/i.test(stamp)&&Date.parse(stamp)<=deadline.getTime();
}
type Mode = "next" | "follow" | "manual";
export function forecastSlice(location: HourlyLocation, at: Date, mode: Mode, hour: number|null) {
  // Advance an absolute hour before converting to the source timezone; this
  // also handles local midnight and spring-forward transitions.
  const moment=mode==="next"?new Date(at.getTime()+3600000):at;
  const live = localHour(moment,location.timezone);
  const day=mode!=="manual" ? live?.day : location.h3?.target;
  const selectedHour=mode!=="manual" ? live?.hour : hour;
  const archive=location.h3_hourly_issued?.find(x=>x.day===day);
  const current=day===location.h3?.target;
  const issuedAt=archive?.issued_at || (current?location.forecast_day?.issued_at:undefined);
  // Next-hour estimates require a real issuance that already exists. Never
  // show stale daily totals or unverified timestamps as upcoming forecasts.
  const validNext=mode==="manual" || (!!archive && uniqueLocalHour(moment,location.timezone)
    && validIssue(issuedAt,at) && validIssue(issuedAt,localHourStart(moment,location.timezone)));
  const geometry=archive?{...location.h3?.cells,...location.h3_geometry}:location.h3?.cells||{};
  const cells=validNext?Object.entries(geometry).flatMap(([h3,c])=>{
    const count=selectedHour===null ? (current?location.h3?.cells[h3]?.expected:undefined) :
      selectedHour===undefined ? undefined : archive ? archive.expected[h3]?.[selectedHour] :
      current ? location.h3?.cells[h3]?.hourly_expected?.[selectedHour] : undefined;
    return typeof count==="number"&&Number.isFinite(count)&&count>=0?
      [{h3,count,lat:c.center[0],lon:c.center[1],boundary:c.boundary}]:[];
  }):[];
  return {day, hour:selectedHour, cells, issuedAt};
}
export function forecastAtlas(snapshot: HourlySnapshot|undefined, at: Date, mode: Mode, hour:number|null): ObservationSnapshot|undefined {
  if (!snapshot) return undefined;
  return {fetched_at:snapshot.fetched_at,resolution:8,window_days:1,row_limit:100,min_cell_count:30,
    sources:Object.fromEntries(Object.entries(snapshot.locations).map(([key,l])=>{
      const slice=forecastSlice(l,at,mode,hour);
      return [key,{city:l.name,country:l.country,source:"forecast:"+key,source_url:l.source_url||"",
        state:l.state==="retained_after_error"?"retained_after_error":slice.cells.length?"sampled":"no_usable_reports",
        since:slice.day,latest_report_date:slice.day,forecastHour:slice.hour,timezone:l.timezone,
        fetched_at:slice.issuedAt,cells:slice.cells}];
    }))};
}

// Last 12 completed local-hour windows, from the immutable daily schedule ledger.
// Missing issuances and publication-lagged observations are different states.
export function recentHourlyRows(archives: {day:string;expected:number[];observed?:number[];issued_at:string}[], at:Date, zone?:string) {
  const windows=Array.from({length:12},(_,i)=>{
    const t=new Date(at.getTime()-(12-i)*3600000);
    const local=localHour(t,zone);
    return local?{target:local.day+"T"+String(local.hour).padStart(2,"0")+":00:00",local,t}:undefined;
  }).filter(x=>x!==undefined);
  return windows.map(({target,local,t})=>{
    const issue=archives.find(x=>x.day===local.day);
    const ambiguous=windows.filter(w=>w.target===target).length>1||!uniqueLocalHour(t,zone);
    const issuedAt=issue?.issued_at;
    const valid=!ambiguous&&validIssue(issuedAt,localHourStart(t,zone));
    const estimate=valid?issue?.expected[local.hour]:undefined;
    const expected=typeof estimate==="number"&&Number.isFinite(estimate)&&estimate>=0?estimate:null;
    const result=expected===null?undefined:issue?.observed?.[local.hour];
    const observed=typeof result==="number"&&Number.isFinite(result)&&result>=0?result:null;
    return {target,label:target.slice(5,16).replace("T"," "),expected,observed,error:expected!==null&&observed!==null?observed-expected:null};
  });
}

// Public timeline uses the same immutable city schedule ledger as scoring.
// Every requested future hour has a row, even if an issuance is missing.
export function upcomingHourlyRows(archives: {day:string;expected:number[];issued_at:string;interval?:{radius:number;nominal_coverage:number;method:string}}[], at:Date, zone?:string, hours=24) {
  const start=localHourStart(at,zone);
  if(!start)return [];
  return Array.from({length:Math.min(24,Math.max(0,hours))},(_,i)=>{
    const t=new Date(start.getTime()+(i+1)*3600000);
    const local=localHour(t,zone);
    const issue=archives.find(x=>x.day===local?.day);
    const valid=!!local && uniqueLocalHour(t,zone) && validIssue(issue?.issued_at,at) && validIssue(issue?.issued_at,t);
    const estimate=valid?issue?.expected[local!.hour]:undefined;
    const expected=typeof estimate==="number"&&Number.isFinite(estimate)&&estimate>=0?estimate:null;
    return {start:t.toISOString(), end:new Date(t.getTime()+3600000).toISOString(), expected, issuedAt:expected!==null?issue?.issued_at:undefined, interval:expected!==null?issue?.interval:undefined};
  });
}
