import {useEffect,useMemo,useRef,useState} from "react";
import type {HourlySnapshot} from "./GlobalAnalysis";
import {advisoryCandidates,nearbyAdvisories,ADVISORY_POLICY,type Fix} from "./advisoryEngine";

const date=(value:string,zone:string)=>new Intl.DateTimeFormat(undefined,{month:"short",day:"numeric",hour:"numeric",minute:"2-digit",timeZone:zone,timeZoneName:"short"}).format(new Date(value));
export default function AreaAdvisories({snapshot,now,unavailable}:{snapshot?:HourlySnapshot;now:Date;unavailable:boolean}){
 const [enabled,setEnabled]=useState(false),[fix,setFix]=useState<Fix>(),[error,setError]=useState(""),[notify,setNotify]=useState(false),[notice,setNotice]=useState("");
 const sent=useRef(new Set<string>()),reg=useRef<ServiceWorkerRegistration|null>(null);
 const results=useMemo(()=>advisoryCandidates(snapshot,now,unavailable),[snapshot,now,unavailable]);
 const nearby=useMemo(()=>enabled?nearbyAdvisories(results.entries,fix,new Date()):[],[results,fix,enabled]);
 useEffect(()=>{
  if(!enabled)return;
  if(!navigator.geolocation){setError("Location is not supported on this device.");return}
  const id=navigator.geolocation.watchPosition(p=>{setFix({lat:p.coords.latitude,lon:p.coords.longitude,accuracy:p.coords.accuracy,timestamp:p.timestamp});setError("")},e=>{setFix(undefined);setError(e.code===1?"Location permission was denied. Enable it in your browser settings if you choose.":"Location could not be determined.")},{enableHighAccuracy:true,maximumAge:15000,timeout:20000});
  return()=>navigator.geolocation.clearWatch(id);
 },[enabled]);
 useEffect(()=>{
  if(!enabled||!notify||!reg.current||document.visibilityState!=="visible")return;
  for(const advisory of nearby){
   if(sent.current.has(advisory.key))continue;
   sent.current.add(advisory.key);
   // Keep notifications generic on the lock screen; disclose no GPS fix,
   // street address or individual information.
   void reg.current.showNotification("Nearby area advisory",{body:"An eligible aggregate incident-count advisory is active or upcoming. Open Forecast-Crime to review its time and limitations.",tag:"area-advisory-"+advisory.key}).catch(()=>setNotice("Browser notification delivery failed; advisory remains visible here."));
  }
  for(const key of sent.current){const start=Date.parse(key.slice(-24));if(Number.isFinite(start)&&start+3600000<=Date.now())sent.current.delete(key);}
 },[nearby,enabled,notify]);
 async function enableNotifications(){
  if(notify){setNotify(false);return}
  try{
   if(!("Notification" in window)||!("serviceWorker" in navigator))throw Error("Browser notifications are not supported.");
   if(await Notification.requestPermission()!=="granted")throw Error("Notification permission was not granted.");
   await navigator.serviceWorker.register("/forecast-notifications.js");reg.current=await navigator.serviceWorker.ready;setNotify(true);setNotice("Notifications are available only while this page is open and active.");
  }catch(e){setNotice(e instanceof Error?e.message:"Notifications unavailable.")}
 }
 function stop(){setEnabled(false);setFix(undefined);setError("");setNotify(false);sent.current.clear();setNotice("")}
 const validFix=fix&&fix.accuracy<=ADVISORY_POLICY.maxAccuracyMetres&&Date.now()-fix.timestamp<=120000;
 return <section className="monitor-card area-advisory" id="area-advisories" aria-labelledby="advisory-title">
  <div className="monitor-heading"><div><h2 id="advisory-title">Nearby safety advisories</h2><p>Optional location-aware warnings before entering an eligible aggregate area.</p></div><span className="monitor-tag">Experimental · not emergency alerts</span></div>
  <p>Forecasts describe reported incident counts, not whether a crime will happen to you. An area with no advisory is not necessarily safe.</p>
  <div className="advisory-status" role="status">
   {results.stale?"Forecast data unavailable or too old — alerts paused.":results.validatedCells===0?"No local area has sufficient independent evidence for proximity alerts yet.":results.entries.length===0?"No eligible elevated-count advisory in the current or next hour.":results.entries.length+" eligible current or upcoming aggregate advisory windows."}
   {!results.stale&&<small>{results.scheduledCells} areas with current/next-hour schedules · {results.validatedCells} areas meet pilot validation requirements.</small>}
  </div>
  <div className="monitor-actions"><button type="button" className="monitor-button" onClick={()=>enabled?stop():setEnabled(true)}>{enabled?"Stop location monitoring":"Enable nearby advisories"}</button>{enabled&&<button type="button" className="monitor-button" onClick={enableNotifications}>{notify?"Turn off notifications":"Enable browser notifications"}</button>}</div>
  <p className="monitor-meta">Location is processed in this browser, never sent to the server or saved. Monitoring stops when disabled or the page closes. Browser background delivery cannot be guaranteed.</p>
  {enabled&&<p className="monitor-meta" role="status">{error||(!fix?"Waiting for a location fix…":!validFix?"Location is too old or imprecise; proximity alerts paused.":nearby.length?"Eligible advisory near you.":"No eligible advisory within "+ADVISORY_POLICY.bufferMetres+" m of your location. Unknown coverage is not safety.")}</p>}
  {notice&&<p className="monitor-meta" role="status">{notice}</p>}
  {nearby.length>0&&<div aria-live="polite" className="advisory-list">{nearby.slice(0,5).map(a=><article key={a.key} className="advisory-item"><strong>Elevated estimated report activity · {a.city}, {a.country}</strong><p>{date(a.start,a.zone)} – {date(a.end,a.zone)} (local time)</p><p>Estimated reports: {a.expected.toFixed(2)} · historical baseline: {a.baseline.toFixed(2)}</p><small>Prior matched days: {a.evidence.days} · pilot alert precision {Math.round(a.evidence.precision!*100)}% · not a personal danger probability.</small><p>Stay aware and follow official advisories. This estimate does not confirm an incident.</p></article>)}</div>}
  <details><summary className="monitor-summary">How advisories are validated</summary><p className="monitor-meta">A current or next-hour estimate must be issued in advance. “Elevated” means at least 2 estimated reports, at least 50% above baseline, and at least 1 report above baseline. The same aggregate area must have at least 14 complete, independently matched days with frozen baselines, at least 10 actual and 10 predicted elevated-count periods, at least 80% precision, 50% recall, and 10% lower count error than baseline in prior issued outcomes. Pilot thresholds are not certified safety guarantees. Missing or retained data cannot trigger an alert.</p></details>
 </section>
}
