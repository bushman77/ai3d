import { invoke } from "@tauri-apps/api/core";
import { renderCompute } from "./computeSettings";
import { openInference, renderInference } from "./inferenceSettings";
import { renderDependencies, openDependencies } from "./dependencySettings";

type Engine="qwen"|"hunyuan"|"paint"|"blender";
type EngineBudget={ram_gib:number;swap_gib:number};
const engines:[Engine,string][]=[["qwen","Qwen Image"],["hunyuan","Hunyuan3D"],["paint","Paint3D"],["blender","Blender"]];
export type Performance = {ram_budget_gib:number|null;vram_budget_gib:number|null;allow_cpu_offload:boolean;minimum_free_gib:number;hardware_clamp:boolean;system_ram_reserve_gib:number;swap_budget_gib:number|null;engine_resources:Record<Engine,EngineBudget>};
export const defaultPerformance:Performance={ram_budget_gib:null,vram_budget_gib:null,allow_cpu_offload:true,minimum_free_gib:2,hardware_clamp:true,system_ram_reserve_gib:2,swap_budget_gib:null,engine_resources:{qwen:{ram_gib:10,swap_gib:1},hunyuan:{ram_gib:12,swap_gib:4},paint:{ram_gib:12,swap_gib:8},blender:{ram_gib:10,swap_gib:4}}};
type Gpu={id:string;vendor:string;vendor_id:number;device_id:number;name:string;driver:string|null;dedicated_bytes:number|null;free_dedicated_bytes:number|null;shared_bytes:number|null;source:string};
type Drive={id:string;manufacturer:string|null;model:string|null;transport:string|null;capacity_bytes:number|null;source:string};
type Volume={name:string;mount:string;filesystem:string;total_bytes:number;available_bytes:number;storage_hint?:string|null};
export type Hardware={schema:string;captured_at_unix_ms:number;os:string;architecture:string;cpu:string|null;physical_cores?:number|null;logical_cores:number;total_ram_bytes:number;available_ram_bytes:number;swap_bytes:number;free_swap_bytes:number;swap_devices?:{path:string;kind:string;allocated_bytes:number;used_bytes:number}[]|null;page_files?:{path:string;allocated_bytes:number;used_bytes:number}[]|null;gpus:Gpu[];drives:Drive[];volumes:Volume[];probes:{name:string;status:string;evidence:string}[];warnings:string[]};
export type ImageGeneration={width:number;height:number;steps:number;cfg_scale:number;seed:number;preview_mode:"none"|"proj"|"tae"|"vae";preview_interval:number};
export const defaultImageGeneration:ImageGeneration={width:512,height:768,steps:16,cfg_scale:2.5,seed:42,preview_mode:"proj",preview_interval:2};
type Section="General"|"Hardware"|"Performance"|"Storage"|"Dependencies"|"Compute backends"|"Inference providers"|"Image generation";
const sections:Section[]=["General","Hardware","Storage","Dependencies","Compute backends","Inference providers","Image generation","Performance"];
let section:Section="General", hw:Hardware|null=null, pending=false, problem="", freshness:"saved"|"current"="saved";
export function getHardwareProfile(){return hw?{snapshot:hw,freshness}:null;}
const e=(v:unknown)=>String(v??"Unknown").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"} as Record<string,string>)[c]);
const gib=(n:number|null)=>n===null?"Unknown":(n/1073741824).toFixed(1)+" GiB";
const metric=(name:string,value:string)=>'<div class="hardware-metric"><small>'+e(name)+'</small><strong>'+e(value)+'</strong></div>';
const line=(name:string,value:unknown)=>'<div class="setting-line"><span>'+e(name)+'</span><span class="path">'+e(value)+'</span></div>';
const meter=(total:number,available:number)=>'<div class="capacity-meter" role="img" aria-label="'+e(gib(available)+" available of "+gib(total))+'"><span style="width:'+Math.max(0,Math.min(100,total?(total-available)/total*100:0))+'%"></span></div>';
export async function refreshHardware(redraw:()=>void){
  if(pending)return;pending=true;problem="";redraw();
  try{hw=await invoke<Hardware>("hardware_snapshot");freshness="current";}catch(err){problem=String(err);freshness="saved";}finally{pending=false;if(section==="Hardware"||section==="Storage"||section==="Performance")redraw();}
}
export async function initializeHardware(redraw:()=>void){
  if(pending||hw)return;
  pending=true;
  try{hw=await invoke<Hardware|null>("hardware_cached");freshness="saved";}catch(err){problem=String(err);}
  finally{pending=false;}
  await refreshHardware(redraw);
}
export function openSystemSettings(redraw:()=>void,repository:string){if(!hw&&!pending&&(section==="Hardware"||section==="Storage"||section==="Performance"))void refreshHardware(redraw);if(section==="Dependencies"||section==="Compute backends")void openDependencies(repository,redraw);if(section==="Inference providers")void openInference(repository,redraw,true); }
export function selectSettingsSection(next:string,redraw:()=>void,repository:string){if(sections.includes(next as Section)){section=next as Section;redraw();openSystemSettings(redraw,repository);}}
function paging(h:Hardware){
  const windows=/windows/i.test(h.os);
  if(windows){
    if(!Array.isArray(h.page_files))return '<p class="muted">Per-page-file usage unavailable. Refresh hardware to query Windows page-file allocation and usage.</p>';
    const allocated=h.page_files.reduce((sum,f)=>sum+f.allocated_bytes,0);
    const used=h.page_files.reduce((sum,f)=>sum+f.used_bytes,0);
    const usage=(n:number)=>n<1073741824?(n/1048576).toFixed(0)+" MiB":gib(n);
    return line("Page file allocated",gib(allocated))+line("Page file in use",usage(used))+line("Page file unused",gib(allocated-used))+meter(allocated,allocated-used)+
      '<details class="hardware-details"><summary>Individual page files ('+h.page_files.length+')</summary>'+h.page_files.map(f=>'<div class="hub-row"><div><strong>'+e(f.path)+'</strong><small>'+e(gib(f.allocated_bytes))+' allocated · '+e(usage(f.used_bytes))+' in use</small></div><span>'+e(gib(f.allocated_bytes-f.used_bytes))+' unused</span></div>').join("")+'</details>';
  }
  return line("Swap total",gib(h.swap_bytes))+line("Swap in use",gib(Math.max(0,h.swap_bytes-h.free_swap_bytes)))+line("Swap available",gib(h.free_swap_bytes))+(h.swap_devices?.map(d=>line(d.path+" · "+d.kind,gib(d.allocated_bytes-d.used_bytes)+" free / "+gib(d.allocated_bytes))).join("")||"")+(h.swap_devices?.some(d=>d.kind.includes("ZRAM"))?'<p class="muted">ZRAM consumes physical RAM; its advertised capacity is not independent additional memory.</p>':"");
}
function hardware(){
  if(!hw)return '<section class="panel"><p>Hardware inventory not loaded.</p></section>';
  return '<div class="hardware-metrics">'+metric("Operating system",hw.os)+metric("Architecture",hw.architecture)+metric("Physical CPU cores",String(hw.physical_cores??"Unknown"))+metric("Logical processors",String(hw.logical_cores))+metric("System RAM",gib(hw.total_ram_bytes))+'</div>'+
    '<section class="panel"><h2>Processor and memory</h2>'+line("Processor",hw.cpu)+line("Available RAM",gib(hw.available_ram_bytes))+meter(hw.total_ram_bytes,hw.available_ram_bytes)+paging(hw)+'</section>'+
    '<section class="panel graphics-panel"><div class="section-head"><h2>Graphics adapters</h2><small>'+hw.gpus.length+' detected</small></div>'+(hw.gpus.length?hw.gpus.map((g,i)=>'<div class="graphics-device"><div class="section-head"><h3>'+e(g.name)+'</h3><small>Adapter '+(i+1)+'</small></div>'+line("Manufacturer",g.vendor)+line("Driver",g.driver)+line("Dedicated video memory / region",gib(g.dedicated_bytes))+line("Free video memory (at detection)",gib(g.free_dedicated_bytes))+line("Shared system memory (not dedicated VRAM)",gib(g.shared_bytes))+(g.dedicated_bytes!==null&&g.free_dedicated_bytes!==null?meter(g.dedicated_bytes,g.free_dedicated_bytes):"")+'<details class="hardware-details"><summary>Device identification &amp; detection source</summary>'+line("Device identifier",g.id)+line("PCI vendor / device",g.vendor_id.toString(16).padStart(4,"0")+" / "+g.device_id.toString(16).padStart(4,"0"))+'<small>'+e(g.source)+'</small></details></div>').join(""):'<p>No hardware graphics adapter identified.</p>')+
    '<details class="hardware-details"><summary>Compute capability &amp; driver diagnostics</summary>'+hw.probes.map(p=>'<div class="hub-row"><div><strong>'+e(p.name)+'</strong><small>'+e(p.evidence)+'</small></div><span class="muted">'+e(p.status)+'</span></div>').join("")+'</details></section>';
}
function storage(){
  if(!hw)return '<section class="panel"><p>Storage inventory not loaded.</p></section>';
  return '<h2>Physical / block devices</h2><p class="muted">Capacity is device capacity, not free space. Virtual and external disks may also be reported.</p>'+
    (hw.drives.length?hw.drives.map(d=>'<section class="panel"><h3>'+e(d.model||d.id)+'</h3>'+line("Device",d.id)+line("Manufacturer",d.manufacturer)+line("Reported storage bus / interface",d.transport)+line("Capacity",gib(d.capacity_bytes))+'<small>'+e(d.source)+'</small></section>').join(""):'<p>No drive inventory returned.</p>')+
    '<h2>Mounted filesystems</h2><p class="muted">Use the actual destination volume when deciding whether a download fits. Cloud and network volumes may report virtual capacity rather than local disk space.</p>'+
    hw.volumes.map(v=>'<section class="panel"><h3 class="path">'+e(v.mount)+'</h3>'+line("Volume",v.name)+line("Filesystem",v.filesystem)+(v.storage_hint?line("Storage evidence",v.storage_hint):"")+line("Capacity",gib(v.total_bytes))+line("Available",gib(v.available_bytes))+meter(v.total_bytes,v.available_bytes)+'</section>').join("");
}
function performance(p:Performance){
  const unit=1073741824;
  const total=hw?hw.total_ram_bytes/unit:null,available=hw?hw.available_ram_bytes/unit:null;
  const vram=hw&&hw.gpus.some(g=>g.dedicated_bytes!==null)?Math.max(...hw.gpus.map(g=>(g.dedicated_bytes||0)/unit)):null;
  const swap=hw?hw.swap_bytes/unit:null;
  const capacity=(n:number|null)=>n===null?65536:Math.max(0,Math.floor(n*100)/100);
  // Keep older requested values editable, even after moving to smaller hardware.
  // Runtime enforcement is independent of the HTML form.
  const number=(name:string,label:string,value:number|null,min:number,max:number,placeholder="")=>'<label>'+e(label)+'<input name="'+name+'" type="number" min="'+min+'" max="'+Math.max(min,max,value??0)+'" step="any" '+(placeholder?'placeholder="'+e(placeholder)+'"':'required')+' value="'+e(value??"")+'"></label>';
  const snapshot=hw?'<div class="hardware-metrics">'+metric("Detected RAM",gib(hw.total_ram_bytes))+metric("Available RAM",gib(hw.available_ram_bytes))+metric("Largest dedicated VRAM",vram===null?"Unknown":vram.toFixed(1)+" GiB")+metric("Free swap",gib(hw.free_swap_bytes))+'</div><p class="muted">'+(freshness==="saved"?"Saved hardware profile":"Last detected")+' · '+e(new Date(hw.captured_at_unix_ms).toLocaleString())+' · estimates use saved settings and are recalculated before each stage.</p>':'<p class="muted">Hardware profile not loaded. Refresh hardware to see detected ceilings.</p>';
  const estimated=available===null||total===null?null:Math.min(p.ram_budget_gib??total,p.hardware_clamp?Math.max(0,available-p.system_ram_reserve_gib):total);
  return '<section class="panel"><h2>Hardware-aware resource policy</h2>'+snapshot+'<form id="performance-form" class="hub-form">'+
    '<label class="setting-checkbox"><input name="hardware_clamp" type="checkbox" '+(p.hardware_clamp?"checked":"")+'> Enable live hardware-aware RAM clamp (recommended)</label>'+
    '<p class="muted">With clamping on, Linux generation uses live available RAM minus the reserve, bounded by the global and engine ceilings. With it off, configured ceilings still apply and RAM cannot exceed detected physical capacity. Disabling the clamp increases system memory pressure risk. Policies are captured at job launch; save and resume to apply changes.</p>'+
    number("ram_budget_gib","Global RAM ceiling (GiB)",p.ram_budget_gib,.25,capacity(total),"Automatic")+
    number("vram_budget_gib","Dedicated VRAM screening ceiling (GiB)",p.vram_budget_gib,.25,capacity(vram),"Automatic")+
    number("system_ram_reserve_gib","System RAM reserve (GiB)",p.system_ram_reserve_gib,.5,capacity(total))+
    number("swap_budget_gib","Global swap ceiling (GiB)",p.swap_budget_gib,0,capacity(swap),"Automatic")+
    '<label class="setting-checkbox"><input name="allow_cpu_offload" type="checkbox" '+(p.allow_cpu_offload?"checked":"")+'> Allow CPU offloading where required by the current generation recipes</label>'+
    '<h3>Engine-specific requested ceilings</h3><p class="muted">These are configurable starting budgets, not minimum model requirements. ZRAM allowance is bounded to half the effective RAM limit; swap is not guaranteed additional capacity.</p>'+
    engines.map(([key,label])=>'<div class="engine-resource-row"><strong>'+label+'</strong>'+number(key+"_ram_gib","RAM (GiB)",p.engine_resources[key].ram_gib,.25,capacity(total))+number(key+"_swap_gib","Swap (GiB)",p.engine_resources[key].swap_gib,0,capacity(swap))+(estimated===null?"":'<small class="muted">Estimated effective RAM: '+Math.min(estimated,p.engine_resources[key].ram_gib).toFixed(2)+' GiB</small>')+'</div>').join("")+
    number("minimum_free_gib","Minimum free disk space after model download (GiB)",p.minimum_free_gib,0,65536)+
    '<p class="muted">Linux RAM and swap are enforced per stage; VRAM remains a Model Hub screening preference, not a hard GPU limit. No quality settings are silently reduced. Windows generation remains disabled.</p><button type="submit" class="primary">Save resource policy</button></form></section>';
}

function imageGeneration(g:ImageGeneration){
  const number=(name:string,label:string,value:number,min:number,max:number,step:number)=>'<label>'+e(label)+'<input required type="number" name="'+name+'" min="'+min+'" max="'+max+'" step="'+step+'" value="'+e(value)+'"></label>';
  const modes=[["none","Disabled — final image only"],["proj","Projection — lightweight (recommended)"],["tae","Tiny autoencoder — requires compatible decoder"],["vae","Full VAE — higher memory demand"]];
  return '<section class="panel"><h2>Image generation defaults</h2><p class="muted">Saved Studio preferences for the character reference workflow. These do not start generation, modify existing projects or override independent CLI runs.</p><form id="image-generation-form" class="hub-form">'+
    number("width","Reference width (px)",g.width,64,2048,16)+number("height","Reference height (px)",g.height,64,2048,16)+number("steps","Sampling steps",g.steps,1,150,1)+number("cfg_scale","CFG scale",g.cfg_scale,0,20,0.1)+number("seed","Seed",g.seed,0,2147483647,1)+
    '<h3>Live preview</h3><label>Preview mode<select name="preview_mode">'+modes.map(([v,label])=>'<option value="'+v+'" '+(g.preview_mode===v?"selected":"")+'>'+e(label)+'</option>').join("")+'</select></label>'+
    number("preview_interval","Update every N denoiser steps",g.preview_interval,1,150,1)+
    '<p class="muted">Projection is the low-overhead starting point. Preview support depends on the installed sd-cli and model; TAE and VAE can increase resource use. A saved preference does not establish runtime compatibility. Studio applies the saved design settings when launching reference generation. Resource limits are managed separately in Performance.</p><div class="actions"><button type="submit" class="primary">Save generation settings</button><button type="button" data-action="reset-image-generation">Restore defaults</button></div></form></section>';
}
export function parseImageGeneration(form:HTMLFormElement):ImageGeneration{
  const d=new FormData(form);
  return {width:Number(d.get("width")),height:Number(d.get("height")),steps:Number(d.get("steps")),cfg_scale:Number(d.get("cfg_scale")),seed:Number(d.get("seed")),preview_mode:String(d.get("preview_mode")) as ImageGeneration["preview_mode"],preview_interval:Number(d.get("preview_interval"))};
}
export function renderSystemSettings(general:string,p:Performance,g:ImageGeneration){
  return '<h1>Settings</h1><p class="lead">Manage your workstation and local development environment.</p><div class="hub-tabs">'+sections.map(s=>'<button data-settings-section="'+s+'" class="'+(section===s?"active":"")+'">'+s+'</button>').join("")+((section==="Hardware"||section==="Storage"||section==="Performance")?'<button class="settings-refresh" data-action="refresh-hardware" '+(pending?"disabled":"")+'>Refresh hardware</button>':'')+'</div>'+
    (pending&&(section==="Hardware"||section==="Storage")?'<div role="status" class="notice">Detecting hardware…</div>':'')+
    (hw&&(section==="Hardware"||section==="Storage")?'<p class="muted">'+(freshness==="saved"?"Saved profile · not refreshed this session":"Last detected")+' · '+e(new Date(hw.captured_at_unix_ms).toLocaleString())+' · available memory and disk space are snapshots, not live values.</p>':'')+(problem?'<div role="alert" class="notice error">'+e(problem)+'</div>':'')+
    ((section==="Hardware"||section==="Storage")?(hw?.warnings||[]).map(w=>'<div class="notice">'+e(w)+'</div>').join(""):"")+
    (section==="General"?general:section==="Hardware"?hardware():section==="Storage"?storage():section==="Dependencies"?renderDependencies(false,hw?.gpus||[],!!hw&&freshness==="current"&&hw.gpus.length>0):section==="Compute backends"?renderCompute()+renderDependencies(true,hw?.gpus||[],!!hw&&freshness==="current"&&hw.gpus.length>0):section==="Inference providers"?renderInference():section==="Image generation"?imageGeneration(g):performance(p));
}
export function parsePerformance(form:HTMLFormElement):Performance{
  const d=new FormData(form);
  const optional=(key:string)=>String(d.get(key)??"").trim()===""?null:Number(d.get(key));
  return {ram_budget_gib:optional("ram_budget_gib"),vram_budget_gib:optional("vram_budget_gib"),allow_cpu_offload:d.has("allow_cpu_offload"),minimum_free_gib:Number(d.get("minimum_free_gib")),
    hardware_clamp:d.has("hardware_clamp"),system_ram_reserve_gib:Number(d.get("system_ram_reserve_gib")),swap_budget_gib:optional("swap_budget_gib"),
    engine_resources:Object.fromEntries(engines.map(([key])=>[key,{ram_gib:Number(d.get(key+"_ram_gib")),swap_gib:Number(d.get(key+"_swap_gib"))}])) as Record<Engine,EngineBudget>};
}
