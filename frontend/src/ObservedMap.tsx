import { useEffect, useState } from "react";
import { CircleMarker, MapContainer, Polygon, Popup, TileLayer, useMap, useMapEvents } from "react-leaflet";
import { latLngBounds } from "leaflet";
import "leaflet/dist/leaflet.css";

export type Cell = { h3: string; count: number; lat: number; lon: number; boundary: [number, number][] };
export type ObservationSource = {
  city: string; country: string; source: string; source_url: string;
  state: "sampled" | "no_usable_reports" | "retained_after_error" | "unavailable";
  fetched_at?: string; since?: string; latest_report_date?: string | null;
  crime_reports?: number; sample_rows?: number; capped?: boolean; displayed_cells?: number; withheld_cells?: number;
  cells: Cell[];
};
export type ObservationSnapshot = {
  fetched_at: string; resolution: number; window_days: number; row_limit: number; min_cell_count: number;
  sources: Record<string, ObservationSource>;
};

function ZoomToSource({ source }: { source?: ObservationSource }) {
  const map = useMap();
  const key = source?.source;
  useEffect(() => {
    if (!source) { map.setView([20, 0], 2); return; }
    const pts = source.cells.map(c => [c.lat, c.lon] as [number, number]);
    if (pts.length) map.fitBounds(latLngBounds(pts), { padding: [25, 25], maxZoom: 12 });
    // Do not interrupt panning when a snapshot is read again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, map]);
  return null;
}

function CoverageMarkers({ sources }: { sources: ObservationSource[] }) {
  const map = useMap();
  const [zoom, setZoom] = useState(map.getZoom());
  useMapEvents({ zoomend: () => setZoom(map.getZoom()) });
  if (zoom > 7) return null;
  return <>{sources.filter(s => s.cells.length).map(s => {
    const bounds = latLngBounds(s.cells.map(c => [c.lat, c.lon] as [number, number]));
    return <CircleMarker key={s.source} center={bounds.getCenter()} radius={7}
      pathOptions={{ color: "#fff", fillColor: "#38bdf8", fillOpacity: 0.8 }}
      eventHandlers={{ click: () => map.fitBounds(bounds, { padding: [25, 25], maxZoom: 12 }) }}>
    </CircleMarker>;
  })}</>;
}

function MapControls({ source }: { source?: ObservationSource }) {
  const map = useMap();
  useEffect(() => {
    const observer = new ResizeObserver(() => map.invalidateSize({ pan: false }));
    observer.observe(map.getContainer());
    return () => observer.disconnect();
  }, [map]);
  return <button type="button" className="map-reset" onClick={() => {
    const points = source?.cells.map(c => [c.lat, c.lon] as [number, number]) || [];
    if (points.length) map.fitBounds(latLngBounds(points), { padding: [25, 25], maxZoom: 12 });
    else map.setView([20, 0], 2);
  }}>Reset view</button>;
}

function AggregateCells({ sources, forecast }: { sources: ObservationSource[]; forecast?:boolean }) {
  const map = useMap();
  const [zoom, setZoom] = useState(map.getZoom());
  useMapEvents({ zoomend: () => setZoom(map.getZoom()) });
  if (zoom <= 7) return null;
  return <>{sources.flatMap(s => s.cells.map(cell => <Polygon key={`${s.source}-${cell.h3}`} positions={cell.boundary}
      pathOptions={{ color: s.state === "retained_after_error" ? "#94a3b8" : "#38bdf8", fillOpacity: Math.min(0.82, 0.21 + cell.count / 24), weight: 1 }}>
      <Popup><strong>{s.city} · {forecast?"daily aggregate estimate":"reported crime sample"}</strong><br />
        {cell.count} {forecast?"expected provider records":"reports"} in this aggregate H3 cell<br />
        {s.since || "—"} to {s.latest_report_date || "—"}<br />
        <small>{forecast?"Estimated aggregate, not an exact event or location.":"Not an exact crime location or a forecast."}</small></Popup>
    </Polygon>))}</>;
}

export default function ObservedMap({ data, selected, forecast }: { data?: ObservationSnapshot; selected: string; forecast?:boolean }) {
  const source = data?.sources[selected];
  const visible = source ? [source] : Object.values(data?.sources || {});
  return <MapContainer center={[20, 0]} zoom={2} minZoom={2} maxZoom={16} scrollWheelZoom={false} style={{ height: "100%", width: "100%" }} className="rounded-xl" worldCopyJump>
    <TileLayer url="https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}"
      attribution="Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ" maxZoom={16} />
    <TileLayer url="https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}" maxZoom={16} />
    <ZoomToSource source={source} />
    <CoverageMarkers sources={visible} />
    <AggregateCells sources={visible} forecast={forecast} />
    <MapControls source={source} />
  </MapContainer>;
}
