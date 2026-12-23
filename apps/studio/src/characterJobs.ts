import {invoke} from "@tauri-apps/api/core";
export const stages=["reference","views","cutout","shape","paint-mesh","paint","texture-views","game","rig","report"] as const;
const labels=["Reference","Multiview","Background removal","Shape","Paint mesh","Texture","HD texture views","Game mesh","Rigging","Quality report"];
type Resources={engine:string;ram_bytes:number;swap_bytes:number;gpu?:string;vram_bytes?:number;free_vram_measured?:boolean;available_ram_bytes:number;reserve_bytes:number;disk_swap_free_bytes:number;zram_free_bytes:number;scope_usage?:Record<string,number>};
type Job={name:string;mode:string;phase:string;stage:string;completed:string[];message:string;resources?:Resources;live_usage?:Record<string,number>};
type ReviewFrame={file:string;image:string|null};
type Review={key:string;stage:string;frames:ReviewFrame[]|null};
type Snapshot={jobs:Job[];active:string|null;owned:string|null;preview:string|null;images:string[];review:Review|null;log:string;supported:boolean};
const empty=():Snapshot=>({jobs:[],active:null,owned:null,preview:null,images:[],review:null,log:"",supported:true});
type QueueJob={id:string;workspace:string;name:string;mode:string;review_action:string;phase:string;message:string;created:number};
type QueueSnapshot={supported:boolean;paused:boolean;jobs:QueueJob[];workspace?:string;scheduler_error?:string};
const emptyQueue=():QueueSnapshot=>({supported:false,paused:true,jobs:[]});
let queue=emptyQueue(),queueError="",queuePending=false;
const liveQueue=(j:QueueJob)=>["queued","starting","running"].includes(j.phase);
const queuedFor=(name:string)=>queue.jobs.find(j=>j.workspace===queue.workspace&&j.name===name&&liveQueue(j));
let snap=empty(),mode="guided",lastName="",targetName="",imageName="",pending=false,polling=false,epoch=0,notice="",loaded=false;
const esc=(v:unknown)=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"} as Record<string,string>)[c]);
const gib=(v:number)=> (v/1073741824).toFixed(2)+" GiB";
function resourceSummary(j:Job|undefined){
  const r=j?.resources;if(!r)return "";
  const usage=j?.live_usage||r.scope_usage||{};
  return '<div class="character-resource-summary"><strong>'+esc(r.engine)+' · applied stage ceilings</strong><p>RAM '+gib(r.ram_bytes)+' · swap '+gib(r.swap_bytes)+'</p><small>Available RAM at preflight: '+gib(r.available_ram_bytes)+' · configured reserve: '+gib(r.reserve_bytes)+'</small>'+
    (r.free_vram_measured&&typeof r.vram_bytes==="number"?'<p>GPU screening envelope: '+esc(r.gpu)+' · '+gib(r.vram_bytes)+' (not a hard GPU cap)</p>':"")+
    (typeof usage["memory.current"]==="number"?'<p>Scope RAM '+gib(usage["memory.current"])+' / '+gib(r.ram_bytes)+(typeof usage["memory.swap.current"]==="number"?' · swap '+gib(usage["memory.swap.current"])+' / '+gib(r.swap_bytes):"")+'</p>':"")+
    (typeof usage["memory.peak"]==="number"?'<small>Scope lifetime RAM peak: '+gib(usage["memory.peak"])+'</small>':"")+'</div>';
}
export function jobFor(name:string){return snap.jobs.find(j=>j.name===name);}
export function jobLocked(name:string){return !!jobFor(name)||!!queuedFor(name)||pending;}
export function jobLaunchAvailable(name:string){return loaded&&lastName===name&&snap.supported&&queue.supported&&!queuedFor(name)&&snap.active!==name&&!pending;}
export function resetJobView(){snap=empty();queue=emptyQueue();queueError="";epoch++;lastName="";targetName="";imageName="";notice="";loaded=false;mode="guided";}
export function turnaroundReview(name:string){
  const j=jobFor(name),r=lastName===name?snap.review:null;
  if(j?.phase!=="view_review")return "";
  const hd=j.stage==="texture-views";
  const frames=r?.frames||[];
  const disabled=pending||!!queuedFor(name)||!snap.supported||!queue.supported;
  const ready=frames.length===4&&frames.every(f=>!!f.image);
  const names=["front","left","back","right"];
  return '<section class="panel turnaround-review"><h2>'+ (hd?"HD texture turnaround review":"Character turnaround review")+'</h2>'+
    '<p>Generation is paused. Check that the same character, clothing and pose appear in every image. The front must face forward; left must face screen-left; back must show the back of the head and heels; right must face screen-right. Head and body must agree.</p>'+
    '<p>Click a view to zoom. Compare eye alignment, head size, shoulders, arm length and hand position. Check visible fingers and thumbs, separated limbs, matching seams and complete boots.</p>'+
    '<div class="turnaround-grid">'+names.map((angle,i)=>{
      const file=hd?"01_hd_"+angle+".png":angle==="front"?"01_reference.png":"01_view_"+angle+".png";
      const frame=frames.find(f=>f.file===file)?.image;
      return '<div class="turnaround-card"><strong>'+["Front","Left profile","Rear","Right profile"][i]+'</strong>'+
        (frame&&/^data:image\/jpeg;base64,/.test(frame)?'<button type="button" class="turnaround-image" data-review-image="'+file+'" title="Inspect full preview"><img alt="'+angle+' character view" src="'+esc(frame)+'"></button>':'<div class="turnaround-missing">Preview unavailable</div>')+
        ('<button type="button" data-redo-review-view="'+angle+'" '+(disabled?"disabled":"")+'>'+(!hd&&angle==="front"?"Regenerate all from a new front":"Regenerate "+angle)+'</button>')+'</div>';
    }).join("")+'</div><p class="muted">Regenerating a profile, the back or an HD image changes only that view. Replacing the original front rebuilds all four. Check the set before approving.</p><div class="actions"><button type="button" class="primary" data-action="run-character-job" '+(disabled||!ready?"disabled":"")+'>Approve all four views &amp; continue</button></div></section>';
}
export function pipelinePanel(name:string,saved:boolean,dirty:boolean){
  const j=jobFor(name),q=queuedFor(name),running=j?.phase==="running",completed=j?.completed||[];
  const next=stages[completed.length],reviewing=j?.phase==="view_review";
  const reviewReady=lastName===name&&snap.review?.frames?.length===4&&snap.review.frames.every(f=>!!f.image);
  const button=reviewing?"Approve all four views & continue":j?.phase==="awaiting_review"?"Approve & continue":j?.phase==="failed"||j?.phase==="cancelled"||j?.phase==="interrupted"||j?.phase==="resource_blocked"?"Resume":mode==="automatic"?"Run until next turnaround review":mode==="manual"?"Run "+(next?labels[completed.length]:"stage"):next==="reference"?"Generate reference":"Continue to review";
  return '<section class="panel character-job"><h2>Character pipeline</h2><label>Execution mode <select id="character-job-mode" '+(running||q||pending?'disabled':'')+'>'+
    [["manual","Manual — one stage"],["guided","Guided — review checkpoints"],["automatic","Automatic — pause for turnaround reviews"]].map(([v,l])=>'<option value="'+v+'" '+(mode===v?'selected':'')+'>'+l+'</option>').join("")+'</select></label>'+
    '<div class="character-stage-list">'+stages.map((stage,i)=>'<div><span>'+String(i+1).padStart(2,"0")+' · '+labels[i]+'</span><small>'+ (reviewing&&j?.stage===stage?"Review required":completed.includes(stage)?"Completed":running&&j?.stage===stage?"Running":j?.phase==="failed"&&j.stage===stage?"Failed":j?.phase==="resource_blocked"&&j.stage===stage?"Resource blocked":"Pending")+'</small></div>').join("")+'</div>'+
    '<p role="status">'+esc(q&&q.phase!=="running"?q.phase+" · "+q.message:j?j.phase+" · "+j.message:!saved?"Save your design before generating.":dirty?"Save your changes before generating.":loaded?"Ready to generate.":"Checking generation status…")+'</p>'+
    resourceSummary(j)+
    '<div class="actions"><button type="button" class="primary" data-action="run-character-job" '+(!saved||dirty||pending||!loaded||lastName!==name||!!q||!next||!snap.supported||!queue.supported||running||(reviewing&&!reviewReady)?'disabled':'')+'>'+esc(q?.phase==="queued"?"Queued":q?.phase==="starting"?"Starting…":button)+'</button>'+
    (q?.phase==="queued"?'<button type="button" data-queue-action="cancel" data-queue-id="'+esc(q.id)+'">Cancel queued request</button>':'')+
    (running?'<button type="button" data-action="cancel-character-job" '+(pending||snap.owned!==name?'disabled':'')+'>Cancel</button>':'')+
    (completed.length?'<button type="button" data-action="inspect-character-assets">'+(j?.phase==="completed"?"Open 3D scene":"Inspect generated assets")+'</button>':'')+'</div>'+
    (!snap.supported?'<p class="muted">Windows execution is not enabled yet.</p>':'')+
    (running&&snap.owned!==name?'<p class="muted">This scope is owned by another Studio session; cancel it from that session or via systemctl.</p>':'')+
    (notice?'<p role="status">'+esc(notice)+'</p>':'')+
    (snap.log&&lastName===name?'<details data-job-log><summary>Generation log (recent)</summary><pre class="character-job-log">'+esc(snap.log)+'</pre></details>':'')+'</section>';
}
function queuePanel(){
  const live=queue.jobs.filter(liveQueue),finished=queue.jobs.filter(j=>!liveQueue(j));
  const controls=queuePending||!queue.supported?" disabled":"";
  return '<section class="panel"><div class="section-head"><h2>Inference queue</h2><strong>'+(!queue.supported?"Unavailable":queue.paused?"Paused":"Enabled")+'</strong></div>'+
    '<p>One managed generation slot · '+live.filter(j=>j.phase==="queued").length+' queued · '+live.filter(j=>j.phase!=="queued").length+' active</p>'+
    '<p class="muted">The native scheduler runs while Studio is open, even when another workspace page is selected. Pause prevents new launches; it does not stop the active job. Only character generation is connected in this milestone. Other inference runtimes and default-model execution are not yet connected.</p>'+
    '<div class="actions"><button data-queue-action="'+(queue.paused?"resume":"pause")+'"'+controls+'>'+(queue.paused?"Resume queue":"Pause queue")+'</button><button data-queue-action="clear_finished"'+(finished.length?controls:" disabled")+'>Clear finished history</button></div>'+
    (queueError?'<p class="notice error" role="alert">'+esc(queueError)+'</p>':'')+
    (queue.scheduler_error?'<p class="notice error" role="alert">Scheduler blocked: '+esc(queue.scheduler_error)+'</p>':'')+
    (!queue.supported?'<p class="muted">Queue execution requires Linux systemd and an available Studio queue owner.</p>':'')+
    (live.length?live.map(j=>'<div class="hub-row"><div><strong>'+esc(j.name)+'</strong><small>'+esc(j.phase)+' · '+esc(j.mode)+' · '+esc(j.review_action)+'</small><span class="path">'+esc(j.workspace)+'</span><p>'+esc(j.message)+(j.workspace!==queue.workspace&&j.phase==="queued"?' · Select this workspace to dispatch.':'')+'</p></div><div class="actions">'+(j.phase==="queued"?'<button data-queue-action="move_next" data-queue-id="'+esc(j.id)+'"'+controls+'>Move next</button>':'')+(j.phase!=="starting"?'<button data-queue-action="cancel" data-queue-id="'+esc(j.id)+'"'+controls+'>Cancel</button>':'')+'</div></div>').join(""):'<p>No active or queued requests.</p>')+
    (finished.length?'<h3>Recent queue outcomes</h3>'+finished.slice(-20).reverse().map(j=>'<div class="hub-row"><div><strong>'+esc(j.name)+'</strong><small>'+esc(j.phase)+' · '+esc(j.mode)+'</small><p>'+esc(j.message)+'</p></div><small>'+esc(new Date(j.created*1000).toLocaleString())+'</small></div>').join(""):'')+'</section>';
}
export async function queueAction(action:string,id:string|null,redraw:()=>void){
  if(queuePending)return;
  if((action==="cancel"||action==="clear_finished")&&!window.confirm(action==="cancel"?"Cancel this request? Completed checkpoints are retained.":"Clear finished queue history? Character assets and checkpoints are retained."))return;
  queuePending=true;queueError="";redraw();
  try{await invoke("inference_queue_action",{action,id});queue=await invoke<QueueSnapshot>("inference_queue_snapshot");}
  catch(e){queueError=String(e);}
  finally{queuePending=false;redraw();}
}
export function jobsPanel(){
  return '<h1>Job manager</h1><p class="lead">Central inference queue and character pipeline history.</p>'+queuePanel()+'<h2>Character pipeline checkpoints</h2>'+
    (snap.jobs.length?snap.jobs.map(j=>'<section class="panel"><div class="section-head"><h2>'+esc(j.name)+'</h2><small>'+esc(j.phase)+'</small></div><p>'+esc(j.stage)+" · "+j.completed.length+' / 10 completed</p><p>'+esc(j.message)+'</p>'+resourceSummary(j)+'<div class="actions"><button data-open-character-job="'+esc(j.name)+'">'+(j.phase==="completed"?"Open 3D scene":"Open character")+'</button>'+
    (j.phase==="running"&&snap.owned===j.name?'<button data-cancel-character-job="'+esc(j.name)+'">Cancel</button>':'')+'</div></section>').join(""):'<div class="empty">No generation jobs yet.</div>')+(notice?'<p role="status">'+esc(notice)+'</p>':'');
}
export function setJobMode(value:string){if(["manual","guided","automatic"].includes(value))mode=value;}
export function setJobImage(value:string){imageName=value;snap.preview=null;epoch++;}
export function previewOptions(name:string){
    if(lastName!==name||!snap.images.length)return "";
    return '<label>Inspect image <select id="character-job-image"><option value="">Latest / live preview</option>'+snap.images.map(v=>'<option value="'+esc(v)+'" '+(imageName===v?'selected':'')+'>'+esc(v)+'</option>').join("")+'</select></label>';
}
export async function pollJobs(name:string|null,redraw:()=>void){
  const requested=name||"";
  if(requested!==targetName){targetName=requested;imageName="";loaded=false;epoch++;notice="";}
  if(pending||polling)return;
  polling=true;const id=++epoch;
  try{
    const result=await invoke<Snapshot>("character_jobs_snapshot",{name,imageName:imageName||null,reviewKey:requested===lastName?snap.review?.key||null:null});
    let nextQueue:QueueSnapshot;
    try{nextQueue=await invoke<QueueSnapshot>("inference_queue_snapshot");if(!queuePending)queueError="";}
    catch(e){nextQueue=emptyQueue();queueError=String(e);}
    if(id===epoch&&!queuePending)queue=nextQueue;
    if(id!==epoch)return;
    if(result.review&&!result.review.frames&&snap.review&&snap.review.key===result.review.key){
      result.review.frames=snap.review.frames;
    }
    if(requested!==lastName){snap=result;lastName=requested;mode=(name?jobFor(name)?.mode:null)||"guided";}
    else snap={...result,preview:result.preview||(result.jobs.find(j=>j.name===name)?.phase==="running"?snap.preview:null)};
    loaded=true;redraw();
  }catch(e){if(id===epoch){notice=String(e);redraw();}}
  finally{polling=false;}
}
export function currentPreview(name:string){return lastName===name?snap.preview:null;}
export async function runJob(name:string,redraw:()=>void,reviewAction="continue"){
  if(pending)return;
  pending=true;notice="Submitting generation request…";epoch++;redraw();
  try{await invoke("start_character_job",{name,mode,reviewAction});notice="Request queued; Job Manager tracks dispatch and progress.";}
  catch(e){notice=String(e);}
  finally{pending=false;await pollJobs(name,redraw);}
}
export async function cancelJob(name:string,redraw:()=>void){
  if(pending)return;
  pending=true;epoch++;redraw();
  try{await invoke("cancel_character_job",{name});notice="Generation stopped.";}
  catch(e){notice=String(e);}
  finally{pending=false;await pollJobs(name,redraw);}
}
