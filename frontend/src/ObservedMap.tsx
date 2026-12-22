import { useEffect, useMemo, useState } from "react";
import { CircleMarker, MapContainer, Polygon, Popup, TileLayer, Tooltip, useMap, useMapEvents } from "react-leaflet";
import { latLngBounds } from "leaflet";
import { worldGeography, type MapUnit } from "./WorldGeography";
import "leaflet/dist/leaflet.css";

export type Cell = { h3: string; count: number; lat: number; lon: number; boundary: [number, number][] };
export type ObservationSource = {
  city: string; country: string; source: string; source_url: string;
  state: "sampled" | "no_usable_reports" | "retained_after_error" | "unavailable";
  forecastHour?:number|null; timezone?:string; fetched_at?: string; since?: string; latest_report_date?: string | null;
  crime_reports?: number; sample_rows?: number; capped?: boolean; displayed_cells?: number; withheld_cells?: number;
  cells: Cell[];
};
export type ObservationSnapshot = {
  fetched_at: string; resolution: number; window_days: number; row_limit: number; min_cell_count: number;
  sources: Record<string, ObservationSource>;
};
export type CoverageState="forecast"|"history"|"retained"|"unverified";
export type CountryStatus=Record<string,CoverageState>;
export type PlaceReference={id:string;name:string;latitude:number;longitude:number;source_url?:string;coverage_state?:string};
const PALETTE:Record<CoverageState,string>={forecast:"#24af9c",history:"#6791d1",retained:"#af8b65",unverified:"#43586b"};
const STATE_LABEL:Record<CoverageState,string>={forecast:"Saved estimate available (any supported period)",history:"Published history",retained:"Past or retained saved series",unverified:"No verified series in current read"};
const validPosition=([lat,lon]:[number,number])=>Number.isFinite(lat)&&Number.isFinite(lon)&&Math.abs(lat)<=90&&Math.abs(lon)<=180;
const validCell=(c:Cell)=>validPosition([c.lat,c.lon])&&Number.isFinite(c.count)&&c.count>=0&&Array.isArray(c.boundary)&&c.boundary.length>=3&&c.boundary.every(validPosition);
function ZoomToSelection({source,country,point,units}:{source?:ObservationSource;country:string;point?:PlaceReference;units:MapUnit[]}){
  const map=useMap();
  const unit=units.find(u=>u.code===country);
  const signature=point?.id||(source?source.source+":"+source.cells.some(validCell):undefined)||unit?.code||"all";
  useEffect(()=>{
    if(point&&validPosition([point.latitude,point.longitude]))map.setView([point.latitude,point.longitude],9);
    else if(source?.cells.some(validCell))map.fitBounds(latLngBounds(source.cells.filter(validCell).map(c=>[c.lat,c.lon])),{padding:[25,25],maxZoom:12});
    else if(unit)map.setView(unit.center,3);
    else map.setView([15,0],2);
    // A background refresh must not reset the user's panning and zoom.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  },[signature,map]);
  return null;
}

function CoverageMarkers({sources,forecast}:{sources:ObservationSource[];forecast?:boolean}){
  const map=useMap();
  const [zoom,setZoom]=useState(map.getZoom());
  useMapEvents({zoomend:()=>setZoom(map.getZoom())});
  if(zoom>7)return null;
  return <>{sources.map(s=>{
    const cells=s.cells.filter(validCell);
    if(!cells.length)return null;
    const bounds=latLngBounds(cells.map(c=>[c.lat,c.lon]));
    return <CircleMarker key={s.source} center={bounds.getCenter()} radius={8}
      pathOptions={{color:"#fff",fillColor:s.state==="retained_after_error"?"#af8b65":"#38bdf8",fillOpacity:.9}}
      eventHandlers={{click:()=>map.fitBounds(bounds,{padding:[25,25],maxZoom:12})}}>
      <Tooltip>{s.city} · {cells.length} aggregate cells · {forecast?((s.since||"Unknown date")+" "+(s.forecastHour==null?"daily":String(s.forecastHour).padStart(2,"0")+":00")+" "+(s.timezone||"") ): "reported sample"} · zoom to inspect</Tooltip>
    </CircleMarker>;
  })}</>;
}

function MapControls({source,country,point,units}:{source?:ObservationSource;country:string;point?:PlaceReference;units:MapUnit[]}){
  const map=useMap();
  useEffect(()=>{
    const observer=new ResizeObserver(()=>map.invalidateSize({pan:false}));
    observer.observe(map.getContainer());
    return()=>observer.disconnect();
  },[map]);
  const [wheel,setWheel]=useState(false);
  useEffect(()=>{if(wheel)map.scrollWheelZoom.enable();else map.scrollWheelZoom.disable();return()=>{map.scrollWheelZoom.disable()}},[map,wheel]);
  return <div className="map-tools"><button type="button" className="map-reset" onClick={()=>{
    const cells=source?.cells.filter(validCell)||[];
    if(point&&validPosition([point.latitude,point.longitude]))map.setView([point.latitude,point.longitude],9);
    else if(cells.length)map.fitBounds(latLngBounds(cells.map(c=>[c.lat,c.lon])),{padding:[25,25],maxZoom:12});
    else if(country&&units.find(u=>u.code===country))map.setView(units.find(u=>u.code===country)!.center,3);
    else map.setView([15,0],2);
  }}>Reset view</button><button type="button" className="map-wheel" aria-pressed={wheel} onClick={()=>setWheel(v=>!v)}>{wheel?"Disable":"Enable"} wheel zoom</button></div>;
}

function AggregateCells({sources,forecast,selected,forecastHour}:{sources:ObservationSource[];forecast?:boolean;selected:boolean;forecastHour?:number|null}){
  const map=useMap();
  const [zoom,setZoom]=useState(map.getZoom());
  useMapEvents({zoomend:()=>setZoom(map.getZoom())});
  if(zoom<=7&&!selected)return null;
  return <>{sources.flatMap(s=>s.cells.filter(validCell).map(cell=><Polygon key={s.source+"-"+cell.h3} positions={cell.boundary}
    pathOptions={{color:s.state==="retained_after_error"?"#af8b65":forecast?"#5ae0ae":"#38bdf8",fillOpacity:Math.min(.8,.25+Math.sqrt(cell.count)/9),weight:1}}>
    <Popup><strong>{s.city} · {forecast?((s.forecastHour??forecastHour)===null||(s.forecastHour??forecastHour)===undefined?"daily aggregate estimate":String(s.forecastHour??forecastHour).padStart(2,"0")+":00 local hourly estimate"):"reported incident sample"}</strong><br/>
      {cell.count.toLocaleString("en",{maximumFractionDigits:3})} {forecast?"expected provider records":"sampled reports"}<br/>
      {forecast?<>{s.since||"Unknown target"} · {s.timezone||"Unknown timezone"}<br/>Issued {s.fetched_at||"timestamp unavailable"}</>:<>{s.since||"—"} to {s.latest_report_date||"—"}</>}<br/>
      <small>H3 cell {cell.h3}<br/>Cell center {cell.lat.toFixed(4)}, {cell.lon.toFixed(4)}<br/>Aggregate only, not an exact incident address or predicted event.{s.state==="retained_after_error"?" Earlier saved data.":""}</small>
    </Popup>
  </Polygon>))}</>;
}

function StreetReference(){
 const map=useMap();const [view,setView]=useState(()=>({point:map.getCenter(),zoom:map.getZoom()}));
 const update=()=>setView({point:map.getCenter(),zoom:map.getZoom()});
 useMapEvents({moveend:update,zoomend:update});
 const lat=view.point.lat.toFixed(5),lon=((view.point.lng+540)%360-180).toFixed(5);
 return <div className="street-reference">{view.zoom>=12?<a href={"https://www.google.com/maps/@?api=1&map_action=pano&viewpoint="+encodeURIComponent(lat+","+lon)} target="_blank" rel="noopener noreferrer">Open Street View ↗</a>:<span>Zoom to street level for Street View</span>}</div>
}
function WorldLayer({units,status,country,onCountry,coverage}:{units:MapUnit[];status:CountryStatus;country:string;onCountry?:(code:string)=>void;coverage:boolean}){
  const map=useMap();
  const [zoom,setZoom]=useState(map.getZoom());
  useMapEvents({zoomend:()=>setZoom(map.getZoom())});
  // Keep compact offline geography as a reference under H3 cells. Detailed
  // third-party tiles are optional and only used after local zoom.
  return <>{units.map((u,i)=>{
    const state=status[u.code]||"unverified";
    const selected=country===u.code&&!!country;
    const color=coverage?PALETTE[state]:"#425b71";
    const label=coverage?STATE_LABEL[state]:"Geographic reference only";
    const click=()=>{if(u.code)onCountry?.(u.code);};
    const opts={color:selected?"#def5ff":"#263f50",weight:selected?2:.7,fillColor:color,fillOpacity:zoom>=6?.08:coverage?.92:.48};
    return <div key={u.code+u.name+i} style={{display:"contents"}}>{u.polygons.map((ring,j)=><Polygon key={j} positions={ring} pathOptions={opts} eventHandlers={{click}}>
      <Tooltip>{u.name} · {label}</Tooltip>
      <Popup><strong>{u.name}</strong><br/>{label}<br/><small>Country-level status means at least one loaded series, not a forecast for every city or island. Map unit boundaries are approximate.</small></Popup>
    </Polygon>)}
    {!u.polygons.length&&validPosition(u.center)&&<CircleMarker center={u.center} radius={selected?7:3.5} pathOptions={{color:selected?"#fff":color,fillColor:color,fillOpacity:.9,weight:1}} eventHandlers={{click}}>
      <Tooltip>{u.name} · {label}</Tooltip><Popup><strong>{u.name}</strong><br/>{label}<br/><small>Representative map location, not an incident.</small></Popup>
    </CircleMarker>}
    </div>;
  })}
  {zoom>=6&&units.length>0&&<TileLayer url="https://tile.openstreetmap.org/{z}/{x}/{y}.png" attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' maxZoom={19}/>}
  </>;
}

export default function ObservedMap({data,selected,forecast,forecastHour=null,coverage=false,country="",countryStatus={},onCountry,point,places=[]}:{data?:ObservationSnapshot;selected:string;forecast?:boolean;forecastHour?:number|null;coverage?:boolean;country?:string;countryStatus?:CountryStatus;onCountry?:(code:string)=>void;point?:PlaceReference;places?:PlaceReference[]}){
  const [units,setUnits]=useState<MapUnit[]>([]);
  const [geometryError,setGeometryError]=useState(false);
  useEffect(()=>{let active=true;void worldGeography().then(v=>{if(active)setUnits(v)}).catch(()=>{if(active)setGeometryError(true)});return()=>{active=false}},[]);
  const source=data?.sources[selected];
  const visible=source?[source]:Object.values(data?.sources||{});
  const validPlaces=useMemo(()=>places.filter(p=>validPosition([p.latitude,p.longitude])).slice(0,200),[places]);
  return <div className="world-map-container" aria-label="Interactive world geographic coverage map">
    <MapContainer center={[15,0]} zoom={2} minZoom={1} maxZoom={19} scrollWheelZoom={false} style={{height:"100%",width:"100%"}} className="rounded-xl" worldCopyJump>
      <WorldLayer units={units} status={countryStatus} country={country} onCountry={onCountry} coverage={coverage}/>
      {geometryError&&<TileLayer url="https://tile.openstreetmap.org/{z}/{x}/{y}.png" attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' maxZoom={19}/>}
      <ZoomToSelection source={source} country={country} point={point} units={units}/>
      <CoverageMarkers sources={coverage?[]:visible} forecast={forecast}/>
      <AggregateCells sources={coverage?[]:visible} forecast={forecast} forecastHour={forecastHour} selected={!!source}/>
      {coverage&&validPlaces.map(p=><CircleMarker key={p.id} center={[p.latitude,p.longitude]} radius={point?.id===p.id?7:4} pathOptions={{color:"#e2c27a",fillColor:"#e2c27a",fillOpacity:.9,weight:1}}>
        <Tooltip>{p.name} · gazetteer reference</Tooltip>
        <Popup><strong>{p.name}</strong><br/>{p.latitude.toFixed(5)}, {p.longitude.toFixed(5)}<br/><small>Gazetteer place position only, not a crime or forecast point.<br/>{p.coverage_state?.replaceAll("_"," ")||"Coverage unknown"}</small></Popup>
      </CircleMarker>)}
      <StreetReference/><MapControls source={source} country={country} point={point} units={units}/>
    </MapContainer>
    {geometryError&&<p className="map-geometry-status">Offline geography unavailable in this browser. Online reference tiles requested.</p>}
    {!geometryError&&units.length===0&&<p className="map-geometry-status">Loading bundled world geometry…</p>}
    <span className="map-source-credit">© Natural Earth public domain · GeoNames CC BY 4.0</span>
  </div>;
}
