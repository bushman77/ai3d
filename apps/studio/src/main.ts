import { invoke } from "@tauri-apps/api/core";
import "./style.css";
import {guidedPrompts,positiveGuide,negativeGuide} from "./characterGuidance";
import {qaPanel,runQa,resetQa,toggleQaCheck,qaTarget} from "./characterQa";
import {loadIndustrial,industrialView,industrialClick,mountIndustrialPreview,industrialKindChange} from "./industrial";
import {groups,designerGroups,groupFor,parentFor,pageLabel,pageTrail,type Page} from "./workspaceNavigation";
import {loadSpacecraft,spacecraftView,spacecraftClick,mountSpacecraftPreview} from "./spacecraft";
import {activeProject,projectCount,projectManagerList,refreshProjectManager,renderProjectManager,projectManagerClick,projectManagerSubmit,outputArchived,assetReferences,projectRegistryReady,assignLibraryOutput,projectAssetFeedback} from "./projectManager";
import {buildWorkspaceCatalog} from "./workspaceAssetCatalog";
import {renderPublishingSources,openPublishingSources,publishingAction,recordPublishingDraft,savePublishingSource} from "./publishingSources";
import {pipelinePanel,turnaroundReview,jobsPanel,jobFor,jobLocked,jobLaunchAvailable,pollJobs,runJob,cancelJob,setJobMode,currentPreview,previewOptions,setJobImage,resetJobView, queueAction } from "./characterJobs";
import {mountProjectEditor} from "./projectEditor";
import {groupAssets,assetFormatLabel,hydrateAssetThumbnails,stopAssetThumbnails,retryAssetThumbnails,mountAssetInspector,inspectKitGeometry,type GeometryStats,type Asset} from "./assetBrowser";
import {worldImportOpen,openWorldImport,closeWorldImport,renderWorldImport,bindWorldImport,handleWorldImportClick} from "./worldImport";
import { testCompute } from "./computeSettings";
import { openInference, saveInference } from "./inferenceSettings";
import { requestManagedInstall, cancelManagedInstall, confirmManagedInstall, requestPackageInstall, cancelPackageInstall, confirmPackageInstall, recordEntryToggle, saveInstallLocation, openDependencies, setDependencyFilter, setDependencyScope, recordDependencyToggle, configureDependency, findRuntimeRelease, closeRuntimeRelease } from "./dependencySettings";
import { openModelHub, renderModelHub, handleHubClick, handleHubChange, handleHubForm, recordPipelineSetupToggle } from "./modelHub";
import { type Performance, defaultPerformance, type ImageGeneration, defaultImageGeneration, parseImageGeneration, initializeHardware, openSystemSettings, refreshHardware, selectSettingsSection, renderSystemSettings, parsePerformance } from "./systemSettings";

type Settings = { repository: string; last_project: string | null; performance: Performance; image_generation: ImageGeneration };
type Project = { name: string; kind: string; detail: string; path: string; evidence: string; modified: number; has_preview:boolean; has_design:boolean; character_complete:boolean; viewer_available:boolean };
type Runtime = { name: string; location: string | null; detail: string };
type Inventory = { projects: Project[]; runtimes: Runtime[]; warnings: string[] };
const descriptions: Record<string,string> = {
  Spacecraft:"Shared hulls · propulsion · mechanical components",
  Stations:"Shared station structures · equipment · interiors",
  "Industrial Equipment":"Interactive industrial machines · collision · interaction anchors",
  Materials:"Material-related model sources · material extraction pending",
  Characters:"Reference generation · multiview · shape · texture · rigging",
  Architecture:"Modular kits · building families · settlements · game packs",
  Worlds:"World libraries · terrain · facilities · spatial streaming",
  Exports:"Existing EQG archives · other export adapters will be connected later",
  "Asset library":"Import licensed 3D asset kits and browse local pipeline outputs."
};
const app = document.querySelector<HTMLDivElement>("#app")!;
let page: Page = "Home";
let settings: Settings = {repository:"",last_project:null,performance:{...defaultPerformance},image_generation:{...defaultImageGeneration}};
let inventory: Inventory | null = null;
let selected: Project | null = null;
let search = "";
let busy = false;
type AssetKit={id:string;name:string;source_archive:string;sha256:string;files:number;bytes:number;models:string[];license_files:string[]};
type AssetCatalog={path:string;kits:AssetKit[];warnings:string[]};
let assetCatalog:AssetCatalog|null=null,assetRepository="",assetLoading=false,assetError="",assetMessage="";
let assetSearch="",assetExpanded=new Set<string>(),assetEpoch=0;
let catalogFilter="All";
let assetTab:"catalog"|"kits"|"outputs"|"registered"="catalog",assetCategory="All assets",assetPage=0,activeKit="",activeAsset="",assetInspectorCleanup:(()=>void)|null=null;
type RegisteredAsset={id:string;name:string;category:string;kit_id:string;paths:string[];scope:string;revision:number;license_status:string};
let registeredAssets:RegisteredAsset[]=[];
type SemanticLabels={roles:string[];description:string};
type SemanticRecord={kit_id:string;path:string;labels:SemanticLabels;evidence:string};
let semanticRows:SemanticRecord[]=[],semanticDraft:{kit_id:string;path:string;labels:SemanticLabels}|null=null,semanticBusy=false,semanticError="";
const semanticRoles=["architecture","station","interior","furniture","character","terrain","mechanical","engines","cockpit","sensor","propulsion_detail","hull_detail","cabling","lighting","other"];
function semanticInspector(kit:AssetKit,asset:Asset){
  if(!asset.preview)return "<p>No GLB/glTF classification source.</p>";
  const record=semanticRows.find(r=>r.kit_id===kit.id&&r.path===asset.preview);const draft=semanticDraft?.kit_id===kit.id&&semanticDraft.path===asset.preview?semanticDraft.labels:record?.labels;
  return '<section class="panel"><h3>Semantic classification</h3><p class="muted">Text metadata only · no geometry or vision verification. Select multiple roles; approval does not certify publishing rights.</p>'+(semanticError?'<p class="notice error">'+escape(semanticError)+'</p>':"")+'<button data-action="semantic-propose" '+(semanticBusy?"disabled":"")+'>'+(semanticBusy?"Classifying…":"Propose AI classification")+'</button><p>'+(record?(record.evidence==="ai_text_metadata"?"Automatically classified · not manually reviewed":"Saved · manually reviewed"):"Not classified")+'</p><div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:6px">'+semanticRoles.map(r=>'<label><input type="checkbox" name="semantic-role" value="'+r+'" '+(draft?.roles.includes(r)?"checked":"")+'> '+r+'</label>').join("")+'</div><textarea id="semantic-description" rows="4" style="width:100%">'+escape(draft?.description||"")+'</textarea><button data-action="semantic-save" '+(semanticBusy?"disabled":"")+'>Approve and save classification</button></section>';
}
async function semanticAction(action:string){
  const kit=selectedKit(),asset=selectedAsset(),repository=settings.repository;if(!kit||!asset?.preview||semanticBusy||semanticBatch?.running||geometryJob?.running)return;const path=asset.preview;
  const labels={roles:[...document.querySelectorAll<HTMLInputElement>('input[name="semantic-role"]:checked')].map(v=>v.value),description:document.querySelector<HTMLTextAreaElement>("#semantic-description")?.value.trim()||""};
  semanticBusy=true;semanticError="";semanticDraft={kit_id:kit.id,path,labels};render();
  try{if(action==="semantic-propose"){const result=await invoke<SemanticLabels>("semantic_asset_propose",{repository,kitId:kit.id,path});if(settings.repository===repository)semanticDraft={kit_id:kit.id,path,labels:result};}
  else{const result=await invoke<SemanticRecord>("semantic_asset_save",{repository,kitId:kit.id,path,labels});if(settings.repository===repository){semanticRows=[...semanticRows.filter(r=>r.kit_id!==kit.id||r.path!==path),result];semanticDraft=null;}}}catch(e){if(settings.repository===repository)semanticError=String(e);}finally{semanticBusy=false;render();}
}

type SemanticTask={kitId:string;path:string};
type BatchState={repository:string;scope:string;tasks:SemanticTask[];next:number;saved:number;running:boolean;cancel:boolean;error:string;done:boolean;failed:{task:SemanticTask;error:string}[]};
let semanticBatch:BatchState|null=null;
function semanticTasks(kits:AssetKit[]):SemanticTask[]{
  return kits.flatMap(k=>[...new Set(assetsFor(k).flatMap(a=>a.preview?[a.preview]:[]))].map(path=>({kitId:k.id,path})));
}
function isClassified(t:SemanticTask){return semanticRows.some(r=>r.kit_id===t.kitId&&r.path===t.path);}
function batchPanel(kit?:AssetKit){
  const tasks=semanticTasks(kit?[kit]:(assetCatalog?.kits??[]));
  const classified=tasks.filter(isClassified).length;
  const manual=tasks.filter(t=>semanticRows.some(r=>r.kit_id===t.kitId&&r.path===t.path&&r.evidence==="user_reviewed_text_metadata")).length;
  const b=semanticBatch?.repository===settings.repository?semanticBatch:null;
  const disabled=semanticBusy||assetLoading||Boolean(b?.running)||Boolean(geometryJob?.running);
  let result='<section class="panel"><h3>'+(kit?"Automatic kit classification":"Automatic library classification")+'</h3><p class="muted">'+classified+' / '+tasks.length+' previewable assets classified and saved · '+manual+' manually reviewed. AI labels use text metadata only; licensing is separate.</p><div class="actions"><button data-action="'+(kit?"semantic-batch-start":"semantic-batch-all")+'" '+(disabled||classified===tasks.length?"disabled":"")+'> '+(kit?"Auto-classify remaining kit assets":"Auto-classify all imported kits")+'</button></div>';
  if(!b)return result+'<p class="muted">Every successful batch is saved immediately. Restart Studio and run again to resume remaining assets. Edit any classification later in the model inspector.</p></section>';
  result+='<p>Current job: '+escape(b.scope)+'</p><progress value="'+b.next+'" max="'+Math.max(1,b.tasks.length)+'" style="width:100%"></progress><p role="status">'+b.next+' / '+b.tasks.length+' processed · '+b.saved+' saved · '+b.failed.length+' failed'+(b.running?' · Running':b.done?' · Complete':' · Paused')+'</p>';
  if(b.error)result+='<p class="notice error">'+escape(b.error)+'</p>';
  if(b.failed.length)result+='<details><summary>'+b.failed.length+' assets require retry</summary>'+b.failed.map(f=>'<p><strong>'+escape(f.task.path.split("/").pop())+'</strong> · '+escape(f.error)+'</p>').join("")+'</details>'+(!b.running&&b.done?'<button data-action="semantic-batch-retry">Retry failed assets</button>':'');
  result+='<div class="actions">'+(b.running?'<button data-action="semantic-batch-pause" '+(b.cancel?"disabled":"")+'>Pause after current request</button>':(!b.done?'<button data-action="semantic-batch-resume" '+(semanticBusy?"disabled":"")+'>Resume</button>':''))+'</div><p class="muted">Saved results are available immediately. Existing classifications are preserved. AI-generated labels are not verified geometry or publication approval.</p></section>';
  return result;
}
async function batchRun(b:BatchState){
  if(b.running||semanticBusy||geometryJob?.running)return;b.running=true;b.cancel=false;b.error="";render();
  try{while(b.next<b.tasks.length&&!b.cancel&&semanticBatch===b&&settings.repository===b.repository){
    const kitId=b.tasks[b.next].kitId;
    let count=0,singleRetries=0;
    while(count<6&&b.next+count<b.tasks.length&&b.tasks[b.next+count].kitId===kitId)count++;
    while(!b.cancel&&semanticBatch===b&&settings.repository===b.repository){
      const batch=b.tasks.slice(b.next,b.next+count);
      try{
        const rows=await invoke<SemanticRecord[]>("semantic_batch_auto",{repository:b.repository,kitId,paths:batch.map(t=>t.path)});
        if(semanticBatch!==b||settings.repository!==b.repository)break;
        const returned=new Map(rows.map(r=>[r.kit_id+"\\n"+r.path,r]));
        semanticRows=[...semanticRows.filter(r=>!returned.has(r.kit_id+"\\n"+r.path)),...rows];
        b.saved+=rows.length;b.next+=batch.length;b.error="";break;
      }catch(e){
        if(semanticBatch!==b||settings.repository!==b.repository)break;
        const message=String(e);
        if(!message.includes("SEMANTIC_INVALID:"))throw e;
        if(count>1){count=Math.max(1,Math.floor(count/2));b.error="Invalid AI response; retrying with "+count+" asset(s).";}
        else if(singleRetries++<1){b.error="Retrying invalid classification for "+batch[0].path.split("/").pop();}
        else{b.failed.push({task:batch[0],error:message});b.next++;b.error="";break;}
        if(page==="Asset library"&&!activeAsset)render();
      }
    }
    if(page==="Asset library"&&!activeAsset)render();
  }b.done=b.next===b.tasks.length;}catch(e){b.error=String(e);}finally{b.running=false;if(page==="Asset library"&&settings.repository===b.repository)render();}
}
async function batchAction(action:string){
  let b=semanticBatch;
  if(action==="semantic-batch-start"||action==="semantic-batch-all"){
    if(semanticBusy||assetLoading||b?.running||geometryJob?.running)return;
    const kit=selectedKit();
    if(action==="semantic-batch-start"&&!kit)return;
    const kits=action==="semantic-batch-all"?(assetCatalog?.kits??[]):kit?[kit]:[];
    const tasks=semanticTasks(kits).filter(t=>!isClassified(t));
    b={repository:settings.repository,scope:action==="semantic-batch-all"?"All imported kits":kit!.name,tasks,next:0,saved:0,running:false,cancel:false,error:"",done:false,failed:[]};semanticBatch=b;await batchRun(b);return;
  }
  if(!b||b.repository!==settings.repository)return;
  if(action==="semantic-batch-pause"){b.cancel=true;render();return;}
  if(b.running||semanticBusy)return;
  if(action==="semantic-batch-resume"){await batchRun(b);return;}
  if(action==="semantic-batch-retry"&&b.done&&b.failed.length){b.tasks=b.failed.map(f=>f.task).filter(t=>!isClassified(t));b.next=0;b.saved=0;b.failed=[];b.done=false;await batchRun(b);}
}

type GeometryRecord={kit_id:string;path:string;stats:GeometryStats};
type GeometryJob={repository:string;tasks:SemanticTask[];next:number;saved:number;running:boolean;cancel:boolean;error:string;failed:{task:SemanticTask;error:string}[]};
let geometryRows:GeometryRecord[]=[],geometryJob:GeometryJob|null=null;
function indexed(t:SemanticTask){return geometryRows.some(r=>r.kit_id===t.kitId&&r.path===t.path);}
function orientationIndexed(t:SemanticTask){return geometryRows.some(r=>r.kit_id===t.kitId&&r.path===t.path&&r.stats.orientation!=null);}
function geometryPanel(kit?:AssetKit){
  const tasks=semanticTasks(kit?[kit]:(assetCatalog?.kits??[])),count=tasks.filter(indexed).length,oriented=tasks.filter(orientationIndexed).length;
  const j=geometryJob?.repository===settings.repository?geometryJob:null;
  const disabled=assetLoading||semanticBusy||Boolean(semanticBatch?.running)||Boolean(j?.running);
  let html='<section class="panel"><h3>Geometry index</h3><p>'+count+' / '+tasks.length+' previewable assets measured and saved.</p><p>'+oriented+' / '+tasks.length+' orientation analyses saved (including ambiguous results).</p><p class="muted">Loaded-scene bounds in source units, triangle and mesh counts, materials, textures and skinning. No LLM inference or thumbnail rendering required.</p><button data-action="'+(kit?"geometry-kit":"geometry-all")+'" '+(disabled||oriented===tasks.length?"disabled":"")+'>'+(kit?"Index remaining kit geometry and orientation":"Index geometry and orientation")+'</button>';
  if(j){
    html+='<progress style="width:100%" value="'+j.next+'" max="'+Math.max(1,j.tasks.length)+'"></progress><p role="status">'+j.next+' / '+j.tasks.length+' processed · '+j.saved+' saved · '+j.failed.length+' failed · '+(j.running?"Running":j.next===j.tasks.length?"Complete":"Paused")+'</p>';
    if(j.error)html+='<p class="notice error">'+escape(j.error)+'</p>';
    if(j.running)html+='<button data-action="geometry-pause" '+(j.cancel?"disabled":"")+'>Pause after current asset</button>';
    if(j.failed.length)html+='<details><summary>Failed measurements ('+j.failed.length+')</summary>'+j.failed.map(f=>'<p>'+escape(f.task.path)+' · '+escape(f.error)+'</p>').join("")+'</details>';
  }
  return html+'<p class="muted">Saved measurements survive restart. Start again to upgrade legacy measurements or retry missing assets. Ambiguous axes retain source orientation. Classifications and source files are unchanged.</p></section>';
}
async function geometryAction(action:string){
  if(action==="geometry-pause"){if(geometryJob)geometryJob.cancel=true;render();return;}
  if(geometryJob?.running||semanticBatch?.running||semanticBusy||assetLoading)return;
  const kit=selectedKit();if(action==="geometry-kit"&&!kit)return;
  const tasks=semanticTasks(action==="geometry-kit"&&kit?[kit]:(assetCatalog?.kits??[])).filter(t=>!orientationIndexed(t));
  const j:GeometryJob={repository:settings.repository,tasks,next:0,saved:0,running:true,cancel:false,error:"",failed:[]};geometryJob=j;render();
  try{
    while(j.next<j.tasks.length&&!j.cancel&&geometryJob===j&&settings.repository===j.repository){
      const task=j.tasks[j.next];let stats:GeometryStats;
      try{stats=await inspectKitGeometry(j.repository,task.kitId,task.path);}
      catch(e){j.failed.push({task,error:String(e)});j.next++;if(page==="Asset library"&&!activeAsset)render();continue;}
      if(geometryJob!==j||settings.repository!==j.repository)break;
      // Storage errors pause rather than silently skip unsaved measurements.
      const saved=await invoke<GeometryRecord>("asset_geometry_save",{repository:j.repository,kitId:task.kitId,path:task.path,stats});
      if(geometryJob!==j||settings.repository!==j.repository)break;
      geometryRows=[...geometryRows.filter(r=>r.kit_id!==saved.kit_id||r.path!==saved.path),saved];
      j.saved++;j.next++;
      if(page==="Asset library"&&!activeAsset&&(j.next%4===0||j.next===j.tasks.length))render();
      await new Promise<void>(resolve=>setTimeout(resolve,0));
    }
  }catch(e){j.error=String(e);}finally{j.running=false;if(page==="Asset library"&&settings.repository===j.repository)render();}
}
function registeredAssetPanel(){
  const current=assetRepository===settings.repository?registeredAssets:[];
  return '<section class="panel"><div class="section-head"><h2>Registered assets ('+current.length+')</h2><button data-action="refresh-asset-kits">Refresh</button></div><p class="muted">Shared library · Explicit registrations reference existing source files. License review is required before publication.</p>'+
    (assetLoading?'<p role="status">Reading asset registry…</p>':"")+(assetError?'<p role="alert" class="notice error">'+escape(assetError)+'</p>':"")+(current.length?'<div class="asset-card-grid">'+current.map(a=>'<div class="panel"><strong>'+escape(a.name)+'</strong><p>'+escape(a.category)+' · Revision '+a.revision+'</p><p class="muted">License: '+escape(a.license_status)+'</p><p class="path">'+escape(a.id)+'</p><p class="muted">'+a.paths.length+' source files</p><button data-registered-open="'+escape(a.id)+'">Inspect source</button></div>').join("")+'</div>':'<p class="muted">No registered assets. Browse an imported kit, inspect a model and register it.</p>')+'</section>';
}
async function registerSelectedAsset(){
  const kit=selectedKit(),asset=selectedAsset(),repository=settings.repository;
  if(!kit||!asset||assetLoading)return;
  assetLoading=true;assetError="";assetMessage="";render();
  try{
    const registered=await invoke<RegisteredAsset>("register_kit_asset",{repository,kitId:kit.id,paths:asset.paths,name:asset.name,category:asset.category});
    const rows=await invoke<RegisteredAsset[]>("list_registered_assets",{repository});
    if(settings.repository===repository){registeredAssets=rows;assetMessage="Registered: "+registered.name+" · shared · revision "+registered.revision;}
  }catch(e){if(settings.repository===repository)assetError=String(e);}
  finally{assetLoading=false;if(page==="Asset library")render();}
}
const assetCategories=["All assets","Architecture","Furniture","Spacecraft","Characters","Props & other"];
const assetGroupsCache=new WeakMap<AssetKit,Asset[]>();
function assetsFor(kit:AssetKit){let value=assetGroupsCache.get(kit);if(!value){value=groupAssets(kit);assetGroupsCache.set(kit,value);}return value;}
const awarePages=["Characters","Architecture","Worlds","Spacecraft","Stations","Materials"];
function assetMatchesWorkspace(a:Asset,workspace:string,kitId:string){
  const roles=semanticRows.find(r=>r.kit_id===kitId&&r.path===a.preview)?.labels.roles;
  const byWorkspace:Record<string,string[]>={Characters:["character"],Architecture:["architecture","interior","furniture","mechanical","lighting","cabling"],Worlds:["architecture","terrain","station"],Spacecraft:["engines","cockpit","sensor","propulsion_detail","hull_detail","cabling"],Stations:["station","architecture","interior","furniture","mechanical","lighting","cabling"]};
  if(roles&&byWorkspace[workspace])return roles.some(r=>byWorkspace[workspace].includes(r));
  const n=a.name.toLowerCase();
  const mechanical=/pipe|vent|clamp|computer|panel|plate|metal.?support|door|window|light|crate|rail|utility|platform|mechanical/.test(n);
  switch(workspace){
    case "Characters":return a.category==="Characters"||/armor|armour|clothing|helmet|skeleton|animation|accessory|astronaut/.test(n);
    case "Architecture":return ["Architecture","Furniture"].includes(a.category)||mechanical||/station|airlock|dock|corridor/.test(n);
    case "Worlds":return a.category==="Architecture"||/terrain|tree|pine|fir|rock|vegetation|building|settlement|ground|landscape/.test(n);
    case "Spacecraft":return ["Spacecraft","Furniture"].includes(a.category)||mechanical||/spaceship|spacecraft|fighter|freighter|shuttle|engine|thruster|cockpit|hull|wing|greeble/.test(n);
    case "Stations":return ["Architecture","Furniture"].includes(a.category)||mechanical||/station|airlock|dock|corridor/.test(n);
    case "Materials":return /material|texture|decal|asphalt|concrete|corrugated|surface/.test(n);
    default:return false;
  }
}
function workspaceAssetPanel(){
  if(!awarePages.includes(page))return "";
  const ready=assetRepository===settings.repository&&assetCatalog!==null;
  const rows=ready?assetCatalog!.kits.flatMap(kit=>assetsFor(kit).filter(a=>assetMatchesWorkspace(a,page,kit.id)).map(asset=>({kit,asset}))):[];
  const matches=rows.filter(({kit,asset})=>!search||[kit.name,asset.name,...asset.paths].join(" ").toLowerCase().includes(search.toLowerCase()));
  return '<section class="panel"><div class="section-head"><h2>Relevant shared assets ('+rows.length+')</h2><div class="actions"><button data-page="Asset library">Import / manage assets</button><button data-action="refresh-asset-kits" '+(assetLoading?"disabled":"")+'>Refresh library</button></div></div><p class="muted">Imported once, visible across relevant workspaces. Associations are inferred from names and categories; inspect before use. No publishing approval implied.</p>'+
    (assetError?'<p role="alert" class="notice error">'+escape(assetError)+'</p>':"")+
    (!ready||assetLoading?'<p class="muted">Reading shared library…</p>':"")+
    (matches.length?'<div class="asset-card-grid">'+matches.slice(0,48).map(({kit,asset})=>'<button class="asset-model-card" data-context-kit="'+escape(kit.id)+'" data-context-model="'+escape(asset.key)+'"><span class="asset-model-art"><span class="asset-placeholder">'+(asset.preview?"Preview pending":"No glTF preview")+'</span>'+(asset.preview?'<img hidden alt="" data-kit="'+escape(kit.id)+'" data-preview="'+escape(asset.preview)+'">':"")+'</span><strong>'+escape(asset.name)+'</strong><small>'+escape(kit.name)+'</small><small>'+escape(asset.category)+'</small></button>').join("")+'</div>':'<p class="muted">No relevant imported models match this view.</p>')+
    (matches.length>48?'<p class="muted">Showing 48 of '+matches.length+' matches. Filter by name or use Asset Library for full browsing.</p>':"")+'</section>';
}
function assetTabs(){return '<div class="character-library-tabs" role="group" aria-label="Asset library view"><button data-asset-tab="catalog" aria-pressed="'+(assetTab==="catalog")+'">All assets</button><button data-asset-tab="kits" aria-pressed="'+(assetTab==="kits")+'">Imported assets</button><button data-asset-tab="registered" aria-pressed="'+(assetTab==="registered")+'">Registered assets</button><button data-asset-tab="outputs" aria-pressed="'+(assetTab==="outputs")+'">Pipeline outputs</button></div>';}
function workspaceCatalogPanel(){
  const repository=settings.repository,active=activeProject(repository),status=projectAssetFeedback(repository);
  const outputs=projects(),refs=assetReferences(repository),kits=assetRepository===repository?registeredAssets:[];
  const archived=new Set([...outputs.map(o=>o.path),...refs.map(a=>a.path)].filter(path=>outputArchived(repository,path)));
  const all=buildWorkspaceCatalog(outputs,refs,kits,archived,repository).filter(row=>!row.archived);
  const categories=["All",...new Set(all.map(row=>row.category))];
  if(!categories.includes(catalogFilter))catalogFilter="All";
  const rows=all.filter(row=>catalogFilter==="All"||row.category===catalogFilter);
  return '<section class="panel"><div class="section-head"><h2>Workspace catalogue ('+all.length+')</h2><button data-action="scan">Refresh outputs</button><button data-action="refresh-asset-kits">Refresh kits</button></div>'+
    '<p class="muted">Existing worlds, generated outputs and registered kit assets · shared sources, no duplicated geometry. Select an asset to inspect it.</p>'+
    (!projectRegistryReady(repository)?'<p class="notice">Project registry unavailable · refresh before assigning assets.</p>':"")+
    (status.error?'<p role="alert" class="notice error">'+escape(status.error)+'</p>':"")+
    (status.feedback?'<p role="status" class="notice">'+escape(status.feedback)+'</p>':"")+
    (assetError?'<p role="alert" class="notice error">'+escape(assetError)+'</p>':"")+
    '<div class="asset-category-tabs">'+categories.map(c=>'<button data-catalog-filter="'+escape(c)+'" aria-pressed="'+(catalogFilter===c)+'">'+escape(c)+'</button>').join("")+'</div>'+
    '<div class="project-grid">'+rows.map(row=>{
      const output=row.path?outputs.find(p=>p.path===row.path):undefined;
      const assigned=!!active&&row.projectIds.includes(active.id);
      const open=row.source==="kit"?'<button data-registered-open="'+escape(row.id.slice(4))+'">Inspect source</button>':
        output?card(output):'<div class="panel"><strong>'+escape(row.name)+'</strong><p>Source unavailable</p></div>';
      const action=row.source==="output"&&row.available&&active?
        '<button data-catalog-assign="'+escape(row.path)+'" '+(assigned||status.pending||busy?"disabled":"")+'>'+
          (assigned?"In "+escape(active.name):"Assign to "+escape(active.name))+'</button>':"";
      return '<div class="pm-asset-card">'+(row.source==="kit"?'<div class="panel"><strong>'+escape(row.name)+'</strong><p>'+escape(row.category)+' · Revision '+row.revision+'</p>'+open+'</div>':open)+
        '<p class="muted">'+escape(row.projectNames.length?"Referenced by "+row.projectNames.join(", "):row.source==="kit"?"Shared kit asset":"Not assigned")+'</p>'+
        '<p class="muted">License: '+escape(row.license)+'</p>'+action+'</div>';
    }).join("")+'</div>'+(!rows.length?'<div class="empty">No assets in this category.</div>':"")+
    '<p class="muted">Kit assets retain their existing registration IDs. Output references use workspace-relative paths. Project-scoped vehicle and equipment designs still use their own editors.</p></section>';
}
function selectedKit(){return assetRepository===settings.repository?assetCatalog?.kits.find(k=>k.id===activeKit):undefined;}
function selectedAsset(){const kit=selectedKit();return kit?assetsFor(kit).find(a=>a.key===activeAsset):undefined;}
function assetLibraryPanel(){
  const current=assetRepository===settings.repository?assetCatalog:null;
  const kits=current?.kits||[];
  const kit=selectedKit(),asset=selectedAsset();
  const header='<div class="section-head"><h2>Imported asset kits</h2><div class="actions"><button class="primary" data-action="import-asset-zip" '+(busy||assetLoading?"disabled":"")+'>+ Import ZIP</button><button data-action="refresh-asset-kits" '+(assetLoading?"disabled":"")+'>Refresh kits</button></div></div><p class="path">'+escape(current?.path||settings.repository+"/assets/kits")+'</p>'+
    (assetLoading?'<p role="status">Reading or importing asset kits…</p>':"")+(assetError?'<p role="alert" class="notice error">'+escape(assetError)+'</p>':"")+(assetMessage?'<p role="status" class="notice">'+escape(assetMessage)+'</p>':"")+(current?.warnings||[]).map(w=>'<p class="muted">'+escape(w)+'</p>').join("");
  if(kit&&asset)return '<section class="panel">'+header+'<div class="actions"><button data-action="back-asset-grid">← Back to '+escape(kit.name)+'</button></div><h2>'+escape(asset.name)+'</h2><div class="actions"><button class="primary" data-action="register-kit-asset" '+(assetLoading?"disabled":"")+'>Register shared asset</button></div><div class="asset-inspector"><div><div class="asset-inspector-viewport"></div><p class="asset-inspector-status muted" role="status">Loading model…</p></div><aside><h3>Model inspector</h3><p class="asset-inspector-stats muted">Geometry not loaded</p><p>Category: '+escape(asset.category)+' (inferred)</p><h3>Source formats</h3>'+asset.paths.map(p=>'<p class="path">'+escape(p)+'</p>').join("")+'<h3>Licensing</h3><p class="muted">Review source license before publishing.</p>'+kit.license_files.slice(0,50).map(p=>'<p class="path">'+escape(p)+'</p>').join("")+'</aside></div>'+semanticInspector(kit,asset)+'</section>';
  if(!kit){
    const query=assetSearch.toLowerCase();
    const matching=kits.filter(k=>k.name.toLowerCase().includes(query)||k.models.some(p=>p.toLowerCase().includes(query)));
    return '<section class="panel">'+header+batchPanel()+geometryPanel()+'<p class="muted">Choose an asset kit to browse its models. Source files are kept intact.</p><input id="asset-kit-search" placeholder="Search kits and models…" aria-label="Search kits and models" value="'+escape(assetSearch)+'"><div class="asset-card-grid">'+matching.map(k=>'<button class="asset-model-card asset-kit-card" data-asset-open-kit="'+escape(k.id)+'"><span class="asset-kit-symbol">▦</span><strong>'+escape(k.name)+'</strong><small>'+assetsFor(k).length+' grouped assets · '+k.models.length+' source files</small><small>'+storageSize(k.bytes)+'</small><small>Browse kit ›</small></button>').join("")+'</div>'+(!matching.length&&!assetLoading?'<p class="muted">No matching kits. Import a ZIP to add assets.</p>':"")+'</section>';
  }
  const query=assetSearch.toLowerCase(),all=assetsFor(kit);
  const matching=all.filter(a=>(assetCategory==="All assets"||a.category===assetCategory)&&[a.name,...a.paths].some(p=>p.toLowerCase().includes(query)));
  const pages=Math.max(1,Math.ceil(matching.length/48)),p=Math.min(assetPage,pages-1);
  const cards=matching.slice(p*48,p*48+48).map(a=>'<button class="asset-model-card" data-asset-open-model="'+escape(a.key)+'"><span class="asset-model-art"><span class="asset-placeholder">'+(a.preview?"Preview pending":"No glTF preview")+'</span>'+(a.preview?'<img hidden alt="" data-kit="'+escape(kit.id)+'" data-preview="'+escape(a.preview)+'">':"")+'</span><strong title="'+escape(a.name)+'">'+escape(a.name)+'</strong><small>'+escape(a.paths.map(assetFormatLabel).join(" · "))+'</small><small>'+escape(a.category)+'</small></button>').join("");
  return '<section class="panel">'+header+'<div class="actions"><button data-action="back-asset-kits">← All kits</button></div><h2>'+escape(kit.name)+'</h2>'+batchPanel(kit)+geometryPanel(kit)+'<p class="muted">'+all.length+' grouped assets · '+kit.models.length+' model files · '+storageSize(kit.bytes)+'</p><input id="asset-kit-search" placeholder="Search models…" aria-label="Search models" value="'+escape(assetSearch)+'"><div class="asset-category-tabs">'+assetCategories.map(cat=>'<button data-asset-category="'+escape(cat)+'" aria-pressed="'+(assetCategory===cat)+'">'+escape(cat)+'</button>').join("")+'</div><p class="muted">'+matching.length+' matching assets · Categories inferred from source folders and filenames</p><div class="actions"><button data-action="retry-asset-previews">Retry failed previews</button></div><div class="asset-card-grid">'+cards+'</div><div class="actions asset-pagination"><button data-action="previous-asset-page" '+(p===0?"disabled":"")+'>Previous</button><span>Page '+(p+1)+' of '+pages+'</span><button data-action="next-asset-page" '+(p+1>=pages?"disabled":"")+'>Next</button></div><details><summary>Kit information</summary><p class="path">'+escape(current!.path+"/"+kit.id+"/content")+'</p><p>Archive: '+escape(kit.source_archive)+'</p><p>License review required.</p>'+kit.license_files.map(v=>'<p class="path">'+escape(v)+'</p>').join("")+'</details></section>';
}
async function refreshAssetLibrary(importZip=false){
  if(assetLoading)return;
  const repository=settings.repository,version=++assetEpoch;
  if(assetRepository!==repository){if(geometryJob)geometryJob.cancel=true;geometryJob=null;geometryRows=[];if(semanticBatch)semanticBatch.cancel=true;semanticBatch=null;semanticRows=[];semanticDraft=null;semanticError="";registeredAssets=[];assetCatalog=null;assetExpanded.clear();assetSearch="";activeKit="";activeAsset="";assetPage=0;}
  assetRepository=repository;assetLoading=true;assetError="";assetMessage="";if(page==="Asset library")render();
  try{
    if(importZip){const kit=await invoke<AssetKit|null>("import_asset_zip",{repository});if(version===assetEpoch&&settings.repository===repository&&kit){assetMessage="Imported or already present: "+kit.name+" · "+kit.models.length+" model files.";assetExpanded.add(kit.id);activeKit=kit.id;activeAsset="";assetTab="kits";assetSearch="";assetCategory="All assets";assetPage=0;}}
    const next=await invoke<AssetCatalog>("list_asset_kits",{repository});
    if(version===assetEpoch&&settings.repository===repository)assetCatalog=next;
    const rows=await invoke<RegisteredAsset[]>("list_registered_assets",{repository});
    if(version===assetEpoch&&settings.repository===repository)registeredAssets=rows;
    const semantic=await invoke<SemanticRecord[]>("semantic_asset_list",{repository});
    if(version===assetEpoch&&settings.repository===repository)semanticRows=semantic;
    const measured=await invoke<GeometryRecord[]>("asset_geometry_list",{repository});
    if(version===assetEpoch&&settings.repository===repository)geometryRows=measured;
  }catch(e){if(version===assetEpoch)assetError=String(e);}
  finally{if(version===assetEpoch){assetLoading=false;if((page==="Asset library"||awarePages.includes(page))&&settings.repository===repository&&!selected&&!characterEditorOpen)render();}}
}
type AtlasImport = {name:string; tiles:number; pages:number; mismatches:number};
async function importWorldAtlas(){
  if(busy||selected||page!=="Worlds")return;
  const repository=settings.repository,version=navigationVersion;
  const here=()=>repository===settings.repository&&version===navigationVersion&&page==="Worlds"&&!selected;
  busy=true;error="";message="";render();
  let imported:AtlasImport|null=null;
  try{
    imported=await invoke<AtlasImport|null>("import_world_atlas",{repository});
    if(!imported||repository!==settings.repository)return;
    const next=await invoke<Inventory>("scan_workspace",{repository});
    if(repository!==settings.repository)return;
    replaceInventory(next);
    if(here()){
      search="";
      const {name,tiles,pages,mismatches}=imported;
      message=name+" imported · "+tiles+" terrain tiles · "+pages+" scene pages. "+
        (mismatches?mismatches+" seams exceed tolerance. Inspect edges in the viewer.":"No seam mismatches above tolerance.");
    }
  }catch(e){
    if(here())error=(imported?"Imported "+imported.name+" but the library refresh failed. ":"")+String(e);
  }finally{busy=false;render();}
}
let planetZoneLevel=5;
async function importPlanet(){
  if(busy||selected||page!=="Worlds")return;
  const repository=settings.repository;
  if(!window.confirm("Import a local SpaceNova terrain directory? Its original files will remain unchanged. The new world will use cube-sphere zone level "+planetZoneLevel+"."))return;
  busy=true;error="";message="";render();
  try{
    const result=await invoke<{zone_count:number;source_tiles:number}|null>("import_planetary_world",{repository,zoneLevel:planetZoneLevel});
    if(result&&repository===settings.repository){
      replaceInventory(await invoke<Inventory>("scan_workspace",{repository}));
      message="Earth imported: "+result.source_tiles.toLocaleString()+" source tiles; "+result.zone_count.toLocaleString()+" indexed zones.";
    }
  }catch(e){error=String(e);}finally{busy=false;render();}
}
type ArchivedWorld={id:string;name:string;logical_bytes:number;exclusive_allocated_bytes:number|null;files:number};
let archiveRepository="",worldArchive:ArchivedWorld[]|null=null;
const storageSize=(bytes:number)=>bytes>=1024**3?(bytes/1024**3).toFixed(2)+" GiB":bytes>=1024**2?(bytes/1024**2).toFixed(2)+" MiB":bytes>=1024?(bytes/1024).toFixed(1)+" KiB":bytes+" B";
function worldArchivePanel(){
  if(archiveRepository!==settings.repository||worldArchive===null)return "";
  const rows=worldArchive;
  return '<section class="panel world-archive-panel"><div class="section-head"><h2>World archive ('+rows.length+')</h2><button data-action="close-world-archive">Close</button></div>'+
    '<p class="muted">Recover removed worlds or permanently delete their archived folders. Logical size includes hard links. On Unix, exclusive allocated size excludes multiply-linked files; actual freed space may differ. External reports and source assets are not included.</p>'+
    (rows.length?'<div class="actions"><button class="character-card-delete" data-action="purge-world-archive" '+(busy?"disabled":"")+'>Permanently delete all '+rows.length+' archived worlds</button></div>': '<p>No archived worlds.</p>')+
    rows.map(w=>'<div class="world-archive-row"><div><strong>'+escape(w.name)+'</strong><small class="muted">'+escape(w.id)+' · '+w.files.toLocaleString()+' files · '+storageSize(w.logical_bytes)+' logical'+(w.exclusive_allocated_bytes===null?' · reclaimable space unknown':' · '+storageSize(w.exclusive_allocated_bytes)+' exclusively allocated')+'</small></div><div class="actions"><button data-world-restore="'+escape(w.id)+'" '+(busy?"disabled":"")+'>Restore</button><button class="character-card-delete" data-world-purge="'+escape(w.id)+'" '+(busy?"disabled":"")+'>Delete permanently</button></div></div>').join("")+'</section>';
}
let starting = true;
type CharacterDesign={name:string;positive_prompt:string;negative_prompt:string;generation:ImageGeneration};
let characterDesign:CharacterDesign|null=null;
let characterRepository="",characterSaved=false,characterDirty=false,characterEditorOpen=false;
let characterSettingsFeedback="",returnToCharacterSettings=false;
let navigationVersion=0,completionAttempted:CharacterDesign|null=null;
type CharacterFilter="all"|"drafts"|"generated";
let characterFilter:CharacterFilter="all";
const isDraft=(p:Project)=>p.kind==="Characters"&&p.evidence==="character_design.json";
function characterMatches(p:Project,filter:CharacterFilter){
  return p.kind==="Characters"&&(filter==="all"||(filter==="drafts"?isDraft(p):!isDraft(p)));
}
function characterTabs(){
  const all=projects().filter(p=>p.kind==="Characters");
  const tabs:[CharacterFilter,string][]=[["all","All characters"],["drafts","Drafts"],["generated","Generated"]];
  return '<div class="character-library-tabs" role="group" aria-label="Character library">'+tabs.map(([id,label])=>'<button type="button" data-character-filter="'+id+'" aria-pressed="'+String(characterFilter===id)+'">'+label+' <span>'+all.filter(p=>characterMatches(p,id)).length+'</span></button>').join("")+'</div>';
}
let anatomyGuide=true;
function beginCharacter(){
  if(characterDirty&&characterRepository===settings.repository&& !window.confirm("Discard the unsaved character design?"))return;
  anatomyGuide=true;
  characterDesign={name:"",positive_prompt:"",negative_prompt:"",generation:{...settings.image_generation}};
  characterRepository=settings.repository;characterSaved=false;characterDirty=false;characterEditorOpen=true;characterSettingsFeedback="";
  page="Characters";error="";message="";render();
}
function characterEditor(){
  if(!characterDesign)return "";
  const d=characterDesign,g=d.generation,locked=characterSaved&&jobLocked(d.name);
  const field=(name:string,label:string,value:string)=>`<label for="${name}">${label}<textarea id="${name}" name="${name}" maxlength="16000" ${locked?"readonly":""} ${name==="positive_prompt"?"required":""} rows="8">${escape(value)}</textarea></label>`;
  return `<div class="section-head"><h1>${characterSaved?"Character design":"Create New Character"}</h1><div class="character-library-links"><button data-action="show-character-drafts" ${busy?"disabled":""}>Browse drafts</button><button data-action="close-character-design" ${busy?"disabled":""}>Back to Characters</button></div></div>
    <p class="lead">Describe one character. Review the front, left, back and right views before reconstruction and again before applying HD textures.</p>
    <form id="character-design-form" class="character-design-form">
      <section class="panel character-design-fields">
        <label for="character-name">Character name<input id="character-name" name="name" required pattern="[A-Za-z0-9_\\-]+" maxlength="80" placeholder="e.g. pilot_v1" value="${escape(d.name)}" ${characterSaved?"readonly":""}></label>
        ${characterSaved?"":`<div class="anatomy-guide">
          <label><input type="checkbox" id="anatomy-guide" ${anatomyGuide?"checked":""}> Add anatomy and pose guidance when saving</label>
          <details><summary>See the instructions for the reference image</summary>
          <p>${escape(positiveGuide)}</p><strong>Added to the negative prompt</strong><p>${escape(negativeGuide)}</p></details>
        </div>`}
        ${field("positive_prompt","Positive prompt — describe the character",d.positive_prompt)}
        ${field("negative_prompt","Negative prompt — what to avoid",d.negative_prompt)}
        <div class="actions"><button type="submit" class="primary" ${busy||locked?"disabled":""}>${characterSaved?"Save design":"Save draft"}</button><button type="button" data-action="image-generation-settings">Generation settings</button></div>
        <p class="muted">${characterSaved?'Saved in <span class="path">'+escape("outputs/"+d.name+"/character_design.json")+'</span>. Open it again in Characters / Drafts.':"Save draft to make this design available in Characters / Drafts."} Generation uses the saved design. Once started, prompts and settings are locked to protect completed checkpoints.</p>
      </section>
      <section class="panel character-preview-panel"><h2>Reference preview</h2><div id="character-job-preview" class="character-preview-empty">No reference generated</div><div id="character-image-options"></div>
        <h3>Generation settings snapshot</h3>
        <div class="character-generation-summary">
        ${[["Resolution",g.width+" × "+g.height],["Sampling steps",g.steps],["CFG scale",g.cfg_scale],["Seed",g.seed],["Preview mode",g.preview_mode],["Preview interval",g.preview_interval]].map(([k,v])=>`<div><small>${escape(k)}</small><strong>${escape(v)}</strong></div>`).join("")}
        </div><button type="button" data-action="apply-generation-defaults" ${busy||locked?"disabled":""}>Apply saved generation settings</button>
        ${!locked&&(g.width<512||g.height<768||g.steps<16)?'<button type="button" data-action="portrait-detail">Use at least 512 × 768 and 16 steps for this draft</button>':""}
        <p class="character-settings-feedback" role="status">${escape(characterSettingsFeedback)}</p>
        <p class="muted">Copies the saved settings above into this design without starting generation. Save the draft to persist any changes.</p>
      </section>
      <div id="character-turnaround-review">${turnaroundReview(d.name)}</div>
      <div id="character-pipeline-panel">${pipelinePanel(d.name,characterSaved,characterDirty)}</div>
      <div id="character-qa-panel">${qaPanel(d.name,characterSaved&&!!jobFor(d.name)?.completed.length)}</div>
    </form>`;
}
let creatorOpen=false;
let unmountEditor:(()=>void)|null=null;
const previewCache=new Map<string,string|null>();
const previewPending=new Set<string>();
let previewEpoch=0, previewObserver:IntersectionObserver|null=null;
let message = "";
let error = "";
const escape = (value: unknown): string => String(value ?? "").replace(/[&<>"']/g, char =>
  ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"} as Record<string,string>)[char]);
const symbol = (kind: string) => ({Characters:"♙",Architecture:"▥",Worlds:"◎",Exports:"⇧"} as Record<string,string>)[kind] || "▤";
const label = pageLabel;
const groupDescriptions:Record<string,string>={Create:"Choose what you want to create.",Vehicles:"Choose a vehicle designer. Spacecraft is available now; other vehicle workflows can be added here.",Structures:"Create buildings, bases, stations and modular structures.",Library:"Manage the reusable assets and materials used across designers.",Export:"Review exported content and optional publishing destinations.",System:"Configure AI models, jobs, hardware and Studio settings."};
function workspaceGroupView(){
  const group=[...groups,...designerGroups].find(g=>g.id===page);
  if(!group||!group.children.length)return null;
  return `<h1>${escape(group.id)}</h1><p class="lead">${escape(groupDescriptions[group.id]||"")}</p><div class="quick-grid workspace-tools">${group.children.map(c=>`<button data-page="${c.id}"><span class="quick-icon">${c.icon}</span><span><strong>${escape(label(c.id))}</strong><small>${escape(c.detail)}</small></span><span aria-hidden="true">›</span></button>`).join("")}</div>`;
}
const projects = () => inventory?.projects || [];
const webgl = (() => {
  try {
    const gl = document.createElement("canvas").getContext("webgl2");
    if (!gl) return "WebGL2 unavailable";
    gl.getExtension("WEBGL_lose_context")?.loseContext();
    return "WebGL2 context available";
  } catch { return "WebGL2 unavailable"; }
})();
function leaveEditor(){creatorOpen=false;unmountEditor?.();unmountEditor=null;selected=null;}
function navigate(next: Page) { closeWorldImport(); if(next==="Projects")projectManagerList(); navigationVersion++;leaveEditor();resetQa();characterEditorOpen=false;returnToCharacterSettings=false;page = next; search = ""; render(); if(next==="Asset library"||awarePages.includes(next))void refreshAssetLibrary(); if(next==="Spacecraft")void loadSpacecraft(settings.repository,activeProject(settings.repository)?.id??"",()=>{if(page==="Spacecraft"&&!selected)render();}); if(next==="Industrial Equipment")void loadIndustrial(settings.repository,activeProject(settings.repository)?.id??"",()=>{if(page==="Industrial Equipment"&&!selected)render();}); if(next==="Publishing Sources")void openPublishingSources(()=>{if(page==="Publishing Sources")render();}); if(next==="Model Hub")openModelHub(settings.repository,render); if(next==="Settings")openSystemSettings(()=>{if(page==="Settings")render();},settings.repository); }
const previewFailures=new Map<string,string>();
function art(p:Project){
  if(isDraft(p))return '<span class="project-art draft-art"><span aria-hidden="true">▤</span><small>Draft</small><span class="preview-state">Not generated</span></span>';
  const preview=previewCache.get(p.path),generated=preview?.startsWith("data:image/png;base64,");
  const status=preview?(generated?"Generated preview":"Project image"):previewCache.has(p.path)?"Preview unavailable":"Loading preview";
  return '<span class="project-art '+escape(p.kind.toLowerCase())+(preview?' has-preview':'')+'" data-preview-project="'+escape(p.path)+'" title="'+escape(previewFailures.get(p.path)||status)+'">'+
    (preview?'<img alt="" src="'+escape(preview)+'">':'<span>'+symbol(p.kind)+'</span>')+'<small>'+escape(p.kind)+'</small><span class="preview-state">'+escape(status)+'</span></span>';
}
let previewQueue:{path:string;epoch:number}[]=[];
let previewWorkers=0;
function paintPreview(path:string,data:string|null){
  for(const element of document.querySelectorAll<HTMLElement>("[data-preview-project]")){
    if(element.dataset.previewProject!==path)continue;
    if(data){
      const img=document.createElement("img");img.alt="";img.src=data;
      element.querySelector(":scope > span:not(.preview-state)")?.remove();
      element.querySelector("img")?.remove();
      element.prepend(img);element.classList.add("has-preview");
    }
    const status=data?(data.startsWith("data:image/png;base64,")?"Generated preview":"Project image"):"Preview unavailable";
    const label=element.querySelector(".preview-state");
    if(label)label.textContent=status;
    element.title=previewFailures.get(path)||status;
  }
}
function runPreviewQueue(){
  while(previewWorkers<2&&previewQueue.length){
    const item=previewQueue.shift()!;
    if(item.epoch!==previewEpoch||previewCache.has(item.path)){previewPending.delete(item.path);continue;}
    if(!Array.from(document.querySelectorAll<HTMLElement>("[data-preview-project]")).some(el=>el.dataset.previewProject===item.path)){
      previewPending.delete(item.path);continue;
    }
    previewWorkers++;
    void (async()=>{
      try{
        const raw=await invoke<string|null>("project_thumbnail",{project:item.path});
        const data=raw&&/^data:image\/(jpeg|png);base64,/.test(raw)?raw:null;
        if(item.epoch===previewEpoch){
          previewCache.set(item.path,data);paintPreview(item.path,data);
        }
      }catch(e){
        if(item.epoch===previewEpoch){previewFailures.set(item.path,String(e));previewCache.set(item.path,null);paintPreview(item.path,null);}
      }finally{
        previewPending.delete(item.path);previewWorkers--;runPreviewQueue();
        if(item.epoch!==previewEpoch)hydratePreviews();
      }
    })();
  }
}
function hydratePreviews(){
  previewObserver?.disconnect();
  const observer=new IntersectionObserver(entries=>{
    for(const entry of entries){
      if(!entry.isIntersecting)continue;
      observer.unobserve(entry.target);
      const path=(entry.target as HTMLElement).dataset.previewProject;
      if(!path||previewPending.has(path)||previewCache.has(path))continue;
      previewPending.add(path);previewQueue.push({path,epoch:previewEpoch});
    }
    runPreviewQueue();
  },{rootMargin:"100px"});
  previewObserver=observer;
  for(const el of document.querySelectorAll<HTMLElement>("[data-preview-project]")){
    if(!previewCache.has(el.dataset.previewProject||""))observer.observe(el);
  }
}
function card(p: Project) {
  const date = p.modified ? new Date(p.modified*1000).toLocaleDateString() : "Unknown";
  const preview=`<button class="project-card${isDraft(p)?" character-draft-card":""}" data-project="${escape(p.path)}">
    ${art(p)}
    <span class="project-info"><strong>${escape(p.name)}</strong><span>${isDraft(p)?"Saved design · Open draft":p.character_complete?"Rigged character · Open 3D scene":p.has_design?escape(p.detail)+" · Open pipeline":escape(p.detail)}</span><small>${escape(date)}</small></span>
  </button>`;
  if(p.kind==="Worlds"&&page==="Worlds"){
    return '<div class="character-card-shell">'+preview+
      '<button type="button" class="character-card-menu-toggle" data-character-menu aria-label="Options for '+escape(p.name)+'" aria-expanded="false" '+(busy?"disabled":"")+'>⋮</button>'+
      '<div class="character-card-menu" hidden>'+
      '<button type="button" data-project="'+escape(p.path)+'">Open world</button>'+
      '<button type="button" data-world-info="'+escape(p.path)+'">Project information</button>'+
      '<button type="button" class="character-card-delete" data-world-archive="'+escape(p.path)+'" '+(busy?"disabled":"")+'>Delete world (recoverable)</button>'+
      '</div></div>';
  }
  if(p.kind!=="Characters"||page!=="Characters")return preview;
  return '<div class="character-card-shell">'+preview+
    '<button type="button" class="character-card-menu-toggle" data-character-menu aria-label="Options for '+escape(p.name)+'" aria-expanded="false" '+(busy?"disabled":"")+'>⋮</button>'+
    '<div class="character-card-menu" hidden>'+
      '<button type="button" data-character-action="regenerate" data-character-name="'+escape(p.name)+'" '+(!p.has_design||busy?'disabled title="A saved design is required"':'')+'>↻ Regenerate</button>'+
      '<button type="button" class="character-card-delete" data-character-action="delete" data-character-name="'+escape(p.name)+'" '+(busy?"disabled":"")+'>Delete</button>'+
    '</div></div>';
}
function cards(rows: Project[],emptyMessage="No matching local projects. Check your repository path or generate an output with an existing pipeline.") {
  return rows.length ? `<div class="project-grid">${rows.map(card).join("")}</div>` :
    '<div class="empty">'+escape(emptyMessage)+'</div>';
}
function settingsForm() {
  return `<section class="panel settings-panel"><h2>Workspace location</h2>
    <p>Installed Studio creates a local workspace automatically. Developers can optionally use an existing AI3D checkout.</p>
    <form id="settings-form"><label for="repository">Absolute directory path</label>
    <input id="repository" name="repository" value="${escape(settings.repository)}" placeholder="/home/your-user/ai3d" required>
    <button type="submit" class="primary" ${busy?"disabled":""}>Save and scan</button></form><button data-action="initialize-workspace" ${busy?"disabled":""}>Retry automatic workspace setup</button><button data-action="use-managed-workspace" ${busy?"disabled":""}>Use bundled workspace</button></section>`;
}
function home() {
  const active=activeProject(settings.repository), count=projectCount(settings.repository);
  return '<div class="eyebrow">YOUR DEVELOPMENT ENVIRONMENT</div><h1>Welcome to AI3D Studio.</h1><p class="lead">Create, reconstruct and export game worlds.</p>'+
    '<section class="panel"><h2>Game projects</h2><p>'+ (active?'Active project: <strong>'+escape(active.name)+'</strong>':'No active project')+'</p><p class="muted">'+(count===null?"Project registry not loaded":count+" registered game projects")+'</p><div class="actions"><button class="primary" data-page="Projects">Manage projects</button><button data-action="scan">Refresh inventory</button></div></section>'+
    '<h2>Workspaces</h2><div class="quick-grid">'+(["Create","Library","Export","System"] as const).map(k=>'<button data-page="'+k+'"><span class="quick-icon">'+(groups.find(g=>g.id===k)?.icon||"▤")+'</span><span><strong>'+label(k)+'</strong><small>'+escape(groupDescriptions[k])+'</small></span><span>›</span></button>').join("")+'</div>';
}
function content() {
  if(creatorOpen) return '<section data-creator></section>';
  if(selected)return `<section class="project-editor" data-editor-root="${escape(selected.path)}"></section>`;
  if (page==="Characters"&&characterEditorOpen&&characterRepository===settings.repository) return characterEditor();
  if (page==="Worlds"&&worldImportOpen()) return renderWorldImport();
  if (page==="Home") return home();
  const category=workspaceGroupView();if(category!==null)return category;
  if(page==="Spacecraft")return spacecraftView(settings.repository,activeProject(settings.repository)?.id??"",workspaceAssetPanel);
  if(page==="Industrial Equipment")return industrialView(settings.repository,activeProject(settings.repository)?.id??"");
  if (page==="Projects") return renderProjectManager(settings.repository,inventory?.projects??null,path=>{const output=projects().find(p=>p.path===path);return output?card(output):"";});
  if (page==="Model Hub") return renderModelHub();
  if (page==="Publishing Sources") return renderPublishingSources();
  if (page==="Settings") return (returnToCharacterSettings&&characterDesign&&characterRepository===settings.repository?'<div class="actions"><button data-action="return-character-settings">← Return to character design</button></div>':"")+renderSystemSettings(`${settingsForm()}<section class="panel"><h2>Renderer</h2><p>${escape(webgl)}. This is a context check, not a performance benchmark.</p><p class="muted">Project renderers open in the central Studio workspace.</p></section>`,settings.performance,settings.image_generation);
  if (page==="Job manager") return '<div id="jobs-panel">'+jobsPanel()+'</div>';
  if(page==="Asset library"&&assetTab==="catalog")return '<h1>Asset Library</h1>'+assetTabs()+workspaceCatalogPanel();
  if(page==="Asset library"&&assetTab==="registered")return `<h1>Asset Library</h1>${assetTabs()}${registeredAssetPanel()}`;
  if(page==="Asset library"&&assetTab==="kits")return `<h1>Asset Library</h1>${assetTabs()}${assetLibraryPanel()}`;
  const rows = projects().filter(p=>!outputArchived(settings.repository,p.path)).filter(p=>(page==="Asset library"||(page==="Characters"?characterMatches(p,characterFilter):p.kind===page))
    && (!search||[p.name,p.detail,p.path].join(" ").toLowerCase().includes(search.toLowerCase())));
  const emptyMessage=page==="Characters"&&characterFilter==="drafts"?(search?"No saved drafts match this filter.":"No saved character drafts in this workspace. Click Create New, enter a name and positive prompt, then Save draft."):undefined;
  return `<h1>${escape(label(page))}</h1><p class="lead">${escape(descriptions[page]||"Browse recognized local pipeline outputs.")}</p><p class="muted">Workspace-wide outputs · project assignment is managed in Projects.</p>
    ${page==="Asset library"?assetTabs():""}
    <div class="actions"><input id="search" aria-label="Filter outputs" placeholder="Filter outputs…" value="${escape(search)}"><button data-action="scan" ${busy?"disabled":""}>Refresh</button>${page==="Characters"?'<button class="primary" data-action="new-character">+ Create New</button><button data-action="open-creator">Character creator</button><button data-action="image-generation-settings">Generation settings</button>'+ (characterDesign&&characterDirty&&characterRepository===settings.repository?'<button data-action="resume-character-design">Continue unsaved design</button>':""):""}</div>
    ${page==="Characters"?characterTabs():page==="Worlds"?'<div class="actions"><button class="primary" data-action="import-planet" '+(busy?"disabled":"")+'>+ Import planet</button><button data-action="open-world-import" '+(busy?"disabled":"")+'>+ Import World</button><label>Zone level <select id="planet-zone-level" '+(busy?"disabled":"")+'>'+[5,6,7,8,9,10].map(l=>'<option value="'+l+'" '+(l===planetZoneLevel?"selected":"")+'>L'+l+' · '+(6*4**l).toLocaleString()+' zones</option>').join("")+'</select></label><button data-action="import-world-atlas" '+(busy?"disabled":"")+'>+ Import terrain atlas</button><button data-action="archive-worlds" '+(busy||!rows.length?"disabled":"")+'>Delete displayed worlds (recoverable)</button><button data-action="show-world-archive" '+(busy?"disabled":"")+'>World archive</button></div><p class="muted">Choose an AI3D atlas JSON to copy its terrain tiles and adjacent scene pages. Original files stay in place. Deleted worlds move into a local archive. Shared inputs and reports are kept; disk space is not freed until permanent deletion.</p>':""}
    <p class="muted">${rows.length} matching ${page==="Characters"?(characterFilter==="drafts"?(rows.length===1?"draft":"drafts"):(rows.length===1?"character":"characters")):"output"+(rows.length===1?"":"s")}</p>${cards(rows,emptyMessage)}${workspaceAssetPanel()}${page==="Worlds"?worldArchivePanel():""}`;
}
let cleanupSpacecraftPreview:(()=>void)|null=null;
let cleanupIndustrialPreview:(()=>void)|null=null;
function render() {
  cleanupSpacecraftPreview?.();cleanupSpacecraftPreview=null;
  cleanupIndustrialPreview?.();cleanupIndustrialPreview=null;
  // The editor owns its viewport lifecycle. Do not tear it down because
  // a preview, hardware probe or unrelated async operation finishes.
  if(creatorOpen&&app.querySelector("[data-creator]"))return;
  if(selected&&app.querySelector<HTMLElement>("[data-editor-root]")?.dataset.editorRoot===selected.path)return;
  assetInspectorCleanup?.();assetInspectorCleanup=null;stopAssetThumbnails();
  app.innerHTML = `<div class="shell"><aside class="sidebar">
    <div class="brand"><span class="brand-mark">◇</span><div><strong>AI3D Studio</strong><small>DEVELOPMENT BUILD · 0.1</small></div></div>
    <div class="nav-label">WORKSPACES</div>
    <nav aria-label="Primary navigation">${groups.map(g=>`<button data-page="${g.id}" class="${groupFor(page)===g.id?"active":""}" ${page===g.id?'aria-current="page"':groupFor(page)===g.id?'aria-current="location"':""}><span class="nav-icon">${g.icon}</span>${g.id}</button>`).join("")}</nav>
    <div class="sidebar-bottom"><small>Active project</small><strong class="pm-active-name">${escape(activeProject(settings.repository)?.name||"None selected")}</strong><small>Local workspace</small><span class="path">${escape(settings.repository||"No checkout selected")}</span></div>
    </aside><div class="main"><header><span>Workspace <span class="muted">/</span> ${escape(activeProject(settings.repository)?.name||"No active project")} <span class="muted">/</span> ${pageTrail(page).map(p=>escape(label(p))).join(" / ")}${selected?` / ${escape(selected.name)}`:""}</span><span class="muted">${busy?"Scanning…":"Local mode"}</span></header>
    <main class="${selected||creatorOpen?"editor-main":""}">${selected||creatorOpen?"":error?`<div role="alert" class="notice error">${escape(error)} <button data-page="Settings">Settings</button></div>`:""}
    ${!creatorOpen&&!selected&&message?`<div role="status" class="notice">${escape(message)}</div>`:""}
    ${selected||creatorOpen?"":(inventory?.warnings||[]).map(w=>`<div class="notice">${escape(w)}</div>`).join("")}
    ${!creatorOpen&&!selected&&parentFor(page)!==page?`<div class="workspace-return"><button data-page="${parentFor(page)}">← ${escape(label(parentFor(page)))}</button></div>`:""}
    ${content()}</main><footer><span>${escape(webgl)}</span><span>PM-001 · Project manager</span></footer></div></div>`;
  if(creatorOpen){
    previewObserver?.disconnect();
    const host=app.querySelector<HTMLElement>("[data-creator]")!;
    host.textContent="Opening character creator…";
    void import("./characters/editor").then(({mountCreator})=>{
      if(host.isConnected && creatorOpen)unmountEditor=mountCreator(host);
    }).catch(()=>{
      if(host.isConnected)host.textContent="Could not open the character creator. Reopen Characters to retry.";
    });
    return;
  }
  if(selected){
    previewObserver?.disconnect();
    const p=selected;
    unmountEditor=mountProjectEditor(app.querySelector<HTMLElement>("[data-editor-root]")!,p,()=>{previewCache.delete(p.path);previewFailures.delete(p.path);p.has_preview=true;});
    return;
  }
  const scHost=app.querySelector<HTMLElement>("[data-sc-preview]");if(scHost)cleanupSpacecraftPreview=mountSpacecraftPreview(scHost,settings.repository,()=>{if(page==="Spacecraft"&&!selected)render();});
  const industrialHost=app.querySelector<HTMLElement>("[data-industrial-preview]");if(industrialHost)cleanupIndustrialPreview=mountIndustrialPreview(industrialHost,settings.repository,activeProject(settings.repository)?.id??"");
  hydratePreviews();
  if(page==="Asset library"&&assetTab==="kits"){const kit=selectedKit(),asset=selectedAsset(),host=app.querySelector<HTMLElement>(".asset-inspector");if(kit&&asset&&host)assetInspectorCleanup=mountAssetInspector(host,settings.repository,kit,asset);else hydrateAssetThumbnails(app,settings.repository);}else if(awarePages.includes(page))hydrateAssetThumbnails(app,settings.repository);
  const kitInput=document.querySelector<HTMLInputElement>("#asset-kit-search");
  if(kitInput)kitInput.oninput=()=>{const pos=kitInput.selectionStart;assetSearch=kitInput.value;assetPage=0;render();const next=document.querySelector<HTMLInputElement>("#asset-kit-search");next?.focus();next?.setSelectionRange(pos,pos);};
  if(page==="Worlds"&&worldImportOpen())bindWorldImport(app);
  const input = document.querySelector<HTMLInputElement>("#search");
  if (input) input.oninput = () => {
    const pos = input.selectionStart; search = input.value; render();
    const next=document.querySelector<HTMLInputElement>("#search");next?.focus();next?.setSelectionRange(pos,pos);
  };
}
function replaceInventory(next:Inventory){
  inventory=next;
  previewEpoch++;previewCache.clear();previewFailures.clear();
  for(const job of previewQueue)previewPending.delete(job.path);previewQueue=[];
}
async function showProject(p:Project){
  if(p.kind==="Characters"){page="Characters";characterFilter="all";search="";}
  characterEditorOpen=false;returnToCharacterSettings=false;selected=p;error="";message="";render();
  const repository=settings.repository;
  try{
    const saved=await invoke<Settings>("save_settings",{settings:{...settings,last_project:p.path}});
    if(settings.repository===repository&&selected===p)settings=saved;
  }catch(e){console.warn("Could not save recent project",e);}
}
// Refresh discovery before routing. A job can finish after the library was
// last scanned. Keep an unfinished job resumable even if it has a rig file.
async function openCharacter(name:string, intent:"route"|"inspect"|"completed"="route"){
  if(busy||selected)return;
  const repository=settings.repository,version=navigationVersion,origin=page;
  const originalDesign=characterDesign;
  if(intent==="route"&&characterDirty&&characterRepository===repository&&!window.confirm("Discard the unsaved character design?"))return;
  const stillHere=()=>settings.repository===repository&&navigationVersion===version&&page===origin&&!selected
      &&(intent==="route"||(characterEditorOpen&&characterDesign===originalDesign));
  busy=true;error="";render();
  try{
    const next=await invoke<Inventory>("scan_workspace",{repository});
    if(!stillHere())return;
    replaceInventory(next);
    const p=projects().find(p=>p.kind==="Characters"&&p.name===name);
    if(!p)throw Error("Character is no longer present in this workspace.");
    if(intent==="completed"&&!p.character_complete)throw Error("Generation completed, but the final rig or report checkpoint is missing. Inspect the available assets or check the job log.");
    if(p.character_complete||(!p.has_design&&p.evidence!=="character_design.json")||(intent==="inspect"&&p.evidence!=="character_design.json")){
      if(intent==="route"&&characterDirty&&characterRepository===repository){characterDesign=null;characterDirty=false;characterSaved=false;}
      busy=false;void showProject(p);return;
    }
    if(intent==="inspect")throw Error("No generated assets are available yet.");
    const draft=await invoke<CharacterDesign>("load_character_design",{repository,name});
    if(!stillHere())return;
    characterDesign=draft;characterRepository=repository;characterSaved=true;characterDirty=false;
    characterEditorOpen=true;characterSettingsFeedback="";completionAttempted=null;page="Characters";error="";message="";
  }catch(e){if(stillHere())error=String(e);}
  finally{busy=false;render();}
}
function closeCharacterMenus(except?:HTMLElement){
  for(const shell of app.querySelectorAll<HTMLElement>(".character-card-shell")){
    if(shell===except)continue;
    const menu=shell.querySelector<HTMLElement>(".character-card-menu");
    const toggle=shell.querySelector<HTMLElement>("[data-character-menu]");
    if(menu)menu.hidden=true;
    toggle?.setAttribute("aria-expanded","false");
  }
}
async function characterLibraryAction(name:string,action:string){
  if(busy||selected||page!=="Characters"||characterEditorOpen)return;
  const p=projects().find(p=>p.kind==="Characters"&&p.name===name);
  if(!p||!["regenerate","delete"].includes(action))return;
  if(action==="regenerate"&&!p.has_design)return;
  const confirmation=action==="delete"
    ?'Delete "'+name+'" from the character library? Its files will be moved to a recoverable local archive.'
    :'Regenerate "'+name+'" as a new version using its saved prompts and settings? The original stays intact. A fresh pipeline will start on supported systems.';
  if(!window.confirm(confirmation))return;
  if(action==="regenerate"&&characterDirty&&characterRepository===settings.repository&&!window.confirm("Discard the unsaved character design?"))return;
  const repository=settings.repository,version=navigationVersion;
  const stillHere=()=>repository===settings.repository&&version===navigationVersion&&page==="Characters"&&!selected;
  busy=true;error="";message="";render();
  try{
    const result=await invoke<{archive?:string;design?:CharacterDesign}>("character_library_action",{name,action});
    if(repository!==settings.repository)return;
    // Clear cached job/thumbnail state after the native filesystem mutation.
    resetJobView();
    if(action==="delete"&&characterRepository===repository&&characterDesign?.name===name){
      characterDesign=null;characterSaved=false;characterDirty=false;characterEditorOpen=false;completionAttempted=null;
    }
    const next=await invoke<Inventory>("scan_workspace",{repository});
    if(repository!==settings.repository)return;
    replaceInventory(next);
    if(!stillHere())return;
    if(action==="delete"){
      message="Character removed from library. Archived at "+(result.archive||"outputs/.studio/character-archive");
    }else if(result.design){
      characterDesign=result.design;characterRepository=repository;characterSaved=true;characterDirty=false;
      characterEditorOpen=true;characterSettingsFeedback="";completionAttempted=null;characterFilter="all";search="";
      message="New character version created. The original is unchanged.";
      // Wait for a fresh native snapshot before requesting a GPU job.
      // Keep the form busy until its initial status is known.
      render();
      await pollJobs(result.design.name,refreshJobPanels);
      if(stillHere()&&characterEditorOpen&&characterDesign===result.design){
        if(jobLaunchAvailable(result.design.name)){
          setJobMode("automatic");
          busy=false;
          await runJob(result.design.name,refreshJobPanels);
        }else{
          message="New version saved. Open its pipeline to start generation when the runtime is available.";
        }
      }
    }else{throw Error("Regeneration did not return a new saved design.");}
  }catch(e){if(stillHere())error=String(e);}
  finally{busy=false;render();}
}
async function refreshWorldArchive(){
  if(busy||selected||page!=="Worlds")return;
  const repository=settings.repository;
  busy=true;error="";message="";archiveRepository=repository;worldArchive=null;render();
  try{
    const rows=await invoke<ArchivedWorld[]>("list_archived_worlds",{repository});
    if(repository===settings.repository){archiveRepository=repository;worldArchive=rows;}
  }catch(e){if(repository===settings.repository)error=String(e);}
  finally{busy=false;render();}
}
async function changeArchivedWorlds(rows:ArchivedWorld[],action:"restore"|"purge"){
  if(busy||selected||page!=="Worlds"||archiveRepository!==settings.repository||!rows.length)return;
  const repository=settings.repository;
  const names=rows.map(w=>w.name+" ("+w.id+")").join("\n");
  if(action==="purge"){
    if(window.prompt("Permanently delete "+rows.length+" archived world(s)? This cannot be undone. External reports and original game data are not removed.\n\n"+names+"\n\nType DELETE to confirm.")!=="DELETE")return;
  }else if(!window.confirm("Restore "+names+" to the active Worlds library? Existing folders are never intentionally overwritten."))return;
  busy=true;error="";message="";render();
  let completed=0,fail="";
  try{
    for(const w of rows){
      if(repository!==settings.repository)throw Error("Workspace changed; stopped.");
      await invoke("archived_world_action",{repository,id:w.id,action,confirmation:action==="purge"?"DELETE":"RESTORE"});
      completed++;
    }
  }catch(e){fail=String(e);}
  try{
    if(repository===settings.repository){
      worldArchive=null;
      const next=await invoke<Inventory>("scan_workspace",{repository});
      if(repository===settings.repository)replaceInventory(next);
      const archives=await invoke<ArchivedWorld[]>("list_archived_worlds",{repository});
      if(repository===settings.repository){archiveRepository=repository;worldArchive=archives;}
    }
  }catch(e){fail+=(fail?" / ":"")+String(e);}
  finally{
    if(repository===settings.repository){
      message=completed+" of "+rows.length+" archived world(s) "+(action==="purge"?"permanently removed.":"restored.");
      if(fail)error=fail;
    }
    busy=false;render();
  }
}
async function archiveWorlds(worlds:Project[]){
  if(busy||selected||page!=="Worlds"||!worlds.length)return;
  const repository=settings.repository,version=navigationVersion;
  const names=worlds.map(p=>p.name).join("\n");
  if(!window.confirm("Remove "+worlds.length+" world(s) from the library?\n\n"+names+"\n\nThe selected world folders will move to a recoverable local archive. Shared inputs, inspection reports and original game files will not be deleted. Disk space will not be freed."))return;
  busy=true;error="";message="";render();
  let completed=0,lastArchive="",failure="";
  try{
    for(const world of worlds){
      if(repository!==settings.repository)throw Error("Workspace changed; operation stopped.");
      lastArchive=await invoke<string>("archive_world_project",{repository,project:world.path,confirmed:true});
      completed++;
      if(settings.last_project===world.path)settings.last_project=null;
    }
  }catch(e){failure=String(e);}
  try{
    if(repository===settings.repository){
      replaceInventory(await invoke<Inventory>("scan_workspace",{repository}));
      if(worldArchive!==null&&archiveRepository===repository){worldArchive=null;worldArchive=await invoke<ArchivedWorld[]>("list_archived_worlds",{repository});}
      if(version===navigationVersion&&page==="Worlds"&&!selected){
        if(completed)message=completed+" world(s) removed from library. Latest archive: "+lastArchive;
        if(failure)error="Stopped after "+completed+" of "+worlds.length+": "+failure;
      }
    }
  }catch(e){
    if(repository===settings.repository){
      inventory=null;
      error="Archived "+completed+" of "+worlds.length+". Refresh inventory: "+String(e)+(failure?" / "+failure:"");
    }
  }finally{busy=false;render();}
}
async function scan() {
  if (busy||selected) return;
  busy=true;error="";message="";render();
  try {
    await refreshProjectManager(settings.repository);
    replaceInventory(await invoke<Inventory>("scan_workspace",{repository:settings.repository}));
    selected=projects().find(p=>p.path===selected?.path)||null;
  } catch(e) { inventory=null;selected=null;error=String(e); }
  finally {busy=false;render();}
}
app.addEventListener("click",async event=>{
  const target=(event.target as Element).closest<HTMLElement>("button");if(!target)return;
  if(starting)return;
  if(target.dataset.industrialAction&&page==="Industrial Equipment"&&!selected){await industrialClick(target,settings.repository,activeProject(settings.repository)?.id??"",app,()=>{if(page==="Industrial Equipment"&&!selected)render();});return;}
  if(target.dataset.scAction&&page==="Spacecraft"&&!selected){await spacecraftClick(target,settings.repository,activeProject(settings.repository)?.id??"",app,()=>{if(page==="Spacecraft"&&!selected)render();});return;}
  if(target.dataset.pmAction&&page==="Projects"&&!selected){if(!busy)await projectManagerClick(target,settings.repository,app,()=>{if(page==="Projects"&&!selected)render();});return;}
  if(target.dataset.publishAction&&page==="Publishing Sources"){await publishingAction(target,()=>{if(page==="Publishing Sources")render();});return;}
  if(target.dataset.action==="import-asset-zip"){if(page==="Asset library"&&!busy)await refreshAssetLibrary(true);return;}
  if(target.dataset.action==="refresh-asset-kits"){if(page==="Asset library"||awarePages.includes(page))await refreshAssetLibrary();return;}
  if(target.dataset.action==="register-kit-asset"){if(page==="Asset library")await registerSelectedAsset();return;}
  if(target.dataset.action?.startsWith("geometry-")){void geometryAction(target.dataset.action);return;}
  if(target.dataset.action?.startsWith("semantic-batch-")){void batchAction(target.dataset.action);return;}
  if(target.dataset.action==="semantic-propose"||target.dataset.action==="semantic-save"){void semanticAction(target.dataset.action);return;}
  if(target.dataset.contextKit&&target.dataset.contextModel){navigationVersion++;leaveEditor();characterEditorOpen=false;page="Asset library";assetTab="kits";activeKit=target.dataset.contextKit;activeAsset=target.dataset.contextModel;render();return;}
  if(target.dataset.registeredOpen){const row=registeredAssets.find(a=>a.id===target.dataset.registeredOpen);const kit=assetCatalog?.kits.find(k=>k.id===row?.kit_id);const asset=kit&&row?assetsFor(kit).find(a=>a.paths.length===row.paths.length&&a.paths.every(p=>row.paths.includes(p))):undefined;if(kit&&asset){assetTab="kits";activeKit=kit.id;activeAsset=asset.key;}else{assetError="Registered source is unavailable. Refresh or restore the source kit.";}render();return;}
  if(target.dataset.catalogFilter){catalogFilter=target.dataset.catalogFilter;render();return;}
  if(target.dataset.catalogAssign){if(!busy)await assignLibraryOutput(settings.repository,target.dataset.catalogAssign,()=>{if(page==="Asset library"&&!selected)render();});return;}
  if(target.dataset.assetTab){assetTab=target.dataset.assetTab==="catalog"?"catalog":target.dataset.assetTab==="outputs"?"outputs":target.dataset.assetTab==="registered"?"registered":"kits";activeAsset="";render();return;}
  if(target.dataset.assetOpenKit){activeKit=target.dataset.assetOpenKit;activeAsset="";assetCategory="All assets";assetPage=0;render();return;}
  if(target.dataset.assetOpenModel){activeAsset=target.dataset.assetOpenModel;render();return;}
  if(target.dataset.assetCategory){assetCategory=target.dataset.assetCategory;assetPage=0;render();return;}
  if(target.dataset.action==="retry-asset-previews"){retryAssetThumbnails();render();return;}
  if(target.dataset.action==="back-asset-grid"){activeAsset="";render();return;}
  if(target.dataset.action==="back-asset-kits"){activeKit="";activeAsset="";assetSearch="";assetPage=0;render();return;}
  if(target.dataset.action==="previous-asset-page"){assetPage=Math.max(0,assetPage-1);render();return;}
  if(target.dataset.action==="next-asset-page"){assetPage++;render();return;}
  if(target.dataset.action==="open-world-import"){if(!busy&&page==="Worlds"&&!selected){openWorldImport();render();}return;}
  if(page==="Worlds"&&worldImportOpen()&&(target.dataset.worldImportAction!==undefined||target.dataset.worldImportGame!==undefined||target.dataset.worldImportFolder!==undefined||target.dataset.worldImportMap!==undefined)){await handleWorldImportClick(target,render,settings.repository);return;}
  if(target.hasAttribute("data-character-menu")){
    const shell=target.closest<HTMLElement>(".character-card-shell");
    const menu=shell?.querySelector<HTMLElement>(".character-card-menu");
    if(shell&&menu){
      const open=menu.hidden;closeCharacterMenus(shell);menu.hidden=!open;
      target.setAttribute("aria-expanded",String(open));
      if(open)menu.querySelector<HTMLButtonElement>("button:not(:disabled)")?.focus();
    }
    return;
  }
  if(target.dataset.action==="import-world-atlas"){await importWorldAtlas();return;}
  if(target.dataset.action==="import-planet"){await importPlanet();return;}
  if(target.dataset.action==="show-world-archive"){await refreshWorldArchive();return;}
  if(target.dataset.action==="close-world-archive"){worldArchive=null;render();return;}
  if(target.dataset.action==="purge-world-archive"){await changeArchivedWorlds(worldArchive||[],"purge");return;}
  if(target.dataset.worldRestore||target.dataset.worldPurge){
    const row=worldArchive?.find(w=>w.id===(target.dataset.worldRestore||target.dataset.worldPurge));
    if(row)await changeArchivedWorlds([row],target.dataset.worldRestore?"restore":"purge");
    return;
  }
  if(target.dataset.worldInfo){
    closeCharacterMenus();
    const p=projects().find(p=>p.kind==="Worlds"&&p.path===target.dataset.worldInfo);
    if(p)window.alert(p.name+"\n"+p.path+"\n"+p.detail+"\nViewer profile: "+(p.viewer_available?"Available":"Not available"));
    return;
  }
  if(target.dataset.worldArchive){
    closeCharacterMenus();
    const p=projects().find(p=>p.kind==="Worlds"&&p.path===target.dataset.worldArchive);
    if(p)await archiveWorlds([p]);
    return;
  }
  if(target.dataset.action==="archive-worlds"){
    closeCharacterMenus();
    await archiveWorlds(projects().filter(p=>p.kind==="Worlds"&&(!search||[p.name,p.detail,p.path].join(" ").toLowerCase().includes(search.toLowerCase()))));
    return;
  }
  if(target.dataset.characterAction){
    closeCharacterMenus();
    if(target.dataset.characterName)await characterLibraryAction(target.dataset.characterName,target.dataset.characterAction);
    return;
  }
  closeCharacterMenus();
  if(target.dataset.action==="use-managed-workspace"){await initializeWorkspace(true);return;}
  if(target.dataset.action==="initialize-workspace"){await initializeWorkspace();return;}
  if(target.dataset.action==="open-creator"){
    navigationVersion++;
    leaveEditor();
    creatorOpen=true;
    render();
    return;
  }
  if(target.dataset.action==="new-character"){if(!busy)beginCharacter();return;}
  if(target.dataset.characterFilter){
    const filter=target.dataset.characterFilter;
    if(page==="Characters"&&!busy&&(filter==="all"||filter==="drafts"||filter==="generated")){
      characterFilter=filter;search="";render();
    }return;
  }
  if(target.dataset.action==="show-character-drafts"){
    if(!busy){characterEditorOpen=false;characterFilter="drafts";search="";page="Characters";await scan();}
    return;
  }
  if(target.dataset.action==="resume-character-design"){characterEditorOpen=true;render();return;}
  if(target.dataset.action==="close-character-design"){characterEditorOpen=false;render();return;}
  if(target.dataset.action==="portrait-detail"&&characterDesign&&!busy){
    if(characterSaved&&jobLocked(characterDesign.name))return;
    const g=characterDesign.generation;
    g.width=Math.max(512,g.width);g.height=Math.max(768,g.height);g.steps=Math.max(16,g.steps);
    characterDirty=true;
    characterSettingsFeedback="More detail for this draft. Higher settings may take longer and use more memory.";
    render();return;
  }
  if(target.dataset.reviewImage&&characterDesign){
    const img=target.querySelector("img");
    if(!img)return;
    const viewer=document.createElement("dialog");
    viewer.className="angle-viewer";
    viewer.setAttribute("aria-label",img.alt);
    const close=document.createElement("button");
    close.textContent="Close";close.onclick=()=>viewer.close();
    const zoom=document.createElement("button");
    zoom.textContent="Zoom in";
    zoom.onclick=()=>{zoom.textContent=viewer.classList.toggle("zoomed")?"Fit image":"Zoom in";};
    const pane=document.createElement("div");
    pane.append(img.cloneNode());
    viewer.append(close,zoom,document.createTextNode(img.alt),pane);
    viewer.onclose=()=>viewer.remove();
    document.body.append(viewer);
    viewer.showModal();return;
  }
  if(target.dataset.redoReviewView){
    if(characterDesign&&characterSaved&&!characterDirty&&!busy&&jobFor(characterDesign.name)?.phase==="view_review"){
      if(target.dataset.redoReviewView==="front"&&jobFor(characterDesign.name)?.stage==="views"&&
        !window.confirm("Replace the front reference and regenerate the other three views from it?"))return;
      await runJob(characterDesign.name,refreshJobPanels,target.dataset.redoReviewView);
    }
    return;
  }
  if(target.dataset.action==="run-character-job"){
    if(characterDesign&&characterSaved&&!characterDirty&&!busy){
      const action=jobFor(characterDesign.name)?.phase==="view_review"?"approve":"continue";
      await runJob(characterDesign.name,refreshJobPanels,action);
    }
    return;
  }
  if(target.dataset.action==="cancel-character-job"){if(characterDesign)await cancelJob(characterDesign.name,refreshJobPanels);return;}
  if(target.dataset.queueAction){await queueAction(target.dataset.queueAction,target.dataset.queueId||null,refreshJobPanels);return;}
  if(target.dataset.cancelCharacterJob){await cancelJob(target.dataset.cancelCharacterJob,refreshJobPanels);return;}
  if(target.dataset.openCharacterJob){await openCharacter(target.dataset.openCharacterJob);return;}
  if(target.dataset.qaAction){
    if(!characterDesign||characterRepository!==settings.repository)return;
    const action=target.dataset.qaAction as "inspect"|"repair"|"cancel";
    if(action==="repair"&&!window.confirm(
        "Repair publishes a new numbered revision beside this character. "+
        "The original run, its images and any earlier repair are left exactly as they are.\n\nContinue?"))return;
    await runQa(action,characterDesign.name,qaTarget().file,refreshQaPanel);
    return;
  }
  if(target.dataset.qaExpand){toggleQaCheck(target.dataset.qaExpand);refreshQaPanel();return;}
  if(target.dataset.qaOpenRevision){
    await runQa("inspect",target.dataset.qaOpenRevision,"07_rigged.glb",refreshQaPanel);
    return;
  }
  if(target.dataset.action==="inspect-character-assets"){
    if(characterDesign&&!busy)await openCharacter(characterDesign.name,"inspect");
    return;
  }
  if(target.dataset.action==="apply-generation-defaults"){
    if(characterDesign&&!busy&&!jobLocked(characterDesign.name)&&characterRepository===settings.repository){
      const next={...settings.image_generation};
      const keys=Object.keys(next) as (keyof ImageGeneration)[];
      const changed=keys.filter(key=>characterDesign!.generation[key]!==next[key]).length;
      if(changed){
        characterDesign.generation=next;characterDirty=true;
        characterSettingsFeedback="✓ Applied saved settings ("+changed+" changed). Save the draft to keep them.";
      }else{
        characterSettingsFeedback="✓ Already up to date — this design matches all saved generation settings.";
      }
      render();
    }return;
  }
  if(target.dataset.action==="image-generation-settings"){
    const fromDesign=characterEditorOpen&&page==="Characters"&&characterRepository===settings.repository;
    navigate("Settings");returnToCharacterSettings=fromDesign;
    selectSettingsSection("Image generation",render,settings.repository);return;
  }
  if(target.dataset.action==="return-character-settings"){
    if(!busy&&characterDesign&&characterRepository===settings.repository){
      navigate("Characters");characterEditorOpen=true;characterSettingsFeedback="";render();
    }return;
  }
  if(target.dataset.action==="reset-image-generation"){
    if(busy)return;
    const form=target.closest("form");
    if(form)for(const [key,value] of Object.entries(defaultImageGeneration)){
      const field=form.elements.namedItem(key);
      if(field instanceof HTMLInputElement||field instanceof HTMLSelectElement)field.value=String(value);
    }
    return;
  }
  if(target.dataset.action==="test-compute"){await testCompute(()=>{if(page==="Settings")render();});return;}
  if(target.dataset.action==="refresh-inference"){await openInference(settings.repository,()=>{if(page==="Settings")render();},true);return;}
  if(target.dataset.managedInstall){await requestManagedInstall(target.dataset.managedInstall,()=>{if(page==="Settings")render();});return;}
  if(target.dataset.action==="cancel-managed-install"){cancelManagedInstall(render);return;}
  if(target.dataset.action==="confirm-managed-install"){await confirmManagedInstall(settings.repository,()=>{if(page==="Settings")render();});return;}
  if(target.dataset.packageInstall&&target.dataset.packageEnv){requestPackageInstall(target.dataset.packageEnv,target.dataset.packageInstall,render);return;}
  if(target.dataset.action==="cancel-package-install"){cancelPackageInstall(render);return;}
  if(target.dataset.action==="confirm-package-install"){await confirmPackageInstall(settings.repository,()=>{if(page==="Settings")render();});return;}
  if(target.dataset.installBrowse){
    const input=target.closest("form")?.querySelector<HTMLInputElement>('input[name="path"]');
    try{const path=await invoke<string|null>("browse_install_location");if(path&&input&&input.isConnected)input.value=path;}
    catch(e){error=String(e);render();}
    return;
  }
  if(target.dataset.dependencyBrowse){
    const form=target.closest("form");
    const input=form?.querySelector<HTMLInputElement>('input[name="path"]');
    try{const path=await invoke<string|null>("browse_dependency",{id:target.dataset.dependencyBrowse});if(path&&input&&input.isConnected)input.value=path;}
    catch(e){error=String(e);render();}
    return;
  }
  if(target.dataset.dependencyRelease){await findRuntimeRelease(target.dataset.dependencyRelease,()=>{if(page==="Settings")render();});return;}
  if(target.dataset.dependencyClose){closeRuntimeRelease(render);return;}
  if(target.dataset.settingsSection){selectSettingsSection(target.dataset.settingsSection,()=>{if(page==="Settings")render();},settings.repository);return;}
  if(target.dataset.action==="refresh-dependencies"){await openDependencies(settings.repository,()=>{if(page==="Settings")render();},true);return;}
  if(target.dataset.action==="refresh-hardware"){await refreshHardware(()=>{if(page==="Settings")render();});return;}
  if(target.dataset.hub){await handleHubClick(target,render);return;}
  const destination=target.dataset.page as Page|undefined;
  if(destination){navigate(destination);return;}
  const id=target.dataset.project;
  if(id){
    if(busy||selected)return;
    const p=projects().find(item=>item.path===id);if(!p)return;
    if(p.kind==="Characters"){
      await openCharacter(p.name);return;
    }
    await showProject(p);
    return;
  }
  switch(target.dataset.action){
    case "close-editor":leaveEditor();render();break;
    case "scan":await scan();break;
  }
});
document.addEventListener("click",event=>{
  if(!(event.target instanceof Element)||!event.target.closest(".character-card-shell"))closeCharacterMenus();
});
document.addEventListener("keydown",event=>{
  if(event.key!=="Escape")return;
  const menu=app.querySelector<HTMLElement>(".character-card-menu:not([hidden])");
  if(menu){const toggle=menu.parentElement?.querySelector<HTMLButtonElement>("[data-character-menu]");closeCharacterMenus();toggle?.focus();}
});
app.addEventListener("input",event=>{
  const target=event.target;
  if(target instanceof HTMLInputElement&&page==="Publishing Sources")recordPublishingDraft(target);
  if(!characterDesign||!(target instanceof HTMLInputElement||target instanceof HTMLTextAreaElement)||target.form?.id!=="character-design-form")return;
  if(target.id==="anatomy-guide"&&target instanceof HTMLInputElement&&!characterSaved)anatomyGuide=target.checked;
  else if(target.name==="name"&&!characterSaved)characterDesign.name=target.value;
  else if(target.name==="positive_prompt")characterDesign.positive_prompt=target.value;
  else if(target.name==="negative_prompt")characterDesign.negative_prompt=target.value;
  else return;
  characterDirty=true;refreshJobPanels();
});
app.addEventListener("change",event=>{
  const target=event.target;
  if(target instanceof Element&&target.closest("[data-editor-root]"))return;
  if(target instanceof HTMLSelectElement){
    if(page==="Industrial Equipment"&&industrialKindChange(target,render))return;
    if(target.id==="character-job-mode"){setJobMode(target.value);refreshJobPanels();return;}
    if(target.id==="character-job-image"){setJobImage(target.value);void pollCurrentJobs();return;}
    if(target.id==="dependency-filter"){setDependencyFilter(target.value,render);return;}
    if(target.id==="dependency-scope"){setDependencyScope(target.value,render);return;}
  }
  if(target instanceof HTMLInputElement||target instanceof HTMLSelectElement)handleHubChange(target,render);
});
app.addEventListener("toggle",event=>{
  const target=event.target;
  if(target instanceof HTMLDetailsElement&&target.isConnected&&target.dataset.pipelineSetup)recordPipelineSetupToggle(target.dataset.pipelineSetup,target.open);
  if(target instanceof HTMLDetailsElement&&target.isConnected&&target.dataset.dependencyEntry)recordEntryToggle(target.dataset.dependencyEntry,target.open);
  if(target instanceof HTMLDetailsElement&&target.isConnected&&target.dataset.dependencyCategory)
    recordDependencyToggle(target.dataset.dependencyCategory,target.open);
},true);
app.addEventListener("submit",async event=>{
  const form=event.target as HTMLFormElement;
  if(starting){event.preventDefault();return;}
  if(form.id==="industrial-form"){event.preventDefault();return;}
  if(form.id==="spacecraft-form"){event.preventDefault();return;}
  if(form.id==="game-project-form"){event.preventDefault();if(page==="Projects"&&!busy&&!selected)await projectManagerSubmit(settings.repository,app,()=>{if(page==="Projects"&&!selected)render();});return;}
  if(form.id==="publishing-source-form"){event.preventDefault();await savePublishingSource(form,()=>{if(page==="Publishing Sources")render();});return;}
  if(form.id==="inference-form"){event.preventDefault();await saveInference(form,settings.repository,()=>{if(page==="Settings")render();});return;}
  if(form.dataset.installLocation){event.preventDefault();await saveInstallLocation(form,settings.repository,()=>{if(page==="Settings")render();});return;}
  if(form.dataset.dependencyForm){event.preventDefault();await configureDependency(form,settings.repository,()=>{if(page==="Settings")render();});return;}
  if(form.dataset.hubForm){event.preventDefault();await handleHubForm(form,render);return;}
  if(form.id==="character-design-form"){
    event.preventDefault();if(busy||!characterDesign||characterRepository!==settings.repository||(characterSaved&&jobLocked(characterDesign.name)))return;
    const design={...characterDesign,name:characterDesign.name.trim()};
    if(!characterSaved&&anatomyGuide){
      try{Object.assign(design,guidedPrompts(design.positive_prompt,design.negative_prompt));}
      catch(e){error=String(e);render();return;}
    }
    busy=true;error="";message="";render();
    try{
      characterDesign=await invoke<CharacterDesign>("save_character_design",{repository:characterRepository,design,update:characterSaved});
      characterSaved=true;characterDirty=false;characterSettingsFeedback="";busy=false;
      characterFilter="drafts";search="";
      await scan();message="Character design saved. Find it in Characters / Drafts.";render();
    }catch(e){error=String(e);busy=false;render();}
    return;
  }
  if(form.id==="image-generation-form"){
    event.preventDefault();if(busy)return;
    const image_generation=parseImageGeneration(form);busy=true;error="";message="";
    try{settings=await invoke<Settings>("save_settings",{settings:{...settings,image_generation}});message="Image generation settings saved.";}
    catch(e){error=String(e);}finally{busy=false;render();}return;
  }
  if(form.id==="performance-form"){
    event.preventDefault();if(busy)return;
    const performance=parsePerformance(form);busy=true;error="";message="";
    try{settings=await invoke<Settings>("save_settings",{settings:{...settings,performance}});message="Resource policy saved.";}
    catch(e){error=String(e);}finally{busy=false;render();}return;
  }
  if(form.id!=="settings-form")return;
  event.preventDefault();if(busy)return;
  const repository=(document.querySelector<HTMLInputElement>("#repository")?.value||"").trim();
  busy=true;error="";message="";render();
  try{settings=await invoke<Settings>("save_settings",{settings:{...settings,repository,last_project:null}});resetJobView();}
  catch(e){error=String(e);busy=false;render();return;}
  busy=false;await scan();
});
async function initializeWorkspace(managed=false){
  starting=true;busy=true;error="";message="Preparing local AI3D workspace…";render();
  try {
    settings=await invoke<Settings>("initialize_workspace",{managed});resetJobView();
    starting=false;busy=false;void initializeHardware(()=>{if(page==="Settings")render();});await scan();
  } catch(e){starting=false;busy=false;message="";error=String(e);page="Settings";render();}
}
function refreshQaPanel(){
  const panel=document.querySelector<HTMLElement>("#character-qa-panel");
  if(!panel||!characterDesign||characterRepository!==settings.repository)return;
  panel.innerHTML=qaPanel(characterDesign.name,true);
}
function refreshJobPanels(){
  const jobs=document.querySelector<HTMLElement>("#jobs-panel");
  if(jobs){jobs.innerHTML=jobsPanel();return;}
  const panel=document.querySelector<HTMLElement>("#character-pipeline-panel");
  if(!panel||!characterDesign||characterRepository!==settings.repository)return;
  const name=characterDesign.name;
  // Only hand off the character currently being viewed. Never interrupt a
  // different workspace/page, or repeatedly retry a missing final asset.
  if(!busy&&characterSaved&&!characterDirty&&characterEditorOpen&&page==="Characters"&&
      jobFor(name)?.phase==="completed"&&completionAttempted!==characterDesign){
    completionAttempted=characterDesign;
    void openCharacter(name,"completed");return;
  }
  const review=document.querySelector<HTMLElement>("#character-turnaround-review");
  if(review){
    const html=turnaroundReview(name);
    if(review.dataset.rendered!==html){review.innerHTML=html;review.dataset.rendered=html;}
  }
  const log=panel.querySelector<HTMLDetailsElement>("[data-job-log]");
  const wasOpen=log?.open||false,scroll=log?.querySelector("pre")?.scrollTop||0;
  const content=pipelinePanel(name,characterSaved,characterDirty);
  if(panel.dataset.rendered!==content){
    panel.innerHTML=content;panel.dataset.rendered=content;
    const next=panel.querySelector<HTMLDetailsElement>("[data-job-log]");
    if(next){next.open=wasOpen;const pre=next.querySelector("pre");if(pre)pre.scrollTop=scroll;}
  }
  const locked=characterSaved&&jobLocked(name);
  for(const field of document.querySelectorAll<HTMLTextAreaElement>("#character-design-form textarea"))field.readOnly=locked;
  const save=document.querySelector<HTMLButtonElement>("#character-design-form button[type=submit]");
  if(save)save.disabled=busy||locked;
  const apply=document.querySelector<HTMLButtonElement>('[data-action="apply-generation-defaults"]');
  if(apply)apply.disabled=busy||locked;
  const options=document.querySelector<HTMLElement>("#character-image-options");
  if(options){const html=previewOptions(name);if(options.dataset.rendered!==html){options.innerHTML=html;options.dataset.rendered=html;}}
  const viewport=document.querySelector<HTMLElement>("#character-job-preview");
  const image=currentPreview(name);
  if(viewport&&viewport.dataset.frame!==(image||"")){
    viewport.dataset.frame=image||"";
    viewport.innerHTML=image&&/^data:image\/jpeg;base64,/.test(image)?'<img alt="Latest decoded character preview" src="'+escape(image)+'">':"Waiting for preview or completed image";
  }
}
async function pollCurrentJobs(){
  if(starting)return;
  if(page==="Job manager"){await pollJobs(null,refreshJobPanels);return;}
  if(page==="Characters"&&characterEditorOpen&&characterSaved&&characterDesign&&characterRepository===settings.repository){
    await pollJobs(characterDesign.name,refreshJobPanels);
  }
}
render();
void initializeWorkspace();
window.setInterval(()=>{void pollCurrentJobs();},1200);

app.addEventListener("change",event=>{const el=event.target;if(el instanceof HTMLSelectElement&&el.id==="planet-zone-level"){const value=Number(el.value);if(Number.isInteger(value)&&value>=5&&value<=10)planetZoneLevel=value;}});
