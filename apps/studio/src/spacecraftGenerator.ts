// Original procedural geometry, independent of third-party kits.
import * as THREE from "three";
import {loadKitModel} from "./assetBrowser";
import {deduplicateAssemblyResources,inspectTextureIdentities,textureInventoryFingerprint,textureProfileStatus,type TextureIdentityReport} from "./assemblyResources";
const identityReports=new WeakMap<THREE.Object3D,TextureIdentityReport>();
import {inventoryTexturePlan,applyTexturePlan,type TexturePlan} from "./textureOptimizer";
import {defaultBudget,measureAssemblyCost,evaluateBudget,enforceBudget,type GeometryBudget,type BudgetReport,type OptimizationProfile} from "./assemblyBudget";
import {inspectInterference,type MountIntent,type CollisionReport,type CollisionFinding} from "./spatialCollision";
import {solveInterferenceAsync,componentIndexFromName,defaultCorrectionLimits,type CorrectionLimits,type CorrectionOutcome,type CorrectionProposal} from "./interferenceCorrection";
import {analyzeOrientation,mountingCorrection,type OrientationAnalysis} from "./assetOrientation";
import {findTopSurface,alignToSurface,nearbyMountOffsets,footprintsConflict,type SurfacePlacementReport} from "./spatialAssembly";
import {GLTFLoader} from "three/addons/loaders/GLTFLoader.js";
import {OrbitControls} from "three/addons/controls/OrbitControls.js";
import {TransformControls} from "three/addons/controls/TransformControls.js";
import {applyPlacementGesture,type EditGesture} from "./placementEditor";
import {GLTFExporter} from "three/addons/exporters/GLTFExporter.js";
export type Tuning={hull_height:number;hull_width:number;wing_sweep:number;engine_length:number;cockpit_length:number;detail_count:number;primary_color:string};
export const defaultTuning:Tuning={hull_height:.20,hull_width:.56,wing_sweep:.26,engine_length:.25,cockpit_length:.145,detail_count:5,primary_color:"#345d83"};
export type ShipPlacement={anchor:"engine_top"|"hull_top"|"wing_top";offset:[number,number,number];rotation_deg:[number,number,number];size_fraction:number;mirror:boolean};
export type ShipComponent={kit_id:string;path:string;slot:"engines"|"cockpit"|"sensor"|"propulsion_detail"|"hull_detail"|"cabling";placement?:ShipPlacement};
export type ShipSpec={length_m:number;width_m:number;engines:number;tuning?:Tuning;components?:ShipComponent[];budget?:GeometryBudget;runtime_budget?:GeometryBudget|null;optimization_profile?:OptimizationProfile|null};
export function buildShip(d:ShipSpec){
  if(!Number.isFinite(d.length_m)||!Number.isFinite(d.width_m)||d.length_m<0.1||d.width_m<0.1||!Number.isInteger(d.engines)||d.engines<1||d.engines>16)throw Error("Native scout generator supports 1–16 engines and positive dimensions.");
  const t=d.tuning??defaultTuning;
  const L=d.length_m,W=d.width_m,H=Math.min(L,W)*t.hull_height;
  const root=new THREE.Group();root.name="SunRacer_assembly";
  // Runtime convention: bow +X, dorsal +Y, span Z. Dimensions in metres.
  const metal=(color:number,roughness=.43)=>new THREE.MeshStandardMaterial({color,metalness:.72,roughness});
  const blue=metal(Number.parseInt(t.primary_color.slice(1),16)),silver=metal(0x98a5ad),dark=metal(0x242e38),glass=new THREE.MeshStandardMaterial({color:0x163a51,metalness:.28,roughness:.17}),glow=new THREE.MeshStandardMaterial({color:0x48bfff,emissive:0x249fff,emissiveIntensity:2});
  function add(name:string,g:THREE.BufferGeometry,mat:THREE.Material,x=0,y=0,z=0){const o=new THREE.Mesh(g,mat);o.name=name;o.position.set(x,y,z);root.add(o);return o;}
  // Closed loft with octagonal cross sections.
  const rings=[[-.41,.23,.56],[-.28,.49,.8],[.06,.50,1],[.29,.32,.72],[.48,.025,.10]];
  const profile=[[-.65,1],[.65,1],[1,.35],[1,-.35],[.65,-1],[-.65,-1],[-1,-.35],[-1,.35]];
  const vertices:number[]=[],indices:number[]=[];
  for(const [x,w,h] of rings)for(const [z,y] of profile)vertices.push(x*L,y*h*H/2,z*w*W*t.hull_width);
  for(let k=0;k<rings.length-1;k++)for(let i=0;i<8;i++){const a=k*8+i,b=k*8+(i+1)%8,c=b+8,e=a+8;indices.push(a,b,e,b,c,e);}
  for(let i=1;i<7;i++){indices.push(0,i+1,i);const a=(rings.length-1)*8;indices.push(a,a+i,a+i+1);}
  const hull=new THREE.BufferGeometry();hull.setAttribute("position",new THREE.Float32BufferAttribute(vertices,3));hull.setIndex(indices);hull.computeVertexNormals();add("hull",hull,blue);
  // Extruded swept planform, mirrored across the centreline.
  for(const sign of [-1,1]){
    const shape=new THREE.Shape();shape.moveTo(.17*L,.19*W);shape.lineTo(-t.wing_sweep*L,.5*W);shape.lineTo(-.38*L,.47*W);shape.lineTo(-.29*L,.15*W);shape.closePath();
    const g=new THREE.ExtrudeGeometry(shape,{depth:H*.10,bevelEnabled:false});g.rotateX(Math.PI/2);if(sign<0)g.scale(1,1,-1);
    if(sign<0){const p=g.getAttribute("position");const normal=g.getAttribute("normal");for(let i=0;i<p.count;i+=3){for(const a of [p,normal]){const x=a.getX(i+1),y=a.getY(i+1),z=a.getZ(i+1);a.setXYZ(i+1,a.getX(i+2),a.getY(i+2),a.getZ(i+2));a.setXYZ(i+2,x,y,z);}const uv=g.getAttribute("uv");const ux=uv.getX(i+1),uy=uv.getY(i+1);uv.setXY(i+1,uv.getX(i+2),uv.getY(i+2));uv.setXY(i+2,ux,uy);}g.computeVertexNormals();}
    add(sign<0?"wing_port":"wing_starboard",g,silver,0,-H*.12,0);
    for(let i=0;i<t.detail_count;i++)add("vent_"+sign+"_"+i,new THREE.BoxGeometry(L*.024,H*.045,W*.095),dark,(-.15+i*.16/Math.max(1,t.detail_count-1))*L,H*.42,sign*W*.17);
  }
  const canopy=add("cockpit_canopy",new THREE.SphereGeometry(1,24,12),glass,.18*L,H*.43,0);canopy.scale.set(L*t.cockpit_length,H*.36,W*.095);
  for(let i=0;i<d.engines;i++){
    const z=d.engines===1?0:(i/(d.engines-1)-.5)*W*.58;
    const radius=Math.min(H*.36,W*.23/d.engines);
    const e=add("engine_"+i,new THREE.CylinderGeometry(radius*.78,radius,L*t.engine_length,24),dark,(-.475+t.engine_length/2)*L,0,z);e.rotation.z=-Math.PI/2;
    const ring=add("nozzle_"+i,new THREE.TorusGeometry(radius*.83,radius*.16,8,24),silver,-.477*L,0,z);ring.rotation.y=Math.PI/2;
    const disk=add("exhaust_"+i,new THREE.CircleGeometry(radius*.68,24),glow,-.48*L,0,z);disk.rotation.y=-Math.PI/2;
    const socket=new THREE.Object3D();socket.name="socket_exhaust_"+i;socket.position.set(-.49*L,0,z);root.add(socket);
  }
  const cockpit=new THREE.Object3D();cockpit.name="socket_cockpit";cockpit.position.set(.18*L,H*.45,0);root.add(cockpit);
  return root;
}
export function uniqueComponents(parts:ShipComponent[]):ShipComponent[]{
  const seen=new Set<string>();return parts.filter(p=>{const key=JSON.stringify([p.kit_id,p.path,p.slot,p.placement?[p.placement.anchor,p.placement.offset,p.placement.rotation_deg,p.placement.size_fraction,p.placement.mirror]:null]);if(seen.has(key))return false;seen.add(key);return true;});
}
// Spacecraft attachments are static. Bake the loaded pose before any cloning,
// so cloned meshes cannot reference joints outside the exported hierarchy.
export function bakeStaticSkins(source:THREE.Object3D):number{
  source.updateMatrixWorld(true);
  const skins:THREE.SkinnedMesh[]=[];
  source.traverse(o=>{if(o instanceof THREE.SkinnedMesh)skins.push(o);});
  const oldGeometries=new Set<THREE.BufferGeometry>(),skeletons=new Set<THREE.Skeleton>();
  for(const mesh of skins){
    const parent=mesh.parent;
    if(!parent)throw Error("Cannot bake a skinned component without a parent.");
    const input=mesh.geometry.getAttribute("position");
    if(!input||!mesh.skeleton)throw Error("Skinned component is missing geometry or skeleton.");
    if(mesh.skeleton.bones.some(b=>!b))throw Error("Imported component has unresolved bones.");
    mesh.skeleton.update();
    const geometry=mesh.geometry.clone();
    const vertices=new Float32Array(input.count*3),v=new THREE.Vector3();
    for(let j=0;j<input.count;j++){
      mesh.getVertexPosition(j,v);
      if(!Number.isFinite(v.x)||!Number.isFinite(v.y)||!Number.isFinite(v.z)){geometry.dispose();throw Error("Invalid baked skin vertex in "+mesh.name);}
      v.toArray(vertices,j*3);
    }
    geometry.setAttribute("position",new THREE.BufferAttribute(vertices,3));
    geometry.deleteAttribute("skinIndex");geometry.deleteAttribute("skinWeight");
    geometry.deleteAttribute("tangent");
    geometry.morphAttributes={};
    geometry.morphTargetsRelative=false;
    geometry.computeVertexNormals();geometry.computeBoundingBox();geometry.computeBoundingSphere();
    const replacement=new THREE.Mesh(geometry,mesh.material);
    THREE.Object3D.prototype.copy.call(replacement,mesh,false);
    replacement.name=mesh.name;
    // Keep local transforms and children (including any visible bone-mounted meshes).
    for(const child of [...mesh.children])replacement.add(child);
    parent.add(replacement);parent.remove(mesh);
    oldGeometries.add(mesh.geometry);skeletons.add(mesh.skeleton);
  }
  const remaining=new Set<THREE.BufferGeometry>();
  source.traverse(o=>{if(o instanceof THREE.Mesh)remaining.add(o.geometry);});
  oldGeometries.forEach(g=>{if(!remaining.has(g))g.dispose();});
  skeletons.forEach(s=>s.dispose());
  source.updateMatrixWorld(true);
  return skins.length;
}
type Packing={movable:Set<ShipComponent>;adjustments:string[]};
export type ProposalPreflight={components:ShipComponent[];adjustments:string[];budget:BudgetReport;collision:CollisionReport};
async function assembleShip(d:ShipSpec,repository:string,packing?:Packing){
  const root=buildShip(d),L=d.length_m,W=d.width_m,H=Math.min(L,W)*(d.tuning??defaultTuning).hull_height;
  const sources=new Map<string,THREE.Object3D>();
  const orientations=new Map<string,OrientationAnalysis>();
  const mountsForDiagnostics:MountIntent[]=[];
  const reports:(SurfacePlacementReport&{component:string;anchor:string;orientation_mode:string;candidate_mounting_up:[number,number,number]|null})[]=[];
  // Resolve replacement hosts first, independent of the order of the saved instructions.
  const rank=(p:ShipComponent)=>p.placement?(packing?.movable.has(p)?2:1):0;
  const parts=uniqueComponents(d.components??[]).sort((a,b)=>rank(a)-rank(b));
  const hostByName=(name:string)=>root.children.find(o=>o.name===name);
  try{for(const part of parts){
    const key=JSON.stringify([part.kit_id,part.path]);
    let source=sources.get(key);
    if(!source){source=(await loadKitModel(repository,part.kit_id,part.path,true)).scene;try{orientations.set(key,analyzeOrientation(source));bakeStaticSkins(source);}catch(e){disposeShip(source);throw Error("Static component conversion failed for "+part.path+": "+String(e));}sources.set(key,source);}
    const model=source.clone(true);
    const wrapper=new THREE.Group();wrapper.add(model);root.add(wrapper);
    const box=new THREE.Box3().setFromObject(model);const size=box.getSize(new THREE.Vector3()),center=box.getCenter(new THREE.Vector3());
    const max=Math.max(size.x,size.y,size.z);if(!Number.isFinite(max)||max<=0)throw Error("Empty component: "+part.path);
    // Normalize a uniformly scaled asset to its role envelope. Imported axes are retained; no inferred orientation.
    model.position.sub(center);const target=part.slot==="engines"?Math.min(L*.28,W*.30/d.engines*2):part.slot==="cockpit"?Math.min(L*.32,W*.24):Math.min(L*.12,W*.15);
    wrapper.scale.setScalar(target/max);
    if(part.placement){
      const t=part.placement, tuning=d.tuning??defaultTuning;
      const mounts:{host:string;x:number;z:number}[]=t.anchor==="engine_top"?Array.from({length:d.engines},(_,j)=>({host:hostByName("imported_engine_"+j)?"imported_engine_"+j:"engine_"+j,x:(-.475+tuning.engine_length/2)*L,z:d.engines===1?0:(j/(d.engines-1)-.5)*W*.58})):t.anchor==="wing_top"?[{host:"wing_starboard",x:-.23*L,z:.33*W}]:[{host:"hull",x:-.08*L,z:0}];
      const scale=Math.min(L,W)*t.size_fraction/max;
      const analysis=orientations.get(key)!;
      const {correction,mode}=mountingCorrection(analysis,t.rotation_deg);
      const rotation=new THREE.Quaternion().setFromEuler(new THREE.Euler(...t.rotation_deg.map(v=>THREE.MathUtils.degToRad(v)) as [number,number,number])).multiply(correction);
      // Prepare linked replicas as a group. Only preflight may change offsets;
      // ordinary generation and interactive edits honor the stored transform.
      const template=wrapper.clone(true);
      const occupied=mountsForDiagnostics.map(m=>new THREE.Box3().setFromObject(m.object));
      const gap=Math.min(L,W)*.004;
      const movable=packing?.movable.has(part)??false;
      const offsets=movable?nearbyMountOffsets(t.offset[0],t.offset[2]):[[t.offset[0],t.offset[2]] as [number,number]];
      let accepted:{instance:THREE.Object3D;hostName:string;report:SurfacePlacementReport;box:THREE.Box3}[]|null=null;
      let selectedOffset:[number,number]=[t.offset[0],t.offset[2]],lastError="";
      for(const [dx,dz] of offsets){
        const group:{instance:THREE.Object3D;hostName:string;report:SurfacePlacementReport;box:THREE.Box3}[]=[];
        try{
          const mount=(hostName:string,x:number,z:number,mirrored:boolean)=>{
            const instance=group.length===0?wrapper:template.clone(true);
            instance.scale.set(scale,scale,mirrored?-scale:scale);
            const host=hostByName(hostName);if(!host)throw Error("Missing attachment host "+hostName);
            const q=mirrored?new THREE.Quaternion(-rotation.x,-rotation.y,rotation.z,rotation.w):rotation;
            const report=alignToSurface(instance,findTopSurface(host,x,z),q,t.offset[1]*H);
            const box=new THREE.Box3().setFromObject(instance);
            if(movable&&[...occupied,...group.map(v=>v.box)].some(b=>footprintsConflict(box,b,gap)))throw Error("Mount footprint occupied");
            group.push({instance,hostName,report,box});
          };
          for(const anchor of mounts){
            const x=anchor.x+dx*L,z=anchor.z+dz*W;
            mount(anchor.host,x,z,false);
            if(t.mirror&&Math.abs(z)>1e-5)mount(anchor.host==="wing_starboard"?"wing_port":anchor.host,x,-z,true);
          }
          accepted=group;selectedOffset=[dx,dz];break;
        }catch(e){lastError=String(e);}
      }
      if(!accepted)throw Error("Cannot "+(movable?"find a free mounting footprint for ":"attach ")+part.path+" on "+t.anchor+": "+lastError+". Reduce attachment size, remove a competing part or choose a different host.");
      if(movable&&(selectedOffset[0]!==t.offset[0]||selectedOffset[1]!==t.offset[2])){
        packing!.adjustments.push(part.path.split("/").pop()+" · "+t.anchor+": X/Z offset "+t.offset[0]+", "+t.offset[2]+" → "+selectedOffset.join(", "));
        t.offset=[selectedOffset[0],t.offset[1],selectedOffset[1]];
      }
      accepted.forEach(({instance,hostName,report},index)=>{
        instance.name="detail_"+part.slot+"_"+(d.components??[]).indexOf(part)+"_"+(index+1);
        reports.push({...report,component:part.path,anchor:t.anchor,orientation_mode:mode,candidate_mounting_up:analysis.mounting_up});
        instance.userData.editorMount={index:(d.components??[]).indexOf(part),primary:index===0,normal:report.normal};
        root.add(instance);mountsForDiagnostics.push({object:instance,host:hostName,clearance:report.clearance,source:part.path});
      });
    }else if(part.slot==="engines"){
      for(let j=0;j<d.engines;j++){const instance=j===0?wrapper:wrapper.clone(true);instance.name="imported_engine_"+j;instance.position.set(-.35*L,0,d.engines===1?0:(j/(d.engines-1)-.5)*W*.58);root.add(instance);for(const name of ["engine_","nozzle_","exhaust_"]){const old=root.getObjectByName(name+j);if(old){old.removeFromParent();disposeShip(old);}}}
    }else if(part.slot==="cockpit"){wrapper.name="imported_cockpit";wrapper.position.set(.18*L,H*.48,0);const old=root.getObjectByName("cockpit_canopy");if(old){old.removeFromParent();/* materials are unique to the canopy */disposeShip(old);}}
    else{wrapper.name="imported_sensor";wrapper.position.set(-.10*L,H*.55,0);}
  }
  const detailObjects=new Set(mountsForDiagnostics.map(m=>m.object));
  // Inspect imported replacements as well as additive details, but do not test native-to-native intentional joins.
  for(const child of root.children){if(child.name.startsWith("imported_"))mountsForDiagnostics.push({object:child,host:"",clearance:0,source:child.name});}
  const structures=root.children.filter(o=>!detailObjects.has(o)&&(o instanceof THREE.Mesh||o instanceof THREE.Group));
  const originalCost=measureAssemblyCost(root);
  if(!packing)identityReports.set(root,inspectTextureIdentities(root));
  deduplicateAssemblyResources(root);
  const budgetReport:BudgetReport={...evaluateBudget(measureAssemblyCost(root),d.budget??defaultBudget),original_cost:originalCost};
  if(!packing)enforceBudget(budgetReport);
  root.userData.performanceBudget=budgetReport;
  root.userData.surfaceAttachments=reports;
  root.userData.collisionDiagnostics=inspectInterference(structures,mountsForDiagnostics,Math.max(1e-6,Math.min(L,W)*1e-6));
  return root;}catch(e){disposeShip(root);throw e;}
}
// Preflight runs on cloned instructions and never stores a model or design.
export async function preflightShipProposal(d:ShipSpec,repository:string,existing:ShipComponent[],all=false):Promise<ProposalPreflight>{
  const components=uniqueComponents(d.components??[]).map(p=>({...p,placement:p.placement?{...p.placement,offset:[...p.placement.offset] as [number,number,number],rotation_deg:[...p.placement.rotation_deg] as [number,number,number]}:undefined}));
  const signature=(p:ShipComponent)=>JSON.stringify([p.kit_id,p.path,p.slot,p.placement?[p.placement.anchor,p.placement.offset,p.placement.rotation_deg,p.placement.size_fraction,p.placement.mirror]:null]);
  const fixed=new Set(existing.map(signature));
  const packing:Packing={movable:new Set(components.filter(p=>p.placement&&(all||!fixed.has(signature(p))))),adjustments:[]};
  const root=await assembleShip({...d,components},repository,packing);
  try{return {components,adjustments:packing.adjustments,budget:root.userData.performanceBudget as BudgetReport,collision:root.userData.collisionDiagnostics as CollisionReport};}
  finally{disposeShip(root);}
}
// OPT-005B: additive attachments are named detail_<slot>_<componentIndex>_<replica>,
// so a diagnostic finding can be traced back to the design entry that produced
// it. Replacement slots (imported_engine_*, imported_cockpit, imported_sensor)
// have generator-owned placement and are deliberately not correctable.
function outcomeFor(collision:CollisionReport,component:string):CorrectionOutcome{
  const mine=collision.findings.filter(f=>f.component===component||f.other===component);
  return {
    valid:true,
    confirmed:mine.filter(f=>f.confirmed).length,
    unresolved:mine.filter(f=>f.kind==="unresolved"||f.kind==="unchecked").length,
    // alignToSurface places onto an actual surface hit and throws when there is
    // none, so a successful assembly is itself the evidence of host contact.
    contact:true,
  };
}
// Real-geometry correction. Each candidate is a full bounded re-assembly, so
// the candidate ceiling is far lower here than the solver's pure-logic default.
export const GEOMETRY_CORRECTION_LIMITS:CorrectionLimits={...defaultCorrectionLimits,maxCandidates:12};
export async function proposeCorrection(
  d:ShipSpec,
  repository:string,
  finding:CollisionFinding,
  collision:CollisionReport,
  limits:CorrectionLimits=GEOMETRY_CORRECTION_LIMITS,
):Promise<CorrectionProposal|null>{
  if(!finding.confirmed)throw Error("Only confirmed interference is eligible for correction. Unresolved overlaps need review, not movement.");
  const index=componentIndexFromName(finding.component);
  if(index===null)throw Error("This finding belongs to a generator-owned replacement slot; its placement is not editable.");
  const components=d.components??[];
  const target=components[index];
  if(!target?.placement)throw Error("No stored placement for "+finding.component+"; nothing to adjust.");
  const before=outcomeFor(collision,finding.component);
  const evaluate=async(placement:ShipPlacement)=>{
    const candidate=components.map((c,i)=>i===index?{...c,placement}:c);
    // "all=false" keeps every unchanged attachment pinned where the author put it.
    const pre=await preflightShipProposal({...d,components:candidate},repository,components,false);
    return outcomeFor(pre.collision,finding.component);
  };
  return solveInterferenceAsync(finding,target.placement,before,evaluate,limits);
}
export function disposeShip(root:THREE.Object3D){const materials=new Set<THREE.Material>(),textures=new Set<THREE.Texture>(),geometries=new Set<THREE.BufferGeometry>();root.traverse(o=>{if(o instanceof THREE.Mesh){geometries.add(o.geometry);for(const m of Array.isArray(o.material)?o.material:[o.material]){materials.add(m);for(const v of Object.values(m))if(v instanceof THREE.Texture)textures.add(v);}}});textures.forEach(t=>{t.dispose();const image=t.source.data;if(typeof ImageBitmap!=="undefined"&&image instanceof ImageBitmap)image.close();});geometries.forEach(g=>g.dispose());materials.forEach(m=>m.dispose());}
export async function exportShip(d:ShipSpec,repository:string,onPlaced?:(count:number,diagnostics:CollisionReport,budget:BudgetReport)=>void,approvedTexturePlan?:TexturePlan,approvedSignature?:string){
  const root=await assembleShip(d,repository);
  try{
    const limit=16*1024*1024;
    const texturePlan=inventoryTexturePlan(root,(d.runtime_budget??d.budget??defaultBudget).texture_mib);
    const signature=await textureInventoryFingerprint(root,texturePlan);
    if(approvedTexturePlan&&approvedSignature&&approvedSignature!==signature)throw Error("Texture content or rendering state changed since review. Regenerate and review a fresh plan.");
    const profile=d.optimization_profile;
    const profileStatus=textureProfileStatus(profile,signature);
    const matched=profileStatus==="matched";
    const effectivePlan=approvedTexturePlan??(matched?texturePlan:undefined);
    if(effectivePlan)applyTexturePlan(root,effectivePlan);
    const optimizedCost=effectivePlan?measureAssemblyCost(root):undefined;
    // Do not silently reduce an approved plan further. Ordinary previews retain
    // the existing global cap and fallback behaviour.
    for(const maxTextureSize of effectivePlan?[Infinity]:[1024,512]){
      const data=await new GLTFExporter().parseAsync(root,{binary:true,maxTextureSize});
      if(!(data instanceof ArrayBuffer))throw Error("Expected binary GLB.");
      if(data.byteLength<=limit){
        // Never replace the saved preview with an export that our own loader cannot read.
        let loaded;
        try{loaded=await new GLTFLoader().parseAsync(data,"");}
        catch(e){throw Error("Generated GLB failed re-import validation: "+String(e));}
        let exportedCost;
        try{exportedCost=measureAssemblyCost(loaded.scene);}finally{disposeShip(loaded.scene);}
        const runtimeReport=d.runtime_budget?evaluateBudget(exportedCost,d.runtime_budget):undefined;
        if(runtimeReport){
          try{enforceBudget(runtimeReport);}catch(e){throw Error("Runtime budget: "+String(e)+(profile&&!matched&&!approvedTexturePlan?" Saved optimization profile needs review; use runtime warn mode to inspect a new plan.":""));}
        }
        const report:BudgetReport={...root.userData.performanceBudget,exported_cost:exportedCost,texture_plan:texturePlan,texture_plan_applied:!!effectivePlan,optimized_source_cost:optimizedCost,texture_identity:identityReports.get(root),runtime_report:runtimeReport,texture_inventory_sha256:signature,profile_status:profileStatus,glb_bytes:data.byteLength};
        onPlaced?.((root.userData.surfaceAttachments as SurfacePlacementReport[]).length,root.userData.collisionDiagnostics as CollisionReport,report);
        return new Uint8Array(data);
      }
      if(effectivePlan)throw Error("Approved optimized GLB exceeds 16 MiB; previous preview preserved. Reduce the texture budget or simplify components.");
      if(maxTextureSize===512)throw Error("Preview GLB is "+(data.byteLength/1048576).toFixed(2)+" MiB even with 512 px textures; limit is 16 MiB. Remove a component or simplify its mesh.");
    }
    throw Error("Preview export failed.");
  }finally{disposeShip(root);}
}
export type ShipEditOptions={selected:number|null;onSelect:(index:number|null)=>void;onEdit:(index:number,placement:ShipPlacement)=>void;onError:(message:string)=>void;};
export function mountShip(host:HTMLElement,d:ShipSpec,bytes:Uint8Array,edit?:ShipEditOptions){
  let closed=false,cleanup=()=>{};host.textContent="Loading exported spacecraft…";
  void new GLTFLoader().parseAsync(Uint8Array.from(bytes).buffer,"").then(result=>{if(closed){disposeShip(result.scene);return;}host.textContent="";cleanup=mountScene(host,d,result.scene,edit);}).catch(e=>{if(!closed)host.textContent=String(e);});return ()=>{closed=true;cleanup();};
}
function mountScene(host:HTMLElement,d:ShipSpec,ship:THREE.Object3D,edit?:ShipEditOptions){
  const scene=new THREE.Scene();scene.background=new THREE.Color(0x253140);scene.add(ship,new THREE.HemisphereLight(0xe8f2ff,0xaab5c4,3));
  const fill=new THREE.DirectionalLight(0xcce2ff,3);fill.position.set(-4,3,-6);scene.add(fill);const lower=new THREE.DirectionalLight(0xffffff,1.8);lower.position.set(0,-5,3);scene.add(lower);
  const light=new THREE.DirectionalLight(0xffffff,3);light.position.set(4,8,5);scene.add(light);
  const renderer=new THREE.WebGLRenderer({antialias:true});renderer.setPixelRatio(Math.min(devicePixelRatio,2));host.append(renderer.domElement);
  const size=Math.max(d.length_m,d.width_m),camera=new THREE.PerspectiveCamera(40,1,size*.001,size*100);camera.position.set(size*.85,size*.65,size*.85);
  const controls=new OrbitControls(camera,renderer.domElement);controls.enableDamping=true;
  const cleanupEditor=edit?attachEditor(host,ship,scene,camera,renderer.domElement,controls,d,edit):()=>{};
  const resize=()=>{const w=Math.max(1,host.clientWidth),h=Math.max(1,host.clientHeight);renderer.setSize(w,h);camera.aspect=w/h;camera.updateProjectionMatrix();};
  const observer=new ResizeObserver(resize);observer.observe(host);resize();renderer.setAnimationLoop(()=>{controls.update();renderer.render(scene,camera);});
  return ()=>{observer.disconnect();renderer.setAnimationLoop(null);cleanupEditor();controls.dispose();disposeShip(ship);renderer.dispose();renderer.domElement.remove();};
}

function attachEditor(host:HTMLElement,ship:THREE.Object3D,scene:THREE.Scene,camera:THREE.Camera,canvas:HTMLCanvasElement,orbit:OrbitControls,d:ShipSpec,edit:ShipEditOptions){
  type Meta={index:number;primary:boolean;normal:[number,number,number]};
  const groups=new Map<number,THREE.Object3D>();
  ship.traverse(o=>{const meta=o.userData.editorMount as Meta|undefined;if(meta?.primary&&d.components?.[meta.index]?.placement)groups.set(meta.index,o);});
  const toolbar=document.createElement("div");toolbar.className="actions";toolbar.style.cssText="position:absolute;top:8px;left:8px;right:8px;z-index:2;padding:8px;background:#17212ddd;border-radius:6px;color:white;display:flex;flex-wrap:wrap;align-items:center;gap:6px";
  const previousPosition=host.style.position;host.style.position="relative";host.append(toolbar);
  const chooser=document.createElement("select");chooser.setAttribute("aria-label","Editable attachment");chooser.add(new Option("Select attachment…",""));
  for(const [index] of groups)chooser.add(new Option((d.components![index].path.split("/").pop()??"Attachment")+" · "+d.components![index].placement!.anchor,String(index)));
  toolbar.append(chooser);
  const label=document.createElement("small");label.textContent="Click an attachment or select it here.";toolbar.append(label);
  const gizmo=new TransformControls(camera,canvas);gizmo.setSize(.85);scene.add(gizmo.getHelper());
  const proxy=new THREE.Object3D();scene.add(proxy);
  let selected:THREE.Object3D|null=null,index:number|null=null,mode:EditGesture["mode"]="translate",dragging=false,gestureUsed=false;
  const basePosition=new THREE.Vector3(),baseQuaternion=new THREE.Quaternion(),baseScale=new THREE.Vector3();
  const buttons:HTMLButtonElement[]=[];
  for(const [value,name] of [["translate","Move"],["rotate","Rotate"],["scale","Scale"]] as const){
    const button=document.createElement("button");button.type="button";button.textContent=name;button.dataset.mode=value;button.onclick=()=>{mode=value;gizmo.setMode(value);gizmo.setSpace(value==="translate"?"world":"local");for(const b of buttons)b.setAttribute("aria-pressed",String(b===button));};buttons.push(button);toolbar.insertBefore(button,label);
  }
  buttons[0].setAttribute("aria-pressed","true");gizmo.setMode("translate");gizmo.setSpace("world");
  function select(next:number|null){
    if(dragging)return;
    selected=next===null?null:groups.get(next)??null;index=selected?next:null;
    chooser.value=index===null?"":String(index);edit.onSelect(index);
    gizmo.detach();for(const b of buttons)b.disabled=!selected;
    if(!selected){label.textContent=groups.size?"Select an additive attachment.":"No editable additive attachments.";return;}
    selected.updateWorldMatrix(true,false);
    selected.getWorldPosition(proxy.position);selected.getWorldQuaternion(proxy.quaternion);proxy.scale.setScalar(1);proxy.updateMatrixWorld(true);
    gizmo.attach(proxy);label.textContent="Linked replicas update together after release.";
  }
  chooser.onchange=()=>select(chooser.value===""?null:Number(chooser.value));
  gizmo.addEventListener("dragging-changed",event=>{dragging=Boolean(event.value);orbit.enabled=!dragging;chooser.disabled=dragging;for(const b of buttons)b.disabled=dragging||!selected;});
  gizmo.addEventListener("mouseDown",()=>{
    gestureUsed=true;if(!selected)return;
    basePosition.copy(selected.position);baseQuaternion.copy(selected.quaternion);baseScale.copy(selected.scale);
  });
  const proxyStart=new THREE.Vector3(),proxyRotation=new THREE.Quaternion();
  gizmo.addEventListener("mouseDown",()=>{proxyStart.copy(proxy.position);proxyRotation.copy(proxy.quaternion);});
  gizmo.addEventListener("objectChange",()=>{
    if(!selected||!dragging)return;
    if(mode==="translate")selected.position.copy(basePosition).add(proxy.position.clone().sub(proxyStart));
    else if(mode==="rotate")selected.quaternion.copy(baseQuaternion).premultiply(proxy.quaternion.clone().multiply(proxyRotation.clone().invert()));
    else{const factor=proxy.scale.toArray().sort((a,b)=>Math.abs(b-1)-Math.abs(a-1))[0];selected.scale.copy(baseScale).multiplyScalar(Math.max(.01,factor));}
    selected.updateMatrixWorld(true);
  });
  gizmo.addEventListener("mouseUp",()=>{
    if(!selected||index===null)return;
    const meta=selected.userData.editorMount as Meta,placement=d.components?.[index]?.placement;if(!placement)return;
    const moved=proxy.position.distanceToSquared(proxyStart)>1e-12||1-Math.abs(proxy.quaternion.dot(proxyRotation))>1e-10||proxy.scale.distanceToSquared(new THREE.Vector3(1,1,1))>1e-12;
    if(!moved)return;
    const gesture:EditGesture={mode,translation:proxy.position.clone().sub(proxyStart).toArray(),quaternion:selected.quaternion.toArray(),scale:proxy.scale.toArray()};
    // Rebuild from the design, never persist a transient edited GLB.
    selected.position.copy(basePosition);selected.quaternion.copy(baseQuaternion);selected.scale.copy(baseScale);selected.updateMatrixWorld(true);
    try{const next=applyPlacementGesture(placement,gesture,[d.length_m,Math.min(d.length_m,d.width_m)*(d.tuning??defaultTuning).hull_height,d.width_m],meta.normal);edit.onEdit(index,next);}
    catch(e){proxy.position.copy(proxyStart);proxy.quaternion.copy(proxyRotation);proxy.scale.setScalar(1);proxy.updateMatrixWorld(true);edit.onError(String(e));}
  });
  const ray=new THREE.Raycaster(),pointer=new THREE.Vector2();let startX=0,startY=0;
  const down=(e:PointerEvent)=>{startX=e.clientX;startY=e.clientY;gestureUsed=Boolean(gizmo.axis);};
  const up=(e:PointerEvent)=>{
    if(e.button!==0||gestureUsed||dragging||Math.hypot(e.clientX-startX,e.clientY-startY)>5)return;
    const rect=canvas.getBoundingClientRect();pointer.set((e.clientX-rect.left)/rect.width*2-1,-(e.clientY-rect.top)/rect.height*2+1);
    ray.setFromCamera(pointer,camera);
    const hit=ray.intersectObject(ship,true)[0];let object:THREE.Object3D|null=hit?.object??null;
    while(object){const meta=object.userData.editorMount as Meta|undefined;if(meta&&groups.has(meta.index)){select(meta.index);return;}object=object.parent;}
    select(null);
  };
  canvas.addEventListener("pointerdown",down,true);canvas.addEventListener("pointerup",up);
  select(edit.selected);
  return ()=>{canvas.removeEventListener("pointerdown",down,true);canvas.removeEventListener("pointerup",up);gizmo.detach();scene.remove(gizmo.getHelper(),proxy);gizmo.dispose();toolbar.remove();host.style.position=previousPosition;};
}

// GA-006: standardized, clean inspection images of the actual exported GLB.
export async function captureShipReview(bytes:Uint8Array):Promise<string>{
  const {scene:ship}=await new GLTFLoader().parseAsync(Uint8Array.from(bytes).buffer,"");
  let renderer:THREE.WebGLRenderer|undefined;
  try{
    const scene=new THREE.Scene();scene.background=new THREE.Color(0x263343);
    scene.add(ship,new THREE.HemisphereLight(0xe8f2ff,0xaab5c4,3));
    for(const [x,y,z,intensity] of [[4,8,5,3],[-4,3,-6,3],[0,-5,3,1.8]]){const light=new THREE.DirectionalLight(0xffffff,intensity);light.position.set(x,y,z);scene.add(light);}
    const bounds=new THREE.Box3().setFromObject(ship),sphere=bounds.getBoundingSphere(new THREE.Sphere());
    if(!Number.isFinite(sphere.radius)||sphere.radius<=0)throw Error("Cannot frame empty spacecraft geometry.");
    renderer=new THREE.WebGLRenderer({antialias:true,preserveDrawingBuffer:true});
    renderer.setPixelRatio(1);renderer.setSize(512,360,false);
    const sheet=document.createElement("canvas");sheet.width=1024;sheet.height=768;
    const ctx=sheet.getContext("2d");if(!ctx)throw Error("Canvas unavailable for visual review.");
    ctx.fillStyle="#17212d";ctx.fillRect(0,0,1024,768);
    const span=sphere.radius*1.12,aspect=512/360;
    const camera=new THREE.OrthographicCamera(-span*aspect,span*aspect,span,-span,sphere.radius*.01,sphere.radius*10);
    const views=[{name:"Front three-quarter (+X)",dir:[1,.7,1]},{name:"Rear three-quarter (-X)",dir:[-1,.7,-1]},{name:"Top (+Y)",dir:[0,1,0]},{name:"Side (+Z)",dir:[0,0,1]}];
    for(let n=0;n<views.length;n++){
      const v=views[n],x=(n%2)*512,y=Math.floor(n/2)*384;
      camera.up.set(0,1,0);if(n===2)camera.up.set(1,0,0);
      camera.position.copy(sphere.center).addScaledVector(new THREE.Vector3(v.dir[0],v.dir[1],v.dir[2]).normalize(),sphere.radius*3);
      camera.lookAt(sphere.center);renderer.render(scene,camera);
      ctx.drawImage(renderer.domElement,x,y+24);ctx.fillStyle="#e5edf8";ctx.font="15px sans-serif";ctx.fillText(v.name,x+10,y+17);
    }
    const data=sheet.toDataURL("image/jpeg",.86);
    if(!data.startsWith("data:image/jpeg;base64,"))throw Error("JPEG encoding failed.");
    return data.slice("data:image/jpeg;base64,".length);
  }finally{renderer?.dispose();renderer?.forceContextLoss();disposeShip(ship);}
}
