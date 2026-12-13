import { invoke } from "@tauri-apps/api/core";

type Source = { id:string; name:string; provider:"git-lfs"; repository:string; branch:string; catalog:"catalog.json" };
type Probe = { git_version:string; lfs_version:string; branch_commit:string };
const escape = (v:unknown) => String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]!));
const fresh = ():Source => ({id:"",name:"",provider:"git-lfs",repository:"",branch:"main",catalog:"catalog.json"});
let sources:Source[] = [], draft:Source|null=null, editing=false, busy=false, loaded=false;
let error="", message="";
const probes=new Map<string,Probe>();
const disabled=()=>busy?"disabled":"";

export function renderPublishingSources(){
  const rows=sources.map(source=>{
    const probe=probes.get(source.id);
    return '<section class="panel publishing-source-card"><div class="section-head"><div><h3>'+escape(source.name)+'</h3><p class="muted">'+escape(source.id)+' · GitHub / Git LFS</p></div><div class="actions">'+
      '<button data-publish-action="test" data-source-id="'+escape(source.id)+'" '+disabled()+'>Test connection</button>'+
      '<button data-publish-action="edit" data-source-id="'+escape(source.id)+'" '+disabled()+'>Edit</button>'+
      '<button data-publish-action="remove" data-source-id="'+escape(source.id)+'" '+disabled()+'>Remove</button></div></div>'+
      '<p class="path">'+escape(source.repository)+'</p><p>Branch: <code>'+escape(source.branch)+'</code> · Catalog: <code>catalog.json</code></p>'+
      (probe?'<p class="notice">✓ Branch reachable · '+escape(probe.branch_commit.slice(0,12))+'</p><p class="muted">'+escape(probe.git_version)+' · '+escape(probe.lfs_version)+'</p><p class="muted">Read-only connection verified. Write access and LFS upload are not tested.</p>':'<p class="muted">Connection not tested in this session.</p>')+
      '<details><summary>Source descriptor for a consuming application</summary><pre class="publishing-descriptor">'+escape(JSON.stringify(source,null,2))+'</pre><button data-publish-action="copy" data-source-id="'+escape(source.id)+'" '+disabled()+'>Copy descriptor</button></details></section>';
  }).join("");
  const form=draft?'<section class="panel"><h2>'+(editing?"Edit publishing source":"New publishing source")+'</h2><form id="publishing-source-form" class="publishing-source-form">'+
    '<label>Display name<input required name="name" maxlength="100" placeholder="SpaceNova Production" value="'+escape(draft.name)+'" '+disabled()+'></label>'+
    '<label>Unique source ID<input required name="id" maxlength="64" pattern="[a-z][a-z0-9\\-]*" placeholder="spacenova-production" value="'+escape(draft.id)+'" '+(editing?"readonly ":"")+disabled()+'></label>'+
    '<label>GitHub repository URL<input required name="repository" maxlength="250" type="url" placeholder="https://github.com/OWNER/REPOSITORY.git" value="'+escape(draft.repository)+'" '+disabled()+'></label>'+
    '<label>Branch<input required name="branch" maxlength="128" value="'+escape(draft.branch)+'" '+disabled()+'></label>'+
    '<p class="muted">Provider: GitHub Git LFS · Catalog: catalog.json. Use an existing initialized repository. Git credentials remain in your system credential helper.</p>'+
    '<div class="actions"><button class="primary" type="submit" '+disabled()+'>Save source</button><button type="button" data-publish-action="cancel" '+disabled()+'>Cancel</button></div></form></section>':"";
  return '<h1>Publishing Sources</h1><p class="lead">Register named destinations for exported game assets. These source descriptors will be consumed by game launchers.</p>'+
    '<div class="actions"><button class="primary" data-publish-action="new" '+disabled()+'>+ New source</button><button data-publish-action="refresh" '+disabled()+'>Refresh</button></div>'+
    (busy?'<p role="status" class="muted">Working…</p>':"")+
    (error?'<p role="alert" class="notice error">'+escape(error)+'</p>':"")+
    (message?'<p role="status" class="notice">'+escape(message)+'</p>':"")+
    form+rows+(loaded&&!sources.length&&!draft?'<section class="panel"><h2>No publishing sources yet</h2><p>Create a source with a stable ID, repository URL and branch. Saving a source does not create a remote repository or publish any assets.</p></section>':"")+
    '<p class="muted">PS-001 · Destination registry and connection check. Export publication and catalog management are not enabled yet.</p>';
}

async function operation(render:()=>void,fn:()=>Promise<void>){
  if(busy)return;
  busy=true;error="";message="";render();
  try{await fn();}catch(e){error=String(e);}finally{busy=false;render();}
}

export async function openPublishingSources(render:()=>void){
  await operation(render,async()=>{sources=await invoke<Source[]>("publishing_sources");loaded=true;});
}

export function recordPublishingDraft(target:HTMLInputElement){
  if(!draft||target.form?.id!=="publishing-source-form")return;
  const key=target.name;
  if(key==="name"||key==="repository"||key==="branch"||(key==="id"&&!editing))draft[key]=target.value;
}

export async function publishingAction(target:HTMLElement,render:()=>void){
  if(busy)return;
  const action=target.dataset.publishAction;
  const source=sources.find(s=>s.id===target.dataset.sourceId);
  error="";message="";
  if(action==="new"){draft=fresh();editing=false;render();return;}
  if(action==="cancel"){draft=null;editing=false;render();return;}
  if(action==="refresh"){await openPublishingSources(render);return;}
  if(!source)return;
  if(action==="edit"){draft={...source};editing=true;render();return;}
  if(action==="remove"){
    if(!window.confirm("Remove the saved source '"+source.name+"' from AI3D? The remote repository and assets will not be changed."))return;
    await operation(render,async()=>{
      sources=await invoke<Source[]>("remove_publishing_source",{id:source.id,confirmed:true});
      probes.delete(source.id);
      if(draft?.id===source.id){draft=null;editing=false;}
      message="Local source removed. Remote repository unchanged.";
    });return;
  }
  if(action==="test"){
    await operation(render,async()=>{
      probes.delete(source.id);
      const probe=await invoke<Probe>("test_publishing_source",{id:source.id});
      probes.set(source.id,probe);
      message="Git and Git LFS responded; remote branch is readable.";
    });return;
  }
  if(action==="copy"){
    try{await navigator.clipboard.writeText(JSON.stringify(source,null,2));message="Source descriptor copied.";}
    catch{error="Clipboard unavailable. Expand the source descriptor and copy its text manually.";}
    render();
  }
}

export async function savePublishingSource(form:HTMLFormElement,render:()=>void){
  if(!draft||busy)return;
  const fields=new FormData(form);
  const source:Source={id:editing?draft.id:String(fields.get("id")??"").trim(),
    name:String(fields.get("name")??"").trim(),repository:String(fields.get("repository")??"").trim(),
    branch:String(fields.get("branch")??"").trim(),provider:"git-lfs",catalog:"catalog.json"};
  draft=source;
  await operation(render,async()=>{
    sources=await invoke<Source[]>("save_publishing_source",{source,update:editing});
    probes.delete(source.id);draft=null;editing=false;loaded=true;message="Publishing source saved.";
  });
}
