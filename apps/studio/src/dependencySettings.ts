import { invoke } from "@tauri-apps/api/core";
import { selectedInference } from "./inferenceSettings";
type Package={name:string;version:string|null;installable?:boolean};
type Entry={id:string;name:string;category:string;purpose:string;path:string|null;version:string|null;status:string;evidence:string;packages:Package[];official_source:string|null;configured_path?:string|null;configurable?:boolean};
export type DependencyProfile={schema:string;repository:string;captured_at_unix_ms:number;entries:Entry[];warnings:string[];install_locations?:{default_root:string;component_dirs:Record<string,string>}};
type Device={vendor:string;dedicated_bytes:number|null};
type Asset={name:string;url:string;bytes:number;digest:string|null;os:string;architecture:string;backend:string;platform_match:boolean};
type Release={repo:string;tag:string;os:string;architecture:string;assets:Asset[];note:string;error?:string};
type Scope="production"|"characters"|"architecture"|"worlds"|"llm"|"development";
let profile:DependencyProfile|null=null, busy=false, error="", freshness="saved", rootKey="";
type ManagedPlan={id:string;tag:string;asset:string;url:string;bytes:number;sha256:string;directory:string};
const managedIds=new Set(["git-lfs","ninja"]);
let managedPlan:ManagedPlan|null=null,managedTarget="";
let repairTarget="",repairNotice="",repairConfirm:{id:string;name:string;path:string}|null=null;
const openEntries=new Set<string>();
const formIssues=new Map<string,{path:string;message:string}>();
let scope:Scope="production", filter="all", release:Release|null=null, releaseId="", releaseBusy=false, releaseError="";
const expanded=new Set<string>();
const collapsed=new Set<string>();
const configurable=new Set(["git","git-lfs","node","npm","rustc","cargo","cmake","ninja","python","gcc","g++","make","systemd-run","webkit","msvc","nvml","cuda","vulkan","hip","sycl","blender","llama","ollama","sd","hunyuan","paint","hub","dotnet","wine"]);
const esc=(v:unknown)=>String(v??"Unknown").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"} as Record<string,string>)[c]);
export function getDependencyProfile(){return profile?{snapshot:profile,freshness}:null;}
export async function openDependencies(repository:string,redraw:()=>void,force=false){
  if(busy)return;
  if(rootKey===repository&&profile&&!force)return;
  if(rootKey!==repository){rootKey=repository;profile=null;release=null;repairConfirm=null;managedPlan=null;repairNotice="";openEntries.clear();formIssues.clear();}
  busy=true;error="";freshness="saved";redraw();
  try{
    if(!profile&&!force){try{profile=await invoke<DependencyProfile|null>("dependencies_cached");redraw();}catch{/* regenerate malformed or obsolete cache */}}
    profile=await invoke<DependencyProfile>("dependencies_snapshot");freshness="current";
  }catch(e){error=String(e);}finally{busy=false;redraw();}
}
const good=(s:string)=>["Version detected","Packages detected","Source present","Present"].includes(s);
const build=new Set(["git","node","npm","rustc","cargo","cmake","ninja","gcc","g++","make","webkit","msvc"]);
const requirements:Record<Scope,string[]>={
  production:["python","hub","blender","sd","hunyuan","paint","dotnet","cue4parse","eqg"],
  characters:["python","blender","sd","hunyuan","paint"],
  architecture:["python","blender"],
  worlds:["python","dotnet","cue4parse","eqg"],
  llm:[],
  development:[...build],
};
function relevance(d:Entry,gpus:Device[],known:boolean):{label:string;required:boolean}{
  if(d.id==="llama"||d.id==="ollama"){const preferred=selectedInference()===d.id;return {label:preferred?"Preferred inference provider":"Alternative inference provider",required:false};}
  if(d.id==="git-lfs"||d.id==="wine"||d.id==="vulkan")return {label:"Optional",required:false};
  const vendors=new Set(gpus.map(g=>g.vendor));
  const vendor=({cuda:"NVIDIA",nvml:"NVIDIA",hip:"AMD",sycl:"Intel"} as Record<string,string>)[d.id];
  if(vendor){
    if(known&&!vendors.has(vendor))return {label:"Not applicable · no "+vendor+" adapter detected",required:false};
    if(d.id==="nvml")return {label:"Optional telemetry",required:false};
    return {label:"Optional compiler · source builds only",required:false};
  }
  if(build.has(d.id)&&scope!=="development")return {label:"Development only",required:false};
  if(d.id==="systemd-run")return {label:"Existing Linux launcher",required:scope==="characters"};
  if(requirements[scope].includes(d.id))return {label:scope==="production"?"Used by a production workflow":"Workflow dependency",required:true};
  return {label:"Outside selected workflow",required:false};
}
function needsReview(d:Entry,gpus:Device[],known:boolean){return relevance(d,gpus,known).required&&!good(d.status);}
function formIssue(key:string){const issue=formIssues.get(key);return issue?'<p role="alert" class="notice error">'+esc(issue.message)+'</p>':"";}
function installForm(id:string){
  const prefs=profile?.install_locations;
  const value=formIssues.get("install:"+id)?.path??(id==="default"?prefs?.default_root||"":prefs?.component_dirs?.[id]||"");
  return '<form class="hub-form dependency-config" data-install-location="'+esc(id)+'"><label>'+(id==="default"?"Default managed runtime directory":"Preferred installation directory (optional)")+'<input name="path" value="'+esc(value)+'" placeholder="'+esc(id==="default"?"Absolute directory":(prefs?.default_root||"Default managed runtime directory")+" / "+id)+'"></label><button type="button" data-install-browse="true" '+(busy?"disabled":"")+'>Browse folder…</button><button type="submit" '+(busy?"disabled":"")+'>Save location</button><small>'+(id==="default"?"Blank resets to the application data directory.":"Blank inherits the default location. Does not move an existing installation.")+'</small>'+formIssue("install:"+id)+'</form>';
}
function packageRow(d:Entry,p:Package){
  return '<div class="setting-line"><span>'+esc(p.name)+'</span>'+
    (p.version?'<span class="path">'+esc(p.version)+'</span>':p.installable&&d.path?
      '<button type="button" data-package-install="'+esc(p.name)+'" data-package-env="'+esc(d.id)+'" '+(busy?"disabled":"")+'>'+(repairTarget===d.id+":"+p.name?"Installing…":"Install")+'</button>':
      '<span class="muted" title="Requires dedicated setup or an environment not supported for wheel repair">Not found · manual setup</span>')+'</div>';
}
function repairPanel(){
  if(!repairConfirm)return "";
  const t=repairConfirm;
  return '<section class="panel"><h2>Install '+esc(t.name)+'</h2><p>Install compatible PyPI wheels into this existing virtual environment:</p><p class="path">'+esc(t.path)+'</p><p class="muted">Studio will first resolve wheel compatibility, reject any plan that replaces existing distributions or adds GPU frameworks, then install hash-checked wheels. No administrator permissions or source builds.</p><div class="dependency-toolbar"><button data-action="confirm-package-install" '+(busy?"disabled":"")+'>Confirm install</button><button data-action="cancel-package-install" '+(busy?"disabled":"")+'>Cancel</button></div></section>';
}
export function requestPackageInstall(id:string,name:string,redraw:()=>void){
  if(busy)return;
  const d=profile?.entries.find(e=>e.id===id);
  if(!d?.path||!d.packages.some(p=>p.name===name&&!p.version&&p.installable))return;
  openEntries.add(id);repairConfirm={id,name,path:d.path};repairNotice="";error="";redraw();
  document.querySelector<HTMLElement>('[data-action="confirm-package-install"]')?.scrollIntoView({block:"nearest"});
}
export function cancelPackageInstall(redraw:()=>void){if(!busy){repairConfirm=null;redraw();}}
export async function confirmPackageInstall(repository:string,redraw:()=>void){
  if(busy||!repairConfirm)return;
  const t=repairConfirm;repairConfirm=null;repairTarget=t.id+":"+t.name;repairNotice="";error="";busy=true;redraw();
  let problem="";
  try{
    const result=await invoke<{message:string;installed:string[]}>("install_python_package",{id:t.id,package:t.name,expectedPath:t.path});
    repairNotice=result.message+(result.installed.length?" Added: "+result.installed.join(", ")+".":"");
  }catch(e){problem=String(e);}
  finally{busy=false;repairTarget="";}
  await openDependencies(repository,redraw,true);
  if(problem){error=problem+(error?" / Rescan: "+error:"");redraw();}
}
export function recordEntryToggle(id:string,open:boolean){if(open)openEntries.add(id);else openEntries.delete(id);}
function managedButton(d:Entry){
  if(good(d.status)||d.path)return "";
  if(managedIds.has(d.id))return '<button class="primary" type="button" data-managed-install="'+esc(d.id)+'" '+(busy?"disabled":"")+'>'+(managedTarget===d.id?"Working…":"Install")+'</button>';
  return d.official_source?'<small class="muted">Managed installation not available yet</small>':"";
}
function managedPanel(){
  const p=managedPlan;if(!p)return "";
  return '<section class="panel"><h2>Install '+esc(p.id)+' '+esc(p.tag)+'</h2><p>Download the official portable executable, verify the release archive SHA-256, check the executable version and register its path in Studio.</p><p class="path">'+esc(p.asset)+' · '+(p.bytes/1048576).toFixed(2)+' MiB</p><p class="path">Destination: '+esc(p.directory)+'</p><p class="path">Source: '+esc(p.url)+'</p><p class="path">SHA-256: '+esc(p.sha256)+'</p><p class="muted">No administrator access, global PATH changes, Git filter configuration or existing installation replacement. Save a preferred directory before requesting a new plan.</p><div class="dependency-toolbar"><button class="primary" data-action="confirm-managed-install" '+(busy?"disabled":"")+'>Confirm install</button><button data-action="cancel-managed-install" '+(busy?"disabled":"")+'>Cancel</button></div></section>';
}
export async function requestManagedInstall(id:string,redraw:()=>void){
  if(busy||!managedIds.has(id))return;
  const d=profile?.entries.find(e=>e.id===id);
  if(!d||good(d.status)||d.path)return;
  managedPlan=null;repairConfirm=null;openEntries.add(id);busy=true;managedTarget=id;repairNotice="";error="";redraw();
  try{managedPlan=await invoke<ManagedPlan>("managed_install_plan",{id});}
  catch(e){error=String(e);}finally{busy=false;managedTarget="";redraw();}
  if(managedPlan)document.querySelector<HTMLElement>('[data-action="confirm-managed-install"]')?.scrollIntoView({block:"nearest"});
}
export function cancelManagedInstall(redraw:()=>void){if(!busy){managedPlan=null;redraw();}}
export async function confirmManagedInstall(repository:string,redraw:()=>void){
  if(busy||!managedPlan)return;
  const approved=managedPlan;managedPlan=null;managedTarget=approved.id;busy=true;error="";repairNotice="";redraw();
  let problem="";
  try{
    const result=await invoke<{path:string;version:string;message:string}>("install_managed_runtime",{approved,confirmed:true});
    repairNotice=result.version+" · "+result.message+" "+result.path;
  }catch(e){problem=String(e);}finally{busy=false;managedTarget="";}
  await openDependencies(repository,redraw,true);
  if(problem){error=problem+(error?" / Rescan: "+error:"");redraw();}
}
function entry(d:Entry,gpus:Device[],known:boolean){
  const r=relevance(d,gpus,known);
  const state=good(d.status)?"found":r.required?"dependency-warning":"muted";
  return '<div class="dependency-entry"><div class="hub-row"><div><strong>'+esc(d.name)+'</strong><small>'+esc(r.label)+' · '+esc(d.purpose)+'</small>'+(d.version?'<small>Reported: '+esc(d.version)+'</small>':'')+'</div><span class="'+state+'">'+esc(d.status)+'</span>'+managedButton(d)+'</div><details class="hardware-details" data-dependency-entry="'+esc(d.id)+'" '+(openEntries.has(d.id)?"open":"")+'><summary>Installation details'+(d.packages.length?' · '+d.packages.length+' packages':'')+'</summary><p class="path">'+esc(d.path||"No path detected")+'</p><p>'+esc(d.evidence)+'</p>'+d.packages.map(p=>packageRow(d,p)).join("")+
    ((d.configurable||configurable.has(d.id))?'<form class="hub-form dependency-config" data-dependency-form="'+esc(d.id)+'"><label>Executable override (blank = automatic)<input name="path" value="'+esc(formIssues.get("executable:"+d.id)?.path??d.configured_path??"")+'" placeholder="'+(["rustc","cargo"].includes(d.id)?"Executable or installation/bin directory":"Absolute executable path")+'"></label><button type="button" data-dependency-browse="'+esc(d.id)+'" '+(busy?"disabled":"")+'>Browse…</button><button type="submit" '+(busy?"disabled":"")+'>Save and rescan</button><small>Trusted local executable only. Overrides configure discovery, not existing CLI pipeline execution.</small>'+formIssue("executable:"+d.id)+'</form>':'')+
    ((d.configurable||configurable.has(d.id))?installForm(d.id):"")+
    (["llama","sd"].includes(d.id)?'<button data-dependency-release="'+esc(d.id)+'" '+(releaseBusy?"disabled":"")+'>Find prebuilt releases</button>':'')+
    (d.official_source?'<p class="muted">Official installation or download source:</p><p class="path dependency-url">'+esc(d.official_source)+'</p>':'')+'</details></div>';
}
function releasePanel(gpus:Device[]){
  if(!releaseId)return "";
  const vendors=new Set(gpus.map(g=>g.vendor));
  const affinity=(a:Asset)=>a.backend==="CUDA"?vendors.has("NVIDIA"):a.backend==="HIP"?vendors.has("AMD"):a.backend==="SYCL"?vendors.has("Intel"):a.backend==="CPU"?true:a.backend==="Vulkan"?gpus.length>0:false;
  return '<section class="panel"><div class="section-head"><h2>Prebuilt release candidates · '+esc(releaseId==="llama"?"llama.cpp":"stable-diffusion.cpp")+'</h2><button data-dependency-close="true">Close</button></div>'+
    (releaseBusy?'<p>Querying official upstream release…</p>':'')+(releaseError?'<p role="alert" class="notice error">'+esc(releaseError)+'</p>':'')+
    (release?'<p>'+esc(release.tag)+' · '+esc(release.os)+' / '+esc(release.architecture)+'</p><p class="muted">'+esc(release.note)+'</p>'+
      (release.assets.length?[...release.assets].sort((a,b)=>Number(b.platform_match&&affinity(b))-Number(a.platform_match&&affinity(a))).map(a=>'<div class="hub-row"><div><strong>'+esc(a.name)+'</strong><small>'+esc(a.backend)+' · '+(a.bytes/1e6).toFixed(1)+' MB · '+(a.platform_match?"Platform filename match":"Platform uncertain")+(affinity(a)?" · Hardware candidate":"")+'</small><small>'+esc(a.digest||"No publisher digest in metadata")+'</small><details><summary>Official download URL</summary><p class="path dependency-url">'+esc(a.url)+'</p></details></div></div>').join(""):'<p>No matching archive candidates in this release. Check the upstream release page.</p>'):'')+'</section>';
}
export async function findRuntimeRelease(id:string,redraw:()=>void){
  if(releaseBusy)return;releaseId=id;release=null;releaseBusy=true;releaseError="";redraw();
  try{const v=await invoke<Release>("runtime_releases",{id});if(v.error)throw Error(v.error);release=v;}
  catch(e){releaseError=String(e);}finally{releaseBusy=false;redraw();}
}
export function closeRuntimeRelease(redraw:()=>void){releaseId="";release=null;redraw();}
export function setDependencyFilter(value:string,redraw:()=>void){filter=value;collapsed.clear();expanded.clear();redraw();}
export function setDependencyScope(value:string,redraw:()=>void){if(value in requirements){scope=value as Scope;collapsed.clear();expanded.clear();redraw();}}
export function recordDependencyToggle(category:string,open:boolean){if(open){expanded.add(category);collapsed.delete(category);}else{collapsed.add(category);expanded.delete(category);}}
export async function configureDependency(form:HTMLFormElement,repository:string,redraw:()=>void){
  if(busy)return;
  const id=form.dataset.dependencyForm||"",path=String(new FormData(form).get("path")||""),key="executable:"+id;
  formIssues.delete(key);error="";openEntries.add(id);
  try{await invoke("configure_dependency",{id,path});await openDependencies(repository,redraw,true);}
  catch(e){formIssues.set(key,{path,message:String(e)});redraw();}
}
export async function saveInstallLocation(form:HTMLFormElement,repository:string,redraw:()=>void){
  if(busy)return;
  const id=form.dataset.installLocation||"",path=String(new FormData(form).get("path")||""),key="install:"+id;
  formIssues.delete(key);error="";openEntries.add(id);
  try{await invoke("save_install_location",{id,path});await openDependencies(repository,redraw,true);}
  catch(e){formIssues.set(key,{path,message:String(e)});redraw();}
}
export function renderDependencies(compute=false,gpus:Device[]=[],known=false){
  const entries=profile?.entries.filter(d=>compute?d.category==="Compute backends":d.category!=="Compute backends")||[];
  const visible=entries.filter(d=>filter==="all"||(filter==="review"?needsReview(d,gpus,known):!good(d.status)));
  const categories=[...new Set(visible.map(d=>d.category))];
  const review=entries.filter(d=>needsReview(d,gpus,known)).length;
  return '<div class="section-head"><h2>'+(compute?"Compute backends":"Installed software")+'</h2><button data-action="refresh-dependencies" '+(busy?"disabled":"")+'>'+(busy?"Scanning…":"Scan dependencies")+'</button></div><p class="muted">'+(compute?"Compiler and driver utility evidence only. No GPU execution tests.":"Build tools are optional unless building from source. Select a workflow to see relevant dependencies.")+'</p>'+
    (busy?'<p role="status" class="notice">'+(managedTarget?"Preparing or downloading verified "+esc(managedTarget)+"…":repairTarget?"Checking and installing compatible wheels…":"Inspecting installed runtimes and package metadata…")+'</p>':'')+(error?'<p role="alert" class="notice error">'+esc(error)+'</p>':'')+
    (!compute?repairPanel()+managedPanel():"")+(repairNotice?'<p class="notice" role="status">'+esc(repairNotice)+'</p>':"")+
    (profile?'<p class="muted">'+(freshness==="current"?"Last scanned":"Saved inventory · not refreshed")+' · '+esc(new Date(profile.captured_at_unix_ms).toLocaleString())+'</p>':'')+
    (profile?.warnings||[]).map(w=>'<div class="notice">'+esc(w)+'</div>').join("")+
    (entries.length?'<div class="hardware-metrics"><div class="hardware-metric"><small>Entries</small><strong>'+entries.length+'</strong></div><div class="hardware-metric"><small>Detected · not functionally tested</small><strong>'+entries.filter(d=>good(d.status)).length+'</strong></div><div class="hardware-metric"><small>Workflow needs review</small><strong>'+review+'</strong></div></div>':'')+
    '<div class="dependency-toolbar"><label>Workflow<select id="dependency-scope">'+[["production","All production workflows"],["characters","Characters"],["architecture","Architecture"],["worlds","World interchange / EQG"],["llm","Local LLM / VLM"],["development","Studio source development"]].map(([v,l])=>'<option value="'+v+'"'+(scope===v?" selected":"")+'>'+l+'</option>').join("")+'</select></label><label>Show<select id="dependency-filter">'+[["all","All dependencies"],["review","Workflow needs review"],["unverified","Missing / unverified"]].map(([v,l])=>'<option value="'+v+'"'+(filter===v?" selected":"")+'>'+l+'</option>').join("")+'</select></label></div>'+
    (!compute&&profile?'<section class="panel"><h2>Managed installation locations</h2><p class="muted">Choose where managed installers put runtimes. Git LFS and Ninja support verified portable installation; other runtimes require dedicated setup. Existing installations are not relocated.</p>'+installForm("default")+'</section>':'')+
    (!compute?releasePanel(gpus):'')+
    categories.map(c=>{const rows=visible.filter(d=>d.category===c);const count=rows.filter(d=>needsReview(d,gpus,known)).length;return '<details class="panel dependency-category" data-dependency-category="'+esc(c)+'" '+(expanded.has(c)||(!collapsed.has(c)&&count>0)?"open":"")+'><summary><strong>'+esc(c)+'</strong><small>'+rows.length+' entries · '+count+' need review</small></summary>'+rows.map(d=>entry(d,gpus,known)).join("")+'</details>';}).join("")+
    (profile&&!visible.length?'<div class="empty">No entries match this filter.</div>':'')+
    (!compute?'<p class="muted">Git LFS and Ninja support managed installation. llama.cpp and stable-diffusion.cpp release discovery currently lists candidates only; their backend-specific installers are not connected.</p>':'');
}
