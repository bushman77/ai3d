// OPT-006B: identity and provenance for a runtime spacecraft artifact.
//
// The manifest describes the artifact that was actually validated, not the
// design that was intended. Its purpose is to make a stale preview detectable:
// if the design or any source dependency has moved since the GLB was produced,
// the stored artifact is no longer current and must not be published.
import type {AssemblyCost,GeometryBudget,OptimizationProfile} from "./assemblyBudget";
import type {CollisionReport} from "./spatialCollision";

export const RUNTIME_MANIFEST_SCHEMA="ai3d.spacecraft_runtime_manifest.v1";
export type SourceDependency={kit_id:string;path:string;kit_sha256:string|null};
export type SpatialValidation={checked_pairs:number;confirmed:number;unresolved:number;benign:number};
export type RuntimeValidation={
  glb_reimport:"passed";                                   // only a re-imported GLB is ever stored
  runtime_budget:"satisfied"|"warnings"|"not_configured";
  spatial:SpatialValidation;
};
export type RuntimeManifest={
  schema:typeof RUNTIME_MANIFEST_SCHEMA;
  project_id:string;design_id:string;runtime_id:string;
  revision:number;generated_unix:number;
  glb_sha256:string;glb_bytes:number;
  design_sha256:string;
  sources:SourceDependency[];
  authoring_cost:AssemblyCost;runtime_cost:AssemblyCost;
  runtime_budget:GeometryBudget|null;
  optimization_profile:OptimizationProfile|null;
  validation:RuntimeValidation;
  provenance:{authorized:boolean;note:string};
};

// Key-sorted serialization so an unchanged design always digests identically.
export function stableStringify(value:unknown):string{
  if(value===null||typeof value!=="object")return JSON.stringify(value)??"null";
  if(Array.isArray(value))return "["+value.map(stableStringify).join(",")+"]";
  const entries=Object.entries(value as Record<string,unknown>)
    .filter(([,v])=>v!==undefined).sort(([a],[b])=>a<b?-1:a>b?1:0);
  return "{"+entries.map(([k,v])=>JSON.stringify(k)+":"+stableStringify(v)).join(",")+"}";
}

export type Hasher=(bytes:Uint8Array)=>Promise<string>;
// Web Crypto where it exists. A missing digest is never silently tolerated:
// without an identity there is nothing to bind validation to.
export const webCryptoHasher:Hasher=async bytes=>{
  const subtle=globalThis.crypto?.subtle;
  if(!subtle)throw Error("Web Crypto is unavailable; a runtime artifact cannot be identified.");
  const digest=await subtle.digest("SHA-256",bytes.slice().buffer as ArrayBuffer);
  return [...new Uint8Array(digest)].map(b=>b.toString(16).padStart(2,"0")).join("");
};

export function runtimeBudgetState(runtimeReport:{violations:string[];unknown:string[]}|undefined,budget:GeometryBudget|null):RuntimeValidation["runtime_budget"]{
  if(!budget||!runtimeReport)return "not_configured";
  return runtimeReport.violations.length||runtimeReport.unknown.length?"warnings":"satisfied";
}

export type ManifestInput={
  project_id:string;design_id:string;runtime_id:string;
  design:unknown;sources:SourceDependency[];
  glb:Uint8Array;
  authoring_cost:AssemblyCost;runtime_cost:AssemblyCost;
  runtime_budget:GeometryBudget|null;
  runtime_report?:{violations:string[];unknown:string[]};
  optimization_profile:OptimizationProfile|null;
  collision:CollisionReport;
  authorized:boolean;
  previous?:RuntimeManifest|null;
  now?:number;
};

export async function buildRuntimeManifest(input:ManifestInput,hash:Hasher=webCryptoHasher):Promise<RuntimeManifest>{
  if(!input.glb.byteLength)throw Error("Refusing to describe an empty runtime artifact.");
  const encoder=new TextEncoder();
  const glb_sha256=await hash(input.glb);
  const design_sha256=await hash(encoder.encode(stableStringify(input.design)));
  // A revision only advances when the bytes actually differ, so regenerating an
  // unchanged design does not inflate the history.
  const previous=input.previous??null;
  const revision=previous?previous.glb_sha256===glb_sha256?previous.revision:previous.revision+1:1;
  return {
    schema:RUNTIME_MANIFEST_SCHEMA,
    project_id:input.project_id,design_id:input.design_id,runtime_id:input.runtime_id,
    revision,generated_unix:Math.floor((input.now??Date.now())/1000),
    glb_sha256,glb_bytes:input.glb.byteLength,
    design_sha256,
    sources:[...input.sources].sort((a,b)=>a.kit_id<b.kit_id?-1:a.kit_id>b.kit_id?1:a.path<b.path?-1:a.path>b.path?1:0),
    authoring_cost:input.authoring_cost,runtime_cost:input.runtime_cost,
    runtime_budget:input.runtime_budget,
    optimization_profile:input.optimization_profile,
    validation:{
      glb_reimport:"passed",
      runtime_budget:runtimeBudgetState(input.runtime_report,input.runtime_budget),
      spatial:{checked_pairs:input.collision.checked_pairs,confirmed:input.collision.confirmed,
        unresolved:input.collision.unresolved,benign:input.collision.benign},
    },
    provenance:{authorized:input.authorized,
      note:"Authorization is the user's recorded assertion of redistribution permission for the source kits; it is not a licence verification."},
  };
}

export type Currency={current:boolean;publishable:boolean;reasons:string[]};
// Binds publication to the artifact in hand. Design drift, source drift, a byte
// mismatch, confirmed interference or a strict runtime violation each block it.
export async function evaluateCurrency(
  manifest:RuntimeManifest|null,
  design:unknown,
  sources:SourceDependency[],
  glb:Uint8Array|null,
  hash:Hasher=webCryptoHasher,
):Promise<Currency>{
  const reasons:string[]=[];
  if(!manifest)return {current:false,publishable:false,reasons:["No runtime manifest: generate and validate a preview first."]};
  if(manifest.schema!==RUNTIME_MANIFEST_SCHEMA)return {current:false,publishable:false,reasons:["Unrecognised manifest schema "+manifest.schema+"."]};
  const encoder=new TextEncoder();
  if(await hash(encoder.encode(stableStringify(design)))!==manifest.design_sha256)
    reasons.push("The design has changed since this artifact was generated.");
  const now=new Map(sources.map(s=>[s.kit_id+"\u0000"+s.path,s.kit_sha256]));
  for(const source of manifest.sources){
    const key=source.kit_id+"\u0000"+source.path;
    if(!now.has(key))reasons.push("Source dependency no longer present: "+source.kit_id+"/"+source.path+".");
    else if(now.get(key)!==source.kit_sha256)reasons.push("Source kit content changed: "+source.kit_id+".");
  }
  for(const [key,digest] of now)if(!manifest.sources.some(s=>s.kit_id+"\u0000"+s.path===key&&s.kit_sha256===digest)){
    const [kit,path]=key.split("\u0000");
    if(!manifest.sources.some(s=>s.kit_id===kit&&s.path===path))reasons.push("Design gained a source dependency not in this artifact: "+kit+"/"+path+".");
  }
  if(glb){
    if(glb.byteLength!==manifest.glb_bytes)reasons.push("Stored artifact size does not match the manifest.");
    else if(await hash(glb)!==manifest.glb_sha256)reasons.push("Stored artifact checksum does not match the manifest.");
  }
  const current=reasons.length===0;
  const blocking=[...reasons];
  if(manifest.validation.spatial.confirmed>0)
    blocking.push(manifest.validation.spatial.confirmed+" confirmed interference finding(s) in the validated artifact.");
  if(manifest.runtime_budget?.mode==="strict"&&manifest.validation.runtime_budget==="warnings")
    blocking.push("Strict runtime budget was not satisfied by the validated artifact.");
  return {current,publishable:blocking.length===0,reasons:blocking};
}
