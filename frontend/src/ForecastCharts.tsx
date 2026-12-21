import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis, ReferenceLine, Legend } from "recharts";

export type ChartRow={label:string;expected?:number|null;observed?:number|null;error?:number|null;value?:number|null;lower?:number|null;upper?:number|null};
const colors={expected:"#63c5ff",observed:"#5ae0ae",error:"#f6bd72",value:"#a9a5ff",lower:"#a9a5ff",upper:"#f6bd72"} as const;
type Field=keyof typeof colors;
export type ChartField={key:Field;name:string};
export const validNumber=(value:unknown):value is number=>typeof value==="number"&&Number.isFinite(value);
function tickLabel(value:string){return value.length>16?value.slice(0,16):value}
function compact(value:number){return new Intl.NumberFormat("en",{notation:Math.abs(value)>=10000?"compact":"standard",maximumFractionDigits:2}).format(value)}
export default function ForecastCharts({rows,fields,label,kind="line",empty="No comparable records available. Missing values are not zero."}:{rows:ChartRow[];fields:ChartField[];label:string;kind?:"line"|"bar";empty?:string}){
  const plotted=rows.filter(r=>fields.some(f=>validNumber(r[f.key])));
  if(!plotted.length)return <div className="chart-empty" role="status">{empty}</div>;
  const shared=[
    <CartesianGrid key="grid" stroke="#283d51" strokeDasharray="3 5" vertical={false}/>,
    <XAxis key="x" dataKey="label" minTickGap={14} tickFormatter={tickLabel} tick={{fill:"#b8ccdf",fontSize:10}}/>,
    <YAxis key="y" width={52} tickFormatter={compact} tick={{fill:"#b8ccdf",fontSize:10}} domain={fields.some(f=>f.key==="error")?["auto","auto"] :[0,"auto"]}/>,
    <Tooltip key="tip" filterNull={true} contentStyle={{background:"#101c2b",border:"1px solid #56758d",borderRadius:7,color:"#e5f2fb"}} labelStyle={{color:"#e8f3ff"}} />,
    fields.length>1?<Legend key="legend" wrapperStyle={{fontSize:11}}/>:null,
    fields.some(f=>f.key==="error")?<ReferenceLine key="zero" y={0} stroke="#7f99ae" strokeDasharray="4 4"/>:null
  ];
  return <figure className="real-chart" aria-label={label}>
    <div className="real-chart-frame">
      <ResponsiveContainer width="100%" height={240} minWidth={0}>
      {kind==="bar"?<BarChart data={rows} margin={{left:0,right:10,top:12,bottom:5}}>{shared}{fields.map(f=><Bar key={f.key} dataKey={f.key} name={f.name} fill={colors[f.key]} radius={[3,3,0,0]} isAnimationActive={false}/>)}</BarChart>:<LineChart data={rows} margin={{left:0,right:10,top:12,bottom:5}}>{shared}{fields.map(f=><Line key={f.key} type="linear" dataKey={f.key} name={f.name} stroke={colors[f.key]} strokeWidth={2} dot={{r:3}} connectNulls={false} isAnimationActive={false}/>)}</LineChart>}
      </ResponsiveContainer>
    </div>
    <details className="chart-data"><summary>Chart values ({plotted.length} populated periods)</summary>
      <div className="chart-data-scroll"><table><caption className="sr-only">{label}</caption><thead><tr><th scope="col">Period</th>{fields.map(f=><th scope="col" key={f.key}>{f.name}</th>)}</tr></thead><tbody>{rows.map((r,i)=><tr key={i}><th scope="row">{r.label}</th>{fields.map(f=><td key={f.key}>{validNumber(r[f.key])?r[f.key]!.toLocaleString("en",{maximumFractionDigits:3}):"Unknown"}</td>)}</tr>)}</tbody></table></div>
    </details>
  </figure>;
}
