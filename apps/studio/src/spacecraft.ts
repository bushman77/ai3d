import {invoke} from "@tauri-apps/api/core";
import {exportShip,mountShip} from "./spacecraftGenerator";
type Design={schema:string;id:string;project_id:string;name:string;runtime_id:string;role:string;crew:number;length_m:number;width_m:number;engines:number;prompt:string};
const esc=(v:unknown)=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"} as Record<string,string>)[c]);
let scope="",rows:Design[]=[],draft:Design|null=null,editing=false,pending=false,loaded=false,error="",notice="",tab="designs",epoch=0;
let preview:Design|null=null;
export function mountSpacecraftPreview(host:HTMLElement){if(!preview)return ()=>{};try{return mountShip(host,preview);}catch(e){host.textContent=String(e);return ()=>{};}}
const key=(r:string,p:string)=>r+"\n"+p;
function reset(r:string,p:string){if(scope===key(r,p))return;scope=key(r,p);rows=[];draft=null;preview=null;editing=false;pending=false;loaded=false;error="";notice="";tab="designs";epoch++;}
export async function loadSpacecraft(repository:string,project:string,render:()=>void){
  reset(repository,project);if(!project||pending)return;
  const ticket=++epoch;pending=true;error="";render();
  try{const next=await invoke<Design[]>("spacecraft_list",{repository,projectId:project});if(ticket===epoch){rows=next;loaded=true;}}
  catch(e){if(ticket===epoch)error=String(e);}
  finally{if(ticket===epoch){pending=false;render();}}
}
const button=(action:string,label:string)=>'<button type="button" data-sc-action="'+action+'" '+(pending?"disabled":"")+'>'+label+'</button>';
export function spacecraftView(repository:string,project:string,components:()=>string){
  reset(repository,project);
  const status=(error?'<p class="notice error" role="alert">'+esc(error)+'</p>':"")+(notice?'<p class="notice" role="status">'+esc(notice)+'</p>':"");
  const tabs='<div class="character-library-tabs">'+["designs","components","generators"].map(t=>'<button type="button" data-sc-action="tab-'+t+'" aria-pressed="'+(tab===t)+'">'+t[0].toUpperCase()+t.slice(1)+'</button>').join("")+'</div>';
  if(tab==="components")return '<h1>Spacecraft</h1>'+tabs+components();
  if(preview&&tab==="designs")return '<h1>'+esc(preview.name)+' · Procedural preview</h1>'+tabs+status+'<div class="actions">'+button("close-preview","Back to designs")+'</div><div data-sc-preview style="height: min(65vh, 720px); min-height: 320px; width:100%; overflow:hidden"></div><p class="muted">Original native procedural draft · bow +X, up +Y · no AI inference or imported components yet.</p>';
  if(tab==="generators")return '<h1>Spacecraft</h1>'+tabs+'<section class="panel"><h2>Procedural generators</h2><p>Native scout generator available: open a saved design and choose Generate preview. Third-party Blender generators are not integrated yet.</p></section>';
  if(!project)return '<h1>Spacecraft</h1>'+tabs+'<section class="panel"><p>Open a game project before creating a spacecraft design.</p><button data-page="Projects">Open Projects</button></section>';
  if(draft){
    const d=draft;
    const field=(label:string,name:string,value:unknown,type="text",extra="")=>'<label>'+label+'<input name="'+name+'" type="'+type+'" value="'+esc(value)+'" '+extra+' required></label>';
    return '<h1>'+esc(editing?d.name:"Create spacecraft")+'</h1>'+tabs+status+'<section class="panel"><form id="spacecraft-form">'+field("Name","name",d.name)+field("Design ID","id",d.id,"text",editing?"readonly":"pattern=\"[a-z][a-z0-9-]{0,63}\"")+field("Runtime model ID","runtime_id",d.runtime_id,"text",editing?"readonly":"pattern=\"[a-z][a-z0-9-]{0,63}\"")+field("Role","role",d.role)+field("Crew","crew",d.crew,"number",'min="1" max="10000" step="1"')+field("Length (m)","length_m",d.length_m,"number",'min="0.1" max="100000" step="any"')+field("Width (m)","width_m",d.width_m,"number",'min="0.1" max="100000" step="any"')+field("Engines","engines",d.engines,"number",'min="1" max="128" step="1"')+'<label>AI design brief<textarea name="prompt" required rows="6">'+esc(d.prompt)+'</textarea></label><p class="muted">Save changes before generating. Native procedural preview uses dimensions and engine count; AI interpretation of the brief is not connected yet.</p><div class="actions"><button type="button" class="primary" data-sc-action="save" '+(pending?"disabled":"")+'>Save design</button>'+(editing?button("generate","Generate preview"):"")+button("back","Back")+'</div></form></section>';
  }
  return '<h1>Spacecraft</h1><p class="lead">Project-owned editable designs · shared components</p>'+tabs+status+'<div class="actions">'+button("new","+ Create New")+button("refresh","Refresh")+'</div>'+(pending?'<p>Reading spacecraft designs…</p>':!loaded?'<p>Designs not loaded.</p>':!rows.length?'<div class="empty">No spacecraft designs. Create your first design.</div>':'<div class="project-grid">'+rows.map(d=>'<button class="project-card" data-sc-action="open" data-sc-id="'+esc(d.id)+'"><span class="project-art worlds"><span>◇</span><small>Design specification</small></span><span class="project-info"><strong>'+esc(d.name)+'</strong><span>'+esc(d.role)+'</span><small>'+d.length_m+' m · '+d.engines+' engines</small></span></button>').join("")+'</div>');
}
function capture(root:ParentNode){const form=root.querySelector<HTMLFormElement>("#spacecraft-form");if(!draft||!form)return;const f=new FormData(form);for(const k of ["name","id","runtime_id","role","prompt"] as const)draft[k]=String(f.get(k)??draft[k]);for(const k of ["crew","length_m","width_m","engines"] as const)draft[k]=Number(f.get(k));}
export async function spacecraftClick(target:HTMLElement,repository:string,project:string,root:ParentNode,render:()=>void){
  reset(repository,project);if(pending)return;capture(root);const action=target.dataset.scAction;
  if(action?.startsWith("tab-")){tab=action.slice(4);render();return;}
  if(action==="refresh"){await loadSpacecraft(repository,project,render);return;}
  if(action==="new"&&project){const first=project==="spacenova"&&rows.length===0;draft={schema:"ai3d.spacecraft_design.v1",project_id:project,id:first?"sunracer":"",name:first?"SunRacer":"",runtime_id:first?"spacenova":"",role:"Light exploration spacecraft",crew:1,length_m:12,width_m:10,engines:2,prompt:"Compact angular reinforced hull, twin main engines, enclosed forward canopy, metallic blue, silver and charcoal."};editing=false;notice="";error="";render();return;}
  if(action==="open"){const d=rows.find(v=>v.id===target.dataset.scId);if(d){draft={...d};editing=true;error="";notice="";render();}return;}
  if(action==="close-preview"){preview=null;draft=null;render();return;}
  if(action==="generate"&&draft&&editing){const saved=rows.find(d=>d.id===draft?.id);if(!saved||JSON.stringify(saved)!==JSON.stringify(draft)){error="Save design changes before generating.";render();return;}const ticket=++epoch;pending=true;error="";notice="";render();try{const bytes=await exportShip(saved);const path=await invoke<string>("spacecraft_store_preview",{repository,projectId:project,designId:saved.id,bytes:Array.from(bytes)});if(ticket===epoch){preview={...saved};notice="Generated GLB: "+path;}}catch(e){if(ticket===epoch)error=String(e);}finally{if(ticket===epoch){pending=false;render();}}return;}
  if(action==="back"){draft=null;error="";render();return;}
  if(action==="save"&&draft){const form=root.querySelector<HTMLFormElement>("#spacecraft-form");if(!form?.reportValidity())return;const ticket=++epoch;pending=true;error="";notice="";render();try{const saved=await invoke<Design>("spacecraft_save",{repository,projectId:project,design:draft,update:editing});if(ticket===epoch){rows=[...rows.filter(d=>d.id!==saved.id),saved].sort((a,b)=>a.name.localeCompare(b.name));draft=null;loaded=true;notice="Saved "+saved.name+".";}}catch(e){if(ticket===epoch)error=String(e);}finally{if(ticket===epoch){pending=false;render();}}}
}
