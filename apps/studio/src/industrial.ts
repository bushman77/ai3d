import {invoke} from "@tauri-apps/api/core";
import {exportIndustrial,mountIndustrial,loadEquipmentMesh,disposeIndustrial,type IndustrialDesign,type IndustrialKind,type Vec3} from "./industrialModel";

const kinds:Record<IndustrialKind,string>={custom:"Prompt-generated",refinery:"Refinery",research_bench:"Research bench",fabricator:"Fabricator",equipment_locker:"Equipment locker",territorial_claim:"Territorial Claim (Deed)"};
let scope="", rows:IndustrialDesign[]=[], draft:IndustrialDesign|null=null, saved:IndustrialDesign|null=null;
type EquipmentMedia={sha256:string;base64:string};
let concept:EquipmentMedia|null=null,conceptPrompt="",meshCache:EquipmentMedia|null=null;
let pending=false,loaded=false,error="",notice="",epoch=0,pendingLabel="",instruction="";
async function media(repository:string,project:string,sha256:string,format:"png"|"glb"){
  if(format==="glb"&&meshCache?.sha256===sha256)return meshCache;
  const result=await invoke<EquipmentMedia>("industrial_media",{repository,projectId:project,sha256,format});
  if(result.sha256!==sha256)throw Error("Equipment media identity mismatch.");
  if(format==="glb"&&scope===key(repository,project))meshCache=result;
  return result;
}
async function generatedModel(d:IndustrialDesign,repository:string,project:string){
  if(!d.mesh_sha256)return undefined;
  const source=await media(repository,project,d.textured_mesh_sha256||d.mesh_sha256,"glb");
  return loadEquipmentMesh(d,source.base64);
}
const esc=(s:unknown)=>String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]!));
const key=(r:string,p:string)=>r+"\n"+p;

function reset(repository:string,project:string){
  const next=key(repository,project);
  if(scope===next)return;
  scope=next;rows=[];draft=null;saved=null;pending=false;loaded=false;error="";notice="";pendingLabel="";instruction="";concept=null;conceptPrompt="";meshCache=null;epoch++;
}

export async function loadIndustrial(repository:string,project:string,render:()=>void){
  reset(repository,project);
  if(!project||pending)return;
  const ticket=++epoch;pending=true;pendingLabel="Loading designs…";error="";render();
  try{const result=await invoke<IndustrialDesign[]>("industrial_list",{repository,projectId:project});
    if(ticket===epoch){rows=result;loaded=true;}}
  catch(e){if(ticket===epoch)error=String(e);}
  finally{if(ticket===epoch){pending=false;render();}}
}

function newDesign(project:string,kind:IndustrialKind="custom"):IndustrialDesign{
  const defaults:Record<IndustrialKind,{id:string;name:string;dimensions:Vec3;anchor:Vec3;radius:number}>={
    custom:{id:"equipment-"+crypto.randomUUID().slice(0,8),name:"New equipment",dimensions:[1,1,1],anchor:[0,0,.95],radius:.75},
    refinery:{id:"public-refinery",name:"Public refinery",dimensions:[4,3,3],anchor:[0,0,2.5],radius:1},
    research_bench:{id:"research-bench",name:"Research bench",dimensions:[2,1.6,1],anchor:[0,0,1.25],radius:1},
    fabricator:{id:"fabricator",name:"Fabricator",dimensions:[3,2.5,2],anchor:[0,0,1.75],radius:1},
    equipment_locker:{id:"equipment-locker",name:"Equipment locker",dimensions:[1.4,2,0.8],anchor:[0,0,1.1],radius:.8},
    territorial_claim:{id:"territorial-claim",name:"Territorial Claim",dimensions:[.65,1.25,.55],anchor:[0,0,.85],radius:.75}
  };
  const preset=defaults[kind];
  return {schema:"ai3d.industrial_design.v1",id:preset.id,project_id:project,runtime_id:preset.id,
    name:preset.name,kind,dimensions_m:preset.dimensions,interaction_m:preset.anchor,interaction_radius_m:preset.radius,color:"#607d8b"};
}

export function industrialKindChange(target:HTMLSelectElement,render:()=>void){
  if(!draft||saved||pending||target.name!=="kind"||!target.closest("#industrial-form"))return false;
  const kind=target.value as IndustrialKind;
  if(!Object.prototype.hasOwnProperty.call(kinds,kind)||kind===draft.kind)return false;
  instruction=document.querySelector<HTMLTextAreaElement>("#equipment-prompt")?.value??instruction;
  draft=newDesign(draft.project_id,kind);concept=null;conceptPrompt="";error="";notice=kind==="custom"?"Enter a prompt to generate geometry.":"Loaded "+kinds[kind]+" optional preset.";render();
  return true;
}
const button=(action:string,label:string,extra="")=>'<button type="button" data-industrial-action="'+action+'" '+extra+' '+(pending?'disabled':'')+'>'+label+'</button>';
const num=(name:string,value:number,min:number,max:number)=>'<label>'+esc(name)+'<input type="number" name="'+esc(name)+'" value="'+value+'" step="any" min="'+min+'" max="'+max+'" required></label>';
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
  const head='<h1>Equipment</h1><p class="lead">Design equipment, tools and props. Export portable 3D assets.</p>';
  if(!project)return head+'<section class="panel"><p>Open a game project first.</p><button data-page="Projects">Manage projects</button></section>';
  const messages=(error?'<p class="notice error" role="alert">'+esc(error)+'</p>':"")+(notice?'<p class="notice" role="status">'+esc(notice)+'</p>':"")+(pending?'<p class="notice" role="status" aria-live="polite">'+esc(pendingLabel||"Working…")+'</p>':"");
  if(!draft)return head+messages+'<section class="panel"><div class="section-head"><h2>Designs</h2><div class="actions">'+button("new","+ Create New")+button("refresh","Refresh")+'</div></div>'+
    (rows.length?'<div class="asset-card-grid">'+rows.map(d=>'<div class="panel"><h3>'+esc(d.name)+'</h3><p>'+esc(kinds[d.kind])+' · '+d.dimensions_m.join(" × ")+' m</p><p class="path">'+esc(d.runtime_id)+'</p>'+button("open","Open",'data-industrial-id="'+esc(d.id)+'"')+'</div>').join("")+'</div>':'<p class="muted">'+(loaded?"No equipment designs yet.":"Load project designs.")+'</p>')+'</section>';
  const d=draft,hasGeometry=d.kind!=="custom"||!!d.parts?.length||!!d.mesh_sha256;
  const promptPanel='<section class="panel equipment-prompt"><h2>AI design prompt</h2><p class="muted">Generate a concept with Qwen Image, reconstruct it with Hunyuan3D, then apply textures with Paint3D. Use your chosen physical dimensions for the resulting model.</p><textarea id="equipment-prompt" rows="4" maxlength="4000" '+(pending?'disabled':'')+' placeholder="Describe the object, its form, materials, dimensions and distinctive details…">'+esc(instruction)+'</textarea><div class="actions">'+button("concept","Generate concept image",'class="primary"')+button("mesh","Build 3D mesh",concept?'class="primary"':"disabled")+button("texture",d.textured_mesh_sha256?"Regenerate textures":"Apply textures",d.mesh_sha256&&d.concept_sha256?'class="primary"':"disabled")+'<button data-page="Model Hub">Model Hub</button></div>'+
    (concept?'<figure class="equipment-concept"><img alt="Generated equipment concept for review" src="data:image/png;base64,'+esc(concept.base64)+'"><figcaption>Review the concept before building its mesh. Apply textures uses the reference linked to the reconstructed mesh.</figcaption></figure>':"")+
    '<details class="industrial-advanced"><summary>Optional · fast procedural blockout</summary>'+button("ai","Generate / refine blockout")+'<p class="muted">Reasoning LLM only; not the image-to-mesh pipeline.</p></details></section>';

  return head+'<div class="industrial-toolbar">'+button("back","← Designs")+button("preview","Update preview",hasGeometry?"":"disabled")+button("save","Save design",hasGeometry?"":"disabled")+button("export","Export GLB + metadata…",hasGeometry?'class="primary"':"disabled")+'</div>'+messages+'<div class="asset-inspector"><div>'+promptPanel+'<div data-industrial-preview style="height:420px;min-height:300px;border:1px solid #344554;border-radius:8px;overflow:hidden"></div><p class="muted">Orbit and zoom · amber collision envelope · green interaction marker and range. Use Update preview to inspect edits before saving. The green ring is interaction range, not claim territory.</p></div><aside><form id="industrial-form" class="panel" '+(pending?'inert':'')+'><h3>Equipment specification</h3>'+
    textField("Name","name",d.name)+textField("Design ID","id",d.id,!!saved)+textField("Runtime ID","runtime_id",d.runtime_id,!!saved)+
    '<label>Equipment type<select name="kind" '+(saved?'disabled':'')+'>'+Object.entries(kinds).map(([k,v])=>'<option value="'+k+'" '+(d.kind===k?'selected':'')+'>'+v+'</option>').join("")+'</select></label>'+
    (saved?'<input type="hidden" name="kind" value="'+esc(d.kind)+'">':"")+
    num("Width (X)",d.dimensions_m[0],.05,30)+num("Height (Y)",d.dimensions_m[1],.05,30)+num("Depth (Z)",d.dimensions_m[2],.05,30)+
    '<label>Untextured preview colour<input type="color" name="color" value="'+esc(d.color)+'"></label><h3>Interaction anchor · local metres</h3>'+
    num("Anchor X",d.interaction_m[0],-15,15)+num("Anchor Y",d.interaction_m[1],0,30)+num("Anchor Z",d.interaction_m[2],0,20)+num("Interaction radius",d.interaction_radius_m,.25,5)+
    '<p class="muted">Dimensions are maximum mesh bounds in metres. Generated meshes are fitted uniformly. Origin at floor centre; +Y up; +Z front. Interaction must be outside the collider.</p></form><details class="industrial-advanced"><summary>Advanced · local preview files</summary>'+button("generate","Generate local GLB",saved?"":"disabled")+'<p class="muted">Optional project-local preview cache. Not required for export.</p></details><p class="muted">Export uses the current design, even if unsaved. Choose a destination folder; no game installation.</p></aside></div>';
}

export function mountIndustrialPreview(host:HTMLElement,repository:string,project:string){
  if(!draft)return ()=>{};
  const prompt=host.parentElement?.querySelector<HTMLTextAreaElement>("#equipment-prompt");
  if(prompt)prompt.oninput=()=>{instruction=prompt.value;};
  const d=draft;
  if(d.mesh_sha256){
    let closed=false,cleanup:(()=>void)|undefined;
    host.textContent="Loading generated mesh…";
    void generatedModel(d,repository,project).then(model=>{
      if(!model)return;
      if(closed){disposeIndustrial(model);return;}
      host.textContent="";
      try{cleanup=mountIndustrial(host,d,model);}catch(e){disposeIndustrial(model);host.textContent=String(e);}
    }).catch(e=>{if(!closed)host.textContent=String(e);});
    return ()=>{closed=true;cleanup?.();};
  }
  if(d.kind==="custom"&&!d.parts?.length){host.textContent="Generate a concept image, then build its 3D mesh.";host.classList.add("equipment-empty-preview");return ()=>{};}
  try{return mountIndustrial(host,d);}catch(e){host.textContent=String(e);return ()=>{};}
}

export async function industrialClick(target:HTMLElement,repository:string,project:string,root:ParentNode,render:()=>void){
  reset(repository,project);if(!project||pending)return;
  const action=target.dataset.industrialAction;
  error="";notice="";
  if(action==="refresh"){await loadIndustrial(repository,project,render);return;}
  if(action==="new"){draft=newDesign(project);saved=null;instruction="";concept=null;conceptPrompt="";render();return;}
  if(action==="back"){draft=null;saved=null;instruction="";concept=null;conceptPrompt="";render();return;}
  if(action==="open"){
    saved=rows.find(d=>d.id===target.dataset.industrialId)??null;draft=saved?structuredClone(saved):null;instruction=draft?.prompt??"";
    concept=null;conceptPrompt=instruction;const ticket=++epoch;
    if(draft?.concept_sha256){
      pending=true;pendingLabel="Loading reference image…";render();
      try{const result=await media(repository,project,draft.concept_sha256,"png");if(ticket===epoch)concept=result;}
      catch(e){if(ticket===epoch)error=String(e);}
      finally{if(ticket===epoch){pending=false;pendingLabel="";render();}}
    }else render();
    return;
  }
  instruction=root.querySelector<HTMLTextAreaElement>("#equipment-prompt")?.value??instruction;
  if(action==="concept"||action==="mesh"||action==="texture"){
    if(!draft)return;
    if(action==="concept"&&!instruction.trim()){error="Enter an object description first.";render();return;}
    if(action==="mesh"&&!concept){error="Generate and review a concept image first.";render();return;}
    const current=readForm(root);if(!current)return;
    if(action==="texture"&&(!current.mesh_sha256||!current.concept_sha256)){error="Build a mesh from a concept first.";render();return;}
    const ticket=++epoch,description=instruction.trim(),reference=concept;
    pending=true;pendingLabel=action==="concept"?"Qwen Image is generating the concept…":action==="texture"?"Paint3D is applying concept-guided textures…":"Hunyuan3D and Blender are reconstructing the mesh…";render();
    try{
      if(action==="concept"){
        const result=await invoke<EquipmentMedia>("industrial_concept",{repository,projectId:project,instruction:description});
        if(ticket===epoch){concept=result;conceptPrompt=description;draft=current;notice="Concept ready. Inspect the reference, then select Build 3D mesh.";}
      }else if(action==="texture"){
        const result=await invoke<EquipmentMedia>("industrial_texture",{repository,projectId:project,design:current});
        if(ticket===epoch){
          const next:IndustrialDesign={...current,textured_mesh_sha256:result.sha256};
          const check=await loadEquipmentMesh(next,result.base64);disposeIndustrial(check);
          if(ticket===epoch){meshCache=result;draft=next;notice="Textures applied. Inspect the result, then save or export. Original mesh and concept preserved.";}
        }
      }else if(reference){
        const result=await invoke<EquipmentMedia>("industrial_mesh",{repository,projectId:project,conceptSha256:reference.sha256});
        if(ticket===epoch){
          const next:IndustrialDesign={...current,mesh_sha256:result.sha256,concept_sha256:reference.sha256,textured_mesh_sha256:undefined,prompt:conceptPrompt,parts:[]};
          const check=await loadEquipmentMesh(next,result.base64);disposeIndustrial(check);
          if(ticket===epoch){meshCache=result;draft=next;notice="Reconstructed mesh ready. Inspect scale and orientation, then Apply textures.";}
        }
      }
    }catch(e){if(ticket===epoch)error=String(e);}
    finally{if(ticket===epoch){pending=false;pendingLabel="";render();}}
    return;
  }
  if(action==="ai"){
    if(!draft)return;
    if(!instruction.trim()){error="Enter an object description first.";render();return;}
    const current=readForm(root);if(!current)return;
    const ticket=++epoch;pending=true;pendingLabel="Reasoning model is designing geometry…";render();
    try{
      const result=await invoke<IndustrialDesign>("industrial_ai_plan",{repository,projectId:project,design:current,instruction:instruction.trim()});
      if(ticket===epoch){draft=result;concept=null;conceptPrompt="";notice="AI generated "+(result.parts?.length??0)+" geometry parts, fitted to the declared envelope. Inspect the model, then save or export.";}
    }catch(e){if(ticket===epoch)error=String(e);}
    finally{if(ticket===epoch){pending=false;pendingLabel="";render();}}
    return;
  }
  if(action!=="save"&&action!=="generate"&&action!=="preview"&&action!=="export")return;
  const next=readForm(root);if(!next)return;
  if(action==="preview"){draft=next;notice="Unsaved preview updated. Save design before generating a GLB.";render();return;}
  if(action==="generate"&&(!saved||JSON.stringify(next)!==JSON.stringify(saved))){
    draft=next;error="Save changes before generating a project-local preview, or use Export directly.";render();return;
  }
  draft=next;const ticket=++epoch;pending=true;
  pendingLabel=action==="save"?"Saving design…":"Generating and checking GLB…";render();
  try{
    if(action==="save"){
      const result=await invoke<IndustrialDesign>("industrial_save",{repository,projectId:project,design:next,update:!!saved});
      if(ticket===epoch){saved=result;draft=structuredClone(result);rows=[...rows.filter(d=>d.id!==result.id),result].sort((a,b)=>a.name.localeCompare(b.name));notice="Design saved locally.";}
    }else{
      const bytes=await withTimeout((async()=>exportIndustrial(next,await generatedModel(next,repository,project)))(),45_000,"GLB generation did not finish. Try exporting again; no files were written.");
      if(ticket!==epoch)return;
      if(action==="export"){
        pendingLabel="Choose an export folder in the native dialog.";render();
        const result=await invoke<{directory:string;model:string;manifest:string;glb_bytes:number}|null>("industrial_export",{repository,projectId:project,design:next,bytes:Array.from(bytes)});
        if(ticket===epoch)notice=result?"Export complete: "+result.directory+" · "+result.glb_bytes.toLocaleString()+" bytes. GLB and asset JSON saved.":"Export cancelled. No files written.";
      }else{
        pendingLabel="Writing local preview files…";render();
        const path=await invoke<string>("industrial_store_preview",{repository,projectId:project,design:next,bytes:Array.from(bytes)});
        if(ticket===epoch)notice="GLB and collision/interaction manifest saved: "+path;
      }
    }
  }catch(e){if(ticket===epoch)error="Action failed: "+String(e);}
  finally{if(ticket===epoch){pending=false;pendingLabel="";render();}}
}

// Bound asynchronous browser-side GLB work; the native chooser is intentionally
// not timed out while the user is deciding where to save.
function withTimeout<T>(work:Promise<T>,ms:number,message:string):Promise<T>{
  return new Promise((resolve,reject)=>{
    const timer=window.setTimeout(()=>reject(new Error(message)),ms);
    work.then(value=>{window.clearTimeout(timer);resolve(value);},error=>{window.clearTimeout(timer);reject(error);});
  });
}
