import test from "node:test";
import assert from "node:assert/strict";
import {savedFreshness,targetTiming,utcMillis} from "../src/savedFreshness.ts";
const now = Date.parse("2026-12-21T16:00:00Z");
test("old saved response is not confused with fresh browser retrieval",()=>{
 assert.equal(savedFreshness("global",{value:{fetched_at:"2026-12-19T12:00:00Z"},checkedAt:new Date(now).toISOString()},now).state,"older");
 assert.equal(savedFreshness("latest",{value:{issued_utc:"2026-12-21T15:00:00Z"},checkedAt:new Date(now).toISOString()},now).state,"recent");
 assert.equal(savedFreshness("global",{value:{fetched_at:"2026-12-21T15:00:00Z"},error:"offline"},now).state,"retained");
 assert.equal(savedFreshness("global",{error:"HTTP 503"},now).state,"unavailable");
 assert.equal(savedFreshness("verified",{value:[]},now).state,"unknown");
});
test("never assumes timezone for a naive source timestamp",()=>{
 assert.ok(Number.isNaN(utcMillis("2026-12-21T12:00:00")));
 assert.equal(savedFreshness("global",{value:{fetched_at:"2026-12-21T12:00:00"}},now).state,"unknown");
});
test("target expiration uses provider timezone not device time",()=>{
 const at=new Date("2026-12-22T01:30:00Z");
 assert.equal(targetTiming("2026-12-21","day","America/Toronto",at),"active");
 assert.equal(targetTiming("2026-12-21","day","Asia/Kolkata",at),"elapsed");
 assert.equal(targetTiming("2026-12-21T17:00:00","hourly","America/Los_Angeles",at),"active");
 assert.equal(targetTiming("2026-12-21T16:00:00","hourly","America/Los_Angeles",at),"elapsed");
 assert.equal(targetTiming("2026-12-21T18:00:00","hourly","America/Los_Angeles",at),"future");
 assert.equal(targetTiming("2027","annual",undefined,at),"future");
 assert.equal(targetTiming("2026-12-21","day",undefined,at),"unknown");
});
