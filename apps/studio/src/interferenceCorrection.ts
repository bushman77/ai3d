// OPT-005C: deterministic correction proposals for confirmed interference.
//
// This module proposes; it never applies, never mutates geometry, and never
// changes a component's size or mirror flag. Size is left alone deliberately:
// it is what keeps the texture inventory — and therefore a saved optimization
// profile — valid across a correction. Mirror is left alone to preserve
// symmetry. Geometric evaluation is injected so the search stays bounded and
// the ranking is testable without a scene.
import type {ShipPlacement} from "./spacecraftGenerator";
import type {CollisionFinding} from "./spatialCollision";

// What a candidate placement actually produced when realised in the assembly.
// "contact" records whether the component still meets its intended host, so a
// correction cannot fix a crossing by floating the part off the ship.
export type CorrectionOutcome={valid:boolean;confirmed:number;unresolved:number;contact:boolean;detail?:string};
export type CorrectionKind="offset"|"clearance"|"rotation"|"anchor";
export type CorrectionCandidate={placement:ShipPlacement;kind:CorrectionKind;description:string;deviation:number};
export type CorrectionProposal={
  component:string;counterpart:string;finding_kind:string;
  original:ShipPlacement;proposed:ShipPlacement;
  kind:CorrectionKind;description:string;reason:string;
  before:CorrectionOutcome;after:CorrectionOutcome;
  deviation:number;evaluated:number;resolved:boolean;
};
export type CorrectionLimits={
  offsetGrid:number[];clearanceSteps:number[];rotationSteps:number[];
  anchors:ShipPlacement["anchor"][];maxCandidates:number;
};
// Offsets match the existing nearbyMountOffsets grid so a correction can only
// land on a placement ordinary generation already accepts.
export const defaultCorrectionLimits:CorrectionLimits={
  offsetGrid:[-.15,-.10,-.05,0,.05,.10,.15],
  clearanceSteps:[.005,.01,.02,.04],
  rotationSteps:[5,-5,10,-10,15,-15],
  anchors:["engine_top","hull_top","wing_top"],
  maxCandidates:48,
};

// Additive attachments are named detail_<slot>_<componentIndex>_<replica>, so a
// diagnostic finding can be traced back to the design entry that produced it.
// Replacement slots (imported_engine_*, imported_cockpit, imported_sensor) have
// generator-owned placement and are deliberately not correctable.
export function componentIndexFromName(name:string):number|null{
  const match=/^detail_.+_(\d+)_(\d+)$/.exec(name);
  if(!match)return null;
  const index=Number(match[1]);
  return Number.isInteger(index)&&index>=0?index:null;
}
const round=(v:number)=>Math.round(v*1e6)/1e6;
function wrapDegrees(v:number){const w=((v+180)%360+360)%360-180;return round(w===-180?180:w);}

// Deviation is reported in the same units the reviewer sees: metres of travel,
// with rotation and an anchor change converted to a comparable penalty so the
// ranking prefers the smallest real departure from the author's placement.
export function placementDeviation(a:ShipPlacement,b:ShipPlacement):number{
  const dx=b.offset[0]-a.offset[0],dz=b.offset[2]-a.offset[2],dy=b.offset[1]-a.offset[1];
  const spin=a.rotation_deg.reduce((sum,v,i)=>sum+Math.abs(wrapDegrees(b.rotation_deg[i]-v)),0);
  return round(Math.hypot(dx,dz)+Math.abs(dy)+spin*0.001+(a.anchor===b.anchor?0:1));
}

function clone(p:ShipPlacement,patch:Partial<ShipPlacement>):ShipPlacement{
  return {...p,offset:[...p.offset] as [number,number,number],rotation_deg:[...p.rotation_deg] as [number,number,number],...patch};
}

// Candidates are grouped by how much they change about the author's intent:
// slide along the surface first, lift away from it next, then rotate, and only
// then move to a different mount. Within a group, nearest first.
export function correctionCandidates(current:ShipPlacement,limits:CorrectionLimits=defaultCorrectionLimits):CorrectionCandidate[] {
  const out:CorrectionCandidate[]=[];
  const add=(placement:ShipPlacement,kind:CorrectionKind,description:string)=>{
    const deviation=placementDeviation(current,placement);
    if(deviation<=0)return;
    out.push({placement,kind,description,deviation});
  };
  for(const x of limits.offsetGrid)for(const z of limits.offsetGrid){
    if(x===current.offset[0]&&z===current.offset[2])continue;
    add(clone(current,{offset:[round(x),current.offset[1],round(z)] as [number,number,number]}),
      "offset","Slide along the mounting surface to X "+round(x)+", Z "+round(z));
  }
  for(const step of limits.clearanceSteps){
    const y=round(current.offset[1]+step);
    add(clone(current,{offset:[current.offset[0],y,current.offset[2]] as [number,number,number]}),
      "clearance","Raise normal clearance to "+y+" m");
  }
  for(const step of limits.rotationSteps){
    const spin=[current.rotation_deg[0],wrapDegrees(current.rotation_deg[1]+step),current.rotation_deg[2]] as [number,number,number];
    add(clone(current,{rotation_deg:spin}),"rotation","Yaw "+(step>0?"+":"")+step+"° about the mounting normal");
  }
  for(const anchor of limits.anchors){
    if(anchor===current.anchor)continue;
    add(clone(current,{anchor,offset:[0,current.offset[1],0] as [number,number,number]}),
      "anchor","Move to the "+anchor.replace("_"," ")+" mount");
  }
  const rank:Record<CorrectionKind,number>={offset:0,clearance:1,rotation:2,anchor:3};
  return out.sort((a,b)=>rank[a.kind]-rank[b.kind]||a.deviation-b.deviation||
    a.placement.offset[0]-b.placement.offset[0]||a.placement.offset[2]-b.placement.offset[2]);
}

// An outcome is only an improvement if it removes confirmed interference
// without introducing new ambiguity and without leaving the intended host.
function improves(before:CorrectionOutcome,after:CorrectionOutcome,requireContact:boolean){
  if(!after.valid)return false;
  if(requireContact&&!after.contact)return false;
  if(after.confirmed>=before.confirmed)return false;
  return after.unresolved<=before.unresolved;
}

// Shared by the sync and async drivers so both rank candidates identically.
function pickBest(
  before:CorrectionOutcome,
  requireContact:boolean,
  best:{candidate:CorrectionCandidate;after:CorrectionOutcome}|null,
  candidate:CorrectionCandidate,
  after:CorrectionOutcome,
){
  if(!improves(before,after,requireContact))return {best,done:false};
  const better=!best||after.confirmed<best.after.confirmed||
    after.confirmed===best.after.confirmed&&candidate.deviation<best.candidate.deviation;
  const next=better?{candidate,after}:best;
  return {best:next,done:after.confirmed===0&&after.unresolved<=before.unresolved};
}
function buildProposal(
  finding:Pick<CollisionFinding,"component"|"other"|"kind"|"relation">,
  current:ShipPlacement,
  before:CorrectionOutcome,
  best:{candidate:CorrectionCandidate;after:CorrectionOutcome},
  requireContact:boolean,
  evaluated:number,
):CorrectionProposal{
  const resolved=best.after.confirmed===0;
  return {
    component:finding.component,counterpart:finding.other,finding_kind:finding.kind,
    original:current,proposed:best.candidate.placement,
    kind:best.candidate.kind,description:best.candidate.description,
    reason:(resolved?"Clears the confirmed "+finding.kind.replace(/_/g," ")+" with "+finding.other:
      "Reduces confirmed interference with "+finding.other+" from "+before.confirmed+" to "+best.after.confirmed)+
      " without introducing new findings"+(requireContact?", and keeps contact with the intended host.":"."),
    before,after:best.after,deviation:best.candidate.deviation,evaluated,resolved,
  };
}

// Async driver for the real-geometry path, where each candidate costs a full
// bounded re-assembly. Same ordering, same acceptance rule, same early stop.
export async function solveInterferenceAsync(
  finding:Pick<CollisionFinding,"component"|"other"|"kind"|"relation">,
  current:ShipPlacement,
  before:CorrectionOutcome,
  evaluate:(placement:ShipPlacement)=>Promise<CorrectionOutcome>,
  limits:CorrectionLimits=defaultCorrectionLimits,
):Promise<CorrectionProposal|null>{
  if(before.confirmed<=0)return null;
  const requireContact=before.contact;
  const candidates=correctionCandidates(current,limits).slice(0,Math.max(0,limits.maxCandidates));
  let best:{candidate:CorrectionCandidate;after:CorrectionOutcome}|null=null;
  let evaluated=0;
  for(const candidate of candidates){
    evaluated++;
    let after:CorrectionOutcome;
    try{after=await evaluate(candidate.placement);}
    catch(e){after={valid:false,confirmed:before.confirmed,unresolved:before.unresolved,contact:false,detail:String(e)};}
    const step=pickBest(before,requireContact,best,candidate,after);
    best=step.best;
    if(step.done)break;
  }
  return best?buildProposal(finding,current,before,best,requireContact,evaluated):null;
}

export function solveInterference(
  finding:Pick<CollisionFinding,"component"|"other"|"kind"|"relation">,
  current:ShipPlacement,
  before:CorrectionOutcome,
  evaluate:(placement:ShipPlacement)=>CorrectionOutcome,
  limits:CorrectionLimits=defaultCorrectionLimits,
):CorrectionProposal|null{
  if(before.confirmed<=0)return null;
  // Intended mounting contact is only required if it existed to begin with.
  const requireContact=before.contact;
  const candidates=correctionCandidates(current,limits).slice(0,Math.max(0,limits.maxCandidates));
  let best:{candidate:CorrectionCandidate;after:CorrectionOutcome}|null=null;
  let evaluated=0;
  for(const candidate of candidates){
    evaluated++;
    let after:CorrectionOutcome;
    try{after=evaluate(candidate.placement);}
    catch(e){after={valid:false,confirmed:before.confirmed,unresolved:before.unresolved,contact:false,detail:String(e)};}
    if(!improves(before,after,requireContact))continue;
    if(!best||after.confirmed<best.after.confirmed||
      after.confirmed===best.after.confirmed&&candidate.deviation<best.candidate.deviation)best={candidate,after};
    // Nothing confirmed left and nothing new introduced: stop searching.
    if(after.confirmed===0&&after.unresolved<=before.unresolved)break;
  }
  if(!best)return null;
  const resolved=best.after.confirmed===0;
  return {
    component:finding.component,counterpart:finding.other,finding_kind:finding.kind,
    original:current,proposed:best.candidate.placement,
    kind:best.candidate.kind,description:best.candidate.description,
    reason:(resolved?"Clears the confirmed "+finding.kind.replace(/_/g," ")+" with "+finding.other:
      "Reduces confirmed interference with "+finding.other+" from "+before.confirmed+" to "+best.after.confirmed)+
      " without introducing new findings"+(requireContact?", and keeps contact with the intended host.":"."),
    before,after:best.after,deviation:best.candidate.deviation,evaluated,resolved,
  };
}
