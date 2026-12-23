import assert from "node:assert/strict";
import { test } from "node:test";
import { forecastSlice, localHour } from "../src/forecastTimeline.ts";
const geometry={center:[41,-87],boundary:[[41,-87],[42,-87],[42,-88]],expected:100,hourly_expected:Array(24).fill(99)};
const location={timezone:"America/Chicago",h3:{target:"2026-12-21",cells:{abc:geometry,def:geometry}},h3_hourly_issued:[{day:"2026-12-20",issued_at:"2026-12-19T13:00:00Z",expected:{abc:Array.from({length:24},(_,h)=>h)}}]};
const now=new Date("2026-12-20T17:05:00Z");
test("follow uses local date and hour and only matching saved issuance",()=>{
 assert.deepEqual(localHour(now,"America/Chicago"),{day:"2026-12-20",hour:11});
 const slice=forecastSlice(location,now,"follow",null);
 assert.equal(slice.day,"2026-12-20");assert.equal(slice.hour,11);
 assert.equal(slice.cells.length,1);assert.equal(slice.cells[0].count,11);
 assert.equal(slice.issuedAt,"2026-12-19T13:00:00Z");
});
test("no issuance stays unknown, never substitutes tomorrow or zero",()=>{
 assert.equal(forecastSlice(location,new Date("2026-12-19T17:00:00Z"),"follow",null).cells.length,0);
 assert.equal(forecastSlice({...location,timezone:undefined},now,"follow",null).cells.length,0);
});
test("manual mode reads requested latest issued interval; zero is real data",()=>{
 assert.equal(forecastSlice(location,now,"manual",8).cells[0].count,99);
 assert.equal(forecastSlice(location,now,"manual",null).cells[0].count,100);
 assert.equal(forecastSlice(location,new Date("2026-12-20T06:00:00Z"),"follow",null).cells[0].count,0);
});
test("next hour follows each local timezone and midnight, never uses expired schedule",()=>{
 const issued={...location,h3_hourly_issued:[...location.h3_hourly_issued,{day:"2026-12-21",issued_at:"2026-12-20T12:00:00Z",expected:{abc:geometry.hourly_expected,def:geometry.hourly_expected}}]};
 const beforeMidnight=new Date("2026-12-21T05:40:00Z");
 const next=forecastSlice(issued,beforeMidnight,"next",null);
 assert.equal(next.day,"2026-12-21");assert.equal(next.hour,0);assert.equal(next.cells.length,2);
 assert.equal(forecastSlice(issued,new Date("2026-12-22T17:00:00Z"),"next",null).cells.length,0);
 assert.equal(forecastSlice(location,beforeMidnight,"next",null).cells.length,0);
 assert.equal(forecastSlice({...issued,h3_hourly_issued:issued.h3_hourly_issued.map(x=>({...x,issued_at:"2026-12-22T00:00:00Z"}))},beforeMidnight,"next",null).cells.length,0);
});
test("next local hour skips daylight-saving spring-forward nonexistent hour",()=>{
 const at=new Date("2026-03-08T07:30:00Z");
 assert.equal(localHour(new Date(at.getTime()+3600000),"America/Chicago").hour,3);
});
test("12-hour comparison preserves pending and distinguishes no issue from reported zero",async()=>{
 const {recentHourlyRows}=await import("../src/forecastTimeline.ts");
 const rows=recentHourlyRows([{day:"2026-12-20",issued_at:"2026-12-19T13:00:00Z",expected:Array(24).fill(2),observed:Array(24).fill(0)}],new Date("2026-12-20T17:05:00Z"),"America/Chicago");
 assert.equal(rows.length,12);assert.equal(rows[0].expected,null);assert.equal(rows[0].observed,null);
 assert.equal(rows.at(-1).target,"2026-12-20T10:00:00");assert.equal(rows.at(-1).observed,0);assert.equal(rows.at(-1).error,-2);
 const pending=recentHourlyRows([{day:"2026-12-20",issued_at:"2026-12-19T13:00:00Z",expected:Array(24).fill(2)}],new Date("2026-12-20T17:05:00Z"),"America/Chicago");
 assert.equal(pending.at(-1).expected,2);assert.equal(pending.at(-1).observed,null);assert.equal(pending.at(-1).error,null);
});
test("reject issuance published after exact target hour start",async()=>{
 const {recentHourlyRows,localHourStart}=await import("../src/forecastTimeline.ts");
 assert.equal(localHourStart(new Date("2026-12-20T17:05:14Z"),"Asia/Kolkata").toISOString(),"2026-12-20T16:30:00.000Z");
 const rows=recentHourlyRows([{day:"2026-12-20",issued_at:"2026-12-20T16:03:00Z",expected:Array(24).fill(2)}],now,"America/Chicago");
 assert.equal(rows.at(-1).expected,null);
});
test("archived H3 cells absent from today's geometry remain visible",()=>{
 const archived={...location,h3:{target:"2026-12-21",cells:{def:geometry}},h3_geometry:{abc:geometry}};
 const slice=forecastSlice(archived,now,"follow",null);
 assert.equal(slice.cells.length,1);assert.equal(slice.cells[0].h3,"abc");
});

test("upcoming timeline changes at hour boundary and leaves unissued hours unknown",async()=>{
 const {upcomingHourlyRows}=await import("../src/forecastTimeline.ts");
 const ledger=[{day:"2026-12-20",issued_at:"2026-12-19T13:00:00Z",expected:Array.from({length:24},(_,h)=>h)}];
 const rows=upcomingHourlyRows(ledger,now,"America/Chicago",24);
 assert.equal(rows.length,24);
 assert.equal(rows[0].start,"2026-12-20T18:00:00.000Z");
 assert.equal(rows[0].expected,12);
 assert.equal(rows[12].expected,null);
 assert.equal(upcomingHourlyRows(ledger,new Date("2026-12-20T18:00:00Z"),"America/Chicago",1)[0].expected,13);
 assert.equal(upcomingHourlyRows([{...ledger[0],issued_at:"2026-12-20T17:30:00Z"}],now,"America/Chicago",1)[0].expected,null);
 assert.equal(upcomingHourlyRows(ledger,new Date("2026-12-21T05:50:00Z"),"America/Chicago",1)[0].expected,null);
});
test("upcoming half-hour zones, DST and real zero are handled",async()=>{
 const {upcomingHourlyRows}=await import("../src/forecastTimeline.ts");
 const ledger=[{day:"2026-12-20",issued_at:"2026-12-19T13:00:00Z",expected:Array(24).fill(0)}];
 const row=upcomingHourlyRows(ledger,new Date("2026-12-20T17:05:00Z"),"Asia/Kolkata",1)[0];
 assert.equal(row.start,"2026-12-20T17:30:00.000Z");
 assert.equal(row.expected,0);
 assert.equal(upcomingHourlyRows(ledger,now,undefined,1).length,0);
 const dst=[{day:"2026-11-01",issued_at:"2026-10-31T12:00:00Z",expected:Array(24).fill(1)}];
 assert.equal(upcomingHourlyRows(dst,new Date("2026-11-01T05:30:00Z"),"America/Chicago",1)[0].expected,null);
});
