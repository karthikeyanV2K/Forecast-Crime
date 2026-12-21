import assert from "node:assert/strict";
import { test } from "node:test";
import { createHash } from "node:crypto";
import { DatabaseSync } from "node:sqlite";
import { createWorker } from "./worker.mjs";

const URL = "https://forecast-crime.mr-v2k.workers.dev";
const TOKEN = "isolated-test-" + "x".repeat(32);
const sha = text => createHash("sha256").update(text).digest("hex");

function fixture() {
  const sql = new DatabaseSync(":memory:");
  sql.exec("PRAGMA foreign_keys=ON");
  const db = {
    prepare(query) {
      return {
        args: [], bind(...args) { this.args=args; return this; },
        run() { return sql.prepare(query).run(...this.args); },
        first() { return sql.prepare(query).get(...this.args) || null; },
        all() { return {results:sql.prepare(query).all(...this.args)}; },
      };
    },
    async batch(statements) {
      sql.exec("BEGIN");
      try { const results=statements.map(s=>s.run()); sql.exec("COMMIT"); return results; }
      catch(error) { sql.exec("ROLLBACK"); throw error; }
    },
  };
  const env={FORECAST_STORAGE_TOKEN:TOKEN,FORECAST_DB:db,ASSETS:{fetch:()=>new Response("asset")}};
  const worker=createWorker(()=>new Response("fallback"));
  const call=(path,method="GET",body,authorized=true)=>worker.fetch(new Request(URL+path,{
    method,headers:authorized?{authorization:"Bearer "+TOKEN,"content-type":"application/json"}:{},
    ...(body===undefined?{}:{body:JSON.stringify(body)}),
  }),env);
  return {sql,env,call};
}

const chicago = (generated_at="2026-12-21T10:00:00.123456+00:00") => ({
  version:1,generated_at,value:{
    kind:"chicago-aggregates-v1",start:"2026-05-25",end:"2026-12-21",counts_checked_day:"2026-12-20",
    counts:Array.from({length:5040},()=>Array(22).fill(2)),
    weather:Array.from({length:5040},()=>[15,null,0]),
  },
});
const sf = {
  version:1,generated_at:"2026-12-21T10:00:00Z",value:{
    kind:"sf-aggregates-v1",history:{day:"2026-12-21",values:[{"2026-12-20T01:00:00":12},{"2026-12-20T01:00:00":0}]},
  },
};
const issuance=(hour)=>({
  city:"chicago",key:"20261221-"+hour+".json",
  value:{city:"Chicago",target_hour:"2026-12-21T"+hour+":00:00",issued_utc:"2026-12-21T10:00:00+00:00",expected_incidents:5,districts:{"005":3,"001":2}},
});

test("cold-start caches are private, bounded, independent and survive new Worker instances",async()=>{
  const {call,sql,env}=fixture();
  await call("/api/storage/init","POST",{});
  assert.equal((await call("/api/storage/cache?city=chicago","GET",undefined,false)).status,401);
  assert.equal((await call("/api/storage/cache?city=chicago","POST",chicago(),false)).status,401);
  assert.equal((await call("/api/storage/cache?city=other")).status,400);
  assert.deepEqual(await (await call("/api/storage/cache?city=chicago")).json(),{cache:null});

  const value=chicago();
  assert.deepEqual(await (await call("/api/storage/cache?city=chicago","POST",value)).json(),{saved:true});
  assert.deepEqual(await (await call("/api/storage/cache?city=sf","POST",sf)).json(),{saved:true});
  const raw=sql.prepare("SELECT payload FROM forecast_input_cache WHERE city='chicago'").get().payload;
  assert.ok(raw.startsWith("gz1:"));
  assert.ok(raw.length<JSON.stringify(value).length/4);
  const next=createWorker(()=>new Response("unavailable"));
  const response=await next.fetch(new Request(URL+"/api/storage/cache?city=chicago",{headers:{authorization:"Bearer "+TOKEN}}),env);
  const saved=(await response.json()).cache;
  assert.deepEqual(JSON.parse(saved.payload),value);
  assert.equal(saved.sha256,sha(saved.payload));
  assert.deepEqual(JSON.parse((await (await call("/api/storage/cache?city=sf")).json()).cache.payload),sf);

  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_input_cache").get().n,2);
  assert.equal((await call("/api/hourly/cache","GET",undefined,false)).status,200); // fallback—not cache data
  assert.equal(await (await call("/api/hourly/cache","GET",undefined,false)).text(),"fallback");
});

test("exact cache retries, older conflicts, equal timestamps, and microseconds are ordered",async()=>{
  const {call,sql}=fixture();
  await call("/api/storage/init","POST",{});
  const value=chicago();
  const issue=issuance("06");
  assert.equal((await call("/api/storage/publish","POST",{archive:[issue],views:{latest:issue.value}})).status,200);
  for(let i=0;i<2;i++) assert.deepEqual(await (await call("/api/storage/cache?city=chicago","POST",value)).json(),{saved:true});
  const older=chicago("2026-12-21T10:00:00.123455Z");
  older.value.counts[0][0]=1;
  assert.deepEqual(await (await call("/api/storage/cache?city=chicago","POST",older)).json(),{saved:false});
  const equal=chicago("2026-12-21T10:00:00.123456Z");
  equal.value.counts[0][0]=3;
  assert.deepEqual(await (await call("/api/storage/cache?city=chicago","POST",equal)).json(),{saved:false});
  const newer=chicago("2026-12-21T10:00:00.123457Z");
  newer.value.counts[0][0]=4;
  assert.deepEqual(await (await call("/api/storage/cache?city=chicago","POST",newer)).json(),{saved:true});
  assert.deepEqual(JSON.parse((await (await call("/api/storage/cache?city=chicago")).json()).cache.payload),newer);
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_input_cache").get().n,1);
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_issuance").get().n,1);
  assert.throws(()=>sql.exec("DELETE FROM forecast_issuance"),/immutable issuance/);
  assert.deepEqual(JSON.parse((await (await call("/api/storage/view?view=latest")).json()).snapshot.payload),issue.value);
});

test("rejects raw/unrecognized/malformed/oversized cache inputs and corrupt cache reads",async()=>{
  const {call,sql}=fixture();
  await call("/api/storage/init","POST",{});
  const malformed=chicago();
  malformed.value.counts[0][0]=null;
  for(const invalid of [malformed,
    {...sf,version:2},{...sf,generated_at:"2026-02-30T10:00:00Z"},
    {...sf,extra:"raw"},{...sf,value:{...sf.value,incident_rows:[]}},
    {...sf,value:{...sf.value,history:{...sf.value.history,values:[{"2026-12-20T01:00:00":-1},{}]}}},
  ]) {
    const city=invalid.value?.kind==="chicago-aggregates-v1"?"chicago":"sf";
    assert.equal((await call("/api/storage/cache?city="+city,"POST",invalid)).status,400);
  }
  const huge=chicago();
  for(const row of huge.value.counts) row.fill(Number.MAX_SAFE_INTEGER);
  assert.equal((await call("/api/storage/cache?city=chicago","POST",huge)).status,400); // > MAX_BODY
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_input_cache").get().n,0);
  await call("/api/storage/cache?city=sf","POST",sf);
  sql.exec("UPDATE forecast_input_cache SET payload='{}'");
  assert.equal((await call("/api/storage/cache?city=sf")).status,503);
});

test("authenticated archive state and saved job status support cold-start recovery",async()=>{
  const {call}=fixture();
  await call("/api/storage/init","POST",{});
  assert.equal((await call("/api/storage/archive-state?city=chicago","GET",undefined,false)).status,401);
  assert.equal((await call("/api/storage/job-status","GET",undefined,false)).status,401);
  assert.deepEqual(await (await call("/api/storage/archive-state?city=chicago")).json(),{count:0,last:null});
  const items=[issuance("06"),issuance("07")];
  await call("/api/storage/publish","POST",{archive:items,views:{}});
  assert.deepEqual(await (await call("/api/storage/archive-state?city=chicago")).json(),{count:2,last:"20261221-07.json"});
  assert.deepEqual(await (await call("/api/storage/archive-state?city=chicago&since=20261221-07.json")).json(),{count:1,last:"20261221-07.json"});
  assert.equal((await call("/api/storage/archive-state?city=chicago&since=../../file")).status,400);
  assert.deepEqual(await (await call("/api/storage/job-status")).json(),{status:null});
  const status={state:"running",started_at:"2026-12-21T10:00:00+00:00",trigger:"scheduled",slot:123,sources:{},current:"sf"};
  await call("/api/storage/job-status","POST",status);
  assert.deepEqual(await (await call("/api/storage/job-status")).json(),{status});
  assert.deepEqual(await (await call("/api/storage/view?view=sf")).json(),{snapshot:null});
  assert.equal((await call("/api/storage/view?view=unknown")).status,400);
});

test("new expanded global snapshots compress losslessly and legacy plaintext is unchanged",async()=>{
  const {call,sql}=fixture();
  await call("/api/storage/init","POST",{});
  const legacy={fetched_at:"2026-12-20T10:00:00Z",locations:{area:{expected:Array(3000).fill(4)}}};
  const original=JSON.stringify(legacy);
  sql.prepare("INSERT INTO forecast_payload(sha256,payload) VALUES (?,?)").run(sha(original),original);
  sql.prepare("INSERT INTO forecast_snapshot(view,rank_key,sha256) VALUES (?,?,?)").run("global","2026-12-20T10:00:00.000Z",sha(original));
  assert.deepEqual(await (await call("/api/hourly/global","GET",undefined,false)).json(),legacy);
  const fresh={...legacy,fetched_at:"2026-12-21T10:00:00Z"};
  assert.equal((await call("/api/storage/publish","POST",{archive:[],views:{global:fresh}})).status,200);
  const freshRaw=JSON.stringify(fresh);
  assert.equal(sql.prepare("SELECT payload FROM forecast_payload WHERE sha256=?").get(sha(original)).payload,original);
  assert.ok(sql.prepare("SELECT payload FROM forecast_payload WHERE sha256=?").get(sha(freshRaw)).payload.startsWith("gz1:"));
  assert.deepEqual(await (await call("/api/hourly/global","GET",undefined,false)).json(),fresh);
  assert.equal(sql.prepare("SELECT COUNT(*) AS n FROM forecast_snapshot WHERE view='global'").get().n,2);
  assert.throws(()=>sql.exec("DELETE FROM forecast_snapshot WHERE view='global'"),/immutable snapshot/);
});
