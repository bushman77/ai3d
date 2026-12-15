import {invoke} from "@tauri-apps/api/core";
import {exportIndustrial,mountIndustrial,type IndustrialDesign,type IndustrialKind,type Vec3} from "./industrialModel";

const kinds:Record<IndustrialKind,string>={refinery:"Refinery",research_bench:"Research bench",fabricator:"Fabricator",equipment_locker:"Equipment locker"};
let scope="", rows:IndustrialDesign[]=[], draft:IndustrialDesign|null=null, saved:IndustrialDesign|null=null;
let pending=false,loaded=false,error="",notice="",epoch=0;
const esc=(s:unknown)=>String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]!));
const key=(r:string,p:string)=>r+"\n"+p;

function reset(repository:string,project:string){
  const next=key(repository,project);
  if(scope===next)return;
  scope=next;rows=[];draft=null;saved=null;pending=false;loaded=false;error="";notice="";epoch++;
}

export async function loadIndustrial(repository:string,project:string,render:()=>void){
  reset(repository,project);
  if(!project||pending)return;
  const ticket=++epoch;pending=true;error="";render();
  try{const result=await invoke<IndustrialDesign[]>("industrial_list",{repository,projectId:project});
    if(ticket===epoch){rows=result;loaded=true;}}
  catch(e){if(ticket===epoch)error=String(e);}
  finally{if(ticket===epoch){pending=false;render();}}
}

function newDesign(project:string):IndustrialDesign{
  return {schema:"ai3d.industrial_design.v1",id:"public-refinery",project_id:project,runtime_id:"public-refinery",
    name:"Public refinery",kind:"refinery",dimensions_m:[4,3,3],interaction_m:[0,0,2.5],interaction_radius_m:1,color:"#607d8b"};
}
const button=(action:string,label:string,extra="")=>'<button type="button" data-industrial-action="'+action+'" '+extra+' '+(pending?'disabled':'')+'>'+label+'</button>';
const num=(name:string,value:number,min:number,max:number)=>'<label>'+esc(name)+'<input type="number" name="'+esc(name)+'" value="'+value+'" step="0.01" min="'+min+'" max="'+max+'" required></label>';
const textField=(label:string,name:string,value:string,disabled=false)=>'<label>'+esc(label)+'<input name="'+name+'" value="'+esc(value)+'" required maxlength="100" '+(disabled?"readonly":"")+'></label>';
function readForm(root:ParentNode):IndustrialDesign|null{
  const form=root.querySelector<HTMLFormElement>("#industrial-form");
  if(!draft||!form?.reportValidity())return null;
  const f=new FormData(form);
  const str=(k:string)=>String(f.get(k)??"").trim(), n=(k:string)=>Number(f.get(k));
  return {...draft,name:str("name"),id:str("id"),runtime_id:str("runtime_id"),kind:str("kind") as IndustrialKind,
    dimensions_m:[n("Width (X)"),n("Height (Y)"),n("Depth (Z)")],interaction_m:[n("Anchor X"),n("Anchor Y"),n("Anchor Z")],
    interaction_radius_m:n("Interaction radius"),color:str("color")};
}

export function industrialView(repository:string,project:string){
  reset(repository,project);
  const head='<h1>Industrial Equipment</h1><p class="lead">Project-owned interactive machine designs and local GLB previews.</p>';
  if(!project)return head+'<section class="panel"><p>Open a game project first.</p><button data-page="Projects">Manage projects</button></section>';
  const messages=(error?'<p class="notice error" role="alert">'+esc(error)+'</p>':"")+(notice?'<p class="notice" role="status">'+esc(notice)+'</p>':"")+(pending?'<p role="status">Working…</p>':"");
  if(!draft)return head+messages+'<section class="panel"><div class="section-head"><h2>Designs</h2><div class="actions">'+button("new","+ Create New")+button("refresh","Refresh")+'</div></div>'+
    (rows.length?'<div class="asset-card-grid">'+rows.map(d=>'<div class="panel"><h3>'+esc(d.name)+'</h3><p>'+esc(kinds[d.kind])+' · '+d.dimensions_m.join(" × ")+' m</p><p class="path">'+esc(d.runtime_id)+'</p>'+button("open","Open",'data-industrial-id="'+esc(d.id)+'"')+'</div>').join("")+'</div>':'<p class="muted">'+(loaded?"No industrial equipment designs yet.":"Load project designs.")+'</p>')+'</section>';
  const d=draft;
  return head+messages+'<div class="actions">'+button("back","← Designs")+'</div><div class="asset-inspector"><div><div data-industrial-preview style="height:420px;min-height:300px;border:1px solid #344554;border-radius:8px;overflow:hidden"></div><p class="muted">Orbit and zoom · amber collision envelope · green interaction marker and range. Preview shows the saved specification, or initial draft.</p></div><aside><form id="industrial-form" class="panel"><h3>Machine specification</h3>'+
    textField("Name","name",d.name)+textField("Design ID","id",d.id,!!saved)+textField("Runtime ID","runtime_id",d.runtime_id,!!saved)+
    '<label>Facility type<select name="kind" '+(saved?'disabled':'')+'>'+Object.entries(kinds).map(([k,v])=>'<option value="'+k+'" '+(d.kind===k?'selected':'')+'>'+v+'</option>').join("")+'</select></label>'+
    (saved?'<input type="hidden" name="kind" value="'+esc(d.kind)+'">':"")+
    num("Width (X)",d.dimensions_m[0],.5,30)+num("Height (Y)",d.dimensions_m[1],.5,30)+num("Depth (Z)",d.dimensions_m[2],.5,30)+
    '<label>Primary colour<input type="color" name="color" value="'+esc(d.color)+'"></label><h3>Interaction anchor · local metres</h3>'+
    num("Anchor X",d.interaction_m[0],-15,15)+num("Anchor Y",d.interaction_m[1],0,30)+num("Anchor Z",d.interaction_m[2],0,20)+num("Interaction radius",d.interaction_radius_m,.25,5)+
    '<p class="muted">Origin at floor centre; +Y up; +Z front. The interaction point must be outside the collider.</p></form><div class="actions">'+button("save","Save design")+button("generate","Generate local GLB",saved?"":"disabled")+'</div><p class="muted">Local draft only. No world placement, commissioning, gameplay configuration or publishing.</p></aside></div>';
}

export function mountIndustrialPreview(host:HTMLElement){
  if(!draft)return ()=>{};
  try{return mountIndustrial(host,saved??draft);}catch(e){host.textContent=String(e);return ()=>{};}
}

export async function industrialClick(target:HTMLElement,repository:string,project:string,root:ParentNode,render:()=>void){
  reset(repository,project);if(!project||pending)return;
  const action=target.dataset.industrialAction;
  error="";notice="";
  if(action==="refresh"){await loadIndustrial(repository,project,render);return;}
  if(action==="new"){draft=newDesign(project);saved=null;render();return;}
  if(action==="back"){draft=null;saved=null;render();return;}
  if(action==="open"){saved=rows.find(d=>d.id===target.dataset.industrialId)??null;draft=saved?structuredClone(saved):null;render();return;}
  if(action!=="save"&&action!=="generate")return;
  const next=readForm(root);if(!next)return;
  if(action==="generate"&&(!saved||JSON.stringify(next)!==JSON.stringify(saved))){
    draft=next;error="Save changes before generating a GLB.";render();return;
  }
  draft=next;const ticket=++epoch;pending=true;render();
  try{
    if(action==="save"){
      const result=await invoke<IndustrialDesign>("industrial_save",{repository,projectId:project,design:next,update:!!saved});
      if(ticket===epoch){saved=result;draft=structuredClone(result);rows=[...rows.filter(d=>d.id!==result.id),result].sort((a,b)=>a.name.localeCompare(b.name));notice="Design saved locally.";}
    }else{
      const bytes=await exportIndustrial(next);
      if(ticket!==epoch)return;
      const path=await invoke<string>("industrial_store_preview",{repository,projectId:project,design:next,bytes:Array.from(bytes)});
      if(ticket===epoch)notice="GLB and collision/interaction manifest saved: "+path;
    }
  }catch(e){if(ticket===epoch)error=String(e);}
  finally{if(ticket===epoch){pending=false;render();}}
}
