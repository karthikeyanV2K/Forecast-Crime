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
  map: "Uploaded Map",
  forecast: "Forecast",
  alerts: "Alerts",
  news: "News",
  engine: "Engine",
  upload: "Upload",
};

function fmtNum(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(Number(n))) return "—";
  return Number(n).toLocaleString();
}

function shortDate(s?: string | null): string {
  if (!s) return "—";
  return String(s).replace("T", " ").slice(0, 16);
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

export { API, TABS, TAB_LABEL, fmtNum, shortDate, Icon, StarCard, BarList, RiskBadge, StatusPill };
export type { Summary, TrendPoint, Pred, Mappt, Report, EngineStatus, Tab };

