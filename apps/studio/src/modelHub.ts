import { invoke } from "@tauri-apps/api/core";

const roles = [
  ["reasoning","Reasoning / LLM"], ["vision","Vision / VLM"], ["image","Image generation"],
  ["image_edit","Image editing"], ["geometry","3D generation"], ["texture","Texture generation"],
  ["embedding","Embeddings"]
] as const;
type Role = typeof roles[number][0];
type FileProbe = {path:string; present:boolean; bytes:number|null};
type Component = FileProbe & {component:string;label:string;suffix:string;default_path:string;overridden:boolean};
type Recipe = {id:string;name:string;role:Role;backend:string;repo:string;files:Component[];note:string};
type Model = {id:string;name:string;role:Role|null;source:string;path?:string;endpoint?:string;model?:string;file?:FileProbe;repo?:string;revision?:string;projector?:string};
type Inventory = {catalogue:Recipe[];catalogue_warning?:string|null;models:Model[];assignments:Partial<Record<Role,string>>;hub_available:boolean;download_directory?:string};
type Result = {repo:string;task:string;downloads:number};
type Repository = {repo:string;revision:string;license:string;gated:boolean;files:{name:string;bytes:number}[];truncated:boolean};
type Tab = "overview"|"providers"|"browse"|"library"|"assignments";
type Provider={id:string;name:string;endpoint:string;status:string;models:string[];evidence:string};
type ProviderSnapshot={preference:{engine:string};engines:Provider[]};
let providers:ProviderSnapshot|null=null,providerBusy=false,providerError="",providerEpoch=0;

let root="", tab:Tab="providers", data:Inventory|null=null, results:Result[]=[];
let current:Repository|null=null, selectedFile="", term="", busy="", error="", notice="";
let loaded=false, registerSource="server";
const esc=(v:unknown)=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"} as Record<string,string>)[c]);
const size=(n:number|null)=>n===null?"Unknown size":n>=1e9?(n/1e9).toFixed(2)+" GB":n>=1e6?(n/1e6).toFixed(1)+" MB":(n/1e3).toFixed(1)+" KB";
const roleOptions=(selected?:string)=>roles.map(([r,l])=>'<option value="'+r+'"'+(r===selected?' selected':'')+'>'+l+'</option>').join("");
const roleName=(r:Role|null)=>roles.find(x=>x[0]===r)?.[1]||"Not assigned a capability";
const request=<T>(args:Record<string,unknown>)=>invoke<T>("model_hub",{repository:root,request:args});
const disabled=()=>busy?" disabled":"";
async function operation(label:string, fn:()=>Promise<void>, redraw:()=>void) {
  if(busy)return;
  busy=label;error="";notice="";redraw();
  try{await fn();}catch(e){error=String(e);}finally{busy="";redraw();}
}
async function refresh(){data=await request<Inventory>({action:"inventory"});loaded=true;}
async function refreshProviders(redraw:()=>void){
  if(providerBusy)return;
  const epoch=++providerEpoch;
  providerBusy=true;providerError="";redraw();
  try{
    const snapshot=await invoke<ProviderSnapshot>("inference_snapshot");
    if(epoch===providerEpoch)providers=snapshot;
  }catch(e){if(epoch===providerEpoch)providerError=String(e);}
  finally{if(epoch===providerEpoch){providerBusy=false;redraw();}}
}
export function openModelHub(repository:string,redraw:()=>void){
  if(root!==repository){if(busy)return;root=repository;data=null;results=[];current=null;loaded=false;error="";notice="";providers=null;providerBusy=false;providerEpoch++;}
  void refreshProviders(redraw);
  if(!loaded&&!busy)void operation("Checking local models…",refresh,redraw);
}
function modelRow(m:Model){
  return '<div class="hub-row"><div><strong>'+esc(m.name)+'</strong><small>'+esc(roleName(m.role))+' · '+esc(m.source)+(m.file?' · '+(m.file.present?'File found':'File missing'):'')+'</small><span class="path">'+esc(m.path||m.endpoint||"")+'</span>'+(m.model?'<small>'+esc(m.model)+'</small>':'')+(m.revision?'<small>Revision '+esc(m.revision.slice(0,12))+'</small>':'')+'</div>'+
    (m.source==="huggingface"&&/\.(gguf|safetensors)$/i.test(m.path||"")?'<form data-hub-form="declare" class="hub-inline"><input type="hidden" name="id" value="'+esc(m.id)+'"><select name="role" aria-label="Declared capability">'+roleOptions(m.role||undefined)+'</select><button'+disabled()+'>Set role</button></form>':'')+'</div>';
}
function componentRow(f:Component){
  return '<div class="hub-file"><strong>'+esc(f.label)+'</strong><small>'+ (f.present?'File found · '+size(f.bytes):'File not found')+' · '+(f.overridden?'Manual override':'Configured default')+'</small>'+
    '<span class="path">'+esc(f.path)+'</span>'+
    (f.overridden?'<small>Default: <span class="path">'+esc(f.default_path)+'</span></small>':'')+
    '<form data-hub-form="set_component_location" class="hub-form"><input type="hidden" name="component" value="'+esc(f.component)+'">'+
    '<label>Model file location<input name="path" value="'+esc(f.path)+'" placeholder="Absolute '+esc(f.suffix)+' path" required'+disabled()+'></label>'+
    '<div class="actions"><button type="button" data-hub="locate-component" data-component="'+esc(f.component)+'" data-suffix="'+esc(f.suffix)+'"'+disabled()+'>'+(f.present?"Change file…":"Locate file…")+'</button>'+
    '<button type="submit"'+disabled()+'>Save path</button>'+
    (f.overridden?'<button type="button" data-hub="reset-component" data-component="'+esc(f.component)+'"'+disabled()+'>Use default</button>':'')+
    '</div></form></div>';
}
function providerModels(){
  const engines=(providers?.engines||[]).filter(e=>e.status==="API responding"||e.id===providers?.preference.engine);
  return '<div class="section-head"><h2>Models reported by local inference providers</h2><button data-hub="refresh-providers" '+(providerBusy?"disabled":"")+'>Detect providers</button></div>'+
    '<p class="muted">Ollama and other inference servers manage their own model files. Use the model identifiers below; do not locate, rename or copy Ollama blobs. Image diffusion, VAE and 3D checkpoints are separate requirements under Pipeline models.</p>'+
    (providerBusy?'<p role="status">Querying local inference servers…</p>':'')+
    (providerError?'<p role="alert" class="notice error">'+esc(providerError)+'</p>':'')+
    (!engines.length&&!providerBusy?'<p>No responding local provider detected. Start your existing server and choose Detect providers, or configure its port in Settings.</p>':'')+
    engines.map(e=>'<section class="panel"><div class="hub-row"><div><strong>'+esc(e.name)+(e.id===providers?.preference.engine?' · Default':'')+'</strong><small>'+esc(e.endpoint)+'</small></div><span>'+esc(e.status)+'</span></div>'+
    '<p class="muted">'+esc(e.evidence)+'</p>'+
    (e.models.length?e.models.map(model=>{
      const registered=(data?.models||[]).filter(m=>m.source==="server"&&m.endpoint===e.endpoint&&m.model===model);
      return '<form class="hub-row hub-inline" data-hub-form="register-provider"><div><strong>'+esc(model)+'</strong><small>'+ (registered.length?esc(registered.map(m=>roleName(m.role)).join(", ")):"Provider-managed · no separate file required")+'</small></div>'+
      '<input type="hidden" name="provider" value="'+esc(e.id)+'"><input type="hidden" name="model" value="'+esc(model)+'">'+
      '<select name="role" aria-label="Declare model capability"><option value="reasoning">Reasoning / LLM</option><option value="vision">Vision / VLM</option><option value="embedding">Embeddings</option></select>'+
      '<button'+(busy||!data?" disabled":"")+'>Register model</button></form>';
    }).join(""):'<p>No model IDs currently reported.</p>')+'</section>').join("")+
    '<p class="muted">Registration is a local preference, not a capability or inference test. Choose only capabilities supported by that model; use Assignments to select defaults.</p>';
}
function overview(){
  return '<h2>Pipeline-specific model files</h2><p class="muted">These are expected weights for image and 3D processing, not your Ollama language model inventory. <button data-hub="tab" data-tab="providers">View provider models</button></p><p class="muted">Default locations come from config/default.json. Locate existing weights on any drive or enter an absolute path. Overrides are saved for Studio’s pipeline inventory; current CLI profiles are unchanged. File presence does not verify model identity or compatibility.</p>'+(data?.catalogue_warning?'<p class="notice" role="status">'+esc(data.catalogue_warning)+'</p>':"")+'<div class="hub-catalogue">'+(data?.catalogue||[]).map(r=>{
    const count=r.files.filter(f=>f.present).length;
    return '<section class="panel hub-recipe"><div class="hub-row"><div><strong>'+esc(r.name)+'</strong><small>'+esc(roleName(r.role))+' · '+esc(r.backend)+'</small></div><span class="'+(r.files.length&&count===r.files.length?'found':'muted')+'">'+(r.files.length?count+'/'+r.files.length+' files found':'Runtime-managed')+'</span></div><p>'+esc(r.note)+'</p><details'+(r.files.some(f=>!f.present||f.overridden)?' open':'')+'><summary>Model files and locations</summary>'+r.files.map(componentRow).join("")+'</details><button data-hub="inspect" data-repo="'+esc(r.repo)+'"'+disabled()+'>Browse repository</button></section>';
  }).join("")+'</div>';
}
function downloadLocation(){
  const path=data?.download_directory||"";
  return '<section class="panel"><h2>Model download storage</h2><p class="muted">Choose an existing folder dedicated to Hugging Face downloads, preferably on a local SSD. This is a cache directory, not an Ollama blob directory. Existing models are not moved.</p>'+
    '<form data-hub-form="set_download_directory" class="hub-form"><label>Cache directory<input name="path" value="'+esc(path)+'" placeholder="Default Hugging Face cache"'+disabled()+'></label><div class="actions"><button type="button" data-hub="browse-cache"'+disabled()+'>Choose folder…</button><button type="submit"'+disabled()+'>Save location</button><button type="button" data-hub="reset-cache"'+disabled()+'>Use default</button></div></form>'+
    '<p class="muted">Free space is checked on the selected filesystem immediately before download, including your configured storage reserve. Cloud-backed volumes may not report actual local storage capacity.</p></section>';
}
function browse(){
  const info=current;
  const file=info?.files.find(f=>f.name===selectedFile);
  return downloadLocation()+'<form data-hub-form="search" class="actions"><input name="query" aria-label="Search Hugging Face" placeholder="Search models, e.g. Qwen GGUF" value="'+esc(term)+'" required><button class="primary"'+disabled()+'>Search Hugging Face</button></form>'+
    '<form data-hub-form="inspect" class="actions"><input name="repo" aria-label="Model repository ID" placeholder="owner/model-name" required><button'+disabled()+'>Open repository</button></form>'+
    (results.length?'<section class="panel"><h2>Search results</h2>'+results.map(r=>'<div class="hub-row"><div><strong>'+esc(r.repo)+'</strong><small>'+esc(r.task||"Unspecified task")+' · '+r.downloads.toLocaleString()+' downloads</small></div><button data-hub="inspect" data-repo="'+esc(r.repo)+'"'+disabled()+'>Inspect</button></div>').join("")+'</section>':'')+
    (info?'<section class="panel"><h2>'+esc(info.repo)+'</h2><p>Revision <code>'+esc(info.revision)+'</code></p><p>Declared license: '+esc(info.license)+(info.gated?' · Access gated; authorize via Hugging Face first.':'')+'</p><p class="muted">Choose an individual file. Downloaded weights are not automatically runnable models. Companion files and compatible runtimes may be required. Review the repository model card and license before use.</p>'+
    '<label for="hub-file-select">File ('+info.files.length+(info.truncated?'+':'')+' listed)</label><select id="hub-file-select" class="hub-select"'+disabled()+'><option value="">Select a weight or configuration file</option>'+info.files.map(f=>'<option value="'+esc(f.name)+'"'+(f.name===selectedFile?' selected':'')+'>'+esc(f.name)+' · '+size(f.bytes)+'</option>').join("")+'</select>'+
    (file?'<div class="hub-confirm"><p><strong>'+size(file.bytes)+'</strong> · exact revision</p><p class="path">Destination: '+esc(data?.download_directory||"Default Hugging Face cache")+'</p><label><input type="checkbox" id="hub-confirm"> I reviewed the license and want to download this file.</label><button class="primary" data-hub="download"'+disabled()+'>Download selected file</button></div>':'')+'</section>':'');
}
function library(){
  return '<h2>Registered models</h2><section class="panel">'+(data?.models.length?data.models.map(modelRow).join(""):'<p>No models registered yet. Download a file or register an existing local model or inference server.</p>')+'</section>'+
    '<section class="panel"><h2>Register existing model</h2><form data-hub-form="register" class="hub-form"><label>Source<select id="hub-source" name="source"><option value="server"'+(registerSource==="server"?' selected':'')+'>OpenAI-compatible server</option><option value="local"'+(registerSource==="local"?' selected':'')+'>Local model weights</option></select></label><label>Display name<input name="name" required placeholder="My local model"></label>'+
    '<label>Capability<select name="role">'+roleOptions()+'</select></label>'+
    (registerSource==="server"?'<label>API base URL<input name="endpoint" required placeholder="http://127.0.0.1:8080/v1"></label><label>Model ID<input name="model" required placeholder="Server model identifier"></label>':'<label>Absolute weight path<input name="path" required placeholder="/home/user/models/model.gguf"></label><label>Backend<input name="backend" placeholder="llama.cpp"></label><label>Vision projector (optional)<input name="projector" placeholder="/home/user/models/mmproj.gguf"></label>')+
    '<p class="muted">Capability is user-declared. Credentials, connections and inference testing are not part of this milestone.</p><button class="primary"'+disabled()+'>Register model</button></form></section>';
}
function assignments(){
  return '<h2>Default model assignments</h2><p class="muted">Choose a registered model for each role. These preferences are saved locally; pipeline execution is not connected yet.</p><section class="panel">'+roles.map(([r,l])=>'<form class="hub-row hub-inline" data-hub-form="assign"><strong>'+l+'</strong><input type="hidden" name="role" value="'+r+'"><select name="id" aria-label="'+l+'"><option value="">Unassigned</option>'+ (data?.models||[]).filter(m=>m.role===r).map(m=>'<option value="'+esc(m.id)+'"'+(data?.assignments[r]===m.id?' selected':'')+'>'+esc(m.name)+'</option>').join("")+'</select><button'+disabled()+'>Save</button></form>').join("")+'</section>';
}
export function renderModelHub(){
  return '<h1>Model Hub</h1><p class="lead">Discover, manage and assign AI models. Local-first, powered by Hugging Face.</p>'+
    '<div class="hub-tabs">'+([["providers","Provider models"],["overview","Pipeline models"],["browse","Discover"],["library","My models"],["assignments","Assignments"]] as [Tab,string][]).map(([t,l])=>'<button data-hub="tab" data-tab="'+t+'" class="'+(tab===t?'active':'')+'">'+l+'</button>').join("")+'<button data-hub="refresh"'+disabled()+'>Refresh</button></div>'+
    (busy?'<div class="notice" role="status">'+esc(busy)+'</div>':'')+(error?'<div class="notice error" role="alert">'+esc(error)+'</div>':'')+(notice?'<div class="notice">'+esc(notice)+'</div>':'')+
    (data&&!data.hub_available?'<div class="notice">Hugging Face support is not installed in the selected Python environment. See apps/studio/README.md for setup. Local discovery and registration still work.</div>':'')+
    (tab==="providers"?providerModels():!data?'<p class="muted">Model inventory not loaded.</p>':tab==="overview"?overview():tab==="browse"?browse():tab==="library"?library():assignments());
}
async function inspectRepo(repo:string){tab="browse";current=null;selectedFile="";current=await request<Repository>({action:"inspect",repo});}
export async function handleHubClick(target:HTMLElement,redraw:()=>void){
  const action=target.dataset.hub;
  if(action==="tab"){tab=target.dataset.tab as Tab;redraw();if(tab==="providers"&&!providers)void refreshProviders(redraw);return;}
  if(action==="refresh-providers"){await refreshProviders(redraw);return;}
  if(busy)return;
  if(action==="refresh"){void refreshProviders(redraw);await operation("Checking local models…",refresh,redraw);}
  if(action==="browse-cache"||action==="reset-cache"){
    await operation("Saving model download location…",async()=>{
      const path=action==="reset-cache"?"":await invoke<string|null>("browse_model_cache");
      if(path===null)return;
      await request({action:"set_download_directory",path});
      await refresh();notice="Download cache location saved.";
    },redraw);
  }
  if(action==="locate-component"){
    const component=target.dataset.component||"",suffix=target.dataset.suffix||"";
    await operation("Choose an existing model file…",async()=>{
      const path=await invoke<string|null>("browse_model_weight",{suffix});
      if(!path)return;
      await request({action:"set_component_location",component,path});
      await refresh();notice="Model location saved and inventory refreshed.";
    },redraw);
  }
  if(action==="reset-component"){
    await operation("Restoring default model location…",async()=>{
      await request({action:"set_component_location",component:target.dataset.component||"",path:""});
      await refresh();notice="Default model location restored.";
    },redraw);
  }
  if(action==="inspect")await operation("Inspecting repository…",()=>inspectRepo(target.dataset.repo||""),redraw);
  if(action==="download"){
    const info=current,file=info?.files.find(f=>f.name===selectedFile);
    if(!info||!file||!document.querySelector<HTMLInputElement>("#hub-confirm")?.checked){error="Confirm the selected download first.";redraw();return;}
    await operation("Downloading "+file.name+" · "+size(file.bytes)+" (progress reporting not yet connected)…",async()=>{
      await request({action:"download",repo:info.repo,revision:info.revision,filename:file.name,bytes:file.bytes,confirmed:true,destination:data?.download_directory||""});
      await refresh();tab="library";notice="File downloaded and registered. Assign a capability before using it.";
    },redraw);
  }
}
export function handleHubChange(target:HTMLInputElement|HTMLSelectElement,redraw:()=>void){
  if(target.id==="hub-file-select"){selectedFile=target.value;redraw();}
  if(target.id==="hub-source"){registerSource=target.value;redraw();}
}
export async function handleHubForm(form:HTMLFormElement,redraw:()=>void){
  const action=form.dataset.hubForm;
  if(!action||busy)return;
  const fields=Object.fromEntries(new FormData(form));
  if(action==="register-provider"){
    const engine=providers?.engines.find(e=>e.id===fields.provider&&e.status==="API responding");
    const model=String(fields.model||""),role=String(fields.role||"");
    if(!engine||!engine.models.includes(model)||!["reasoning","vision","embedding"].includes(role)){error="Refresh provider discovery and select a reported model.";redraw();return;}
    await operation("Registering provider model…",async()=>{
      await request({action:"register",source:"server",name:model.slice(0,160),model,endpoint:engine.endpoint,role});
      await refresh();notice="Provider model registered. Choose it in Assignments.";
    },redraw);
  }
  else if(action==="search"){term=String(fields.query||"");await operation("Searching Hugging Face…",async()=>{results=await request<Result[]>({action:"search",query:term});if(!results.length)notice="No matching models.";},redraw);}
  else if(action==="inspect")await operation("Inspecting repository…",()=>inspectRepo(String(fields.repo||"")),redraw);
  else await operation("Saving local model registry…",async()=>{
    await request({action,...fields});await refresh();notice=action==="set_component_location"?"Model location saved and inventory refreshed.":"Model registry saved.";
  },redraw);
}
