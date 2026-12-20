export type Issuance<T> = {day:string;issued_at:string;expected:T;observed?:T};
export type Outcome = "pending"|"as reported"|"underestimated"|"overestimated"|"zero reported";
export function comparison(expected:unknown, actual:unknown) {
 const finite=(x:unknown):x is number=>typeof x==="number"&&Number.isFinite(x)&&x>=0;
 if(!finite(expected))return undefined;
 if(!finite(actual))return {expected,actual:null,error:null,status:"pending" as Outcome};
 const error=actual-expected;
 return {expected,actual,error,status:(actual===0?"zero reported":error>0?"underestimated":error<0?"overestimated":"as reported") as Outcome};
}
export function cellRows(archives:Issuance<Record<string,number[]>>[],cell:string) {
 return archives.flatMap(a=>(a.expected[cell]||[]).flatMap((expected,h)=>{
  const c=comparison(expected,a.observed?.[cell]?.[h]);
  return c?[{...c,target:a.day+"T"+String(h).padStart(2,"0")+":00",issued:a.issued_at}]:[];
 })).sort((a,b)=>b.target.localeCompare(a.target));
}
