import {invoke} from "@tauri-apps/api/core";

type Output = {path:string;name:string;kind:string;detail:string};
type AssetRef = {relative:string;path:string;name:string;kind:string};
type PublishingProvider = "local_directory" | "github_releases";
type PublishingSettings = {provider:PublishingProvider;staging_directory:string;repository:string|null};
type GameProject = {id:string;name:string;directory:string;assets:AssetRef[];publishing:PublishingSettings|null};
type Snapshot = {active:string|null;projects:GameProject[];archived:string[]};
type Request =
  | {action:"archive"|"restore";paths:string[]}
  | {action:"create";id:string;name:string;parent:string|null}
  | {action:"rename";id:string;name:string}
  | {action:"set_publishing";id:string;settings:PublishingSettings|null}
  | {action:"select";id:string|null}
  | {action:"assign";id:string;path:string}
  | {action:"assign_many";id:string;paths:string[]}
  | {action:"unassign";id:string;relative:string};

const esc=(v:unknown)=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"} as Record<string,string>)[c]);
let scope="", data:Snapshot|null=null, error="", feedback="", pending=false, epoch=0;
let archiveView=false, checked=new Set<string>();
export function outputArchived(repository:string,path:string){return scope===repository&&(data?.archived??[]).includes(path);}
export function assetReferences(repository:string){
  return scope===repository?(data?.projects??[]).flatMap(p=>p.assets.map(a=>({...a,projectId:p.id,projectName:p.name}))):[];
}
export function projectRegistryReady(repository:string){return scope===repository&&data!==null;}
export async function assignLibraryOutput(repository:string,path:string,render:()=>void){
  const active=activeProject(repository);
  if(!active)return;
  await update(repository,{action:"assign",id:active.id,path},render);
}
export function projectAssetFeedback(repository:string){
  return scope===repository?{error,feedback,pending}:{error:"",feedback:"",pending:false};
}
let view:"list"|"project"|"unassigned"="list";
let form:"create"|"rename"|"publishing"|"release"|null=null;
type PreparedRelease = {directory:string;manifest_sha256:string;manifest:{schema:string;assets:{kind:string;sha256:string;bytes:number}[]}};
let releaseDraft={id:"",tag:"content-v0.1.0",world:"",equipment:[] as string[],confirmed:false};
let prepared:{id:string;tag:string;destination:string|null;result:PreparedRelease}|null=null;
let published:{id:string;tag:string;url:string}|null=null;
let reopenTag="content-v0.1.0";
let publishingDraft:{id:string;provider:PublishingProvider|"none";staging_directory:string;repository:string}={id:"",provider:"none",staging_directory:"",repository:""};
let draft={id:"",name:"",parent:""};

function reset(repository:string){
  if(scope===repository)return;
  scope=repository;prepared=null;published=null;reopenTag="content-v0.1.0";feedback="";archiveView=false;checked.clear();data=null;error="";pending=false;epoch++;view="list";form=null;draft={id:"",name:"",parent:""};
}
export function activeProject(repository:string):GameProject|undefined{
  return scope===repository?data?.projects.find(p=>p.id===data?.active):undefined;
}
export function projectCount(repository:string):number|null{
  return scope===repository&&data?data.projects.length:null;
}
export function projectManagerList(){view="list";form=null;}
export async function refreshProjectManager(repository:string){
  reset(repository);
  if(pending)return;
  const ticket=++epoch;pending=true;error="";
  try{const next=await invoke<Snapshot>("project_manager_snapshot",{repository});if(ticket===epoch&&scope===repository)data=next;}
  catch(e){if(ticket===epoch){data=null;error=String(e);}}
  finally{if(ticket===epoch)pending=false;}
}
function readDraft(root:ParentNode){
  const f=root.querySelector<HTMLFormElement>("#game-project-form");if(!f)return;
  const fields=new FormData(f);
  if(form==="release"){
    releaseDraft.tag=String(fields.get("release_tag")??releaseDraft.tag);
    releaseDraft.confirmed=fields.get("release_rights")==="on";
    return;
  }
  if(form==="publishing"){
    const provider=String(fields.get("provider")??"none");
    publishingDraft.provider=provider==="local_directory"||provider==="github_releases"?provider:"none";
    publishingDraft.staging_directory=String(fields.get("staging_directory")??publishingDraft.staging_directory);
    publishingDraft.repository=String(fields.get("repository")??publishingDraft.repository);
    return;
  }
  draft.name=String(fields.get("name")??draft.name);
  draft.id=String(fields.get("id")??draft.id);
}
async function update(repository:string,request:Request,render:()=>void){
  reset(repository);if(pending)return;
  const ticket=++epoch;pending=true;error="";feedback="";render();
  try{
    console.info("[PM-TRACE] invoke",request);
    const next=await invoke<Snapshot>("project_manager_update",{repository,request});
    console.info("[PM-TRACE] response",next);
    if(ticket!==epoch||scope!==repository)return;
    data=next;
    if(request.action==="assign_many"){
      const project=next.projects.find(p=>p.id===request.id);
      if(!project||!request.paths.every(path=>project.assets.some(a=>a.path===path))){error="Assignment response did not contain all selected assets.";return;}
      checked.clear();feedback="Assigned "+request.paths.length+" asset(s) to "+project.name+".";view="project";
    }
    if(request.action==="assign"){
      const assigned=next.projects.find(p=>p.id===request.id)?.assets.find(a=>a.path===request.path);
      if(!assigned){error="Assignment returned without the requested asset. Refresh the project and retry.";return;}
      checked.delete(request.path);
      feedback="Assigned "+assigned.name+" to "+(next.projects.find(p=>p.id===request.id)?.name??request.id)+".";
      view="project";
    }
    if(request.action==="set_publishing"){
      prepared=null;published=null;form=null;view="project";feedback=request.settings?"Publishing settings saved. No assets uploaded.":"Publishing destination cleared.";
    }
    if(request.action==="create"||request.action==="rename"||request.action==="select"){
      view=next.active?"project":"list";form=null;
    }
  }catch(e){console.error("[PM-TRACE] update failed",e);if(ticket===epoch)error=String(e);}
  finally{if(ticket===epoch){pending=false;render();}}
}
export async function projectManagerClick(target:HTMLElement,repository:string,root:ParentNode,render:()=>void){
  const action=target.dataset.pmAction;if(!action)return;
  console.info("[PM-TRACE] click",action,target.dataset.pmPath??"",{pending,view,active:data?.active});
  reset(repository);if(pending){console.warn("[PM-TRACE] ignored click while pending",action);return;}
  error="";feedback="";
  const active=activeProject(repository);
  if(action==="new"){draft={id:"",name:"",parent:""};form="create";render();return;}
  if(action==="list"){view="list";form=null;render();return;}
  if(action==="show-active"&&active){view="project";form=null;render();return;}
  if(action==="unassigned"||action==="archived"){view="unassigned";archiveView=action==="archived";checked.clear();form=null;render();return;}
  if(action==="toggle-output"&&target.dataset.pmPath){const p=target.dataset.pmPath;if(checked.has(p))checked.delete(p);else checked.add(p);target.setAttribute("aria-pressed",String(checked.has(p)));target.closest(".pm-asset-card")?.classList.toggle("pm-selected",checked.has(p));for(const b of root.querySelectorAll<HTMLButtonElement>("[data-pm-bulk]")){b.disabled=!checked.size;b.textContent=(b.dataset.pmBulk??"")+" ("+checked.size+")";}return;}
  if(action==="assign-selected"){if(active&&checked.size)await update(repository,{action:"assign_many",id:active.id,paths:[...checked]},render);return;}
  if(action==="clear-selection"){checked.clear();render();return;}
  if(action==="archive-selected"||action==="restore-selected"||action==="archive-one"||action==="restore-one"){
    const paths=target.dataset.pmPath?[target.dataset.pmPath]:[...checked];
    if(!paths.length)return;
    const archive=action.startsWith("archive");
    if(archive&&!window.confirm("Archive "+paths.length+" output(s)? Files remain untouched and can be restored."))return;
    await update(repository,{action:archive?"archive":"restore",paths},render);checked.clear();render();return;
  }
  if(action==="cancel"){form=null;render();return;}
  if(action==="save"){await projectManagerSubmit(repository,root,render);return;}
  if(action==="reopen-release"&&active?.publishing){
    reopenTag=root.querySelector<HTMLInputElement>("#pm-release-tag")?.value.trim()??reopenTag;
    if(!/^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/.test(reopenTag)||reopenTag.endsWith(".")){error="Enter a valid staged release tag.";render();return;}
    const ticket=++epoch;pending=true;prepared=null;published=null;form=null;render();
    try{
      const result=await invoke<PreparedRelease>("project_release_action",{repository,projectId:active.id,tag:reopenTag,action:"inspect",expectedDigest:null,expectedRepository:null,confirmed:false});
      if(ticket!==epoch||scope!==repository)return;
      prepared={id:active.id,tag:reopenTag,destination:active.publishing.repository,result};feedback="Staged release reopened and checksums verified.";
    }catch(e){if(ticket===epoch)error=String(e);}
    finally{if(ticket===epoch){pending=false;render();}}
    return;
  }
  if(action==="publish-release"&&active?.publishing?.provider==="github_releases"&&prepared?.id===active.id){
    const p=prepared,destination=active.publishing.repository;
    if(!destination||p.destination!==destination){error="Publishing destination changed. Reopen and review the release.";render();return;}
    if(!window.confirm("Publish "+p.tag+" publicly to "+destination+"? Confirm that all selected assets may be redistributed. A draft will be uploaded and verified before publication."))return;
    const ticket=++epoch;pending=true;published=null;render();
    try{
      const result=await invoke<{tag:string;url:string}>("project_release_action",{repository,projectId:active.id,tag:p.tag,action:"publish",expectedDigest:p.result.manifest_sha256,expectedRepository:destination,confirmed:true});
      if(ticket!==epoch||scope!==repository)return;
      published={id:active.id,...result};feedback="Release published after remote download verification.";
    }catch(e){if(ticket===epoch)error=String(e);}
    finally{if(ticket===epoch){pending=false;render();}}
    return;
  }
  if(action==="prepare-release"&&active?.publishing){
    releaseDraft={id:active.id,tag:"content-v0.1.0",world:"",equipment:[],confirmed:false};
    prepared=null;published=null;form="release";render();return;
  }
  if(form==="release"&&active?.id===releaseDraft.id&&(action==="pick-world"||action==="pick-equipment")){
    readDraft(root);
    const ticket=++epoch;pending=true;render();
    try{
      const path=await invoke<string|null>("project_release_pick",{kind:action==="pick-world"?"world":"equipment"});
      if(path&&ticket===epoch&&scope===repository){
        if(action==="pick-world")releaseDraft.world=path;
        else if(!releaseDraft.equipment.includes(path)){
          if(releaseDraft.equipment.length>=127)throw Error("Select at most 127 equipment exports.");
          releaseDraft.equipment.push(path);
        }
        releaseDraft.confirmed=false;
      }
    }catch(e){if(ticket===epoch)error=String(e);}
    finally{if(ticket===epoch){pending=false;render();}}
    return;
  }
  if(form==="release"&&action==="remove-equipment"){
    readDraft(root);
    releaseDraft.equipment=releaseDraft.equipment.filter((_,i)=>String(i)!==target.dataset.pmIndex);
    releaseDraft.confirmed=false;render();return;
  }
  if(action==="publishing"&&active){
    const p=active.publishing;
    publishingDraft={id:active.id,provider:p?.provider??"none",staging_directory:p?.staging_directory??"",repository:p?.repository??""};
    form="publishing";render();return;
  }
  if(action==="rename"&&active){form="rename";draft={id:active.id,name:active.name,parent:""};render();return;}
  if(action==="default-location"){readDraft(root);draft.parent="";render();return;}
  if(action==="browse-location"){
    readDraft(root);
    const ticket=++epoch;pending=true;render();
    try{
      const location=await invoke<string|null>("project_manager_browse");
      if(location&&ticket===epoch&&scope===repository){
        if(form==="publishing")publishingDraft.staging_directory=location;
        else draft.parent=location;
      }
    }catch(e){if(ticket===epoch)error=String(e);}
    finally{if(ticket===epoch){pending=false;render();}}
    return;
  }
  if(action==="open"&&target.dataset.pmId)await update(repository,{action:"select",id:target.dataset.pmId},render);
  if(action==="close")await update(repository,{action:"select",id:null},render);
  if(action==="assign"){
    if(!active||!target.dataset.pmPath){error="Select an active game project and a valid output before assigning.";render();return;}
    await update(repository,{action:"assign",id:active.id,path:target.dataset.pmPath},render);return;
  }
  if(action==="unassign"&&active&&target.dataset.pmRelative&&window.confirm("Remove this reference from the project? The original files will remain untouched.")){
    await update(repository,{action:"unassign",id:active.id,relative:target.dataset.pmRelative},render);
  }
}
export async function projectManagerSubmit(repository:string,root:ParentNode,render:()=>void){
  if(pending||scope!==repository||!form)return;
  readDraft(root);
  if(form==="release"){
    const p=releaseDraft;
    if(activeProject(repository)?.id!==p.id)return;
    if(!/^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/.test(p.tag)||p.tag.endsWith(".")){error="Enter a valid release tag.";render();return;}
    if(!p.world){error="Select the commissioned EQG world.";render();return;}
    if(!p.confirmed){error="Confirm redistribution rights for the selected files.";render();return;}
    const ticket=++epoch;pending=true;error="";feedback="";prepared=null;render();
    try{
      const result=await invoke<PreparedRelease>("project_prepare_release",{repository,projectId:p.id,tag:p.tag,world:p.world,equipment:p.equipment,confirmed:p.confirmed});
      if(ticket!==epoch||scope!==repository)return;
      prepared={id:p.id,tag:p.tag,destination:activeProject(repository)?.publishing?.repository??null,result};reopenTag=p.tag;form=null;
      feedback="Release staged and checksums verified. Nothing uploaded.";
    }catch(e){if(ticket===epoch)error=String(e);}
    finally{if(ticket===epoch){pending=false;render();}}
    return;
  }
  if(form==="publishing"){
    if(activeProject(repository)?.id!==publishingDraft.id)return;
    const p=publishingDraft;
    if(p.provider!=="none"&&!p.staging_directory.trim()){error="Choose an absolute publishing directory.";render();return;}
    if(p.provider==="github_releases"&&!p.repository.trim()){error="Enter a GitHub repository URL.";render();return;}
    await update(repository,{action:"set_publishing",id:p.id,settings:p.provider==="none"?null:{
      provider:p.provider,staging_directory:p.staging_directory.trim(),repository:p.provider==="github_releases"?p.repository.trim():null
    }},render);
    return;
  }
  if(form==="create"){
    const name=draft.name.trim();
    const id=draft.id.trim()||name.toLowerCase().replace(/[^a-z0-9]+/g,"-").replace(/^-+|-+$/g,"");
    draft.id=id;
    if(!name){error="Enter a project name before creating a project.";render();return;}
    if(!/^[a-z][a-z0-9-]{0,63}$/.test(id)||id.endsWith("-")){
      error="Enter a stable project ID beginning with a letter, using lowercase letters, digits and hyphens.";render();return;
    }
    await update(repository,{action:"create",id,name,parent:draft.parent||null},render);
  }
  else if(form==="rename"&&activeProject(repository)?.id===draft.id)await update(repository,{action:"rename",id:draft.id,name:draft.name.trim()},render);
}
function button(action:string,label:string,attrs="",primary=false){
  return '<button type="button" data-pm-action="'+action+'" '+attrs+(primary?' class="primary"':'')+(pending?' disabled':'')+'>'+esc(label)+'</button>';
}
function editor(){
  if(!form)return "";
  if(form==="release"){
    const p=releaseDraft;
    return '<section class="panel pm-editor"><h2>Prepare content release</h2><p class="muted">SpaceNova content v1 profile · local staging only. Select commissioned, authorized exports. No upload.</p><form id="game-project-form" novalidate>'+
      '<label>Release tag<input name="release_tag" maxlength="80" value="'+esc(p.tag)+'" '+(pending?"disabled":"")+'></label>'+
      '<h3>Required world (EQG)</h3><p class="path">'+esc(p.world||"No world selected")+'</p>'+button("pick-world","Choose EQG")+
      '<h3>Equipment models (GLB)</h3>'+
      (p.equipment.length?p.equipment.map((path,i)=>'<div class="actions"><span class="path">'+esc(path)+'</span>'+button("remove-equipment","Remove",'data-pm-index="'+i+'"')+'</div>').join(""):'<p class="muted">No equipment selected. Include all models required by the game server.</p>')+
      button("pick-equipment","Add GLB")+
      '<label><input type="checkbox" name="release_rights" '+(p.confirmed?"checked ":"")+(pending?"disabled":"")+'> I have reviewed redistribution rights for all selected files.</label>'+
      '<div class="actions">'+button("save","Prepare and verify release","",true)+button("cancel","Cancel")+'</div></form></section>';
  }
  if(form==="publishing"){
    const p=publishingDraft;
    const option=(value:string,label:string)=>'<option value="'+value+'" '+(p.provider===value?"selected":"")+'>'+label+'</option>';
    return '<section class="panel pm-editor"><h2>Publishing settings</h2><form id="game-project-form" novalidate>'+
      '<label>Provider<select name="provider">'+option("none","Not configured")+option("local_directory","Local directory")+option("github_releases","GitHub Releases")+'</select></label>'+
      '<label>Local publishing / staging directory<input name="staging_directory" maxlength="4096" value="'+esc(p.staging_directory)+'" placeholder="Absolute directory path"></label>'+
      '<div class="actions">'+button("browse-location","Choose folder")+'</div>'+
      '<label>GitHub repository URL (GitHub Releases only)<input name="repository" maxlength="250" value="'+esc(p.repository)+'" placeholder="https://github.com/OWNER/REPOSITORY"></label>'+
      '<p class="muted">Local directory is the destination for local publishing, or staging for GitHub Releases. Settings only: no files are created, uploaded or published. No credentials are stored.</p>'+
      '<div class="actions">'+button("save","Save publishing settings","",true)+button("cancel","Cancel")+'</div></form></section>';
  }
  return '<section class="panel pm-editor"><h2>'+(form==="create"?"Create project":"Rename project")+'</h2><form id="game-project-form" novalidate>'+
    '<label>Project name<input name="name" required maxlength="100" value="'+esc(draft.name)+'" placeholder="Enter project name"></label>'+
    (form==="create"?'<label>Stable project ID<input name="id" required pattern="[a-z][a-z0-9\\-]{0,63}" maxlength="64" value="'+esc(draft.id)+'" placeholder="Auto-generated from project name"></label><p class="muted">The ID identifies the project folder and does not change when renamed.</p><label>Storage parent</label><p class="path">'+esc(draft.parent||"Default: workspace/projects")+'</p><div class="actions">'+button("browse-location","Choose folder")+button("default-location","Use default")+'</div>':"")+
    '<div class="actions"><button class="primary" type="button" data-pm-action="save" '+(pending?"disabled":"")+'>'+(form==="create"?"Create project":"Save name")+'</button>'+button("cancel","Cancel")+'</div></form></section>';
}
export function renderProjectManager(repository:string,outputs:Output[]|null,assetCard:(path:string)=>string){
  if(scope!==repository||!data){
    return '<h1>Projects</h1><p class="lead">Manage actual game projects, not pipeline outputs.</p>'+
      (error&&scope===repository?'<p role="alert" class="notice error">'+esc(error)+'</p><button data-action="scan">Retry</button>':'<div class="empty">Loading project registry…</div>');
  }
  const active=activeProject(repository),assigned=new Set(data.projects.flatMap(p=>p.assets.map(a=>a.path)));
  const archived=new Set(data.archived??[]);
  const unassigned=outputs?.filter(o=>!assigned.has(o.path)&&!archived.has(o.path))??[];
  const archivedRows=[...archived].map(path=>outputs?.find(o=>o.path===path)??{path,name:path,kind:"Unavailable",detail:"Source not discovered"});
  const activePaths=new Set(active?.assets.map(a=>a.path)??[]);
  const assignable=active?(outputs??[]).filter(o=>!archived.has(o.path)&&!activePaths.has(o.path)):unassigned;
  const visible=archiveView?archivedRows:assignable;
  const visiblePaths=new Set(visible.map(o=>o.path));
  for(const p of checked)if(!visiblePaths.has(p))checked.delete(p);
  const bulk=(action:string,label:string)=>button(action,label+" ("+checked.size+")",'data-pm-bulk="'+esc(label)+'" '+(!checked.size?"disabled":""));
  const byPath=new Map(outputs?.map(o=>[o.path,o])??[]);
  const status=(feedback?'<p role="status" class="notice">'+esc(feedback)+'</p>':"")+(error?'<p role="alert" class="notice error">'+esc(error)+'</p>':"")+(pending?'<p role="status" class="muted">'+(form==="release"?"Preparing or selecting release assets…":"Working with project metadata or release assets…")+'</p>':"");
  if(view==="unassigned"){
    return '<div class="section-head"><h1>'+(archiveView?"Archived outputs":active?"Available assets":"Unassigned assets")+'</h1>'+button("list","← All projects")+'</div><p class="lead">Select existing assets to reference in this project. Other projects can share the same source files.</p>'+
      '<div class="actions">'+button("unassigned","Available ("+assignable.length+")")+button("archived","Archived ("+archived.size+")")+(!archiveView&&active?bulk("assign-selected","Assign to "+active.name):"")+(archiveView?bulk("restore-selected","Restore selected"):active?"":bulk("archive-selected","Archive selected"))+button("clear-selection","Clear selection")+'</div>'+
      '<div class="actions">'+(active?button("show-active","Back to active project"):"")+'<button type="button" data-action="scan">Refresh outputs</button></div>'+status+
      (outputs===null?'<div class="empty">Output inventory unavailable. Refresh to inspect assets.</div>':visible.length?'<div class="project-grid">'+visible.map(o=>{
        const selected=checked.has(o.path);
        const preview=assetCard(o.path);
        const card=preview?preview.replace(/<button class="project-card([^"]*)" data-project="[^"]*">/, '<button type="button" class="project-card$1 pm-select-card" data-pm-action="toggle-output" data-pm-path="'+esc(o.path)+'" aria-pressed="'+selected+'" '+(pending?"disabled":"")+'>'):button("toggle-output",o.name,'data-pm-path="'+esc(o.path)+'" aria-pressed="'+selected+'"');
        return '<div class="pm-asset-card pm-select-shell'+(selected?' pm-selected':'')+'">'+card+'<span class="pm-selection-mark" aria-hidden="true">✓</span><details class="pm-card-options"><summary aria-label="Asset actions">⋮</summary><div class="panel">'+(byPath.has(o.path)?'<button type="button" data-project="'+esc(o.path)+'">Inspect asset</button>':"")+(archiveView||!assigned.has(o.path)?button(archiveView?"restore-one":"archive-one",archiveView?"Restore":"Archive",'data-pm-path="'+esc(o.path)+'"'):"")+(!archiveView&&active?button("assign","Assign to "+active.name,'data-pm-path="'+esc(o.path)+'"'):"")+'</div></details></div>';
      }).join("")+'</div>':'<div class="empty">No matching outputs.</div>');
  }
  if(view==="project"&&active){
    const groups=["Characters","Architecture","Worlds","Exports"];
    return '<div class="section-head"><h1>'+esc(active.name)+'</h1><div class="actions">'+button("list","← All projects")+button("rename","Rename")+button("publishing","Publishing")+button("close","Close project")+'</div></div><p class="lead">Active game project · '+esc(active.id)+'</p><p class="path">'+esc(active.directory)+'</p><div class="actions">'+button("unassigned","Assign existing assets","",true)+'<button data-action="scan">Refresh outputs</button></div>'+status+editor()+
      '<section class="panel"><h2>Publishing destination</h2>'+(active.publishing?
        '<p>'+esc(active.publishing.provider==="github_releases"?"GitHub Releases":"Local directory")+'</p><p class="path">'+esc(active.publishing.staging_directory)+'</p>'+
        (active.publishing.repository?'<p class="path">'+esc(active.publishing.repository)+'</p>':"")+
        '<div class="actions">'+button("prepare-release","Prepare release","",true)+'</div><label>Existing staged release tag<input id="pm-release-tag" maxlength="80" value="'+esc(reopenTag)+'" '+(pending?"disabled":"")+'></label><div class="actions">'+button("reopen-release","Reopen and verify release")+'</div>':'<p class="muted">Not configured.</p>')+'</section>'+
      (prepared?.id===active.id?'<section class="panel"><h2>Prepared release</h2><p class="path">'+esc(prepared.result.directory)+'</p><p>'+prepared.result.manifest.assets.length+' verified asset(s) · '+prepared.result.manifest.assets.reduce((n,a)=>n+a.bytes,0).toLocaleString()+' bytes</p><details><summary>Review manifest and SHA-256 checksums</summary><pre>'+esc(JSON.stringify(prepared.result.manifest,null,2))+'</pre></details><p class="muted">SHA-256 of manifest: '+esc(prepared.result.manifest_sha256)+'</p><p class="muted">Local package verified. GitHub CLI authentication is required for public publishing. Launcher integration is separate.</p>'+
      (active.publishing?.provider==="github_releases"&&published?.tag!==prepared.tag?'<div class="actions">'+button("publish-release","Publish release to GitHub","",true)+'</div>':"")+'</section>':"")+
      (published?.id===active.id?'<section class="panel"><h2>Published release</h2><p class="path">'+esc(published.url)+'</p><p>Remote assets verified before publication.</p></section>':"")+
      '<p class="muted">Shared asset references · Original files remain in the workspace. Unassigning never deletes an asset.</p>'+
      groups.map(kind=>{const rows=active.assets.filter(a=>a.kind===kind);return '<h2>'+kind+' ('+rows.length+')</h2>'+(rows.length?'<div class="project-grid">'+rows.map(a=>'<div class="pm-asset-card">'+(byPath.has(a.path)?assetCard(a.path):'<div class="panel"><strong>'+esc(a.name)+'</strong><p class="muted">'+(outputs===null?"Inventory unavailable":"Output unavailable")+'</p><p class="path">'+esc(a.relative)+'</p></div>')+button("unassign","Unassign",'data-pm-relative="'+esc(a.relative)+'"')+'</div>').join("")+'</div>':'<div class="empty">No assigned '+kind.toLowerCase()+'.</div>');}).join("");
  }
  return '<div class="section-head"><h1>Projects</h1>'+button("new","+ New project","",true)+'</div><p class="lead">Create and manage your game development projects.</p>'+status+editor()+
    (data.projects.length?'<div class="project-grid">'+data.projects.map(p=>'<button class="project-card pm-game-card" data-pm-action="open" data-pm-id="'+esc(p.id)+'" '+(pending?"disabled":"")+'><span class="project-art worlds"><span>◇</span><small>Game project</small></span><span class="project-info"><strong>'+esc(p.name)+'</strong><span>'+p.assets.length+' assigned outputs</span><small>'+esc(p.id)+(p.id===data?.active?" · Active project":"")+'</small></span></button>').join("")+'</div>':'<div class="empty">No game projects yet. Create a project to begin organizing your content.</div>')+
    '<section class="panel pm-unassigned"><div class="section-head"><h2>Unassigned assets'+(outputs===null?"":" ("+unassigned.length+")")+'</h2>'+button("unassigned","Review outputs")+button("archived","Archived ("+archived.size+")")+'</div><p class="muted">Browse existing outputs and share them across projects. Nothing is moved or automatically assigned.</p></section>';
}
