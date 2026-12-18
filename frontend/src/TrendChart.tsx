import { AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from "recharts";
import type { TrendPoint } from "./AppParts";
export default function TrendChart({ trend }: { trend: TrendPoint[] }) {
  return (<ResponsiveContainer width="100%" height="100%">
              <AreaChart data={trend}><CartesianGrid stroke="#263449" strokeDasharray="3 3" />
                <XAxis dataKey="date" tick={{ fill: "#94a3b8", fontSize: 11 }} /><YAxis tick={{ fill: "#94a3b8", fontSize: 11 }} />
                <Tooltip contentStyle={{ background: "#0f172a", border: "1px solid #334155" }} />
                <Area type="monotone" dataKey="count" stroke="#38bdf8" fill="#38bdf8" fillOpacity={0.18} />
              </AreaChart></ResponsiveContainer>);
}
