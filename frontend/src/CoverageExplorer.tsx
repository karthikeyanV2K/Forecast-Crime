import { useEffect, useState } from "react";
import { countryCodes } from "./countryCatalog";
import type { PlaceReference } from "./ObservedMap";
type CatalogRow={id:string;code:string;name:string;level:string;country_code:string;kind:string;subdivision_count?:number;parent_code?:string|null;coverage_state:string;connector_ids:string[]};
type CityRow=CatalogRow&PlaceReference;
type Catalog={country_count:number;subdivision_count:number;city_count:number;country_detail_scope?:string;country_detail_count?:number;countries:CatalogRow[];subdivisions:CatalogRow[];cities:CityRow[];city_page?:{total:number;offset:number;next_offset:number|null};limitations:string[]};
type Audit={views:{view:string;state:string;published_at?:string|null;summary?:{unit:string;total:number;forecast_available:number;historical_only:number;retained:number;withheld:number;observed_only:number;unknown:number;h3_forecast_cells?:number|null;h3_hourly_cells?:number|null;countries_with_data:string[];source_rows?:number|null}|null}[];disclaimer:string};
const displayNames=new Intl.DisplayNames(["en"],{type:"region"});
const nameFor=(code:string)=>displayNames.of(code)||code;
const knownCountries=countryCodes.map(c=>({code:c,name:nameFor(c)})).sort((a,b)=>a.name.localeCompare(b.name));
export default function CoverageExplorer({country,onCountry,onPlace,onPlaces}:{country:string;onCountry:(code:string)=>void;onPlace:(p?:PlaceReference)=>void;onPlaces:(p:PlaceReference[])=>void}){
  const [query,setQuery]=useState("");
  const [offset,setOffset]=useState(0);
  const [result,setResult]=useState<{key:string;data:Catalog}>();
  const [pendingKey,setPendingKey]=useState("");
  const [failure,setFailure]=useState<{key:string;message:string}>();
  const [audit,setAudit]=useState<Audit>();
  const [auditError,setAuditError]=useState("");
  const [retry,setRetry]=useState(0);
  const [subdivision,setSubdivision]=useState("");
  const requestKey=JSON.stringify([country,query.trim(),offset]);
  const catalog=result?.key===requestKey?result.data:undefined;
  const error=failure?.key===requestKey?failure.message:"";
  const loading=!catalog&&!error||pendingKey===requestKey;
  useEffect(()=>{setQuery("");setOffset(0);setSubdivision("");onPlace(undefined)},[country]); // selection reset, not a network fallback
  useEffect(()=>{
    const controller=new AbortController();
    let timedOut=false;
    let deadline:number|undefined;
    onPlaces([]);
    const timer=window.setTimeout(async()=>{
      setPendingKey(requestKey);setFailure(undefined);
      deadline=window.setTimeout(()=>{timedOut=true;controller.abort()},25_000);
      try{
        const params=new URLSearchParams({offset:String(offset),limit:"60"});
        if(country)params.set("country",country);
        if(country&&query.trim())params.set("q",query.trim());
        const r=await fetch("/api/world-coverage?"+params,{signal:controller.signal,cache:"no-store"});
        if(!r.ok)throw Error("HTTP "+r.status);
        const data:Catalog=await r.json();
        if(!Array.isArray(data.countries)||!Array.isArray(data.cities)||!Array.isArray(data.subdivisions))throw Error("Unexpected catalog response");
        if(controller.signal.aborted)return;
        if(data.cities.some(c=>c.country_code!==country))throw Error("Catalog country mismatch");
        setResult({key:requestKey,data});onPlaces(data.cities);
      }catch(e){if(!controller.signal.aborted||timedOut){setFailure({key:requestKey,message:e instanceof Error?e.message:"Catalog unavailable"});setResult(undefined);onPlaces([])}}
      finally{window.clearTimeout(deadline);if(!controller.signal.aborted||timedOut)setPendingKey("")}
    },180);
    return()=>{window.clearTimeout(timer);window.clearTimeout(deadline);controller.abort()};
  },[country,query,offset,onPlaces,requestKey,retry]);
  useEffect(()=>{
    let active=true;const controller=new AbortController();
    fetch("/api/hourly/coverage-audit",{signal:controller.signal,cache:"no-store"}).then(async r=>{
      if(!r.ok)throw Error("HTTP "+r.status);
      const d:Audit=await r.json();if(!Array.isArray(d.views))throw Error("Unexpected audit response");
      if(active)setAudit(d)
    }).catch(e=>{if(active)setAuditError(e instanceof Error?e.message:"Unavailable")});
    return()=>{active=false;controller.abort()};
  },[retry]);
  const row=catalog?.countries.find(c=>c.code===country);
  const sub=catalog?.subdivisions.find(c=>c.code===subdivision);
  const cities=catalog?.cities||[];
  return <section className="coverage-explorer" aria-label="Country, territory, subdivision and city catalog">
    <label className="map-filter">Country / territory<select value={country} onChange={e=>onCountry(e.target.value)}><option value="">All countries and territories</option>{knownCountries.map(c=><option key={c.code} value={c.code}>{c.name}</option>)}</select></label>
    {catalog&&<p className="monitor-meta">{catalog.country_count?.toLocaleString()} countries / territories · {catalog.subdivision_count?.toLocaleString()} subdivisions · {catalog.city_count?.toLocaleString()} gazetteer places. Geographic inventory, not forecast coverage.</p>}
    {loading&&<p className="monitor-meta" role="status">Loading geographic inventory…</p>}
    {error&&<><p className="monitor-warning">Geographic catalog unavailable ({error}). Country selector is still usable; unsupported coverage remains unknown.</p><button className="monitor-button" onClick={()=>setRetry(v=>v+1)}>Retry saved catalog</button></>}
    {country&&<>
      <p className="monitor-meta">{nameFor(country)} · {row?.coverage_state==="connector_configured"?"Source connector configured; check saved report status separately.":"No verified local coverage inferred from the geographic catalog."}</p>
      {!!catalog?.subdivisions.length&&<label className="map-filter">State / region<select value={subdivision} onChange={e=>setSubdivision(e.target.value)}><option value="">All subdivisions</option>{catalog.subdivisions.map(r=><option key={r.code} value={r.code}>{r.name} ({r.kind})</option>)}</select></label>}
      {sub&&<p className="monitor-meta">{sub.name} · {sub.coverage_state.replaceAll("_"," ")}. State boundaries or forecast measurements are not inferred from the ISO identifier.</p>}
      <label className="map-filter">City / island place<input value={query} placeholder="Search named places…" onChange={e=>{setQuery(e.target.value);setOffset(0);setSubdivision("")}}/></label>
      <p className="monitor-meta">{catalog?.city_page?.total?.toLocaleString()??"—"} listed places matching search. Gazetteer positions are reference coordinates; not incidents. {catalog?.country_detail_scope==="geonames_country_extract"?"Expanded country extract includes named settlements and islands.":"City subset is based on GeoNames cities15000; smaller places and islands may be missing."}</p>
      <div className="gazetteer-list">{cities.filter(c=>!subdivision||c.parent_code===subdivision).map(c=><button className="gazetteer-row" key={c.id} onClick={()=>onPlace(c)} type="button"><span><strong>{c.name}</strong><small>{c.kind==="island"?"Island · ":""}{c.latitude.toFixed(4)}, {c.longitude.toFixed(4)}</small></span><span>{c.coverage_state.replaceAll("_"," ")}</span></button>)}
      {!loading&&catalog&&!cities.length&&<p className="monitor-meta">No matching populated place in this bounded gazetteer page.</p>}
      {subdivision&&<p className="monitor-meta">Subdivision filter applies only to this page of country results; other pages may contain more places.</p>}</div>
      <div className="coverage-pages"><button className="monitor-button" disabled={offset<=0||loading} onClick={()=>setOffset(Math.max(0,offset-60))}>Previous</button><button className="monitor-button" disabled={catalog?.city_page?.next_offset==null||loading} onClick={()=>setOffset(catalog?.city_page?.next_offset??0)}>Next places</button></div>
    </>}
    <details className="coverage-audit"><summary className="monitor-summary">Saved coverage audit</summary>
      {!audit?<p className="monitor-meta">Audit unavailable{auditError?" ("+auditError+")":""}. No totals inferred.</p>:<><p className="monitor-meta">{audit.disclaimer}</p>{audit.views.map(v=><div className="audit-row" key={v.view}><strong>{v.view}</strong><span>{v.state.replaceAll("_"," ")}{v.published_at?" · "+v.published_at:""}</span>{v.summary&&<small>{v.summary.total.toLocaleString()} {v.summary.unit} · {v.summary.forecast_available} estimates · {v.summary.historical_only} historical only · {v.summary.retained} retained · {v.summary.withheld} withheld{v.summary.h3_forecast_cells!=null?" · "+v.summary.h3_forecast_cells+" daily H3 cells":""}{v.summary.h3_hourly_cells!=null?" · "+v.summary.h3_hourly_cells+" hourly H3 cells":""}</small>}</div>)}</>}
    <button className="monitor-button" onClick={()=>setRetry(v=>v+1)}>Read updated coverage audit</button></details>
    <p className="monitor-meta">Source: <a href="https://www.geonames.org/" target="_blank" rel="noreferrer">GeoNames · CC BY 4.0</a> and ISO-3166. Catalog and model coverage are separate.</p>
  </section>
}
