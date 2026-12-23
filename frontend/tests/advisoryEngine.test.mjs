import test from 'node:test';
import assert from 'node:assert/strict';
import {evidenceForCell,advisoryCandidates,distanceToBoundary,nearbyAdvisories} from '../src/advisoryEngine.ts';
const now=new Date('2026-12-23T12:15:00Z'), cell='cell-test';
const vec=(value=0,hour=12)=>Array.from({length:24},(_,i)=>i===hour?value:0);
const row=(day,overrides={})=>({day,issued_at:new Date(Date.parse(day)-3600000).toISOString(),observed_at:new Date(Date.parse(day)+86400000*2).toISOString(),observed_complete:true,expected:{[cell]:vec(2)},baseline:{[cell]:vec(.5)},observed:{[cell]:vec(2)},...overrides});
const histories=()=>Array.from({length:14},(_,i)=>row('2026-12-'+String(i+1).padStart(2,'0')));
const boundary=[[0,.002],[.002,.001],[.002,-.001],[0,-.002],[-.002,-.001],[-.002,.001]];
const snapshot=()=>({fetched_at:now.toISOString(),locations:{demo:{name:'Test city',country:'Test country',timezone:'UTC',state:'forecast_available',h3_geometry:{[cell]:{boundary}},h3_hourly_issued:[...histories(),row('2026-12-23',{observed:undefined,observed_complete:false,observed_at:undefined})]}}});
test('same-cell previously issued and independently reconciled days meet pilot rules',()=>{
 const e=evidenceForCell(histories(),cell,'UTC',now);
 assert.equal(e.days,14); assert.equal(e.precision,1);assert.equal(e.recall,1);assert.equal(e.improvement,1);assert.equal(e.eligible,true);
});
test('incomplete, missing baseline, duplicate days and future observations never fill validation gaps',()=>{
 for(const bad of [{observed_complete:false},{observed_at:'2026-12-25T00:00:00Z'},{baseline:undefined},{issued_at:'2026-12-01T00:00:00Z'}]){
  const h=histories();Object.assign(h[0],bad);assert.equal(evidenceForCell(h,cell,'UTC',now).eligible,false);
 }
 const h=histories();h.push(h[0]);assert.equal(evidenceForCell(h,cell,'UTC',now).days,13);
 assert.equal(evidenceForCell(histories(),'other','UTC',now).eligible,false);
});
test('false positives, missed elevations and no baseline advantage block warnings',()=>{
 const h=histories().map(r=>({...r,observed:{[cell]:vec(0)}}));assert.equal(evidenceForCell(h,cell,'UTC',now).eligible,false);
 const m=histories().map(r=>({...r,observed:{[cell]:vec(2,1)}}));assert.equal(evidenceForCell(m,cell,'UTC',now).eligible,false);
 const b=histories().map(r=>({...r,expected:{[cell]:vec(20)}}));assert.equal(evidenceForCell(b,cell,'UTC',now).eligible,false);
});
test('only current/next local hour can trigger a candidate',()=>{
 const r=advisoryCandidates(snapshot(),now);assert.equal(r.entries.length,1);assert.equal(r.entries[0].start,'2026-12-23T12:00:00.000Z');assert.equal(r.entries[0].end,'2026-12-23T13:00:00.000Z');assert.equal(r.validatedCells,1);
 const s=snapshot();s.locations.demo.h3_hourly_issued.at(-1).expected[cell]=vec(2,14);assert.equal(advisoryCandidates(s,now).entries.length,0);
});
test('retained, expired, unavailable, incomplete geometry, future issues or missing baseline do not alert',()=>{
 for(const mutate of [
 s=>s.fetched_at='2026-12-20T00:00:00Z',s=>s.fetched_at='2026-12-24T00:00:00Z',
 s=>s.locations.demo.state='retained_after_error',s=>delete s.locations.demo.h3_geometry,
 s=>s.locations.demo.h3_hourly_issued.at(-1).issued_at='2026-12-23T12:10:00Z',
 s=>delete s.locations.demo.h3_hourly_issued.at(-1).baseline,
 s=>s.locations.demo.h3_hourly_issued.splice(0,1)]) {
 const s=snapshot();mutate(s);assert.equal(advisoryCandidates(s,now).entries.length,0);
 }
 assert.equal(advisoryCandidates(snapshot(),now,true).entries.length,0);
});
test('proximity checks use polygon distance, GPS accuracy, freshness and window expiration',()=>{
 const f={lat:0,lon:0,accuracy:20,timestamp:now.getTime()};
 assert.equal(distanceToBoundary(f,boundary),0);
 assert.ok(distanceToBoundary({...f,lon:.003},boundary)>100);
 const c=advisoryCandidates(snapshot(),now).entries;
 assert.equal(nearbyAdvisories(c,f,now).length,1);
 assert.equal(nearbyAdvisories(c,{...f,lon:.02},now).length,0);
 assert.equal(nearbyAdvisories(c,{...f,accuracy:200},now).length,0);
 assert.equal(nearbyAdvisories(c,{...f,timestamp:f.timestamp-121000},now).length,0);
 assert.equal(nearbyAdvisories(c,{...f,timestamp:f.timestamp+10000},now).length,0);
 assert.equal(nearbyAdvisories(c,{...f,timestamp:Date.parse(c[0].end)},new Date(c[0].end)).length,0);
});
test('captured live snapshot cannot qualify with no scored H3 days',async()=>{
 const fixture=process.env.ADVISORY_LIVE_FIXTURE;if(!fixture)return;
 const {readFile}=await import('node:fs/promises');const s=JSON.parse(await readFile(fixture,'utf8'));const t=new Date(Date.parse(s.fetched_at)+3600000);
 assert.equal(advisoryCandidates(s,t).entries.length,0);
});
