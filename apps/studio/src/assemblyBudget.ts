// GA-004: reusable assembly resource accounting, not GPU profiling.
import * as THREE from "three";
import type {TexturePlan} from "./textureOptimizer";
import type {TextureIdentityReport} from "./assemblyResources";
export type GeometryBudget={triangles:number;materials:number;textures:number;texture_mib:number;mode:"warn"|"strict"};
export const defaultBudget:GeometryBudget={triangles:30000,materials:24,textures:16,texture_mib:128,mode:"warn"};
export type AssemblyCost={triangles:number;meshes:number;materials:number;textures:number;texture_mib:number;unknown_textures:number};
export type OptimizationProfile={version:1;inventory_sha256:string};
export type BudgetReport={budget:GeometryBudget;cost:AssemblyCost;violations:string[];unknown:string[];original_cost?:AssemblyCost;exported_cost?:AssemblyCost;texture_plan?:TexturePlan;texture_plan_applied?:boolean;optimized_source_cost?:AssemblyCost;texture_identity?:TextureIdentityReport;runtime_report?:BudgetReport;texture_inventory_sha256?:string;profile_status?:"none"|"matched"|"stale";glb_bytes?:number};
export function measureAssemblyCost(root:THREE.Object3D):AssemblyCost{
  let triangles=0,meshes=0;
  const materials=new Set<THREE.Material>(),textures=new Set<THREE.Texture>();
  root.traverse(o=>{
    if(!(o instanceof THREE.Mesh))return;
    const count=Math.floor((o.geometry.index?.count??o.geometry.getAttribute("position")?.count??0)/3);
    const copies=o instanceof THREE.InstancedMesh?o.count:1;
    triangles+=count*copies;meshes+=copies;
    for(const m of Array.isArray(o.material)?o.material:[o.material]){
      materials.add(m);for(const v of Object.values(m))if(v instanceof THREE.Texture)textures.add(v);
    }
  });
  let bytes=0,unknown_textures=0;
  for(const texture of textures){
    const data=texture.source?.data as {width?:number;height?:number;depth?:number}|null;
    const w=Number(data?.width),h=Number(data?.height);
    if(!Number.isFinite(w)||!Number.isFinite(h)||w<1||h<1||(data?.depth??1)>1||texture instanceof THREE.CubeTexture||texture instanceof THREE.CompressedTexture){unknown_textures++;continue;}
    let x=Math.floor(w),y=Math.floor(h);
    do{bytes+=x*y*4;if(!texture.generateMipmaps||(x===1&&y===1))break;x=Math.max(1,Math.floor(x/2));y=Math.max(1,Math.floor(y/2));}while(true);
  }
  return {triangles,meshes,materials:materials.size,textures:textures.size,texture_mib:bytes/1048576,unknown_textures};
}
export function evaluateBudget(cost:AssemblyCost,budget:GeometryBudget):BudgetReport{
  const violations:string[]=[],unknown:string[]=[];
  for(const key of ["triangles","materials","textures","texture_mib"] as const){
    if(!Number.isFinite(budget[key])||budget[key]<=0)throw Error("Invalid assembly budget: "+key);
    if(cost[key]>budget[key])violations.push(key+": "+Number(cost[key].toFixed(3))+" exceeds "+budget[key]);
  }
  if(cost.unknown_textures)unknown.push(cost.unknown_textures+" texture(s) have unknown RGBA8-equivalent memory.");
  return {budget:{...budget},cost,violations,unknown};
}
export function enforceBudget(report:BudgetReport){
  if(report.budget.mode==="strict"&&(report.violations.length||report.unknown.length))throw Error("Assembly exceeds or cannot verify strict performance budget: "+[...report.violations,...report.unknown].join("; ")+". Previous preview preserved. Adjust budget or simplify components.");
}
