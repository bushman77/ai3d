import type {Face} from "./planetaryMath";

export type ContentSite={id:string;name:string;latitude:number;longitude:number;building_count:number;source:string;digest:string};
export type ZoneAddress={face:Face;x:number;y:number};
export type ContentZone=ZoneAddress&{key:string;sites:ContentSite[]};
export function zoneKey(a:ZoneAddress,level:number){return "earth/"+a.face+"/L"+level+"/"+a.x+"/"+a.y;}
export function groupContentZones(sites:readonly ContentSite[],level:number,resolve:(latitude:number,longitude:number,n:number)=>ZoneAddress):ContentZone[]{
  if(!Number.isInteger(level)||level<0||level>10)throw Error("Invalid content zone level.");
  const result=new Map<string,ContentZone>(),seen=new Set<string>();
  for(const site of sites){
    if(!site.id||!site.name||seen.has(site.id))throw Error("Missing or duplicate content site identifier.");
    seen.add(site.id);
    const a=resolve(site.latitude,site.longitude,2**level),key=zoneKey(a,level);
    const current=result.get(key);
    if(current)current.sites.push(site);
    else result.set(key,{...a,key,sites:[site]});
  }
  return [...result.values()].map(z=>({...z,sites:z.sites.sort((a,b)=>a.name.localeCompare(b.name)||a.id.localeCompare(b.id))}))
    .sort((a,b)=>a.sites[0].name.localeCompare(b.sites[0].name)||a.key.localeCompare(b.key));
}
export function zoneLabel(zone:ContentZone){
  return zone.sites.map(s=>s.name).join(", ")+" — "+zone.key;
}
