import { useEffect, useMemo } from "react";
import { MapContainer, TileLayer, CircleMarker, Marker, Popup, useMap } from "react-leaflet";
import { divIcon, latLngBounds, type DivIcon } from "leaflet";
import "leaflet/dist/leaflet.css";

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

function Icon({ name, className = "h-4 w-4" }: { name: string; className?: string }) {
  const common = {
    fill: "none", stroke: "currentColor", strokeWidth: 1.8,
    strokeLinecap: "round" as const, strokeLinejoin: "round" as const,
    viewBox: "0 0 24 24", className,
  };
  switch (name) {
    case "overview":
      return (
        <svg {...common}>
          <rect x="3" y="3" width="7" height="7" rx="1.5" />
          <rect x="14" y="3" width="7" height="7" rx="1.5" />
          <rect x="3" y="14" width="7" height="7" rx="1.5" />
          <rect x="14" y="14" width="7" height="7" rx="1.5" />
        </svg>
      );
    case "map":
      return (
        <svg {...common}>
          <path d="M12 21s-7-6.2-7-11a7 7 0 1 1 14 0c0 4.8-7 11-7 11z" />
          <circle cx="12" cy="10" r="2.5" />
        </svg>
      );
    case "forecast":
      return (
        <svg {...common}>
          <path d="M3 17l5-6 4 3 6-8" />
          <path d="M15 6h4v4" />
        </svg>
      );
    case "alerts":
      return (
        <svg {...common}>
          <path d="M6 8a6 6 0 1 1 12 0c0 7 3 7 3 9H3c0-2 3-2 3-9z" />
          <path d="M10 21h4" />
        </svg>
      );
    case "news":
      return (
        <svg {...common}>
          <rect x="3" y="4" width="18" height="16" rx="2" />
          <path d="M7 9h10M7 13h10M7 17h6" />
        </svg>
      );
    case "engine":
      return (
        <svg {...common}>
          <path d="M3 12h4l2-6 4 12 2-6h6" />
        </svg>
      );
    default:
      return (
        <svg {...common}>
          <path d="M12 16V4" />
          <path d="M7 9l5-5 5 5" />
          <path d="M4 20h16" />
        </svg>
      );
  }
}

function StarCard({ label, value, sub, tone = "text-white" }: {
  label: string; value: string; sub?: string; tone?: string;
}) {
  return (
    <div className="glass card-glow rise-in rounded-2xl p-4 transition-all duration-300">
      <div className="text-[10px] uppercase tracking-[0.18em] text-slate-400">{label}</div>
      <div className={`mt-1.5 text-2xl font-semibold tabular-nums ${tone}`}>{value}</div>
      {sub && <div className="mt-1 text-[11px] text-slate-500 truncate">{sub}</div>}
    </div>
  );
}

function BarList({ rows, gradient }: { rows: [string, number][]; gradient: string }) {
  const max = Math.max(1, ...rows.map(([, n]) => n));
  return (
    <div className="space-y-2.5">
      {rows.map(([label, n]) => (
        <div key={label}>
          <div className="flex justify-between text-xs mb-1">
            <span className="truncate text-slate-300 max-w-[75%]">{label}</span>
            <span className="text-slate-400 tabular-nums">{fmtNum(n)}</span>
          </div>
          <div className="h-1.5 rounded-full bg-white/5 overflow-hidden">
            <div className={`h-full rounded-full ${gradient}`} style={{ width: `${Math.max(3, (n / max) * 100)}%` }} />
          </div>
        </div>
      ))}
    </div>
  );
}

function RiskBadge({ risk }: { risk: string }) {
  const cls = risk === "high"
    ? "bg-rose-500/15 text-rose-300 border-rose-400/30"
    : risk === "medium"
      ? "bg-amber-500/15 text-amber-300 border-amber-400/30"
      : "bg-emerald-500/15 text-emerald-300 border-emerald-400/30";
  return <span className={`inline-block rounded-full border px-2 py-0.5 text-[10px] uppercase tracking-wider ${cls}`}>{risk}</span>;
}

function StatusPill({ status }: { status: string }) {
  const raw = status || "—";
  const s = raw.toLowerCase();
  const cls = s === "ok" || s === "done" || s === "clean" || s === "recovered" || s === "retrained"
    ? "bg-emerald-500/15 text-emerald-300 border-emerald-400/25"
    : s === "error" || s.startsWith("error") || s === "mismatch"
      ? "bg-rose-500/15 text-rose-300 border-rose-400/25"
      : s === "running" || s === "recoverable" || s === "attention"
        ? "bg-amber-500/15 text-amber-300 border-amber-400/25"
        : "bg-slate-500/15 text-slate-300 border-slate-400/25";
  const label = s.startsWith("error") ? "error" : raw;
  return <span title={raw} className={`inline-flex shrink-0 items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] uppercase tracking-wider ${cls}`}>{label}</span>;
}

export { API, TABS, TAB_LABEL, fmtNum, shortDate, HotspotMap, Icon, StarCard, BarList, RiskBadge, StatusPill };
export type { Summary, TrendPoint, Pred, Mappt, Report, EngineStatus, Tab };

