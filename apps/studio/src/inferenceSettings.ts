import { invoke } from "@tauri-apps/api/core";
type Preference={engine:string;llama_port:number;ollama_port:number;lmstudio_port:number;compatible_port:number};
type Engine={id:string;name:string;executable:string|null;endpoint:string;status:string;models:string[];evidence:string};
type ImageRuntime={id:string;name:string;path:string|null;version:string|null;status:string;evidence:string};
type Snapshot={preference:Preference;engines:Engine[];image_runtime?:ImageRuntime};
let state:Snapshot|null=null,busy=false,error="",notice="",root="";
const esc=(v:unknown)=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"} as Record<string,string>)[c]);
export async function openInference(repository:string,redraw:()=>void,force=false){
  if(busy)return;
  if(root!==repository){root=repository;state=null;}
  if(state&&!force)return;
  busy=true;error="";redraw();
  try{state=await invoke<Snapshot>("inference_snapshot");}
  catch(e){error=String(e);}finally{busy=false;redraw();}
}
export function selectedInference(){return state?.preference.engine??null;}
export async function saveInference(form:HTMLFormElement,repository:string,redraw:()=>void){
  if(busy||!state)return;
  const d=new FormData(form);
  const preference={engine:String(d.get("engine")),llama_port:Number(d.get("llama_port")),ollama_port:Number(d.get("ollama_port")),lmstudio_port:Number(d.get("lmstudio_port")),compatible_port:Number(d.get("compatible_port"))};
  busy=true;error="";notice="";redraw();
  try{
    const saved=await invoke<Preference>("save_inference_preference",{preference});
    state={preference:saved,engines:state.engines};
    notice="Default inference provider and ports saved.";
  }catch(e){error=String(e);busy=false;redraw();return;}
  busy=false;await openInference(repository,redraw,true);
}
export function renderInference(){
  const p=state?.preference;
  return '<div class="section-head"><h2>Inference providers and image runtime</h2><button data-action="refresh-inference" '+(busy?"disabled":"")+'>'+(busy?"Detecting…":"Detect providers")+'</button></div>'+
  '<p class="muted">Discover existing executables and local server APIs. Choose one preferred reasoning/vision provider. Image generation runtime is listed separately; it is not a reasoning/vision provider.</p>'+
  (error?'<p role="alert" class="notice error">'+esc(error)+'</p>':'')+(notice?'<p role="status" class="notice">'+esc(notice)+'</p>':'')+
  (p?'<section class="panel"><h2>Default inference provider</h2><form id="inference-form" class="hub-form"><label>Preferred provider<select name="engine">'+[["none","Not configured"],["llama","llama.cpp"],["ollama","Ollama"],["lmstudio","LM Studio"],["compatible","Other OpenAI-compatible server"]].map(([v,n])=>'<option value="'+v+'"'+(v===p.engine?" selected":"")+'>'+n+'</option>').join("")+'</select></label>'+
  '<div class="dependency-toolbar">'+[["llama_port","llama.cpp"],["ollama_port","Ollama"],["lmstudio_port","LM Studio"],["compatible_port","Compatible server"]].map(([k,n])=>'<label>'+n+' port<input type="number" name="'+k+'" min="1" max="65535" required value="'+p[k as keyof Preference]+'"></label>').join("")+'</div>'+
  '<button class="primary" type="submit" '+(busy?"disabled":"")+'>Save default and detect</button></form><p class="muted">Only loopback HTTP endpoints are queried; no model loading or generation. The saved preference is for future Studio inference routing.</p></section>':'')+
  (state?.engines||[]).map(e=>'<section class="panel"><div class="hub-row"><div><strong>'+esc(e.name)+(p?.engine===e.id?' · Default':'')+'</strong><small>'+esc(e.endpoint)+'</small><small>'+esc(e.executable||"No executable detected (server may be installed elsewhere)")+'</small></div><span class="'+(e.status==="API responding"?"found":"muted")+'">'+esc(e.status)+'</span></div><p>'+esc(e.evidence)+'</p><details><summary>Models reported by server ('+e.models.length+')</summary>'+ (e.models.length?e.models.map(m=>'<p class="path">'+esc(m)+'</p>').join(""):'<p>No model IDs reported.</p>')+'</details></section>').join("")+
  (state?.image_runtime?'<section class="panel"><div class="hub-row"><div><strong>stable-diffusion.cpp</strong><small>Standalone image generation / editing</small><small>'+esc(state.image_runtime.path||"No executable detected")+'</small></div><span class="'+(state.image_runtime.status==="Version detected"?"found":"muted")+'">'+esc(state.image_runtime.status)+'</span></div>'+(state.image_runtime.version?'<p>Reported: '+esc(state.image_runtime.version)+'</p>':'')+'<p>'+esc(state.image_runtime.evidence)+'</p><p class="muted">No API server is required for sd-cli. Manage the executable in Dependencies and image weights in Model Hub / Pipeline models.</p></section>':'')+
  '<p class="muted">An API response does not prove engine identity, model capability, loaded state, or successful inference. No server is automatically started, and no provider is silently substituted.</p>';
}
