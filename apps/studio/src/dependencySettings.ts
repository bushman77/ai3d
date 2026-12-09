import { invoke } from "@tauri-apps/api/core";
type Package={name:string;version:string|null};
type Entry={id:string;name:string;category:string;purpose:string;path:string|null;version:string|null;status:string;evidence:string;packages:Package[];official_source:string|null};
export type DependencyProfile={schema:string;repository:string;captured_at_unix_ms:number;entries:Entry[];warnings:string[]};
let profile:DependencyProfile|null=null, busy=false, error="", freshness="saved", rootKey="";
const esc=(v:unknown)=>String(v??"Unknown").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"} as Record<string,string>)[c]);
export function getDependencyProfile(){return profile?{snapshot:profile,freshness}:null;}
export async function openDependencies(repository:string,redraw:()=>void,force=false){
  if(busy)return;
  if(rootKey===repository&&profile&&!force)return;
  if(rootKey!==repository){rootKey=repository;profile=null;}
  busy=true;error="";freshness="saved";redraw();
  try{
    if(!profile&&!force){try{profile=await invoke<DependencyProfile|null>("dependencies_cached");redraw();}catch{/* regenerate malformed or obsolete cache */}}
    profile=await invoke<DependencyProfile>("dependencies_snapshot");freshness="current";
  }catch(e){error=String(e);}finally{busy=false;redraw();}
}
const good=(s:string)=>["Version detected","Packages detected","Source present","Present"].includes(s);
function entry(d:Entry){
  return '<div class="dependency-entry"><div class="hub-row"><div><strong>'+esc(d.name)+'</strong><small>'+esc(d.purpose)+'</small>'+(d.version?'<small>Reported: '+esc(d.version)+'</small>':'')+'</div><span class="'+(good(d.status)?'found':'muted')+'">'+esc(d.status)+'</span></div><details class="hardware-details"><summary>Installation details'+(d.packages.length?' · '+d.packages.length+' packages':'')+'</summary><p class="path">'+esc(d.path||"No path detected")+'</p><p>'+esc(d.evidence)+'</p>'+d.packages.map(p=>'<div class="setting-line"><span>'+esc(p.name)+'</span><span class="'+(p.version?'path':'muted')+'">'+esc(p.version||"Not found")+'</span></div>').join("")+(d.official_source?'<p class="muted">Official installation or download source (copy into your browser):</p><p class="path dependency-url">'+esc(d.official_source)+'</p>':'')+'</details></div>';
}
export function renderDependencies(compute=false){
  const entries=profile?.entries.filter(d=>compute?d.category==="Compute backends":d.category!=="Compute backends")||[];
  const categories=[...new Set(entries.map(d=>d.category))];
  return '<div class="section-head"><h2>'+(compute?"Compute backends":"Installed software")+'</h2><button data-action="refresh-dependencies" '+(busy?"disabled":"")+'>'+(busy?"Scanning…":"Scan dependencies")+'</button></div><p class="muted">'+(compute?"Driver tools and compiler evidence, not GPU execution tests.":"Discover installed software without modifying your system. Build tools are optional unless compiling from source.")+'</p>'+
    (busy?'<p role="status" class="notice">Inspecting installed runtimes and package metadata…</p>':'')+(error?'<p role="alert" class="notice error">'+esc(error)+'</p>':'')+
    (profile?'<p class="muted">'+(freshness==="current"?"Last scanned":"Saved inventory · not refreshed")+' · '+esc(new Date(profile.captured_at_unix_ms).toLocaleString())+'</p>':'')+
    (profile?.warnings||[]).map(w=>'<div class="notice">'+esc(w)+'</div>').join("")+
    (entries.length?'<div class="hardware-metrics"><div class="hardware-metric"><small>Entries</small><strong>'+entries.length+'</strong></div><div class="hardware-metric"><small>Version / metadata / source detected</small><strong>'+entries.filter(d=>good(d.status)).length+'</strong></div><div class="hardware-metric"><small>Needs review</small><strong>'+entries.filter(d=>!good(d.status)).length+'</strong></div></div>':'')+
    categories.map(c=>'<section class="panel"><h2>'+esc(c)+'</h2>'+entries.filter(d=>d.category===c).map(entry).join("")+'</section>').join("")+
    (!compute?'<section class="panel"><h2>Prebuilt runtimes</h2><p>Prefer official platform-specific binary packages when available. Download sources are listed in installation details. Automatic release selection, checksum verification, extraction, registration and installer execution are not yet connected.</p></section>':'');
}
