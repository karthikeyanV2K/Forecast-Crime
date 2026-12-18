import { useEffect, useMemo, useRef, useState } from "react";
import axios from "axios";
import { MapContainer, TileLayer, CircleMarker, Marker, Popup, useMap } from "react-leaflet";
import { divIcon, latLngBounds, type DivIcon } from "leaflet";
import "leaflet/dist/leaflet.css";
import {
  AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid,
} from "recharts";

const API = "/api";

type Summary = {
  total: number;
  statistics?: number;
  countries: number;
  areas: number;
  sources: number;
  min_datetime: string | null;
  max_datetime: string | null;
  by_type: Record<string, number>;
  by_cause: Record<string, number>;
  by_category: Record<string, number>;
  by_severity: Record<string, number>;
  by_source: Record<string, number>;
  by_country: Record<string, number>;
  by_rarity: Record<string, number>;
  by_event_type: Record<string, number>;
};

type TrendPoint = { date: string; count: number };

type Pred = {
  area: string; lat: number | null; lon: number | null; date: string;
  predicted_count: number; low: number; high: number; risk: string;
};

type Mappt = {
  id: string; datetime?: string | null; lat: number; lon: number; area: string;
  country?: string | null; incident_type?: string | null; source?: string | null;
  severity?: string | null; crime_category?: string | null;
};

type Check = {
  id: string; label: string; description: string; count: number;
  status: string; repairable: boolean; severity: string; sample: Mappt[];
};

type Report = {
  generated_at: string; total: number; checks: Check[]; check_count: number;
  mismatch_checks: number; mismatch_total: number; repairable_total: number; status: string;
};

type Backfill = {
  id: string; source: string; status: string; done_units: number; total_units: number;
  rows_added: number; cursor?: string | null; message?: string | null; updated_at?: string | null;
  started_at?: string | null;
};

type EngineStatus = {
  generated_at: string;
  db: { total: number; statistics: number; min_datetime: string | null; max_datetime: string | null; countries: number; areas: number; sources: number };
  sources: { name: string; status: string; last_run?: string | null }[];
  jobs: { id: string; type: string; status: string; started_at?: string; details?: any }[];
  model: { model: string; rows_trained: number; areas: number; window_days: number; horizon_days: number; created_at: string } | null;
  model_runs: { id: string; model: string; rows_trained: number; areas: number; created_at: string }[];
  forecast: { run_id: string; model: string; rows: number; created_at: string; last_date?: string } | null;
  repairs: { id: string; status: string; created_at: string; before?: { total: number }; after?: { total: number }; fixed?: { resolved_total: number; remaining_total?: number } }[];
  backfills: Backfill[];
};

const TABS = ["overview", "map", "forecast", "alerts", "news", "engine", "upload"] as const;
type Tab = (typeof TABS)[number];

const TAB_LABEL: Record<Tab, string> = {
  overview: "Overview",
  map: "Live Map",
  forecast: "Forecast",
  alerts: "Alerts",
  news: "News",
  engine: "Engine",
  upload: "Upload",
};

function fmtNum(n: number | null | undefined): string {
  if (n == null || Number.isNaN(Number(n))) return "0";
  return Number(n).toLocaleString();
}

function shortDate(s?: string | null): string {
  if (!s) return "—";
  return String(s).replace("T", " ").slice(0, 16);
}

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
      <MapContainer center={[20, 0]} zoom={2} minZoom={2} style={{ height: "100%", width: "100%" }}
        className="rounded-xl" worldCopyJump>
        <TileLayer
          url="https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}"
          attribution="Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ"
          maxZoom={16}
        />
        <TileLayer
          url="https://server.arc