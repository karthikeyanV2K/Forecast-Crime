import {test} from "node:test";
import assert from "node:assert/strict";
import {comparison,cellRows} from "../src/verificationRows.ts";
test("unpublished records remain pending; no false zero or match",()=>{
 for(const missing of [undefined,null,NaN,"0",-1])assert.deepEqual(comparison(2,missing),{expected:2,actual:null,error:null,status:"pending"});
 assert.equal(comparison(undefined,0),undefined);
});
test("zero reported and positive/negative errors are distinct",()=>{
 assert.deepEqual(comparison(2,0),{expected:2,actual:0,error:-2,status:"zero reported"});
 assert.equal(comparison(2,3).status,"underestimated");
 assert.equal(comparison(2,1).status,"overestimated");
 assert.equal(comparison(2,2).status,"as reported");
});
test("same cell, same target hour, original issuance only",()=>{
 const rows=cellRows([{day:"2026-12-20",issued_at:"2026-12-19T01:00:00Z",expected:{a:[2,3],b:[8,9]},observed:{a:[0],b:[10,11]}},{day:"2026-12-21",issued_at:"2026-12-20T01:00:00Z",expected:{a:[5]}}],"a");
 assert.deepEqual(rows.map(r=>[r.target,r.expected,r.actual,r.status]),[["2026-12-21T00:00",5,null,"pending"],["2026-12-20T01:00",3,null,"pending"],["2026-12-20T00:00",2,0,"zero reported"]]);
 assert.equal(rows[2].issued,"2026-12-19T01:00:00Z");
});
