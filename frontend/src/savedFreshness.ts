/* Freshness describes the saved snapshot and issued period, never source truth. */
export type SavedRead = { value?: unknown; error?: string; checkedAt?: string };
export type Freshness = { state:"waiting"|"unavailable"|"retained"|"older"|"recent"|"unknown"; label:string; stamp?:string };
export type TargetTiming = "future"|"active"|"elapsed"|"unknown";
export const utcMillis = (value:unknown):number => typeof value==="string" && /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? Date.parse(value) : NaN;
function object(value:unknown):Record<string,unknown> { return value && typeof value==="object" && !Array.isArray(value) ? value as Record<string,unknown> : {}; }
function timestamp(view:string,value:unknown):unknown {
  const row=object(value);
  return view==="latest"?row.issued_utc:view==="sf"?object(row.forecast).issued:row.fetched_at;
}
export function savedFreshness(view:string, entry:SavedRead|undefined, now=Date.now()):Freshness {
  if (!entry?.value && entry?.error) return {state:"unavailable",label:"Read unavailable ("+entry.error+")"};
  if (!entry?.value) return {state:"waiting",label:"Waiting for saved data"};
  const stamp=timestamp(view,entry.value);
  const age=now-utcMillis(stamp);
  const time=typeof stamp==="string"&&Number.isFinite(age)?stamp:undefined;
  if(entry.error)return {state:"retained",label:"Read failed · showing previous browser response",stamp:time};
  // These are conservative display thresholds, not the upstream provider's reporting delay.
  const maxAge=(view==="latest"||view==="sf"?3:view==="headlines"?30:36)*3600000;
  if(!Number.isFinite(age)||age < -120000) return {state:"unknown",label:"Saved response · issuance age unavailable",stamp:time};
  if(age>maxAge)return {state:"older",label:"Older saved snapshot ("+Math.floor(age/3600000)+"h old)",stamp:time};
  return {state:"recent",label:"Recently saved snapshot",stamp:time};
}
export function targetTiming(target:string|undefined, frequency:string|undefined, zone:string|undefined, now:Date):TargetTiming {
  if(!target||!Number.isFinite(now.getTime()))return "unknown";
  // Year-only annual periods and year-month periods do not depend on local clock precision.
  const tz=zone||((frequency==="annual"||frequency==="monthly")?"UTC":undefined);
  if(!tz)return "unknown";
  try {
    const p=Object.fromEntries(new Intl.DateTimeFormat("en-CA",{timeZone:tz,year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",hourCycle:"h23"}).formatToParts(now).map(x=>[x.type,x.value]));
    const day=p.year+"-"+p.month+"-"+p.day;
    let period:string, reference:string;
    if(frequency==="annual"&&/^\d{4}$/.test(target)){period=target;reference=p.year;}
    else if(frequency==="monthly"&&/^\d{4}-\d{2}(?:-01)?$/.test(target)){period=target.slice(0,7);reference=day.slice(0,7);}
    else if(/^\d{4}-\d{2}-\d{2}$/.test(target)){period=target;reference=day;}
    else if(frequency==="hourly"&&/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?$/.test(target)){period=target.slice(0,13);reference=day+"T"+p.hour;}
    else return "unknown";
    return period<reference?"elapsed":period>reference?"future":"active";
  }catch{return "unknown";}
}
export function periodLabel(timing:TargetTiming):string {
  return timing==="elapsed"?"Past target · saved estimate":timing==="future"?"Future issued target":timing==="active"?"Current target window":"Target timing unconfirmed";
}
