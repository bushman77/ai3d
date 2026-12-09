import { invoke } from "@tauri-apps/api/core";
type Report={backend:string;status:string;devices:string[];evidence:string};
let reports:Report[]|null=null,busy=false,error="",last="";
const esc=(v:unknown)=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"} as Record<string,string>)[c]);
export async function testCompute(redraw:()=>void){
  if(busy)return;busy=true;error="";redraw();
  try{reports=await invoke<Report[]>("compute_snapshot");last=new Date().toLocaleString();}
  catch(e){error=String(e);}finally{busy=false;redraw();}
}
export function renderCompute(){
  return '<section class="panel"><div class="section-head"><h2>Runtime capability checks</h2><button data-action="test-compute" '+(busy?"disabled":"")+'>'+(busy?"Testing…":"Test runtime availability")+'</button></div>'+
  '<p>Check runtime initialization and device enumeration independently of compiler installation. No models are loaded and no inference kernels are executed.</p>'+
  (busy?'<p role="status" class="notice">Testing compute APIs in isolated processes…</p>':'')+
  (error?'<p role="alert" class="notice error">'+esc(error)+'</p>':'')+
  (last?'<p class="muted">Last tested: '+esc(last)+'</p>':'')+
  (reports||[]).map(r=>'<div class="dependency-entry"><div class="hub-row"><strong>'+esc(r.backend)+'</strong><span class="'+(r.status==="Devices enumerated"||r.status==="Available"?"found":"muted")+'">'+esc(r.status)+'</span></div>'+
    r.devices.map(d=>'<p class="path">'+esc(d)+'</p>').join("")+'<p class="muted">'+esc(r.evidence)+'</p></div>').join("")+
  '<p class="muted">Device enumeration is not proof that a particular prebuilt inference engine or model will execute successfully. Vendor and runtime version requirements may differ.</p></section>';
}
