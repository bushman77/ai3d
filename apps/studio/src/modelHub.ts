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
type Classification={roles:Role[];architecture:string|null;evidence:string;requires_projector:boolean};
type Model = {declared_roles?:Role[];roles?:Role[];classification?:Classification;id:string;name:string;role:Role|null;source:string;path?:string;endpoint?:string;model?:string;file?:FileProbe;repo?:string;revision?:string;projector?:string;filename?:string};
type Inventory = {scan_directories?:string[];catalogue:Recipe[];catalogue_warning?:string|null;models:Model[];assignments:Partial<Record<Role,string>>;hub_available:boolean;download_directory?:string;default_download_directory?:string};
type Result = {repo:string;task:string;downloads:number};
type Repository = {repo:string;revision:string;license:string;gated:boolean;files:{name:string;bytes:number}[];truncated:boolean};
type Tab = "overview"|"providers"|"browse"|"library"|"assignments";
type Provider={id:string;name:string;endpoint:string;status:string;models:string[];evidence:string;executable?:string|null};
type ImageRuntime={id:string;name:string;path:string|null;version:string|null;status:string;evidence:string};
type ProviderSnapshot={preference:{engine:string};engines:Provider[];image_runtime?:ImageRuntime};
type Capability={provider:string;endpoint:string;model:string;observed_at:number;family:string|null;quantization:string|null;parameter_size:string|null;capabilities:string[];roles:string[];evidence:string;residency:string|null;size_vram:number|null;digest:string|null};
type ModelTest={role:string;success:boolean;evidence:string;elapsed_ms:number};
let providers:ProviderSnapshot|null=null,providerBusy=false,providerError="",providerEpoch=0;
const capabilityCache=new Map<string,Capability>();
const detectionErrors=new Map<string,string>();
const modelTests=new Map<string,ModelTest>();
type ManagedTest={role:string;model:string;success:boolean;evidence:string;response:string;elapsed_ms:number;runtime:string};
const managedTests=new Map<string,ManagedTest>();
const managedKey=(role:string,id:string)=>JSON.stringify([role,id]);
const capKey=(provider:string,endpoint:string,model:string)=>JSON.stringify([provider,endpoint,model]);
const providerRoles=roles.filter(([r])=>r==="reasoning"||r==="vision"||r==="embedding");
function providerKey(e:Provider,model:string){return capKey(e.id,e.endpoint,model);}
function observation(e:Provider,model:string){return capabilityCache.get(providerKey(e,model));}
async function loadCapabilities(){
  const rows=await invoke<Capability[]>("model_capabilities_cached");
  capabilityCache.clear();
  for(const row of rows)capabilityCache.set(capKey(row.provider,row.endpoint,row.model),row);
}
async function detectCapability(e:Provider,model:string){
  const key=providerKey(e,model);
  detectionErrors.delete(key);
  try{
    const row=await invoke<Capability>("detect_model_capability",{provider:e.id,model,expectedEndpoint:e.endpoint});
    capabilityCache.set(key,row);
  }catch(err){detectionErrors.set(key,String(err));}
}
function reportedModel(provider:string,model:string){
  return providers?.engines.find(e=>e.id===provider&&e.status==="API responding"&&e.models.includes(model));
}


let root="", tab:Tab="providers", data:Inventory|null=null, results:Result[]=[];
let current:Repository|null=null, selectedFile="", term="", busy="", error="", notice="";
let loaded=false, registerSource="server";
type LocalWeight={classification?:Classification|null;path:string;name:string;bytes:number;kind:"companion"|"shard"|"possible_diffusion"|"unclassified"};
type LocalScan={managed_models?:{name:string;store:string;bytes:number;files_present:boolean}[];registered?:number;roots:string[];candidates:LocalWeight[];warnings:string[]};
let localScan:LocalScan|null=null,localRegistrationPath="";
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
    if(epoch===providerEpoch){providers=snapshot;await loadCapabilities();}
  }catch(e){if(epoch===providerEpoch)providerError=String(e);}
  finally{if(epoch===providerEpoch){providerBusy=false;redraw();}}
}
export function openModelHub(repository:string,redraw:()=>void){
  if(root!==repository){if(busy)return;localScan=null;localRegistrationPath="";pipelineDiscovery.clear();showExcluded.clear();openedSetup.clear();candidateContext=null;root=repository;data=null;results=[];current=null;loaded=false;error="";notice="";providers=null;providerBusy=false;providerEpoch++;capabilityCache.clear();detectionErrors.clear();modelTests.clear();managedTests.clear();}
  void refreshProviders(redraw);
  if(!loaded&&!busy)void operation("Checking local models…",refresh,redraw);
}
const modelRoles=(m:Model):Role[]=>Array.from(new Set([...(m.role?[m.role]:[]),...(m.roles||[])]));
function defaultButton(m:Model,category?:Role){
  return modelRoles(m).filter(r=>!category||category===r).map(r=>data?.assignments[r]===m.id?
    '<span class="found">Default '+esc(roleName(r))+'</span>':
    '<button type="button" data-hub="set-default" data-id="'+esc(m.id)+'" data-type="'+esc(r)+'"'+(busy||m.file?.present===false?" disabled":"")+'>Set as default'+(category?'':' · '+esc(roleName(r)))+'</button>').join("");
}
const recipeId=(r:Recipe)=>"recipe:"+r.id;
const recipeSelectable=(r:Recipe)=>r.files.length>0&&r.files.every(f=>f.present);
function recipeDefaultButton(r:Recipe){
  const selected=data?.assignments[r.role]===recipeId(r);
  return '<div class="actions">'+(selected?'<span class="'+(recipeSelectable(r)?'found':'muted')+'">Default '+esc(roleName(r.role))+(recipeSelectable(r)?'':' · Files missing or unverified')+'</span>':'<button type="button" data-hub="set-recipe-default" data-id="'+esc(r.id)+'"'+(busy||!recipeSelectable(r)?" disabled":"")+'>Set as default</button>')+
    (!recipeSelectable(r)?'<small class="muted">'+(r.files.length?'Locate all required files first.':'Runtime-managed weights are not yet verified.')+'</small>':'')+'</div>';
}
function managedTestControl(role:Role,m:Model|undefined){
  if((role!=="reasoning"&&role!=="vision")||!m||m.source!=="local"||!/\.gguf$/i.test(m.path||""))return "";
  const result=managedTests.get(managedKey(role,m.id));
  const missing=m.file?.present===false||(role==="vision"&&!m.projector);
  return '<div><button type="button" data-hub="test-managed" data-type="'+role+'" data-id="'+esc(m.id)+'"'+(busy||missing?' disabled':'')+'>Test '+esc(roleName(role))+'</button>'+
    (missing?'<small class="muted">Weights or matching projector required.</small>':'<small class="muted">Starts local runtime on demand; no running server required.</small>')+
    (result?'<small class="'+(result.success?'found':'capability-error')+'">'+(result.success?'Passed':'Failed')+' · '+esc(result.evidence)+' · '+(result.elapsed_ms/1000).toFixed(1)+' s</small>'+
      (result.response?'<small>Response: '+esc(result.response)+'</small>':'')+'<small>'+esc(result.runtime)+'</small>':'')+'</div>';
}
function defaultSummary(){
  return '<section class="panel"><div class="section-head"><h3>Studio default models</h3><button data-hub="tab" data-tab="assignments">Manage defaults</button></div>'+
    roles.map(([r,l])=>{
      const id=data?.assignments[r];
      const m=data?.models.find(m=>m.id===id&&modelRoles(m).includes(r));
      const recipe=data?.catalogue.find(x=>recipeId(x)===id&&x.role===r);
      const missing=m?.file?.present===false||(recipe&&!recipeSelectable(recipe));
      return '<div class="hub-row"><div><strong>'+esc(l)+(r==="reasoning"?' · Primary assistant':'')+'</strong><small>'+esc(m?.name||recipe?.name||(id?"Saved selection unavailable":"Not assigned"))+'</small>'+(m?'<span class="path">'+esc(m.path||m.endpoint||"")+'</span>':recipe?'<small>'+esc(recipe.backend)+'</small>':"")+'</div><span class="'+((m||recipe)&&!missing?"found":"muted")+'">'+(missing?"Files missing / unverified":m||recipe?"Selected":id?"Unavailable":"Unassigned")+'</span>'+managedTestControl(r,m)+'</div>';
    }).join("")+'<p class="muted">Defaults are saved in this workspace. Reasoning and vision use managed local inference when requested. Tests start an assigned local GGUF model on demand, run a real challenge, and release any server owned by Studio. File presence alone is not runtime compatibility.</p></section>';
}
function modelRow(m:Model,category?:Role){
  return '<div class="hub-row"><div><strong>'+esc(m.name)+'</strong><small>'+esc(modelRoles(m).map(roleName).join(" · ")||"Unclassified")+' · '+esc(m.source)+(m.file?' · '+(m.file.present?'File found':'File missing'):'')+'</small><span class="path">'+esc(m.path||m.endpoint||"")+'</span>'+(m.model?'<small>'+esc(m.model)+'</small>':'')+(m.revision?'<small>Revision '+esc(m.revision.slice(0,12))+'</small>':'')+(m.classification?'<small>'+esc(m.classification.evidence)+'</small>':'')+
    (m.declared_roles?.length?'<small>Declared / registered: '+esc(m.declared_roles.map(roleName).join(", "))+'</small>':'')+
    (m.classification?.requires_projector&&!m.projector?'<small class="muted">Vision requires matching projector configuration; not yet runnable.</small>':'')+'</div>'+defaultButton(m,category)+
    ((m.source==="huggingface"||m.source==="local")&&/\.(gguf|safetensors)$/i.test(m.path||"")?'<form data-hub-form="declare" class="hub-inline"><input type="hidden" name="id" value="'+esc(m.id)+'"><select name="role" aria-label="Declared capability">'+roleOptions(m.role||undefined)+'</select><button'+disabled()+'>Add capability</button></form>':'')+'</div>';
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
function capabilitySummary(e:Provider,model:string){
  const key=providerKey(e,model), c=observation(e,model), failure=detectionErrors.get(key), test=modelTests.get(key);
  const observed=c?new Date(c.observed_at*1000).toLocaleString():"";
  const details=c?[c.family,c.parameter_size,c.quantization].filter(Boolean).join(" · "):"";
  const labels=c?.capabilities||[];
  return '<div class="model-capabilities">'+
    (details?'<small>'+esc(details)+'</small>':'')+
    '<div class="capability-tags">'+(labels.length?labels.map(v=>'<span>'+esc(v)+'</span>').join(""):'<span>Capability unknown</span>')+'</div>'+
    (c?'<small>'+esc(c.evidence)+' · Observed '+esc(observed)+'</small>':'<small>Detect reads metadata only. No model is loaded by Studio.</small>')+
    (c?.residency?'<small>Residency at detection: '+esc(c.residency)+(c.size_vram!==null?' · '+size(c.size_vram)+' reported VRAM':'')+'</small>':'')+
    (failure?'<small class="capability-error">Latest detection failed: '+esc(failure)+(c?' · Prior observation shown above.':'')+'</small>':'')+
    (test?'<small class="'+(test.success?'found':'capability-error')+'">'+esc(test.success?"Smoke test responded":"Smoke test failed")+' · '+esc(roleName(test.role as Role))+' · '+(test.elapsed_ms/1000).toFixed(1)+' s · '+esc(test.evidence)+'</small>':'')+'</div>';
}
function imageRuntimeCard(){
  const runtime=providers?.image_runtime;
  const recipes=(data?.catalogue||[]).filter(r=>r.backend==="stable-diffusion.cpp");
  const status=runtime?.status||(providerBusy?"Detecting…":"Not checked");
  const verified=runtime?.status==="Version detected";
  return '<section class="panel"><div class="hub-row"><div><strong>stable-diffusion.cpp</strong><small>Image inference runtime · standalone CLI</small><small>Image generation / image editing</small></div><span class="'+(verified?'found':'muted')+'">'+esc(status)+'</span></div>'+
    (runtime?.path?'<p class="path">'+esc(runtime.path)+'</p>':'')+
    (runtime?.version?'<p>Reported: '+esc(runtime.version)+'</p>':'')+
    (runtime?'<p class="muted">'+esc(runtime.evidence)+'</p>':'')+
    '<p class="muted">Unlike a language model server, sd-cli does not need a running API. Model weights and companion files are configured in Pipeline models. Detection does not generate an image or validate model compatibility.</p>'+
    (recipes.length?recipes.map(r=>{const n=r.files.filter(f=>f.present).length;return '<div class="hub-row"><div><strong>'+esc(r.name)+'</strong><small>'+esc(roleName(r.role))+'</small></div><span class="'+(r.files.length&&n===r.files.length?'found':'muted')+'">'+n+'/'+r.files.length+' files found</span></div>';}).join(""):'<p class="muted">'+(data?'No image recipes in the current catalogue.':'Pipeline inventory not loaded.')+'</p>')+
    '<div class="actions"><button data-hub="tab" data-tab="overview">Configure pipeline models</button><button data-hub="refresh-providers"'+(busy||providerBusy?' disabled':'')+'>Detect runtime</button></div>'+
    '<p class="muted">Configure the sd-cli executable or view release candidates in Settings / Dependencies. Image generation testing and runtime execution through Studio are not connected here yet.</p></section>';
}
function providerModelCard(e:Provider,model:string,role?:Role){
  const blocked=Boolean(busy)||providerBusy,buttonDisabled=blocked?" disabled":"";
      const registered=(data?.models||[]).filter(m=>m.source==="server"&&m.endpoint===e.endpoint&&m.model===model);
      const observed=observation(e,model), reported=observed?.roles||[];
      const preferred=role||reported[0]||"reasoning";
      const choices=providerRoles.map(([r,label])=>'<option value="'+r+'"'+(r===preferred?' selected':'')+'>'+label+(reported.includes(r)?' · reported':' · manual')+'</option>').join("");
      const attrs=' data-provider="'+esc(e.id)+'" data-model="'+esc(model)+'"';
      return '<div class="provider-model-card"><strong>'+esc(model)+'</strong><small>'+ (registered.length?esc(Array.from(new Set(registered.flatMap(modelRoles))).map(roleName).join(", ")):"Provider-managed · no separate file required")+'</small>'+
      capabilitySummary(e,model)+
      (registered.some(m=>modelRoles(m).some(r=>data?.assignments[r]===m.id))?'<small class="found">Assigned as default for '+esc(registered.flatMap(m=>modelRoles(m).filter(r=>data?.assignments[r]===m.id)).map(roleName).join(", "))+'</small>':"")+
      '<form class="hub-inline provider-model-actions" data-hub-form="register-provider"><input type="hidden" name="provider" value="'+esc(e.id)+'"><input type="hidden" name="model" value="'+esc(model)+'">'+
      '<label>Role<select name="role" aria-label="Declare model capability"'+buttonDisabled+'>'+choices+'</select></label>'+
      '<label><input type="checkbox" name="make_default"'+buttonDisabled+'> Use as default for selected role</label>'+
      '<button type="submit"'+(blocked||!data?" disabled":"")+'>Register model</button>'+
      '<button type="button" data-hub="detect-capability"'+attrs+buttonDisabled+'>Detect</button>'+
      '<button type="button" data-hub="test-model"'+attrs+buttonDisabled+'>Test model</button></form></div>';

}
function providerModels(){
  const engines=(providers?.engines||[]).filter(e=>e.status==="API responding"||e.executable||e.id===providers?.preference.engine);
  const blocked=Boolean(busy)||providerBusy;
  const buttonDisabled=blocked?' disabled':'';
  return '<div class="section-head"><h2>Local AI providers and runtimes</h2><div class="actions"><button data-hub="refresh-providers"'+buttonDisabled+'>Detect providers</button><button data-hub="detect-all-capabilities"'+buttonDisabled+'>Detect all capabilities</button></div></div>'+
    '<p class="muted">Capability detection reads provider metadata without starting inference. An offline llama.cpp server is normal when idle. Use Default models to test assigned local weights on demand. Test model sends a small fixed prompt or embedding request and may load a large model. Cached observations are dated, not live measurements. Pipeline model files remain separate.</p>'+
    (providerBusy?'<p role="status">Checking local inference servers and image runtime…</p>':'')+
    (providerError?'<p role="alert" class="notice error">'+esc(providerError)+'</p>':'')+
    (!engines.length&&!providerBusy?'<p>No responding local provider detected. Start your existing server and choose Detect providers, or configure its port in Settings.</p>':'')+
    engines.map(e=>'<section class="panel"><div class="hub-row"><div><strong>'+esc(e.name)+(e.id===providers?.preference.engine?' · Default':'')+'</strong><small>'+esc(e.endpoint)+'</small></div><span>'+esc(e.status)+'</span></div>'+
    '<p class="muted">'+esc(e.evidence)+'</p>'+
    (e.models.length?e.models.map(model=>{
      return providerModelCard(e,model);
    }).join(""):'<p>No model IDs currently reported.</p>')+'</section>').join("")+
    imageRuntimeCard()+
    '<p class="muted">Reported roles are suggested from metadata. Manual declarations remain available and require confirmation if not advertised. Text and embedding smoke tests are available; image/vision, tool-use and reasoning quality tests are not yet implemented. Register a model for each desired role, then choose defaults in Assignments.</p>';
}
// Group by declared pipeline capability, not filename or inference backend.
const pipelineCategories:readonly {role:Role;title:string;description:string}[]=[
  {role:"image",title:"Image generation",description:"Text-to-image and reference artwork."},
  {role:"image_edit",title:"Image editing",description:"Modify reference images and produce additional views."},
  {role:"geometry",title:"3D geometry generation",description:"Generate meshes from reference images."},
  {role:"texture",title:"Texture generation",description:"Generate and apply surface textures to 3D assets."},
  {role:"reasoning",title:"Language and reasoning",description:"Language models for planning, structured instructions and reasoning."},
  {role:"vision",title:"Vision and image understanding",description:"Visual asset recognition and scene evaluation."},
  {role:"embedding",title:"Embeddings",description:"Vector representations for retrieval and similarity search."}
];
type WeightFit="gpu_candidate"|"capacity_candidate"|"offload_candidate"|"oversize"|"unknown";
type DiscoveryCandidate={repo:string;revision:string;task:string;filename:string|null;bytes:number|null;fit:WeightFit;recipe:string|null;component:string|null;gated:boolean};
type MemoryBudget={gpu:string;dedicated_bytes:number;vram_bytes:number;ram_bytes:number;gpu_weight_budget:number;cpu_weight_budget:number;free_vram_measured:boolean;allow_cpu_offload:boolean;captured_at_unix_ms:number|null};
type DiscoveryResult={role:Role;budget:MemoryBudget;candidates:DiscoveryCandidate[];errors:string[];inspected:number;note:string};
const pipelineDiscovery=new Map<Role,DiscoveryResult>();
const showExcluded=new Set<Role>();
const openedSetup=new Set<string>();
export function recordPipelineSetupToggle(role:string,open:boolean){if(open)openedSetup.add(role);else openedSetup.delete(role);}
let candidateContext:{role:Role;candidate:DiscoveryCandidate}|null=null;
let pipelineFilter:string="all";
const weightGib=(n:number)=> (n/1073741824).toFixed(1)+" GiB";
const fitLabels:Record<WeightFit,string>={gpu_candidate:"Within GPU weight budget",capacity_candidate:"Within nominal GPU capacity",offload_candidate:"Possible with CPU offload",oversize:"Exceeds weight budget",unknown:"Memory requirements unknown"};

function recipeCard(r:Recipe){
    const count=r.files.filter(f=>f.present).length;
    return '<section class="panel hub-recipe"><div class="hub-row"><div><strong>'+esc(r.name)+'</strong><small>'+esc(roleName(r.role))+' · '+esc(r.backend)+'</small></div><span class="'+(r.files.length&&count===r.files.length?'found':'muted')+'">'+(r.files.length?count+'/'+r.files.length+' files found':'Runtime-managed')+'</span></div>'+recipeDefaultButton(r)+'<p>'+esc(r.note)+'</p><details'+(r.files.some(f=>!f.present||f.overridden)?' open':'')+'><summary>Model files and locations</summary>'+r.files.map(componentRow).join("")+'</details><button data-hub="inspect" data-repo="'+esc(r.repo)+'"'+disabled()+'>Browse repository</button></section>';
}
function localRecipe(r:Recipe){
  // A shared encoder/VAE alone must not make two diffusion recipes appear installed.
  return r.files.length>0&&r.files[0].present;
}
function categoryDiscovery(role:Role){
  const result=pipelineDiscovery.get(role);
  const showAll=showExcluded.has(role);
  const local=(data?.models||[]).filter(m=>modelRoles(m).includes(role)&&m.file?.present&&m.source!=="server");
  const candidates=(result?.candidates||[]).filter(c=>!local.some(m=>m.repo===c.repo&&m.revision===c.revision&&m.filename===c.filename));
  const visible=candidates.filter(c=>showAll||c.fit==="gpu_candidate"||c.fit==="capacity_candidate"||c.fit==="offload_candidate");
  const b=result?.budget;
  return '<div class="pipeline-discovery"><div class="section-head"><h4>Available on Hugging Face</h4><button type="button" data-hub="pipeline-discover" data-type="'+esc(role)+'"'+disabled()+'>'+(result?"Search again":"Search")+'</button></div>'+
    (b?'<p class="muted">'+esc(b.gpu||"No dedicated GPU detected")+' · '+weightGib(b.dedicated_bytes)+' dedicated VRAM · '+weightGib(b.ram_bytes)+' available RAM within budget · '+weightGib(b.gpu_weight_budget)+' GPU weight limit'+(b.allow_cpu_offload?' · '+weightGib(b.cpu_weight_budget)+' additional CPU weight allowance':' · CPU offload disabled')+(b.free_vram_measured?'':' · free VRAM unknown; nominal capacity only')+'</p><small>Hardware observed '+esc(b.captured_at_unix_ms?new Date(b.captured_at_unix_ms).toLocaleString():"unknown")+' · excludes shared VRAM, swap and page files · reserves 25% or at least 1 GiB per memory pool.</small>':'')+
    (result?'<p class="muted">'+esc(result.note)+'</p><div class="actions"><button data-hub="pipeline-show-excluded" data-type="'+esc(role)+'" aria-pressed="'+String(showAll)+'">'+(showAll?"Hide oversized / unknown":"Show oversized / unknown ("+(candidates.length-candidates.filter(c=>c.fit!=="oversize"&&c.fit!=="unknown").length)+")")+'</button></div>'+
      (result.errors.length?'<details><summary>'+result.errors.length+' search / inspection errors</summary>'+result.errors.map(e=>'<p class="muted">'+esc(e)+'</p>').join("")+'</details>':'')+
      (visible.length?'<div class="hub-catalogue pipeline-recipes">'+visible.map(c=>'<section class="panel hub-recipe model-not-installed"><div class="hub-row"><div><strong>'+esc(c.recipe||c.repo)+'</strong><small>'+esc(c.repo)+'</small></div><span class="muted">'+esc(fitLabels[c.fit])+'</span></div>'+
        '<p class="path">'+esc(c.filename||"No unambiguous supported single weight candidate")+'</p><p>'+esc(c.bytes===null?"Size unknown":weightGib(c.bytes)+" weight file")+(c.gated?' · gated':'')+'</p><small class="model-install-status">Not installed</small><small>Remote candidate · runtime compatibility unverified</small><button class="primary" data-hub="pipeline-candidate" data-type="'+esc(role)+'" data-index="'+result.candidates.indexOf(c)+'"'+disabled()+'>'+(c.filename&&c.bytes!==null?"Install":"Choose files")+'</button></section>').join("")+'</div>':'<p class="muted">No matching weight candidates passed the screen. Show oversized / unknown to review other results.</p>')+
      '<small>Inspected up to '+result.inspected+' repositories. Search is not exhaustive.</small>':'<p class="muted">Search this category using a fresh local hardware snapshot. No model weights are downloaded during discovery.</p>')+'</div>';
}
function providerEntries(){
  const rows=(providers?.engines||[]).filter(e=>e.status==="API responding").flatMap(e=>e.models.map(model=>({e,model})));
  // One API can be detected under more than one configured provider port.
  // Preserve the preferred provider's metadata when the endpoint is shared.
  const seen=new Set<string>();
  return rows.sort((a,b)=>Number(b.e.id===providers?.preference.engine)-Number(a.e.id===providers?.preference.engine)).filter(({e,model})=>{
    const key=JSON.stringify([e.endpoint,model]);if(seen.has(key))return false;seen.add(key);return true;
  });
}
function detectedRoles(e:Provider,model:string):string[]{
  const roles=new Set(observation(e,model)?.roles||[]);
  for(const m of data?.models||[])if(m.source==="server"&&m.endpoint===e.endpoint&&m.model===model)for(const r of modelRoles(m))roles.add(r);
  return [...roles];
}
function modelDirectories(){
  const dirs=data?.scan_directories||[];
  return '<section class="panel"><div class="section-head"><h3>Model directories</h3><button data-hub="add-scan-directory"'+disabled()+'>Add model folder…</button></div>'+
    '<p class="muted">Standard AI3D, home, LM Studio and Hugging Face caches are checked automatically when scanning. Add other folders, including folders on secondary drives. Removing a folder only removes its scan location; existing files, registered models and defaults are retained.</p>'+
    (dirs.length?dirs.map(p=>'<div class="hub-row"><span class="path">'+esc(p)+'</span><button data-hub="remove-scan-directory" data-path="'+esc(p)+'"'+disabled()+'>Remove folder</button></div>').join(""):'<p class="muted">No additional folders configured.</p>')+'</section>';
}
function localWeightsPanel(){
  const items=localScan?.candidates||[];
  const available=items.filter(m=>!(data?.models||[]).some(r=>r.path===m.path));
  const main=available.filter(m=>m.kind==="unclassified");
  const other=available.filter(m=>m.kind!=="unclassified");
  return '<section class="panel"><div class="section-head"><h3>Existing local GGUF weights</h3><div class="actions"><button data-hub="scan-local-gguf"'+disabled()+'>Scan and classify local models</button><button data-hub="locate-local-gguf"'+disabled()+'>Locate model file…</button></div></div>'+
    '<p class="muted">Scan standard model/cache directories and your additional folders. Reads GGUF architecture and pooling metadata, skips zero-tensor files and separates likely companion/diffusion weights. Recognized models are registered automatically and shown in every detected capability category. Unknown models remain available for manual review. No inference or download is started.</p>'+
    (localScan?'<p>'+(localScan.registered||0)+' automatically registered · '+main.length+' unclassified weight candidates · '+other.length+' possible diffusion, companion or shard files</p><details><summary>Scanned directories and warnings</summary>'+localScan.roots.map(p=>'<p class="path">'+esc(p)+'</p>').join("")+localScan.warnings.map(w=>'<p class="muted">'+esc(w)+'</p>').join("")+'</details>':"")+
    (main.length?'<details open><summary>Unclassified weights ('+main.length+')</summary>'+main.map(m=>'<div class="hub-row"><div><strong>'+esc(m.name)+'</strong><small>'+size(m.bytes)+' · '+esc(m.classification?.evidence||'GGUF header declares tensors')+'</small><span class="path">'+esc(m.path)+'</span></div><form data-hub-form="register-local-weight" class="hub-inline"><input type="hidden" name="path" value="'+esc(m.path)+'"><input type="hidden" name="name" value="'+esc(m.name.slice(0,160))+'"><label>Declare role<select name="role">'+providerRoles.map(([r,n])=>'<option value="'+r+'">'+n+'</option>').join("")+'</select></label><label><input type="checkbox" name="make_default"'+disabled()+'> Use as default</label><button'+disabled()+'>Register</button></form></div>').join("")+'</details>':"")+
    (localScan?.managed_models?.length?'<details open><summary>Ollama managed models ('+localScan.managed_models.length+')</summary><p class="muted">Found in local manifests; run Ollama and Detect providers to establish model capabilities. No server has been started.</p>'+localScan.managed_models.map(m=>'<div class="hub-row"><div><strong>'+esc(m.name)+'</strong><small>'+size(m.bytes)+' · '+(m.files_present?'Manifest blobs present (size check)':'Missing or mismatched blobs')+'</small><span class="path">'+esc(m.store)+'</span></div></div>').join("")+'</details>':'')+
    (other.length?'<details><summary>Possible diffusion / companion / split weights ('+other.length+')</summary>'+other.map(m=>'<p class="path">'+esc(m.path)+' · '+esc(m.kind)+'</p>').join("")+'</details>':"")+
    '<p class="muted">Use Locate model file for weights stored elsewhere. Registering a file does not start a provider or demonstrate that the model fits this machine.</p></section>';
}
function providerDiscoveryPanel(){
  const rows=providerEntries();
  const unknown=rows.filter(({e,model})=>!detectedRoles(e,model).length);
  const blocked=busy||providerBusy?" disabled":"";
  const offline=(data?.models||[]).filter(m=>m.source==="server"&&!rows.some(({e,model})=>m.endpoint===e.endpoint&&m.model===model));
  return '<section class="panel"><div class="section-head"><h3>Local language and vision providers</h3><div class="actions"><button data-hub="refresh-providers"'+blocked+'>Detect providers</button><button data-hub="detect-all-capabilities"'+blocked+'>Detect all capabilities</button></div></div>'+
  '<p class="muted">Detect existing local APIs without loading models or downloading weights. Provider-reported models are separate from disk files; reported availability does not establish GPU residency or successful inference.</p>'+
  (providerBusy?'<p role="status">Detecting providers…</p>':"")+(providerError?'<p role="alert" class="notice error">'+esc(providerError)+'</p>':"")+
  '<p>'+rows.length+' distinct responding model endpoint(s) · '+unknown.length+' with unclassified capability</p>'+
  (!rows.length&&!providerBusy?'<p class="muted">No models reported by a responding provider. Start your existing inference server, or locate existing local weights below.</p>':"")+
  (unknown.length?'<details open><summary>Detected models — capability not yet established ('+unknown.length+')</summary>'+unknown.map(({e,model})=>'<p class="muted">'+esc(e.name)+' · '+esc(e.endpoint)+'</p>'+providerModelCard(e,model)).join("")+'</details>':"")+
  (offline.length?'<details><summary>Registered but not currently reported ('+offline.length+')</summary>'+offline.map(m=>modelRow(m)).join("")+'</details>':"")+'</section>';
}
function pipelineSection(role:Role,title:string,description:string,recipes:Recipe[]){
  const installed=recipes.filter(localRecipe);
  const registered=(data?.models||[]).filter(m=>modelRoles(m).includes(role)&&m.file?.present&&m.source!=="server"&&!installed.some(r=>r.files.some(f=>f.path===m.path)));
  const setup=recipes.filter(r=>!localRecipe(r));
  const detected=providerEntries().filter(({e,model})=>detectedRoles(e,model).includes(role));
  const counts=installed.length+registered.length;
  return '<section class="pipeline-category"><div class="pipeline-category-heading"><div><h3>'+esc(title)+'</h3><p class="muted">'+esc(description)+'</p></div><small>'+counts+' local '+(counts===1?"entry":"entries")+(detected.length?' · '+detected.length+' provider model(s)':'')+'</small></div>'+
    '<h4>Local models</h4>'+
    (installed.length?'<div class="hub-catalogue pipeline-recipes">'+installed.map(recipeCard).join("")+'</div>':'')+
    (registered.length?'<section class="panel">'+registered.map(m=>modelRow(m,role)).join("")+'</section>':'')+
    (!counts?'<p class="muted">No local model weights detected in this category.</p>':'')+
    (setup.length?'<details class="pipeline-setup" '+(openedSetup.has(role)?"open":"")+' data-pipeline-setup="'+esc(role)+'"><summary>Configure existing weights / recipes ('+setup.length+')</summary><p class="muted">These are expected recipe configurations, not installed models. Runtime-managed cache completeness is not checked.</p><div class="hub-catalogue pipeline-recipes">'+setup.map(recipeCard).join("")+'</div></details>':'')+
    (providerRoles.some(([r])=>r===role)?'<h4>Detected provider models</h4>'+(detected.length?detected.map(({e,model})=>'<section class="panel"><p class="muted">'+esc(e.name)+' · '+esc(e.endpoint)+'</p>'+providerModelCard(e,model,role)+'</section>').join(""):'<p class="muted">No provider model classified in this category. Check unclassified models or detect capabilities above.</p>'):"")+
    categoryDiscovery(role)+'</section>';
}
function overview(){
  const catalogue=data?.catalogue||[];
  const groups=pipelineCategories.map(c=>({...c,recipes:catalogue.filter(r=>r.role===c.role)}));
  const other=catalogue.filter(r=>!pipelineCategories.some(c=>c.role===r.role));
  const filters=[{role:"all",title:"All types"},...groups.map(c=>({role:c.role,title:c.title}))];
  const active=filters.some(f=>f.role===pipelineFilter)?pipelineFilter:"all";
  return '<h2>Pipeline models by capability</h2><p class="muted">Inspect local weight files and provider-managed models by capability. Discover Hugging Face candidates screened against this machine’s hardware. Provider metadata, manual declarations and inference tests are distinct.</p>'+
    (data?.catalogue_warning?'<p class="notice" role="status">'+esc(data.catalogue_warning)+'</p>':"")+
    '<div class="pipeline-filters" role="group" aria-label="Filter pipeline model types">'+filters.map(f=>'<button type="button" data-hub="pipeline-filter" data-type="'+esc(f.role)+'" aria-pressed="'+String(f.role===active)+'">'+esc(f.title)+'</button>').join("")+'</div>'+
    (active==="all"||providerRoles.some(([r])=>r===active)?providerDiscoveryPanel()+modelDirectories()+localWeightsPanel():"")+
    groups.filter(c=>active==="all"||active===c.role).map(c=>pipelineSection(c.role,c.title,c.description,c.recipes)).join("")+
    (other.length&&active==="all"?'<section class="pipeline-category"><h3>Other / unclassified recipes</h3>'+other.filter(localRecipe).map(recipeCard).join("")+'<details><summary>Configure other recipes</summary>'+other.filter(r=>!localRecipe(r)).map(recipeCard).join("")+'</details></section>':"")+
    ((data?.models||[]).some(m=>m.file?.present&&!modelRoles(m).length)?'<p class="muted">Some local downloads have no declared category. <button data-hub="tab" data-tab="library">Classify in My models</button></p>':'');
}
function effectiveDownloadDirectory(){return data?.download_directory||data?.default_download_directory||"AI3D workspace / models";}
function downloadLocation(){
  const path=data?.download_directory||"";
  return '<section class="panel"><h2>Model download storage</h2><p class="muted">By default, models are stored in the selected AI3D workspace’s models directory. Choose a custom existing folder if desired. Existing models are not moved.</p>'+
    '<form data-hub-form="set_download_directory" class="hub-form"><label>Cache directory<input name="path" value="'+esc(path)+'" placeholder="'+esc(data?.default_download_directory||"AI3D workspace / models")+'"'+disabled()+'></label><div class="actions"><button type="button" data-hub="browse-cache"'+disabled()+'>Choose folder…</button><button type="submit"'+disabled()+'>Save location</button><button type="button" data-hub="reset-cache"'+disabled()+'>Use AI3D default</button></div></form>'+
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
    (file?'<div class="hub-confirm"><p><strong>'+size(file.bytes)+'</strong> · exact revision</p>'+(candidateContext&&candidateContext.candidate.filename===file.name?'<p class="muted">Download as a '+esc(roleName(candidateContext.role))+' candidate; category is a declaration, not compatibility validation.</p>':'')+'<p class="path">Destination: '+esc(effectiveDownloadDirectory())+'</p><div class="actions"><button type="button" data-hub="browse-cache"'+disabled()+'>Choose custom location…</button><button type="button" data-hub="reset-cache"'+disabled()+'>Use AI3D default</button></div><label><input type="checkbox" id="hub-confirm"> I reviewed the license and want to download this file.</label><button class="primary" data-hub="download"'+disabled()+'>'+(candidateContext&&candidateContext.candidate.filename===file.name?"Install model":"Download selected file")+'</button></div>':'')+'</section>':'');
}
function library(){
  return '<h2>Registered models</h2><section class="panel">'+(data?.models.length?data.models.map(m=>modelRow(m)).join(""):'<p>No models registered yet. Download a file or register an existing local model or inference server.</p>')+'</section>'+
    '<section class="panel"><h2>Register existing model</h2><form data-hub-form="register" class="hub-form"><label>Source<select id="hub-source" name="source"><option value="server"'+(registerSource==="server"?' selected':'')+'>OpenAI-compatible server</option><option value="local"'+(registerSource==="local"?' selected':'')+'>Local model weights</option></select></label><label>Display name<input name="name" required placeholder="My local model" value="'+esc(registerSource==="local"?localRegistrationPath.split(/[\\/]/).pop()?.slice(0,160)||"":"")+'"></label>'+
    '<label>Capability<select name="role">'+roleOptions()+'</select></label>'+
    (registerSource==="server"?'<label>API base URL<input name="endpoint" required placeholder="http://127.0.0.1:8080/v1"></label><label>Model ID<input name="model" required placeholder="Server model identifier"></label>':'<label>Absolute weight path<input name="path" required placeholder="/home/user/models/model.gguf" value="'+esc(localRegistrationPath)+'"></label><label>Backend<input name="backend" placeholder="llama.cpp"></label><label>Vision projector (optional)<input name="projector" placeholder="/home/user/models/mmproj.gguf"></label>')+
    '<p class="muted">Capability is user-declared. Registering does not load the model.</p><label><input type="checkbox" name="make_default"'+disabled()+'> Use as default for selected role</label><button class="primary"'+disabled()+'>Register model</button></form></section>';
}
function assignments(){
  return '<h2>Default model assignments</h2><p class="muted">Choose a registered model or configured pipeline recipe for each role. Missing or unverified recipe files must be configured before selection. Reasoning / LLM is the primary assistant. Defaults do not start inference.</p><section class="panel">'+roles.map(([r,l])=>{
    const selected=data?.assignments[r];
    const models=(data?.models||[]).filter(m=>modelRoles(m).includes(r));
    const recipes=(data?.catalogue||[]).filter(m=>m.role===r);
    const unknown=selected&&!models.some(m=>m.id===selected)&&!recipes.some(m=>recipeId(m)===selected);
    return '<form class="hub-row hub-inline" data-hub-form="assign"><strong>'+esc(l)+'</strong><input type="hidden" name="role" value="'+r+'"><select name="id" aria-label="'+esc(l)+'"><option value="">Unassigned</option>'+
      (unknown?'<option selected disabled value="'+esc(selected)+'">Saved selection unavailable</option>':'')+
      models.map(m=>'<option value="'+esc(m.id)+'"'+(selected===m.id?' selected':'')+(m.file?.present===false&&selected!==m.id?' disabled':'')+'>'+esc(m.name)+(m.file?.present===false?' · File missing':'')+'</option>').join("")+
      recipes.map(m=>'<option value="'+esc(recipeId(m))+'"'+(selected===recipeId(m)?' selected':'')+(!recipeSelectable(m)&&selected!==recipeId(m)?' disabled':'')+'>'+esc(m.name)+(recipeSelectable(m)?' · Configured recipe':' · Files missing / unverified')+'</option>').join("")+
      '</select><button'+disabled()+'>Save</button></form>';
  }).join("")+'</section>';
}
export function renderModelHub(){
  return '<h1>Model Hub</h1><p class="lead">Discover, manage and assign AI models. Local-first, powered by Hugging Face.</p>'+
    '<div class="hub-tabs">'+([["providers","Provider models"],["overview","Pipeline models"],["browse","Discover"],["library","My models"],["assignments","Default models"]] as [Tab,string][]).map(([t,l])=>'<button data-hub="tab" data-tab="'+t+'" class="'+(tab===t?'active':'')+'">'+l+'</button>').join("")+'<button data-hub="refresh"'+disabled()+'>Refresh</button></div>'+
    (busy?'<div class="notice" role="status">'+esc(busy)+'</div>':'')+(error?'<div class="notice error" role="alert">'+esc(error)+'</div>':'')+(notice?'<div class="notice">'+esc(notice)+'</div>':'')+
    (data&&!data.hub_available?'<div class="notice">Hugging Face support is not installed in the selected Python environment. See apps/studio/README.md for setup. Local discovery and registration still work.</div>':'')+
    (tab==="providers"?providerModels():!data?'<p class="muted">Model inventory not loaded.</p>':tab==="overview"?overview():tab==="browse"?browse():tab==="library"?library():defaultSummary()+assignments());
}
async function inspectRepo(repo:string){candidateContext=null;tab="browse";current=null;selectedFile="";current=await request<Repository>({action:"inspect",repo});}
export async function handleHubClick(target:HTMLElement,redraw:()=>void){
  const action=target.dataset.hub;
  if(action==="tab"){tab=target.dataset.tab as Tab;redraw();if(tab==="providers"&&!providers)void refreshProviders(redraw);return;}
  if(action==="test-managed"){
    const role=target.dataset.type as Role,id=target.dataset.id||"";
    if(busy||data?.assignments[role]!==id)return;
    await operation("Testing "+roleName(role)+" · loading local weights and running inference…",async()=>{
      const key=managedKey(role,id);managedTests.delete(key);
      const result=await invoke<ManagedTest>("test_managed_model",{repository:root,role,expectedId:id});
      managedTests.set(key,result);notice=result.success?"Managed inference test passed.":"Managed inference test failed.";
    },redraw);
    return;
  }
  if(action==="set-recipe-default"){
    const r=data?.catalogue.find(r=>r.id===target.dataset.id);
    if(!r||!recipeSelectable(r)||busy)return;
    await operation("Saving pipeline default…",async()=>{await request({action:"assign",role:r.role,id:recipeId(r)});await refresh();notice=r.name+" is now the default for "+roleName(r.role)+".";},redraw);
    return;
  }
  if(action==="set-default"){
    const m=data?.models.find(m=>m.id===target.dataset.id);
    const role=target.dataset.type as Role;
    if(!m||!modelRoles(m).includes(role)||m.file?.present===false||busy)return;
    await operation("Saving default model…",async()=>{await request({action:"assign",role,id:m.id});await refresh();notice=m.name+" is now the default for "+roleName(role)+".";},redraw);
    return;
  }
  if(action==="add-scan-directory"||action==="remove-scan-directory"){
    await operation("Updating model scan directories…",async()=>{
      const path=action==="add-scan-directory"?await invoke<string|null>("browse_model_cache"):target.dataset.path;
      if(!path)return;
      await request({action:action==="add-scan-directory"?"add_scan_directory":"remove_scan_directory",path});
      localScan=null;await refresh();notice="Model folders updated. Scan and classify local models to refresh discovery.";
    },redraw);return;
  }
  if(action==="scan-local-gguf"){
    await operation("Scanning local GGUF weights…",async()=>{localScan=await request<LocalScan>({action:"scan_local_gguf",register_detected:true});await refresh();notice=(localScan.registered||0)+" models classified and registered. No defaults changed.";},redraw);return;
  }
  if(action==="locate-local-gguf"){
    await operation("Locating existing GGUF file…",async()=>{
      const path=await invoke<string|null>("browse_model_weight",{suffix:".gguf"});
      if(!path)return;
      registerSource="local";localRegistrationPath=path;tab="library";notice="Review the model name, capability and optional projector before registering.";
    },redraw);return;
  }
  if(action==="pipeline-filter"){pipelineFilter=target.dataset.type||"all";redraw();return;}
  if(action==="pipeline-show-excluded"){const role=target.dataset.type as Role;if(showExcluded.has(role))showExcluded.delete(role);else showExcluded.add(role);redraw();return;}
  if(action==="pipeline-discover"){
    const role=target.dataset.type as Role;if(!pipelineCategories.some(c=>c.role===role)||busy)return;
    await operation("Reading hardware and searching "+roleName(role)+" models…",async()=>{
      const result=await request<DiscoveryResult>({action:"discover_pipeline",role});
      pipelineDiscovery.set(role,result);notice="Search finished. Weight-size estimates are not functional compatibility tests.";
    },redraw);return;
  }
  if(action==="pipeline-candidate"){
    if(busy)return;
    const role=target.dataset.type as Role,candidate=pipelineDiscovery.get(role)?.candidates[Number(target.dataset.index)];
    if(!candidate)return;
    await operation("Preparing model installation…",async()=>{
      candidateContext=null;await inspectRepo(candidate.repo);
      if(!current)return;
      if(current.revision!==candidate.revision){notice="Repository revision changed; review the files again. Previous hardware estimate no longer applies.";return;}
      if(candidate.filename&&current.files.some(f=>f.name===candidate.filename&&f.bytes===candidate.bytes)){
        selectedFile=candidate.filename;candidateContext={role,candidate};
      }
    },redraw);return;
  }
  if(action==="refresh-providers"){if(!busy)await refreshProviders(redraw);return;}
  if(busy)return;
  if(action==="detect-capability"||action==="detect-all-capabilities"){
    if(providerBusy)return;
    const model=target.dataset.model||"";
    const engine=reportedModel(target.dataset.provider||"",model);
    const jobs=action==="detect-capability"?(engine?[{engine,model}]:[]):(providers?.engines||[]).filter(e=>e.status==="API responding").flatMap(e=>e.models.map(model=>({engine:e,model})));
    if(!jobs.length){error="Detect a responding provider first.";redraw();return;}
    await operation("Inspecting model metadata…",async()=>{
      let failed=0,classified=0;
      for(const [i,job] of jobs.entries()){
        busy="Detecting capabilities "+(i+1)+"/"+jobs.length+" · "+job.model;redraw();
        await detectCapability(job.engine,job.model);
        if(detectionErrors.has(providerKey(job.engine,job.model))){failed++;continue;}
        const detected=(observation(job.engine,job.model)?.roles||[]).filter(r=>providerRoles.some(([p])=>p===r));
        if(detected.length){await request({action:"register",source:"server",name:job.model.slice(0,160),model:job.model,endpoint:job.engine.endpoint,role:detected[0],roles:detected});classified++;}
      }
      await refresh();notice="Metadata detection finished: "+(jobs.length-failed)+" responses, "+classified+" classified, "+failed+" errors. No defaults changed or inference requested.";
    },redraw);
    return;
  }
  if(action==="test-model"){
    if(providerBusy)return;
    const model=target.dataset.model||"",engine=reportedModel(target.dataset.provider||"",model);
    const role=target.closest("form")?.querySelector<HTMLSelectElement>('select[name="role"]')?.value||"";
    if(!engine){error="Refresh provider discovery first.";redraw();return;}
    if(role!=="reasoning"&&role!=="embedding"){error="Vision smoke testing is not implemented. Select Reasoning / LLM for a text-only test or Embeddings for an embedding test.";redraw();return;}
    if(!window.confirm("Run a "+(role==="embedding"?"small embedding":"short text")+" test with "+model+"? This may load the model, use substantial RAM/VRAM, evict other models, or be routed by the server. Only a fixed test prompt is sent. The server may keep the model loaded."))return;
    await operation("Testing "+model+" (up to 120 seconds for inference)…",async()=>{
      const key=providerKey(engine,model);modelTests.delete(key);
      const result=await invoke<ModelTest>("test_provider_model",{provider:engine.id,model,expectedEndpoint:engine.endpoint,role,confirmed:true});
      modelTests.set(key,result);notice=result.success?"Model returned a smoke-test response.":"Model test did not produce a valid response.";
      await detectCapability(engine,model);
    },redraw);
    return;
  }
  if(action==="refresh"){void refreshProviders(redraw);await operation("Checking local models…",refresh,redraw);}
  if(action==="browse-cache"||action==="reset-cache"){
    await operation("Saving model download location…",async()=>{
      const path=action==="reset-cache"?"":await invoke<string|null>("browse_model_cache");
      if(path===null)return;
      await request({action:"set_download_directory",path});
      await refresh();notice="Model download location saved.";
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
      const context=candidateContext&&candidateContext.candidate.filename===file.name&&candidateContext.candidate.revision===info.revision?candidateContext:null;
      const model=await request<Model>({action:"download",repo:info.repo,revision:info.revision,filename:file.name,bytes:file.bytes,confirmed:true,destination:data?.download_directory||""});
      if(context&&!model.role&&/\.(gguf|safetensors)$/i.test(file.name)){
        await request({action:"declare",id:model.id,role:context.role});
      }
      await refresh();candidateContext=null;
      if(context){pipelineFilter=context.role;tab="overview";notice="Weight downloaded and registered. Additional files or runtime configuration may still be required.";}
      else{tab="library";notice="File downloaded and registered. Assign a capability before using it.";}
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
  if(action==="declare"&&!window.confirm("Add this capability as a manual declaration? It is not an inference test."))return;
  if(action==="register-local-weight"){
    const path=String(fields.path||""),role=String(fields.role||""),candidate=localScan?.candidates.find(m=>m.path===path&&m.kind==="unclassified");
    if(!candidate||!providerRoles.some(([r])=>r===role)){error="Rescan and choose a local weight candidate.";redraw();return;}
    if(!window.confirm("Register "+candidate.name+" as "+roleName(role as Role)+"? This is a manual declaration, not verified model capability."))return;
    await operation("Registering existing weights…",async()=>{
      await request({action:"register",source:"local",name:candidate.name.slice(0,160),path,role,backend:"Unspecified",make_default:fields.make_default==="on"});
      await refresh();notice=fields.make_default==="on"?"Local weight registered and selected as default. Engine management is not yet connected.":"Local weight registered. Configure an inference provider before using it.";
    },redraw);return;
  }
  if(action==="register-provider"){
    const engine=providers?.engines.find(e=>e.id===fields.provider&&e.status==="API responding");
    const model=String(fields.model||""),role=String(fields.role||"");
    if(!engine||!engine.models.includes(model)||!["reasoning","vision","embedding"].includes(role)){error="Refresh provider discovery and select a reported model.";redraw();return;}
    if(!observation(engine,model)?.roles.includes(role)&&!window.confirm("This role is not advertised in the detected metadata. Register it as a manual declaration?"))return;
    await operation("Registering provider model…",async()=>{
      await request({action:"register",source:"server",name:model.slice(0,160),model,endpoint:engine.endpoint,role,roles:(observation(engine,model)?.roles||[]).filter(r=>providerRoles.some(([p])=>p===r)),make_default:fields.make_default==="on"});
      await refresh();notice=fields.make_default==="on"?"Provider model registered and selected as default.":"Provider model registered with all reported capabilities. Choose defaults in Default models.";
    },redraw);
  }
  else if(action==="search"){term=String(fields.query||"");await operation("Searching Hugging Face…",async()=>{results=await request<Result[]>({action:"search",query:term});if(!results.length)notice="No matching models.";},redraw);}
  else if(action==="inspect")await operation("Inspecting repository…",()=>inspectRepo(String(fields.repo||"")),redraw);
  else await operation("Saving local model registry…",async()=>{
    await request(action==="register"?{action,...fields,make_default:fields.make_default==="on"}:{action,...fields});await refresh();notice=action==="set_component_location"?"Model location saved and inventory refreshed.":"Model registry saved.";
  },redraw);
}
