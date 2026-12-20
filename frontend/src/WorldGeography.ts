// Natural Earth 1:50m admin-0 map units. Public domain; simplified to 0.1°
// coordinate quantization and 0.35° overview geometry. This is a reference
// layer, not jurisdictional/legal boundaries or incident coordinates.
// https://www.naturalearthdata.com/about/terms-of-use/
// Source: https://github.com/nvkelso/natural-earth-vector/blob/master/geojson/ne_50m_admin_0_map_units.geojson
import part1 from "./worldGeometry1";
import part2 from "./worldGeometry2";
export type MapUnit = {code:string;name:string;center:[number,number];polygons:[number,number][][]};
type Row=[string,string,number,number,[number,number][][]];
let cache:Promise<MapUnit[]>|undefined;
export function worldGeography():Promise<MapUnit[]> {
  if(!cache)cache=(async()=>{
    const bytes=Uint8Array.from(atob(part1+part2),c=>c.charCodeAt(0));
    const body=new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));
    const raw:Row[]=JSON.parse(await new Response(body).text());
    return raw.map<MapUnit>(([code,name,x,y,polys])=>({code,name,center:[y/100,x/100],polygons:polys.map(r=>r.map(([lon,lat])=>[lat/10,lon/10] as [number,number]))}));
  })().catch(error=>{cache=undefined;throw error;});
  return cache;
}
