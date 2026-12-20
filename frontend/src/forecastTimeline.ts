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
type Mode = "follow" | "manual";
export function forecastSlice(location: HourlyLocation, at: Date, mode: Mode, hour: number|null) {
  const live = localHour(at,location.timezone);
  const day=mode==="follow" ? live?.day : location.h3?.target;
  const selectedHour=mode==="follow" ? live?.hour : hour;
  const archive=location.h3_hourly_issued?.find(x=>x.day===day);
  const current=day===location.h3?.target;
  const cells=Object.entries(location.h3?.cells||{}).flatMap(([h3,c])=>{
    // Historical issuance contains values but not historical geometries. Use only
    // matching stable H3 cell identifiers, never substitute today's forecast.
    const count=selectedHour===null ? (current?c.expected:undefined) :
      selectedHour===undefined ? undefined : archive ? archive.expected[h3]?.[selectedHour] :
      current ? c.hourly_expected?.[selectedHour] : undefined;
    return typeof count==="number"&&Number.isFinite(count)&&count>=0?
      [{h3,count,lat:c.center[0],lon:c.center[1],boundary:c.boundary}]:[];
  });
  return {day, hour:selectedHour, cells, issuedAt:archive?.issued_at || (current?location.forecast_day?.issued_at:undefined)};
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
