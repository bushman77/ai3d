import {invoke} from "@tauri-apps/api/core";
import type {CollisionReport,CollisionFinding} from "./spatialCollision";
import {componentIndexFromName,type CorrectionProposal} from "./interferenceCorrection";
import {defaultBudget,type GeometryBudget,type BudgetReport,type OptimizationProfile} from "./assemblyBudget";
import {captureShipReview,preflightShipProposal,type ProposalPreflight,exportShip,mountShip,defaultTuning,uniqueComponents,type Tuning,type ShipComponent,type ShipPlacement,proposeCorrection} from "./spacecraftGenerator";
type Design={schema:string;id:string;project_id:string;name:string;runtime_id:string;role:string;crew:number;length_m:number;width_m:number;engines:number;prompt:string;tuning:Tuning;components:ShipComponent[];budget:GeometryBudget;runtime_budget:GeometryBudget|null;optimization_profile:OptimizationProfile|null};
const esc=(v:unknown)=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"} as Record<string,string>)[c]);
let scope="",rows:Design[]=[],draft:Design|null=null,editing=false,pending=false,loaded=false,error="",notice="",tab="designs",epoch=0;
let preview:Design|null=null,previewBytes:Uint8Array|null=null,collisionReport:CollisionReport|null=null,performanceReport:BudgetReport|null=null;
let previewDirty=false,selectedAttachment:number|null=null;
// OPT-005B: the diagnostics finding under review, and its correction proposal.
let selectedFinding:number|null=null,correction:CorrectionProposal|null=null,correcting=false;
type VisionReview={model:string;provider:string;review:string};
let visualReview:VisionReview|null=null;
type Proposal={tuning:Tuning;explanation:string;components:ShipComponent[];candidates:string[];preflight?:ProposalPreflight;preflightError?:string};
let proposal:Proposal|null=null, refinement="Make this spacecraft more industrial and realistic within the supported parameters.";
export function mountSpacecraftPreview(host:HTMLElement,repository:string,render:()=>void){if(!preview||!previewBytes)return ()=>{};try{return mountShip(host,preview,previewBytes,pending?undefined:{selected:selectedAttachment,onSelect:index=>{selectedAttachment=index;},onEdit:(index,placement)=>{void editPreview(repository,index,placement,render);},onError:message=>{error=message;render();}});}catch(e){host.textContent=String(e);return ()=>{};}}
async function editPreview(repository:string,index:number,placement:ShipPlacement,render:()=>void){
  if(!preview||pending||!preview.components[index]?.placement)return;
  const next:Design={...preview,components:preview.components.map((part,n)=>n===index?{...part,placement}:part)};
  const ticket=++epoch;pending=true;error="";notice="Resolving edited attachment…";render();
  try{
    let diagnostics:CollisionReport|null=null,budgetResult:BudgetReport|null=null;
    const bytes=await exportShip(next,repository,(_,report,budget)=>{diagnostics=report;budgetResult=budget;});
    if(ticket===epoch){preview=next;visualReview=null;previewBytes=bytes;collisionReport=diagnostics;performanceReport=budgetResult;previewDirty=true;notice="Unsaved viewport edit · surface placement, interference and budgets recalculated.";}
  }catch(e){if(ticket===epoch){error=String(e);notice="Edit rejected; previous preview retained.";}}
  finally{if(ticket===epoch){pending=false;render();}}
}
const key=(r:string,p:string)=>r+"\n"+p;
function reset(r:string,p:string){if(scope===key(r,p))return;scope=key(r,p);rows=[];draft=null;preview=null;previewBytes=null;collisionReport=null;performanceReport=null;previewDirty=false;selectedAttachment=null;visualReview=null;proposal=null;editing=false;pending=false;loaded=false;error="";notice="";tab="designs";epoch++;}
export async function loadSpacecraft(repository:string,project:string,render:()=>void){
  reset(repository,project);if(!project||pending)return;
  const ticket=++epoch;pending=true;error="";render();
  try{const next=await invoke<Design[]>("spacecraft_list",{repository,projectId:project});if(ticket===epoch){rows=next;loaded=true;}}
  catch(e){if(ticket===epoch)error=String(e);}
  finally{if(ticket===epoch){pending=false;render();}}
}
const button=(action:string,label:string)=>'<button type="button" data-sc-action="'+action+'" '+(pending?"disabled":"")+'>'+label+'</button>';
// Escape model output before adding only the supported Markdown presentation.
function formatVisualReview(value:string){
  const inline=(line:string)=>esc(line).replace(/\*\*([^*\n]+)\*\*/g,"<strong>$1</strong>");
  return value.split(/\r?\n/).map(line=>{
    const heading=line.match(/^#{1,6}\s+(.+)$/);
    if(heading)return '<h4 style="margin:12px 0 4px">'+inline(heading[1])+'</h4>';
    const numbered=line.match(/^(\d+)\.\s+(.+)$/);
    if(numbered)return '<div style="padding:3px 0 3px 12px">'+esc(numbered[1])+'. '+inline(numbered[2])+'</div>';
    const bullet=line.match(/^[-*]\s+(.+)$/);
    if(bullet)return '<div style="padding:3px 0 3px 12px">• '+inline(bullet[1])+'</div>';
    return line.trim()?'<p style="margin:4px 0">'+inline(line)+'</p>':'';
  }).join("");
}
function visualReviewPanel(){
  return '<section class="panel"><h3>AI visual inspection</h3><p class="muted">Render four clean views of the exported model and send them to the assigned Vision / VLM through the preferred loopback provider. Confirm your provider runs locally. No automatic design changes.</p>'+button("visual-review","Inspect with vision model")+(visualReview?'<p><strong>'+esc(visualReview.model)+' · '+esc(visualReview.provider)+'</strong></p><div>'+formatVisualReview(visualReview.review)+'</div>'+(previewDirty?'<p class="muted">Save viewport edits before using this review as a refinement request.</p>':button("review-refine","Use review as refinement request")):"")+'</section>';
}
function proposalPanel(p:Proposal,d:Design){
  const labels:Record<keyof Tuning,string>={hull_height:"Hull height",hull_width:"Hull width",wing_sweep:"Wing sweep",engine_length:"Engine length",cockpit_length:"Cockpit length",detail_count:"Detail count",primary_color:"Primary color"};
  const tuning=(Object.keys(labels) as (keyof Tuning)[]).filter(k=>d.tuning[k]!==p.tuning[k]);
  const signature=(c:ShipComponent)=>JSON.stringify([c.kit_id,c.path,c.slot,c.placement?[c.placement.anchor,c.placement.offset,c.placement.rotation_deg,c.placement.size_fraction,c.placement.mirror]:null]);
  const old=new Set(d.components.map(signature)),next=new Set(p.components.map(signature));
  const describe=(c:ShipComponent)=>esc(c.path.split("/").pop())+" · "+esc(c.slot)+(c.placement?" · "+esc(c.placement.anchor)+" · offset "+esc(c.placement.offset.join(", "))+" · size "+esc(c.placement.size_fraction)+(c.placement.mirror?" · mirrored":""):" · default placement");
  const added=p.components.filter(c=>!old.has(signature(c))),removed=d.components.filter(c=>!next.has(signature(c)));
  const pre=p.preflight,blocked=Boolean(p.preflightError||!pre||pre.budget.budget.mode==="strict"&&(pre.budget.violations.length||pre.budget.unknown.length));
  return '<section class="panel"><h3>Review proposed changes</h3><p>'+esc(p.explanation)+'</p><h4>Native tuning</h4>'+
    (tuning.length?tuning.map(k=>'<div class="hub-row"><strong>'+esc(labels[k])+'</strong><span>'+esc(d.tuning[k])+' → '+esc(p.tuning[k])+'</span></div>').join(""):'<p class="muted">No tuning changes.</p>')+
    '<h4>Component changes</h4><p>'+p.components.length+' resulting entries · '+added.length+' added or modified · '+removed.length+' removed or modified</p>'+
    added.map(c=>'<p>+ '+describe(c)+'</p>').join("")+removed.map(c=>'<p>− '+describe(c)+'</p>').join("")+
    (p.preflightError?'<p class="notice error">Preflight failed: '+esc(p.preflightError)+'</p>':pre?'<h4>Spatial and budget preflight</h4><p>'+pre.adjustments.length+' mounting offsets adjusted · '+pre.collision.confirmed+' confirmed · '+pre.collision.unresolved+' unresolved</p>'+
      pre.adjustments.map(v=>'<p>'+esc(v)+'</p>').join("")+
      '<p>'+pre.budget.cost.triangles.toLocaleString()+' triangles · '+pre.budget.cost.materials+' materials · '+pre.budget.cost.textures+' textures · '+pre.budget.cost.texture_mib.toFixed(2)+' MiB estimated source texture memory</p>'+
      resourceSavings(pre.budget)+pre.budget.violations.map(v=>'<p class="notice error">'+esc(v)+'</p>').join("")+pre.budget.unknown.map(v=>'<p class="notice">'+esc(v)+'</p>').join("")+
      '<p class="muted">Free-footprint search is conservative and bounded; it is not collision certification. Strict budget violations block approval.</p>':'<p class="muted">Preflight not completed.</p>')+
    '<div class="actions">'+(blocked?'':button("ai-apply","Apply to draft"))+button("ai-discard","Discard")+'</div>'+
    '<details><summary>Developer details · raw proposal and candidate catalogue</summary><pre style="max-height:360px;overflow:auto">'+esc(JSON.stringify({tuning:p.tuning,components:p.components,candidates:p.candidates},null,2))+'</pre></details></section>';
}
function resourceSavings(r:BudgetReport){
  const b=r.original_cost;if(!b)return "";
  return '<p><strong>Lossless resource deduplication</strong> · materials '+b.materials+' → '+r.cost.materials+' · textures '+b.textures+' → '+r.cost.textures+' · source texture estimate '+b.texture_mib.toFixed(2)+' → '+r.cost.texture_mib.toFixed(2)+' MiB</p>';
}
function textureIdentityPanel(r:BudgetReport){
  const report=r.texture_identity;if(!report)return "";
  const rows=report.entries.map(t=>'<tr><td>#'+t.id+' · '+esc(t.name||"Unnamed")+'</td><td>'+esc(t.maps.join(", "))+'</td><td>'+esc(t.hosts.join(", "))+'</td><td>'+esc(t.fingerprint||"Unavailable")+'</td><td>'+t.sourceGroup+'</td><td>'+esc(t.blocked.join(", ")||"None")+'</td></tr>').join("");
  const names=new Map(report.entries.map(t=>[t.id,t.name||"Unnamed"]));
  const pairs=report.pairs.map(pair=>'<tr><td>#'+pair.a+' · '+esc(names.get(pair.a))+' / #'+pair.b+' · '+esc(names.get(pair.b))+'</td><td>'+esc(pair.image)+'</td><td>'+esc(pair.stateDifferences.join(", ")||"None")+'</td><td>'+esc(pair.blocked.join(", ")||"None")+'</td><td>'+ (pair.mergeable?"Equivalent":pair.image==="different"?"Distinct image":pair.image==="unverified"?"Image identity unverified":"Keep separate")+'</td></tr>').join("");
  return '<section class="panel"><h3>Texture identity diagnostics · OPT-003A</h3><p>'+report.entries.length+' source texture objects · '+report.distinctNames+' distinct nonempty names · '+report.fingerprinted+' verified image fingerprints · '+report.candidatePairs+' candidate pairs · '+report.mergeablePairs+' equivalent pairs</p>'+
    (!report.hashAvailable?'<p class="notice error">Web Crypto SHA-256 unavailable in this webview. Independent image identity cannot be verified by the current loader.</p>':report.fingerprinted<report.entries.length?'<p class="notice">Some image fingerprints are unavailable. Missing fingerprints are not proof of different content.</p>':"")+
    (report.truncated?'<p class="notice">Pair comparison or display limit reached; pair counts may be incomplete.</p>':"")+
    '<details open><summary>Compare candidate texture pairs</summary><div style="overflow:auto"><table style="width:100%;text-align:left"><thead><tr><th>Source textures</th><th>Image identity</th><th>Differing state fields</th><th>Unsupported state</th><th>Decision</th></tr></thead><tbody>'+pairs+'</tbody></table></div></details>'+
    '<details><summary>Full source fingerprint inventory</summary><div style="overflow:auto"><table style="width:100%;text-align:left;overflow-wrap:anywhere"><thead><tr><th>Texture</th><th>Maps</th><th>Hosts</th><th>Encoded image fingerprint</th><th>Source group</th><th>Unsupported state</th></tr></thead><tbody>'+rows+'</tbody></table></div></details>'+
    '<p class="muted">Captured before deduplication and resizing. Names only identify candidates, never prove equality. Equal hashes identify matching encoded bytes and MIME; different hashes may still decode to identical pixels. Equivalent pairs are not a count of removable textures. No new merging or UV changes are performed by this diagnostic.</p></section>';
}
function profilePanel(r:BudgetReport){
  const saved=preview?.optimization_profile;
  const matched=!!saved&&saved.inventory_sha256===r.texture_inventory_sha256;
  const text=matched?"Saved profile matches this texture inventory.":saved?"Saved profile is stale; automatic application is disabled. Review and apply the new plan.":"No saved optimization profile.";
  return '<h4>Persistent optimization profile · OPT-004</h4><p>'+esc(text)+'</p>'+
    (r.texture_plan_applied&&!matched&&r.texture_inventory_sha256&&!previewDirty?button("save-texture-profile","Save approved optimization profile"):r.texture_plan_applied&&!r.texture_inventory_sha256?'<p class="notice">Persistent approval unavailable: texture identity or state cannot be fully verified.</p>':"")+
    '<p class="muted">Profiles bind exact source fingerprints, texture state, usage and planned resolutions. Unchanged inventories automatically reuse approval. Changed inventories require review; standard preview fallback is subject to budget limits. Save viewport edits before saving a new profile.</p>';
}
function textureInspector(r:BudgetReport){
  const plan=r.texture_plan;if(!plan)return "";
  const dims=(w:number,h:number)=>w&&h?w+" × "+h:"Unknown";
  const rows=plan.entries.map(t=>'<tr><td>'+esc(t.name)+'<br><small>'+esc(t.maps.join(", "))+'</small></td><td>'+esc(t.hosts.join(", "))+'</td><td>'+dims(t.width,t.height)+'</td><td>'+dims(t.targetWidth,t.targetHeight)+'</td><td>'+t.afterMiB.toFixed(2)+'</td><td>'+(!t.resizable?"Keep · unsupported":t.width===t.targetWidth&&t.height===t.targetHeight?"Keep":"Resize")+'</td></tr>').join("");
  return '<section class="panel"><h3>Texture inspector · OPT-002</h3><p>'+plan.changed+' of '+plan.entries.length+' textures proposed for resizing · '+plan.beforeMiB.toFixed(2)+' → '+plan.afterMiB.toFixed(2)+' MiB estimated known source memory · target '+plan.targetMiB.toFixed(2)+' MiB</p>'+
    (plan.unknown?'<p class="notice">'+plan.unknown+' unknown texture(s); target cannot be fully verified.</p>':"")+
    (plan.afterMiB>plan.targetMiB?'<p class="notice error">Target not reached within resolution floors.</p>':"")+
    '<details><summary>Review per-texture changes</summary><div style="overflow:auto"><table style="width:100%;text-align:left"><thead><tr><th>Texture / maps</th><th>Assembly hosts</th><th>Source</th><th>Proposed</th><th>Est. MiB</th><th>Action</th></tr></thead><tbody>'+rows+'</tbody></table></div></details>'+
    '<p class="muted">Primary surfaces: up to 1024 px; additive details: up to 512 px. Further reductions preserve primary colour/normal maps first. Resizing is lossy, does not reduce texture count, and never edits kit assets. Source and optional runtime budgets are evaluated separately. Saved matching profiles automatically reapply during regeneration and viewport edits.</p>'+
    (r.texture_plan_applied?'<p>Approved plan applied to this preview. Re-import cost is shown above.</p>':previewDirty?'<p>Save viewport edits before applying a texture plan.</p>':plan.changed?button("optimize-textures","Apply plan and regenerate preview"):'<p>No eligible resize proposed.</p>')+profilePanel(r)+'</section>';
}
// OPT-004B: authoring and runtime budgets are distinct measurements with
// distinct consequences. A warn-mode authoring overage is not an error, and a
// strict runtime violation is not a warning. Severity reflects the configured
// mode, never the raw fact that a number is above a limit.
type Severity="ok"|"warn"|"error"|"neutral";
function severityOf(r:BudgetReport):Severity{
  if(!r.violations.length&&!r.unknown.length)return "ok";
  return r.budget.mode==="strict"?"error":"warn";
}
function noticeClass(level:Severity){return level==="ok"?"notice ok":level==="warn"?"notice warn":level==="error"?"notice error":"notice";}
// Clamped fills made 128/128 and 256/128 look identical. Report the ratio too.
function budgetMetric(label:string,cost:number,limit:number){
  const over=cost>limit,pct=limit>0?Math.round((cost/limit)*100):0;
  return '<p><strong>'+label+'</strong> · '+cost.toLocaleString(undefined,{maximumFractionDigits:2})+' / '+limit.toLocaleString()+
    ' · <span class="'+(over?"over":"muted")+'">'+pct+'%'+(over?" — over limit":"")+'</span></p>'+
    '<progress class="'+(over?"over":"")+'" style="width:100%" value="'+Math.min(cost,limit)+'" max="'+limit+'"></progress>';
}
function budgetFindings(r:BudgetReport,level:Severity){
  const cls=noticeClass(level);
  return r.violations.map(v=>'<p class="'+cls+'">'+esc(v)+'</p>').join("")+
    r.unknown.map(v=>'<p class="notice warn">'+esc(v)+'</p>').join("");
}
function runtimeBudgetPanel(r:BudgetReport){
  const runtime=r.runtime_report;
  const size=r.glb_bytes?(r.glb_bytes/1048576).toFixed(2)+' MiB':null;
  const profile=r.profile_status==="matched"?["ok","Saved optimization profile matched and applied."]
    :r.profile_status==="stale"?["warn","Saved optimization profile is stale; standard preview path used."]
    :["neutral","No saved optimization profile."];
  const head='<section class="panel"><h3>Runtime resource budget</h3>';
  const shared='<p class="'+noticeClass(profile[0] as Severity)+'">'+esc(profile[1])+'</p>'+
    (size?'<p><strong>GLB file size</strong> · '+size+'</p>':"")+
    '<p class="notice ok">GLB re-import validation passed; measurements below come from the validated artifact.</p>'+
    '<p class="muted">Runtime figures are RGBA8-equivalent estimates from the re-imported GLB, not measured GPU allocation.</p></section>';
  if(!runtime)return head+'<p class="notice">Separate runtime budget not configured. Exported measurements below are informational only. Enable a runtime budget in the design editor.</p>'+
    (r.exported_cost?'<p>'+r.exported_cost.triangles.toLocaleString()+' triangles · '+r.exported_cost.materials+' materials · '+r.exported_cost.textures+' textures · '+r.exported_cost.texture_mib.toFixed(2)+' MiB estimated</p>':"")+shared;
  const level=severityOf(runtime);
  const metrics=[["Runtime triangles","triangles"],["Runtime materials","materials"],["Runtime textures","textures"],["Estimated runtime texture MiB","texture_mib"]] as const;
  return head+'<p class="'+noticeClass(level)+'">'+esc(runtime.budget.mode)+' mode · '+
    (level==="ok"?"All measured runtime limits satisfied.":runtime.violations.length+" exceeded limit(s)"+(runtime.budget.mode==="strict"?" — strict enforcement blocks the preview.":" — advisory only."))+'</p>'+
    metrics.map(([label,key])=>budgetMetric(label,runtime.cost[key],runtime.budget[key])).join("")+
    budgetFindings(runtime,level)+shared;
}
function performancePanel(){
  const r=performanceReport;if(!r)return "";
  const level=severityOf(r);
  const metrics=[["Triangles","triangles"],["Unique materials","materials"],["Unique textures","textures"],["Estimated source texture MiB (RGBA8 + mips)","texture_mib"]] as const;
  return '<section class="panel"><h3>Authoring resource budget</h3>'+
    '<p class="'+noticeClass(level)+'">'+esc(r.budget.mode)+' mode · '+r.cost.meshes+' mesh instances · '+
    (level==="ok"?"No measured limits exceeded.":r.violations.length+" exceeded limit(s)"+(r.budget.mode==="strict"?" — strict enforcement blocks the preview.":" — advisory; the optimized runtime artifact is budgeted separately below."))+'</p>'+
    metrics.map(([label,k])=>budgetMetric(label,r.cost[k],r.budget[k])).join("")+
    resourceSavings(r)+budgetFindings(r,level)+
    '<p class="muted">Authoring cost is the high-resolution source assembly, measured before GLB texture resizing. It is an RGBA8-equivalent estimate, not measured GPU allocation.</p></section>'+
    runtimeBudgetPanel(r);
}

// OPT-005A: findings now carry a geometric classification and a relationship.
// Confirmed problems, expected contact and genuine ambiguity are shown apart so
// a conservative bounding overlap is not read as a collision.
const KIND_LABEL:Record<string,string>={
  surface_crossing:"Confirmed transverse crossing",
  containment:"Confirmed containment",
  coplanar:"Coplanar face overlap",
  negative_clearance:"Negative mounting clearance",
  mounting_contact:"Intended mounting contact",
  benign_proximity:"Benign proximity",
  unresolved:"Unresolved — geometry inconclusive",
  unchecked:"Unchecked — budget exhausted",
};
const RELATION_LABEL:Record<string,string>={
  attachment_host:"at intended host",
  attachment_attachment:"against another attachment",
  attachment_structure:"against unrelated structure",
};
function findingSeverity(f:CollisionFinding):Severity{
  if(f.confirmed)return "error";
  if(f.kind==="unresolved"||f.kind==="unchecked")return "warn";
  return "ok";
}
function placementSummary(p:CorrectionProposal["original"]){
  return esc(p.anchor.replace("_"," "))+' \u00b7 offset X '+p.offset[0]+', clearance '+p.offset[1]+', Z '+p.offset[2]+
    ' \u00b7 rotation '+p.rotation_deg.join("/")+'\u00b0 \u00b7 size '+p.size_fraction+(p.mirror?" \u00b7 mirrored":"");
}
// OPT-005D: every proposal states what moves, why, and what it costs, before
// anything is applied. Deterministic geometry is authoritative here; the local
// model may only suggest a request, never authorise a placement.
function correctionPanel(finding:CollisionFinding){
  if(correcting)return '<p class="notice">Searching for a correction\u2026 each candidate is a bounded re-assembly.</p>';
  if(!correction)return "";
  const c=correction;
  const movedBudget=c.proposed.size_fraction===c.original.size_fraction;
  return '<div class="panel"><h4>Proposed correction \u00b7 '+esc(c.component)+'</h4>'+
    '<p class="'+noticeClass(c.resolved?"ok":"warn")+'">'+esc(c.reason)+'</p>'+
    '<p><strong>Adjustment</strong> \u00b7 '+esc(c.description)+' ('+esc(c.kind)+', deviation '+c.deviation+')</p>'+
    '<p><strong>Intended host</strong> \u00b7 '+esc(finding.relation==="attachment_host"?finding.other:c.original.anchor.replace("_"," "))+'</p>'+
    '<p><strong>Original placement</strong><br><small>'+placementSummary(c.original)+'</small></p>'+
    '<p><strong>Proposed placement</strong><br><small>'+placementSummary(c.proposed)+'</small></p>'+
    '<p><strong>Interference</strong> \u00b7 confirmed '+c.before.confirmed+' \u2192 '+c.after.confirmed+
      ' \u00b7 unresolved '+c.before.unresolved+' \u2192 '+c.after.unresolved+' \u00b7 '+c.evaluated+' candidate(s) evaluated</p>'+
    '<p class="'+noticeClass(movedBudget?"ok":"warn")+'"><strong>Resource budget</strong> \u00b7 '+
      (movedBudget?"Size and mirror are unchanged, so triangle, material and texture counts are unaffected.":"Size changed; budgets must be re-measured.")+'</p>'+
    '<p class="'+noticeClass(movedBudget?"ok":"warn")+'"><strong>Optimization profile</strong> \u00b7 '+
      (movedBudget?"The texture inventory is unchanged, so a saved approval stays valid.":"The texture inventory may change; approval will need review.")+'</p>'+
    (c.resolved?"":'<p class="notice warn">This does not clear every confirmed finding. Review the remaining ones before applying.</p>')+
    '<p class="muted">Applying saves the design and regenerates the preview. The two writes are not transactional: if regeneration fails, the saved placement stands and the previous preview is preserved.</p>'+
    '<div class="actions">'+button("correction-apply","Apply correction")+button("correction-discard","Discard")+button("correction-to-ai","Send to AI assistant")+'</div></div>';
}
function collisionPanel(){
  const r=collisionReport;if(!r)return "";
  const level:Severity=r.confirmed?"error":r.unresolved?"warn":"ok";
  const rows=r.findings.map((f,index)=>'<div class="hub-row"><div><strong>'+esc(KIND_LABEL[f.kind]??f.kind.replace(/_/g," "))+' · '+esc(f.component)+' / '+esc(f.other)+'</strong>'+
    '<small>'+esc(RELATION_LABEL[f.relation]??f.relation)+' · '+esc(f.source)+'</small>'+
    '<p class="'+noticeClass(findingSeverity(f))+'">'+esc(f.detail)+'</p>'+
    '<small>Bounding overlap (m): '+f.overlap_m.map(v=>v.toFixed(4)).join(" × ")+' · '+(f.overlap_fraction*100).toFixed(2)+'% of the smaller part</small>'+
    '<div class="actions">'+button("inspect-finding-"+index,selectedFinding===index?"Selected":"Inspect")+
      (f.confirmed&&componentIndexFromName(f.component)!==null?button("correct-finding-"+index,"Propose correction"):"")+'</div>'+
    (selectedFinding===index?correctionPanel(f):"")+
    '</div></div>').join("");
  return '<section class="panel"><h3>Assembly interference diagnostics</h3>'+
    '<p class="'+noticeClass(level)+'">'+r.checked_pairs+' pairs checked · '+r.confirmed+' confirmed · '+r.benign+' expected or benign · '+r.unresolved+' unresolved</p>'+
    '<p class="muted">Review only: components are not moved or removed. Confirmed findings are transverse crossings, containment or coplanar overlap. Unresolved findings are conservative bounding overlaps the available geometry cannot classify, not confirmed collisions. A clear result does not certify solid-volume or runtime collision geometry.</p>'+
    (!r.findings.length?'<p class="notice ok">No interference detected in the checked imported component pairs.</p>':'<details open><summary>'+r.findings.length+' findings</summary>'+rows+'</details>')+
    '</section>';
}

export function spacecraftView(repository:string,project:string,components:()=>string){
  reset(repository,project);
  const status=(error?'<p class="notice error" role="alert">'+esc(error)+'</p>':"")+(notice?'<p class="notice" role="status">'+esc(notice)+'</p>':"");
  const tabs='<div class="character-library-tabs">'+["designs","components","generators"].map(t=>'<button type="button" data-sc-action="tab-'+t+'" aria-pressed="'+(tab===t)+'">'+t[0].toUpperCase()+t.slice(1)+'</button>').join("")+'</div>';
  if(tab==="components")return '<h1>Spacecraft</h1>'+tabs+components();
  if(preview&&tab==="designs")return '<h1>'+esc(preview.name)+' · Procedural preview</h1>'+tabs+status+'<div class="actions">'+button("close-preview","Back to designs")+(previewDirty?button("save-preview-edits","Save viewport edits"):"")+'</div><div data-sc-preview style="height: min(65vh, 720px); min-height: 320px; width:100%; overflow:hidden"></div><p class="muted">Original native procedural draft · bow +X, up +Y · AI-tunable native geometry · Imported parts include additive attachments · surface-aligned additive mounts · select an attachment to edit; linked copies update on release. Orientation and license review required.</p>'+visualReviewPanel()+performancePanel()+(performanceReport?textureInspector(performanceReport)+textureIdentityPanel(performanceReport):"")+collisionPanel();
  if(tab==="generators")return '<h1>Spacecraft</h1>'+tabs+'<section class="panel"><h2>Procedural generators</h2><p>Native scout generator available: open a saved design and choose Generate preview. Third-party Blender generators are not integrated yet.</p></section>';
  if(!project)return '<h1>Spacecraft</h1>'+tabs+'<section class="panel"><p>Open a game project before creating a spacecraft design.</p><button data-page="Projects">Open Projects</button></section>';
  if(draft){
    const d=draft;
    return '<h1>'+esc(editing?d.name:"Create spacecraft")+'</h1>'+tabs+status+'<section class="panel"><form id="spacecraft-form">'+field("Name","name",d.name)+field("Design ID","id",d.id,"text",editing?"readonly":"pattern=\"[a-z][a-z0-9-]{0,63}\"")+field("Runtime model ID","runtime_id",d.runtime_id,"text",editing?"readonly":"pattern=\"[a-z][a-z0-9-]{0,63}\"")+field("Role","role",d.role)+field("Crew","crew",d.crew,"number",'min="1" max="10000" step="1"')+field("Length (m)","length_m",d.length_m,"number",'min="0.1" max="100000" step="any"')+field("Width (m)","width_m",d.width_m,"number",'min="0.1" max="100000" step="any"')+field("Engines","engines",d.engines,"number",'min="1" max="128" step="1"')+'<h3>Performance budget</h3>'+field("Triangles","budget_triangles",d.budget.triangles,"number",'min="1" max="10000000" step="1"')+field("Unique materials","budget_materials",d.budget.materials,"number",'min="1" max="4096" step="1"')+field("Unique textures","budget_textures",d.budget.textures,"number",'min="1" max="4096" step="1"')+field("Source texture memory estimate (MiB)","budget_texture_mib",d.budget.texture_mib,"number",'min="1" max="32768" step="1"')+'<label>Budget mode<select name="budget_mode"><option value="warn" '+(d.budget.mode==="warn"?"selected":"")+'>Warn only</option><option value="strict" '+(d.budget.mode==="strict"?"selected":"")+'>Strict — reject over-budget preview</option></select></label>'+runtimeBudgetFields(d)+'<label>AI design brief<textarea name="prompt" required rows="6">'+esc(d.prompt)+'</textarea></label><p class="muted">Save changes before generating. Native procedural preview uses dimensions and engine count; Use AI refinement to propose supported geometry changes, then save and generate.</p><div class="actions"><button type="button" class="primary" data-sc-action="save" '+(pending?"disabled":"")+'>Save design</button>'+(editing?button("generate","Generate preview"):"")+button("back","Back")+'</div></form></section>'+(editing?'<section class="panel"><h2>AI design assistant</h2><p>Uses the default reasoning model on your configured local provider. Proposals require approval.</p><textarea id="sc-refinement" rows="3" style="width:100%;resize:vertical"> '+esc(refinement)+'</textarea><div class="actions">'+button("ai-plan",pending?"Working…":"Propose refinement")+button("ai-tuning","Propose tuning only")+button("ai-assembly","Propose additive assembly")+'</div>'+button("distribute-draft","Distribute existing attachments")+(proposal?proposalPanel(proposal,d):"")+'<p class="muted">Current draft tuning: '+esc(JSON.stringify(d.tuning))+'</p><h3>Selected components ('+d.components.length+')</h3>'+d.components.map((c,index)=>'<div class="actions"><span>'+esc(c.path.split("/").pop())+' · '+esc(c.slot)+' · '+esc(c.placement?.anchor??"default")+'</span>'+button("remove-component-"+index,"Remove")+'</div>').join("")+(uniqueComponents(d.components).length<d.components.length?'<p class="notice">Identical attachments detected. Preview ignores duplicates; save a cleaned design to remove them permanently.</p>'+button("deduplicate-components","Remove identical attachments"):"")+'</section>':"");
  }
  return '<h1>Spacecraft</h1><p class="lead">Project-owned editable designs · shared components</p>'+tabs+status+'<div class="actions">'+button("new","+ Create New")+button("refresh","Refresh")+'</div>'+(pending?'<p>Reading spacecraft designs…</p>':!loaded?'<p>Designs not loaded.</p>':!rows.length?'<div class="empty">No spacecraft designs. Create your first design.</div>':'<div class="project-grid">'+rows.map(d=>'<div class="spacecraft-card-shell"><button type="button" class="project-card" data-sc-action="open" data-sc-id="'+esc(d.id)+'"><span class="project-art worlds"><span>◇</span><small>Design specification</small></span><span class="project-info"><strong>'+esc(d.name)+'</strong><span>'+esc(d.role)+'</span><small>'+d.length_m+' m · '+d.engines+' engines</small></span></button><button type="button" class="spacecraft-card-delete" data-sc-action="delete" data-sc-id="'+esc(d.id)+'" aria-label="Delete '+esc(d.name)+'">Delete design</button></div>').join("")+'</div>');
}
const field=(label:string,name:string,value:unknown,type="text",extra="")=>'<label>'+label+'<input name="'+name+'" type="'+type+'" value="'+esc(value)+'" '+extra+' required></label>';
function runtimeBudgetFields(d:Design){
  const b=d.runtime_budget??d.budget;
  return '<h3>Runtime resource budget</h3><label><input type="checkbox" name="runtime_enabled" '+(d.runtime_budget?"checked":"")+'> Enable separate runtime budget</label>'+
    field("Runtime triangles","runtime_triangles",b.triangles,"number",'min="1" max="10000000" step="1"')+
    field("Runtime materials","runtime_materials",b.materials,"number",'min="1" max="4096" step="1"')+
    field("Runtime textures","runtime_textures",b.textures,"number",'min="1" max="4096" step="1"')+
    field("Runtime texture memory (MiB)","runtime_texture_mib",b.texture_mib,"number",'min="1" max="32768" step="1"')+
    '<label>Runtime budget mode<select name="runtime_mode"><option value="warn" '+(b.mode==="warn"?"selected":"")+'>Warn only</option><option value="strict" '+(b.mode==="strict"?"selected":"")+'>Strict — reject over-budget exported GLB</option></select></label>'+
    '<p class="muted">Runtime texture target controls the resize plan when enabled. Source strict mode remains independent. Use warn mode to review a new profile if strict validation prevents a preview.</p>'+
    (d.optimization_profile?'<p>Saved optimization profile v1</p>'+button("clear-texture-profile","Clear saved optimization profile"):'<p>No saved optimization profile.</p>');
}
function capture(root:ParentNode){const form=root.querySelector<HTMLFormElement>("#spacecraft-form");if(!draft||!form)return;const f=new FormData(form);for(const k of ["name","id","runtime_id","role","prompt"] as const)draft[k]=String(f.get(k)??draft[k]);for(const k of ["crew","length_m","width_m","engines"] as const)draft[k]=Number(f.get(k));draft.budget={triangles:Number(f.get("budget_triangles")),materials:Number(f.get("budget_materials")),textures:Number(f.get("budget_textures")),texture_mib:Number(f.get("budget_texture_mib")),mode:f.get("budget_mode")==="strict"?"strict":"warn"};draft.runtime_budget=f.has("runtime_enabled")?{triangles:Number(f.get("runtime_triangles")),materials:Number(f.get("runtime_materials")),textures:Number(f.get("runtime_textures")),texture_mib:Number(f.get("runtime_texture_mib")),mode:f.get("runtime_mode")==="strict"?"strict":"warn"}:null;}
export async function spacecraftClick(target:HTMLElement,repository:string,project:string,root:ParentNode,render:()=>void){
  reset(repository,project);if(pending)return;capture(root);const action=target.dataset.scAction;
  if(action?.startsWith("tab-")){tab=action.slice(4);render();return;}
  if(action==="refresh"){await loadSpacecraft(repository,project,render);return;}
  if(action==="new"&&project){const first=project==="spacenova"&&rows.length===0;draft={schema:"ai3d.spacecraft_design.v1",project_id:project,id:first?"sunracer":"",name:first?"SunRacer":"",runtime_id:first?"spacenova":"",role:"Light exploration spacecraft",crew:1,length_m:12,width_m:10,engines:2,prompt:"Compact angular reinforced hull, twin main engines, enclosed forward canopy, metallic blue, silver and charcoal.",tuning:{...defaultTuning},components:[],budget:{...defaultBudget},runtime_budget:null,optimization_profile:null};editing=false;notice="";error="";render();return;}
  if(action==="delete"&&project&&tab==="designs"&&!draft&&!preview){
    const d=rows.find(v=>v.id===target.dataset.scId);
    if(!d)return;
    if(!window.confirm('Permanently delete "'+d.name+'" ('+d.id+') and its local generated preview?\n\nThis cannot be undone. Shared asset kits, other designs and already installed or published game assets are not deleted.'))return;
    const ticket=++epoch;pending=true;error="";notice="Deleting spacecraft design…";render();
    try{
      await invoke("spacecraft_delete",{repository,projectId:project,designId:d.id,confirmed:true});
      if(ticket===epoch){rows=rows.filter(v=>v.id!==d.id);proposal=null;notice="Deleted "+d.name+" and its local preview (if present).";}
    }catch(e){if(ticket===epoch){error=String(e);notice="Deletion did not complete. Refresh to verify the saved design."}}
    finally{if(ticket===epoch){pending=false;render();}}return;
  }
  if(action==="open"){const d=rows.find(v=>v.id===target.dataset.scId);if(d){draft={...d};proposal=null;editing=true;error="";notice="";render();}return;}
  if((action==="ai-plan"||action==="ai-assembly"||action==="ai-tuning")&&draft&&editing){const saved=rows.find(d=>d.id===draft?.id);if(!saved||JSON.stringify(saved)!==JSON.stringify(draft)){error="Save changes before requesting refinement.";render();return;}refinement=root.querySelector<HTMLTextAreaElement>("#sc-refinement")?.value.trim()??"";if(!refinement){error="Enter a refinement request.";render();return;}const ticket=++epoch;pending=true;proposal=null;error="";notice="Requesting local AI proposal…";render();try{const result=await invoke<{tuning:Tuning;explanation:string;components:ShipComponent[];candidates:string[]}>("spacecraft_ai_plan",{repository,projectId:project,designId:saved.id,instruction:refinement,additiveOnly:action==="ai-assembly",tuningOnly:action==="ai-tuning"});if(ticket!==epoch)return;notice="Checking proposed geometry, mounting footprints and source budget…";render();
    const next:Proposal=result;
    try{const pre=await preflightShipProposal({...saved,tuning:result.tuning,components:result.components},repository,saved.components);next.components=pre.components;next.preflight=pre;}
    catch(e){next.preflightError=String(e);}
    if(ticket===epoch){proposal=next;notice=next.preflightError?"Proposal preflight failed. Saved design unchanged.":"Review the preflight and proposed changes before applying.";}}catch(e){if(ticket===epoch){error=String(e);notice="";}}finally{if(ticket===epoch){pending=false;render();}}return;}
  if(action==="distribute-draft"&&draft&&editing){
    const saved=rows.find(d=>d.id===draft?.id);if(!saved||JSON.stringify(saved)!==JSON.stringify(draft)){error="Save design changes before distributing attachments.";render();return;}
    const ticket=++epoch;pending=true;proposal=null;error="";notice="Searching free mounting surfaces for existing attachments…";render();
    const next:Proposal={tuning:saved.tuning,components:saved.components,candidates:[],explanation:"Redistribute existing additive attachments; no new assets or tuning changes."};
    try{const pre=await preflightShipProposal(saved,repository,[],true);next.components=pre.components;next.preflight=pre;}
    catch(e){next.preflightError=String(e);}
    finally{if(ticket===epoch){proposal=next;pending=false;notice=next.preflightError?"Distribution failed. Saved design unchanged.":"Review adjusted mounting positions before applying.";render();}}return;
  }
  if(action==="ai-apply"&&draft&&proposal){
    if(proposal.preflightError||!proposal.preflight||proposal.preflight.budget.budget.mode==="strict"&&(proposal.preflight.budget.violations.length||proposal.preflight.budget.unknown.length)){error="Complete a valid preflight before applying.";render();return;}draft={...draft,tuning:{...proposal.tuning},components:[...proposal.components]};proposal=null;notice="Applied to draft. Save design, reopen and generate preview.";render();return;}
  if(action==="deduplicate-components"&&draft){draft={...draft,components:uniqueComponents(draft.components)};proposal=null;error="";notice="Removed identical attachments from draft. Save design to persist.";render();return;}
  if(action?.startsWith("remove-component-")&&draft){const index=Number(action.slice("remove-component-".length));if(Number.isInteger(index)&&index>=0&&index<draft.components.length){draft={...draft,components:draft.components.filter((_,n)=>n!==index)};proposal=null;error="";notice="Component removed from draft. Save design to persist.";render();}return;}
  if(action==="ai-discard"){proposal=null;notice="Proposal discarded.";render();return;}
  if(action==="close-preview"){if(previewDirty&&!window.confirm("Discard unsaved viewport edits?"))return;previewDirty=false;selectedAttachment=null;selectedFinding=null;correction=null;visualReview=null;preview=null;previewBytes=null;collisionReport=null;performanceReport=null;draft=null;render();return;}
  if(action==="clear-texture-profile"&&draft){
    draft={...draft,optimization_profile:null};proposal=null;notice="Profile cleared from draft. Save design to persist.";render();return;
  }
  if(action==="save-texture-profile"&&preview&&!previewDirty&&performanceReport?.texture_plan_applied&&performanceReport.texture_inventory_sha256){
    const next:Design={...preview,optimization_profile:{version:1,inventory_sha256:performanceReport.texture_inventory_sha256}};
    const ticket=++epoch;pending=true;error="";render();
    try{
      const saved=await invoke<Design>("spacecraft_save",{repository,projectId:project,design:next,update:true});
      if(ticket===epoch){rows=rows.map(d=>d.id===saved.id?saved:d);preview=saved;notice="Approved texture optimization profile saved. Matching inventories will automatically reuse it.";}
    }catch(e){if(ticket===epoch)error=String(e);}
    finally{if(ticket===epoch){pending=false;render();}}return;
  }
  if(action==="optimize-textures"&&preview&&previewBytes&&!previewDirty&&performanceReport?.texture_plan&&!performanceReport.texture_plan_applied){
    const saved=preview,plan=performanceReport.texture_plan,signature=performanceReport.texture_inventory_sha256,ticket=++epoch;
    pending=true;error="";notice="Applying reviewed texture resolution plan…";render();
    try{
      let diagnostics:CollisionReport|null=null,budgetResult:BudgetReport|null=null;
      const bytes=await exportShip(saved,repository,(_,report,budget)=>{diagnostics=report;budgetResult=budget;},plan,signature);
      if(ticket!==epoch)return;
      const path=await invoke<string>("spacecraft_store_preview",{repository,projectId:project,designId:saved.id,bytes:Array.from(bytes)});
      if(ticket===epoch){previewBytes=bytes;visualReview=null;collisionReport=diagnostics;performanceReport=budgetResult;notice="Optimized preview GLB: "+path+" · "+(bytes.byteLength/1048576).toFixed(2)+" MiB · approved texture resolution plan";}
    }catch(e){if(ticket===epoch){error=String(e);notice="Texture optimization failed; previous preview retained.";}}
    finally{if(ticket===epoch){pending=false;render();}}return;
  }
  if(action==="visual-review"&&preview&&previewBytes){
    const ticket=++epoch,bytes=previewBytes,brief=preview.prompt;pending=true;visualReview=null;error="";notice="Rendering inspection views and requesting local vision review…";render();
    try{
      const jpeg=await captureShipReview(bytes);
      const safeBrief=Array.from(brief).slice(0,900).join("");
      const result=await invoke<VisionReview>("spacecraft_visual_review",{repository,jpeg,brief:safeBrief});
      if(ticket===epoch){visualReview=result;notice="Visual review received. Review suggestions before applying.";}
    }catch(e){if(ticket===epoch){error=String(e);notice="Visual inspection unavailable; design unchanged.";}}
    finally{if(ticket===epoch){pending=false;render();}}return;
  }
  if(action==="review-refine"&&preview&&visualReview&&!previewDirty){
    draft={...preview};editing=true;proposal=null;refinement="Consider this visual review and propose supported design refinements only:\n"+visualReview.review;
    preview=null;previewBytes=null;visualReview=null;collisionReport=null;performanceReport=null;selectedAttachment=null;error="";notice="Visual review copied into the AI design assistant. Request a refinement, then review and approve the proposal.";render();return;
  }
  if(action==="save-preview-edits"&&preview&&previewBytes&&previewDirty){
    const next=preview,bytes=previewBytes,ticket=++epoch;pending=true;error="";render();
    let designSaved=false;
    try{
      const saved=await invoke<Design>("spacecraft_save",{repository,projectId:project,design:next,update:true});designSaved=true;
      if(ticket!==epoch)return;
      rows=rows.map(d=>d.id===saved.id?saved:d);preview=saved;
      const path=await invoke<string>("spacecraft_store_preview",{repository,projectId:project,designId:saved.id,bytes:Array.from(bytes)});
      if(ticket===epoch){previewDirty=false;notice="Saved viewport edits and regenerated GLB: "+path;}
    }catch(e){if(ticket===epoch){error=String(e);notice=designSaved?"Design saved, GLB storage failed. Retry Save viewport edits.":"Viewport edits not saved.";}}
    finally{if(ticket===epoch){pending=false;render();}}return;
  }
  if(action==="generate"&&draft&&editing){const saved=rows.find(d=>d.id===draft?.id);if(!saved||JSON.stringify(saved)!==JSON.stringify(draft)){error="Save design changes before generating.";render();return;}const ticket=++epoch;pending=true;error="";notice="";render();try{let placed=0,diagnostics:CollisionReport|null=null,budgetResult:BudgetReport|null=null;const bytes=await exportShip(saved,repository,(count,report,budget)=>{placed=count;diagnostics=report;budgetResult=budget;});const path=await invoke<string>("spacecraft_store_preview",{repository,projectId:project,designId:saved.id,bytes:Array.from(bytes)});if(ticket===epoch){preview={...saved};visualReview=null;previewDirty=false;selectedAttachment=null;selectedFinding=null;correction=null;previewBytes=bytes;collisionReport=diagnostics;performanceReport=budgetResult;notice="Generated GLB: "+path+" · "+(bytes.byteLength/1048576).toFixed(2)+" MiB · "+placed+" surface-aligned attachments · "+((budgetResult as BudgetReport|null)?.texture_plan_applied?"approved texture profile applied":"standard preview texture cap")+(uniqueComponents(saved.components).length<saved.components.length?" · identical attachments skipped":"");}}catch(e){if(ticket===epoch)error=String(e);}finally{if(ticket===epoch){pending=false;render();}}return;}
  // OPT-005B: selecting a finding also selects its attachment in the viewport,
  // so the existing GA-005 selection highlights the part under review.
  if(action&&action.startsWith("inspect-finding-")&&collisionReport){
    const index=Number(action.slice("inspect-finding-".length));
    const finding=collisionReport.findings[index];
    if(!finding)return;
    selectedFinding=selectedFinding===index?null:index;
    correction=null;
    selectedAttachment=selectedFinding===null?null:componentIndexFromName(finding.component);
    error="";notice=selectedFinding===null?"":"Reviewing "+finding.component+" / "+finding.other+".";
    render();return;
  }
  if(action&&action.startsWith("correct-finding-")&&preview&&collisionReport){
    const index=Number(action.slice("correct-finding-".length));
    const finding=collisionReport.findings[index];
    if(!finding)return;
    if(previewDirty){error="Save viewport edits before requesting a correction.";render();return;}
    const ticket=++epoch;selectedFinding=index;correction=null;correcting=true;pending=true;error="";notice="";render();
    try{
      const found=await proposeCorrection(preview,repository,finding,collisionReport);
      if(ticket===epoch){
        correction=found;
        notice=found?"":"No supported placement cleared this finding within the bounded search. Adjust it manually, or widen the mounting options.";
      }
    }catch(e){if(ticket===epoch)error=String(e);}
    finally{if(ticket===epoch){correcting=false;pending=false;render();}}
    return;
  }
  if(action==="correction-discard"){correction=null;notice="Correction discarded. Nothing was changed.";render();return;}
  // The local model may only receive the findings and reply with a request; the
  // deterministic solver and the geometry checks stay authoritative.
  if(action==="correction-to-ai"&&collisionReport){
    const confirmed=collisionReport.findings.filter(f=>f.confirmed);
    refinement="Resolve these confirmed assembly interference findings without changing component size or symmetry:\n"+
      confirmed.map(f=>"- "+f.component+" vs "+f.other+" ("+f.kind.replace(/_/g," ")+", "+f.relation.replace(/_/g," ")+"): "+f.detail).join("\n")+
      (correction?"\nA deterministic solver proposes: "+correction.description+" ("+correction.reason+")":"");
    notice="Findings copied into the AI design assistant. Any proposal it returns is still validated geometrically and needs your approval.";
    render();return;
  }
  if(action==="correction-apply"&&preview&&correction){
    if(previewDirty){error="Save viewport edits before applying a correction.";render();return;}
    const index=componentIndexFromName(correction.component);
    if(index===null||!preview.components[index]){error="The corrected attachment is no longer in this design.";render();return;}
    const ticket=++epoch;pending=true;error="";notice="";render();
    const next:Design={...preview,components:preview.components.map((c,i)=>i===index?{...c,placement:correction!.proposed}:c)};
    try{
      const saved=await invoke<Design>("spacecraft_save",{repository,projectId:project,design:next,update:true});
      rows=[...rows.filter(d=>d.id!==saved.id),saved].sort((a,b)=>a.name.localeCompare(b.name));
      let placed=0,diagnostics:CollisionReport|null=null,budgetResult:BudgetReport|null=null;
      const bytes=await exportShip(saved,repository,(count,report,budget)=>{placed=count;diagnostics=report;budgetResult=budget;});
      const path=await invoke<string>("spacecraft_store_preview",{repository,projectId:project,designId:saved.id,bytes:Array.from(bytes)});
      if(ticket===epoch){
        preview={...saved};previewBytes=bytes;collisionReport=diagnostics;performanceReport=budgetResult;
        visualReview=null;previewDirty=false;selectedAttachment=null;selectedFinding=null;correction=null;
        notice="Correction applied and preview regenerated: "+path+" \u00b7 "+placed+" surface-aligned attachments \u00b7 "+
          (diagnostics as CollisionReport|null)?.confirmed+" confirmed finding(s) remaining.";
      }
    }catch(e){if(ticket===epoch)error="Correction saved to the design but the preview could not be regenerated: "+String(e);}
    finally{if(ticket===epoch){pending=false;render();}}
    return;
  }
  if(action==="back"){draft=null;error="";render();return;}
  if(action==="save"&&draft){const form=root.querySelector<HTMLFormElement>("#spacecraft-form");if(!form?.reportValidity())return;const ticket=++epoch;pending=true;error="";notice="";render();try{const saved=await invoke<Design>("spacecraft_save",{repository,projectId:project,design:draft,update:editing});if(ticket===epoch){rows=[...rows.filter(d=>d.id!==saved.id),saved].sort((a,b)=>a.name.localeCompare(b.name));draft=null;loaded=true;notice="Saved "+saved.name+".";}}catch(e){if(ticket===epoch)error=String(e);}finally{if(ticket===epoch){pending=false;render();}}}
}
