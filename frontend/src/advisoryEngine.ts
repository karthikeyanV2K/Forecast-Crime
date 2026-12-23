import type { HourlySnapshot, HourlyLocation } from "./GlobalAnalysis";
import { localHour, localHourStart } from "./forecastTimeline.ts";

// Pilot alert rules are intentionally conservative; not evidence of a person's
// likelihood of being harmed. Evaluate the identical rule on prior issued
// estimates and subsequently reconciled outcomes for the SAME aggregate area.
export const ADVISORY_POLICY={minDays:14,minPositive:10,minPredicted:10,minPrecision:.8,minRecall:.5,minImprovement:.1,maxSnapshotAgeHours:36,bufferMetres:500,maxAccuracyMetres:150} as const;
type Archive={day:string;issued_at:string;observed_at?:string;observed_complete?:boolean;expected:Record<string,number[]>;baseline?:Record<string,number[]>;observed?:Record<string,number[]>};
export type Advisory={key:string;city:string;country:string;zone:string;start:string;end:string;issuedAt:string;expected:number;baseline:number;boundary:[number,number][];evidence:CellEvidence};
export type CellEvidence={days:number;predicted:number;positives:number;truePositive:number;precision:number|null;recall:number|null;improvement:number|null;eligible:boolean};
export type Fix={lat:number;lon:number;accuracy:number;timestamp:number};
const n=(v:unknown):v is number=>typeof v==="number"&&Number.isFinite(v)&&v>=0;
const vector=(v:unknown):v is number[]=>Array.isArray(v)&&v.length===24&&v.every(n);
const stamp=(v:unknown)=>typeof v==="string"&&/(?:Z|[+-]\d{2}:?\d{2})$/i.test(v)?Date.parse(v):NaN;
const keyDay=(t:number,zone:string)=>Number.isFinite(t)?localHour(new Date(t),zone)?.day:undefined;
const elevated=(value:number,baseline:number)=>value>=Math.max(2,baseline*1.5,baseline+1);
const validCoord=(p:unknown):p is [number,number]=>Array.isArray(p)&&p.length===2&&typeof p[0]==="number"&&typeof p[1]==="number"&&Number.isFinite(p[0])&&Number.isFinite(p[1])&&Math.abs(p[0])<=90&&Math.abs(p[1])<=180;
const validBoundary=(p:unknown):p is [number,number][]=>Array.isArray(p)&&p.length>=5&&p.length<=10&&p.every(validCoord);
const cleanDay=(v:unknown):v is string=>typeof v==="string"&&/^\d{4}-\d{2}-\d{2}$/.test(v);

export function evidenceForCell(archives:Archive[],cell:string,zone:string,now:Date):CellEvidence{
 const seen=new Set<string>();let days=0,predicted=0,positives=0,truePositive=0,modelError=0,baselineError=0;
 for(const row of archives){
  if(!cleanDay(row.day)||seen.has(row.day))continue;
  // Duplicate target days are ambiguous: exclude both rather than pick a revision.
  if(archives.filter(r=>r.day===row.day).length!==1)continue;
  seen.add(row.day);
  const issuedDay=keyDay(stamp(row.issued_at),zone), obsTime=stamp(row.observed_at), obsDay=keyDay(obsTime,zone);
  if(!issuedDay||issuedDay>=row.day||!obsDay||obsDay<=row.day||obsTime>now.getTime()||row.observed_complete!==true)continue;
  const p=row.expected?.[cell],b=row.baseline?.[cell],a=row.observed?.[cell];
  if(!vector(p)||!vector(b)||!vector(a))continue;
  days++;
  for(let i=0;i<24;i++){
   const prediction=elevated(p[i],b[i]), outcome=elevated(a[i],b[i]);
   predicted+=Number(prediction);positives+=Number(outcome);truePositive+=Number(prediction&&outcome);
   modelError+=Math.abs(p[i]-a[i]);baselineError+=Math.abs(b[i]-a[i]);
  }
 }
 const precision=predicted?truePositive/predicted:null,recall=positives?truePositive/positives:null;
 const improvement=baselineError?(baselineError-modelError)/baselineError:null;
 const eligible=days>=ADVISORY_POLICY.minDays&&predicted>=ADVISORY_POLICY.minPredicted&&positives>=ADVISORY_POLICY.minPositive&&precision!==null&&precision>=ADVISORY_POLICY.minPrecision&&recall!==null&&recall>=ADVISORY_POLICY.minRecall&&improvement!==null&&improvement>=ADVISORY_POLICY.minImprovement;
 return {days,predicted,positives,truePositive,precision,recall,improvement,eligible};
}
function localWindows(location:HourlyLocation,now:Date){
 const zone=location.timezone,start=localHourStart(now,zone);
 if(!zone||!start)return [];
 return [0,1].flatMap(i=>{
  const t=new Date(start.getTime()+i*3600000),local=localHour(t,zone);
  if(!local)return [];
  const before=localHour(new Date(t.getTime()-3600000),zone),after=localHour(new Date(t.getTime()+3600000),zone);
  if(JSON.stringify(before)===JSON.stringify(local)||JSON.stringify(after)===JSON.stringify(local))return [];
  return [{start:t,end:new Date(t.getTime()+3600000),day:local.day,hour:local.hour}];
 });
}
export function advisoryCandidates(snapshot:HourlySnapshot|undefined,now:Date,unavailable=false){
 const entries:Advisory[]=[];let scheduledCells=0,validatedCells=0;const scored=new Set<string>(),supported=new Set<string>();
 const age=snapshot?now.getTime()-stamp(snapshot.fetched_at):NaN;
 if(unavailable||!snapshot||!Number.isFinite(age)||age<0||age>ADVISORY_POLICY.maxSnapshotAgeHours*3600000)return {entries,scheduledCells,validatedCells,stale:true};
 for(const [source,l] of Object.entries(snapshot.locations||{})){
  if(l.state!=="forecast_available"||!l.timezone)continue;
  const zone=l.timezone, rows=(l.h3_hourly_issued||[]) as Archive[];
  for(const w of localWindows(l,now)){
   const issues=rows.filter(x=>x.day===w.day);if(issues.length!==1)continue;
   const row=issues[0],issued=stamp(row.issued_at),issuedDay=keyDay(issued,zone);
   if(!issuedDay||issuedDay>=w.day||issued>now.getTime()||issued>w.start.getTime())continue;
   for(const [cell,counts] of Object.entries(row.expected||{})){
    const geometry=l.h3_geometry?.[cell]||l.h3?.cells[cell];
    if(!vector(counts)||!validBoundary(geometry?.boundary))continue;
    const k=source+":"+cell;
    if(!supported.has(k)){supported.add(k);scheduledCells++}
    const evidence=evidenceForCell(rows,cell,zone,now);
    if(!evidence.eligible)continue;
    if(!scored.has(k)){scored.add(k);validatedCells++}
    const baseline=row.baseline?.[cell];
    if(!vector(baseline)||!elevated(counts[w.hour],baseline[w.hour]))continue;
    entries.push({key:k+":"+w.start.toISOString(),city:l.name,country:l.country,zone,start:w.start.toISOString(),end:w.end.toISOString(),issuedAt:row.issued_at,expected:counts[w.hour],baseline:baseline[w.hour],boundary:geometry.boundary,evidence});
   }
  }
 }
 return {entries,scheduledCells,validatedCells,stale:false};
}

// Local tangent-plane distance to the actual polygon, including inside
// detection and wrapped longitude. No location is uploaded or persisted.
export function distanceToBoundary(fix:Fix,boundary:[number,number][]){
 if(!validCoord([fix.lat,fix.lon])||!validBoundary(boundary))return Infinity;
 const rad=Math.PI/180, scale=6371008.8*rad;
 const points=boundary.map(([lat,lon])=>[((lon-fix.lon+540)%360-180)*scale*Math.cos(fix.lat*rad),(lat-fix.lat)*scale]);
 let inside=false,best=Infinity;
 for(let i=0,j=points.length-1;i<points.length;j=i++){
  const [x,y]=points[i],[u,v]=points[j];
  if((y>0)!==(v>0)&&0<(u-x)*(-y)/(v-y)+x)inside=!inside;
  const dx=u-x,dy=v-y,t=Math.max(0,Math.min(1,-(x*dx+y*dy)/(dx*dx+dy*dy||1)));
  best=Math.min(best,Math.hypot(x+t*dx,y+t*dy));
 }
 return inside?0:best;
}
export function nearbyAdvisories(candidates:Advisory[],fix:Fix|undefined,now:Date){
 if(!fix||!validCoord([fix.lat,fix.lon])||!n(fix.accuracy)||fix.accuracy>ADVISORY_POLICY.maxAccuracyMetres||
   !Number.isFinite(fix.timestamp)||now.getTime()-fix.timestamp>120000||fix.timestamp>now.getTime()+5000)return [];
 return candidates.filter(c=>Date.parse(c.end)>now.getTime()).map(c=>({...c,distance:distanceToBoundary(fix,c.boundary)}))
  .filter(c=>c.distance+fix.accuracy<=ADVISORY_POLICY.bufferMetres).sort((a,b)=>a.distance-b.distance||a.start.localeCompare(b.start));
}
