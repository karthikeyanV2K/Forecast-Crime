import { useEffect, useMemo } from "react";
import { MapContainer, TileLayer, CircleMarker, Marker, Popup, useMap } from "react-leaflet";
import { divIcon, latLngBounds, type DivIcon } from "leaflet";
import "leaflet/dist/leaflet.css";

import { shortDate } from "./AppParts";
import type { Pred, Mappt } from "./AppParts";

function riskColor(r: string): string {
  return r === "high" ? "#fb7185" : r === "medium" ? "#fbbf24" : "#34d399";
}

function sevColor(sev?: string | null): string {
  if (sev === "S5" || sev === "S4") return "#fb7185";
  if (sev === "S3") return "#fbbf24";
  return "#38bdf8";
}

const PULSE_ICONS: Record<string, DivIcon> = {
  high: divIcon({
    className: "hotspot-icon",
    html: '<span class="hotspot-pin risk-high"><span class="pulse-ring r1"></span><span class="pulse-ring r2"></span><span class="pin-core"></span></span>',
    iconSize: [34, 34], iconAnchor: [17, 17], popupAnchor: [0, -14],
  }),
  medium: divIcon({
    className: "hotspot-icon",
    html: '<span class="hotspot-pin risk-medium"><span class="pulse-ring r1"></span><span class="pulse-ring r2"></span><span class="pin-core"></span></span>',
    iconSize: [34, 34], iconAnchor: [17, 17], popupAnchor: [0, -14],
  }),
  low: divIcon({
    className: "hotspot-icon",
    html: '<span class="hotspot-pin risk-low"><span class="pulse-ring r1"></span><span class="pulse-ring r2"></span><span class="pin-core"></span></span>',
    iconSize: [34, 34], iconAnchor: [17, 17], popupAnchor: [0, -14],
  }),
};

function FitBounds({ points }: { points: [number, number][] }) {
  const map = useMap();
  const sig = points.map((p) => `${p[0].toFixed(3)},${p[1].toFixed(3)}`).join("|");
  useEffect(() => {
    if (points.length === 0) return;
    if (points.length === 1) {
      map.setView(points[0], 11);
      return;
    }
    map.fitBounds(latLngBounds(points), { padding: [40, 40], maxZoom: 11 });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sig, map]);
  return null;
}

function HotspotMap({ predictions, incidents, showIncidents }: {
  predictions: Pred[];
  incidents: Mappt[];
  showIncidents: boolean;
}) {
  const valid = useMemo(
    () => predictions.filter(
      (p) => p.lat != null && p.lon != null && Number.isFinite(Number(p.lat)) && Number.isFinite(Number(p.lon))
    ),
    [predictions]
  );
  const dates = useMemo(() => Array.from(new Set(valid.map((p) => p.date))).sort(), [valid]);
  const focusDate = dates[0];
  const hotspots = useMemo(() => {
    const pool = valid.filter((p) => p.date === focusDate);
    const usePool = pool.length ? pool : valid;
    const strong = usePool.filter((p) => p.predicted_count >= 0.1);
    return [...(strong.length ? strong : usePool)]
      .sort((a, b) => b.predicted_count - a.predicted_count)
      .slice(0, 25);
  }, [valid, focusDate]);
  const fitPoints = useMemo<[number, number][]>(() => {
    const pts = hotspots.map((p) => [Number(p.lat), Number(p.lon)] as [number, number]);
    if (pts.length) return pts;
    return incidents.slice(0, 60).map((i) => [Number(i.lat), Number(i.lon)] as [number, number]);
  }, [hotspots, incidents]);

  return (
    <div className="relative h-full w-full">
      <MapContainer center={[20, 0]} zoom={2} style={{ height: "100%", width: "100%" }}
        className="rounded-xl" worldCopyJump>
        <TileLayer
          url="https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}"
          attribution="Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ"
          maxZoom={16}
        />
        <TileLayer
          url="https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}"
          maxZoom={16}
        />
        <FitBounds points={fitPoints} />

        {showIncidents && incidents.map((inc) => (
          <CircleMarker key={inc.id} center={[Number(inc.lat), Number(inc.lon)]} radius={4}
            pathOptions={{ color: sevColor(inc.severity), fillColor: sevColor(inc.severity), fillOpacity: 0.72, weight: 1 }}>
            <Popup>
              <div className="min-w-[190px]">
                <div className="font-semibold text-sky-300 text-[13px]">{inc.area}</div>
                <div className="mt-0.5 text-slate-300">{inc.incident_type || "incident"}</div>
                <div className="text-slate-400">{shortDate(inc.datetime)}</div>
                <div className="text-slate-400">Source: {inc.source || "—"}{inc.severity ? ` · ${inc.severity}` : ""}</div>
                <div className="mt-1 text-[10px] text-slate-500">Pinpoint: {Number(inc.lat).toFixed(4)}, {Number(inc.lon).toFixed(4)}</div>
              </div>
            </Popup>
          </CircleMarker>
        ))}

        {hotspots.map((p) => (
          <Marker key={`${p.area}-${p.date}`} position={[Number(p.lat), Number(p.lon)]}
            icon={PULSE_ICONS[p.risk] || PULSE_ICONS.low}>
            <Popup>
              <div className="min-w-[190px]">
                <div className="font-semibold text-sky-300 text-[13px]">{p.area}</div>
                <div className="mt-1 flex items-center gap-2">
                  <span className="inline-block h-2 w-2 rounded-full" style={{ background: riskColor(p.risk) }} />
                  <span className="uppercase text-[10px] tracking-widest text-slate-400">{p.risk} risk</span>
                </div>
                <div className="mt-1 text-slate-200">Predicted <b>{p.predicted_count}</b> on {p.date}</div>
                <div className="text-slate-400">Range {p.low} – {p.high}</div>
                <div className="mt-1 text-[10px] text-slate-500">Pinpoint: {Number(p.lat).toFixed(4)}, {Number(p.lon).toFixed(4)}</div>
              </div>
            </Popup>
          </Marker>
        ))}
      </MapContainer>

      <div className="pointer-events-none absolute bottom-3 left-3 z-[500] glass-soft rounded-lg px-3 py-2 flex flex-wrap items-center gap-3 text-[11px] text-slate-300">
        <span className="flex items-center gap-1.5"><span className="inline-block h-2 w-2 rounded-full bg-rose-400" /> High risk</span>
        <span className="flex items-center gap-1.5"><span className="inline-block h-2 w-2 rounded-full bg-amber-400" /> Medium</span>
        <span className="flex items-center gap-1.5"><span className="inline-block h-2 w-2 rounded-full bg-emerald-400" /> Low</span>
        <span className="flex items-center gap-1.5"><span className="inline-block h-2 w-2 rounded-full bg-sky-400" /> Recent incident</span>
      </div>
      {hotspots.length === 0 && incidents.length === 0 && (
        <div className="absolute inset-0 z-[450] flex items-center justify-center pointer-events-none">
          <div className="glass rounded-xl px-4 py-2 text-xs text-slate-300">Waiting for geolocated data…</div>
        </div>
      )}
    </div>
  );
}

export default HotspotMap;
