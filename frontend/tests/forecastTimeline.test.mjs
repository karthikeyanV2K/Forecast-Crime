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
