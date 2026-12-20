import { useState } from "react";
import type { HourlyLocation } from "./GlobalAnalysis";
import { cellRows } from "./verificationRows";

export default function CellVerification({location}:{location?:HourlyLocation}) {
 const [selected,setSelected]=useState("");
 const [onlyScored,setOnlyScored]=useState(false);
 const archives=location?.h3_hourly_issued||[];
 const cells=[...new Set(archives.flatMap(a=>Object.keys(a.expected)))].sort();
 const cell=cells.includes(selected)?selected:cells[0];
 const rows=cell?cellRows(archives,cell):[];
 const shown=onlyScored?rows.filter(r=>r.actual!==null):rows;
 return <section className="monitor-card" id="cell-verification">
   <h2>Local area forecast audit</h2>
   <p className="monitor-meta">Compare the original hourly forecast with later published counts for the same aggregate H3 area and local hour. No news-to-incident matching.</p>
   {!location||!cell?<p className="monitor-warning">Select a saved hourly H3 series in Forecasts. No local comparison is available for the current selection.</p>:<>
   <p className="monitor-meta">{location.name} · {location.timezone} · {rows.length} saved intervals · {rows.filter(r=>r.actual!==null).length} scored</p>
   <label className="map-filter">Aggregate area<select value={cell} onChange={e=>setSelected(e.target.value)}>{cells.map(c=><option key={c}>{c}</option>)}</select></label>
   <label className="map-filter">Results<select value={onlyScored?"scored":"all"} onChange={e=>setOnlyScored(e.target.value==="scored")}><option value="all">All issuances</option><option value="scored">Published outcomes only</option></select></label>
   <div className="audit-table"><table><thead><tr><th>Target local hour</th><th>Forecast</th><th>Reported</th><th>Error</th><th>Status</th></tr></thead><tbody>{shown.slice(0,120).map(r=><tr key={r.target}><td>{r.target.replace("T"," ")}<small>Issued {r.issued}</small></td><td>{r.expected.toFixed(2)}</td><td>{r.actual??"Pending"}</td><td>{r.error?.toFixed(2)??"—"}</td><td>{r.status}</td></tr>)}</tbody></table></div>
   {!shown.length&&<p className="monitor-warning">No verified observations for this area yet.</p>}
   <p className="monitor-meta">Maximum 120 latest matching intervals. Zero reported is a published provider count, not proof no crime occurred. Geocoding and reporting gaps apply.</p>
   </>}
 </section>
}
