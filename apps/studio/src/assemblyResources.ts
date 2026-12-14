// OPT-001: lossless assembly-local resource interning. Kit files are unchanged.
import * as THREE from "three";
const imageKeys=new WeakMap<THREE.Source,string>();
export function identifyTextureSource(texture:THREE.Texture,key:string){
  if(key)imageKeys.set(texture.source,key);
}
export async function imageFingerprint(bytes:ArrayBuffer,mime:string):Promise<string|undefined>{
  try{
    if(!globalThis.crypto?.subtle)return;
    const digest=await globalThis.crypto.subtle.digest("SHA-256",bytes);
    return mime.toLowerCase()+":"+Array.from(new Uint8Array(digest),b=>b.toString(16).padStart(2,"0")).join("");
  }catch{return undefined;}
}
// Compare enumerable rendering state. Unknown/custom state fails closed.
function comparable(value:unknown):unknown{
  if(value===null)return ["null"];
  if(value===undefined)return ["undefined"];
  if(typeof value==="number")return ["number",Object.is(value,-0)?"-0":String(value)];
  if(typeof value==="string"||typeof value==="boolean")return [typeof value,value];
  if(value instanceof THREE.Texture)return ["texture",value.uuid];
  if(value instanceof THREE.Color)return ["color",...value.toArray().map(comparable)];
  if(value instanceof THREE.Vector2||value instanceof THREE.Vector3||value instanceof THREE.Vector4)
    return [value.constructor.name,...value.toArray().map(comparable)];
  if(value instanceof THREE.Matrix3||value instanceof THREE.Matrix4)
    return [value.constructor.name,...value.elements.map(comparable)];
  // Standard PBR materials include envMapRotation (Euler); physical
  // materials also include a numeric iridescence thickness range.
  if(value instanceof THREE.Euler)return ["euler",comparable(value.x),comparable(value.y),comparable(value.z),value.order];
  if(Array.isArray(value)&&value.every(v=>typeof v==="number"))
    return ["numeric-array",...value.map(comparable)];
  if(typeof value==="object"&&Object.getPrototypeOf(value)===Object.prototype){
    const entries=Object.entries(value);
    if(Object.getOwnPropertySymbols(value).length||entries.some(([,v])=>v!==null&&!["string","number","boolean","undefined"].includes(typeof v)))throw Error("Unsupported record");
    return ["record",...entries.sort(([a],[b])=>a.localeCompare(b)).map(([k,v])=>[k,comparable(v)])];
  }
  throw Error("Unsupported resource state");
}
function inspectState(resource:THREE.Material|THREE.Texture,ignored:Set<string>){
  const fields=new Map<string,string>(),blocked:string[]=[];
  if(Object.getOwnPropertySymbols(resource).length)blocked.push("symbol properties");
  // GLTFLoader r180 adds userData.mimeType to every loaded image.
  // This is meaningful export metadata: compare its value, never discard it.
  // All other texture extras and all nonempty material metadata remain blocked.
  const metadata=resource.userData;
  const keys=Reflect.ownKeys(metadata);
  if(keys.length){
    const mime=Object.getOwnPropertyDescriptor(metadata,"mimeType");
    const standardMime=resource instanceof THREE.Texture&&
      Object.getPrototypeOf(metadata)===Object.prototype&&
      keys.length===1&&keys[0]==="mimeType"&&mime?.enumerable===true&&
      typeof mime.value==="string"&&
      ["image/png","image/jpeg","image/webp","image/avif"].includes(mime.value);
    if(!standardMime){
      blocked.push("userData");
      for(const key of keys)blocked.push("userData."+String(key));
    }
  }
  const record=resource as unknown as Record<string,unknown>;
  for(const key of Object.keys(resource).filter(k=>!ignored.has(k)).sort()){
    try{fields.set(key,JSON.stringify(comparable(record[key])));}catch{blocked.push(key);}
  }
  return {fields,blocked:[...new Set(blocked)]};
}
function stateKey(resource:THREE.Material|THREE.Texture,ignored:Set<string>):string|undefined{
  const {fields,blocked}=inspectState(resource,ignored);
  return blocked.length?undefined:JSON.stringify([...fields]);
}
const identityFields=new Set(["id","uuid","name","version"]);
const textureFields=new Set([...identityFields,"source"]);
function textureEligibility(t:THREE.Texture){
  const reasons:string[]=[];
  if(Object.getPrototypeOf(t)!==THREE.Texture.prototype)reasons.push("nonstandard texture type");
  if(!t.source.data)reasons.push("missing image data");
  if(t.isRenderTargetTexture)reasons.push("render target");
  if(t.mipmaps?.length)reasons.push("explicit mipmaps");
  return reasons;
}
export type TextureIdentityEntry={id:number;name:string;fingerprint:string|null;sourceGroup:number;maps:string[];hosts:string[];blocked:string[]};
export type TextureIdentityPair={a:number;b:number;image:"same"|"different"|"unverified";stateDifferences:string[];blocked:string[];mergeable:boolean};
export type TextureIdentityReport={entries:TextureIdentityEntry[];pairs:TextureIdentityPair[];fingerprinted:number;candidatePairs:number;mergeablePairs:number;distinctNames:number;hashAvailable:boolean;truncated:boolean};
export function inspectTextureIdentities(root:THREE.Object3D):TextureIdentityReport{
  const usage=new Map<THREE.Texture,{maps:Set<string>;hosts:Set<string>}>();
  root.traverse(o=>{
    if(!(o instanceof THREE.Mesh))return;
    let host:THREE.Object3D=o;
    while(host.parent&&host.parent!==root)host=host.parent;
    for(const m of Array.isArray(o.material)?o.material:[o.material])for(const [map,t] of Object.entries(m)){
      if(!(t instanceof THREE.Texture))continue;
      let info=usage.get(t);
      if(!info){info={maps:new Set(),hosts:new Set()};usage.set(t,info);}
      info.maps.add(map);info.hosts.add(host.name||o.name||"Unnamed mesh");
    }
  });
  const textures=[...usage.keys()],sourceIds=new Map<THREE.Source,number>();
  const states=textures.map(t=>inspectState(t,textureFields));
  const entries=textures.map((t,id):TextureIdentityEntry=>{
    if(!sourceIds.has(t.source))sourceIds.set(t.source,sourceIds.size+1);
    const info=usage.get(t)!;
    return {id:id+1,name:t.name,fingerprint:imageKeys.get(t.source)??null,sourceGroup:sourceIds.get(t.source)!,
      maps:[...info.maps].sort(),hosts:[...info.hosts].sort(),
      blocked:[...textureEligibility(t),...states[id].blocked]};
  });
  const pairs:TextureIdentityPair[]=[];
  let candidatePairs=0,mergeablePairs=0,truncated=false;
  // Limit report size and work on unusually large scenes. Consider matching
  // names, verified image hashes, and shared Source identity independently.
  const maxCompared=200000,maxPairs=256;
  let compared=0;
  outer:for(let i=0;i<entries.length;i++)for(let j=i+1;j<entries.length;j++){
    if(++compared>maxCompared){truncated=true;break outer;}
    const a=entries[i],b=entries[j];
    const shared=a.sourceGroup===b.sourceGroup;
    const matchingHash=!!a.fingerprint&&a.fingerprint===b.fingerprint;
    if(!(a.name&&a.name===b.name)&&!shared&&!matchingHash)continue;
    candidatePairs++;
    const image=shared||matchingHash?"same":a.fingerprint&&b.fingerprint?"different":"unverified";
    const left=states[i].fields,right=states[j].fields;
    const stateDifferences=[...new Set([...left.keys(),...right.keys()])].filter(k=>left.get(k)!==right.get(k));
    if(textures[i].source.dataReady!==textures[j].source.dataReady)stateDifferences.push("source.dataReady");
    const blocked=[...new Set([...a.blocked,...b.blocked])];
    // Same predicate as interning, including the fingerprint-vs-source key.
    const mergeable=image==="same"&&!stateDifferences.length&&!blocked.length;
    if(mergeable)mergeablePairs++;
    if(pairs.length<maxPairs)pairs.push({a:a.id,b:b.id,image,stateDifferences,blocked,mergeable});
    else truncated=true;
  }
  return {entries,pairs,fingerprinted:entries.filter(t=>t.fingerprint!==null).length,candidatePairs,mergeablePairs,
    distinctNames:new Set(entries.filter(t=>t.name).map(t=>t.name)).size,
    hashAvailable:!!globalThis.crypto?.subtle,truncated};
}

// Persistent approval is bound to the post-deduplication texture inventory,
// exact encoded identity, supported state and versioned resolution plan.
export async function textureInventoryFingerprint(root:THREE.Object3D,plan:unknown):Promise<string|undefined>{
  const textures=new Set<THREE.Texture>();
  root.traverse(o=>{
    if(!(o instanceof THREE.Mesh))return;
    for(const m of Array.isArray(o.material)?o.material:[o.material])
      for(const t of Object.values(m))if(t instanceof THREE.Texture)textures.add(t);
  });
  const records:unknown[]=[];
  for(const t of textures){
    const hash=imageKeys.get(t.source),state=stateKey(t,textureFields);
    if(!hash||state===undefined||textureEligibility(t).length)return;
    records.push([hash,t.source.dataReady,state]);
  }
  const encoded=new TextEncoder().encode(JSON.stringify(["texture-profile-v1",records,plan]));
  const key=await imageFingerprint(encoded.buffer,"application/json");
  return key?.split(":")[1];
}
// Single approval decision used by export and exercised without a WebView.
export function textureProfileStatus(profile:{version:number;inventory_sha256:string}|null|undefined,signature:string|undefined):"none"|"matched"|"stale"{
  if(!profile)return "none";
  return profile.version===1&&!!signature&&profile.inventory_sha256===signature?"matched":"stale";
}
export function deduplicateAssemblyResources(root:THREE.Object3D){
  const meshes:THREE.Mesh[]=[];
  const materials=new Set<THREE.Material>(),textures=new Set<THREE.Texture>();
  root.traverse(o=>{
    if(!(o instanceof THREE.Mesh))return;
    meshes.push(o);
    for(const m of Array.isArray(o.material)?o.material:[o.material]){
      materials.add(m);
      for(const v of Object.values(m))if(v instanceof THREE.Texture)textures.add(v);
    }
  });
  const sourceIds=new Map<THREE.Source,number>();
  const canonicalTextures=new Map<string,THREE.Texture>(),textureReplacements=new Map<THREE.Texture,THREE.Texture>();
  for(const t of textures){
    // Only ordinary static 2D textures; no custom mipmaps or render targets.
    if(textureEligibility(t).length)continue;
    const state=stateKey(t,textureFields);if(state===undefined)continue;
    if(!sourceIds.has(t.source))sourceIds.set(t.source,sourceIds.size);
    const fingerprint=imageKeys.get(t.source);
    const key=JSON.stringify([fingerprint?["encoded",fingerprint]:["source",sourceIds.get(t.source)],t.source.dataReady,state]);
    const existing=canonicalTextures.get(key);
    if(existing)textureReplacements.set(t,existing);else canonicalTextures.set(key,t);
  }
  // Assembly owns its newly loaded materials. Preserve material slot order.
  for(const m of materials){
    const record=m as unknown as Record<string,unknown>;
    for(const [key,value] of Object.entries(record))
      if(value instanceof THREE.Texture&&textureReplacements.has(value))record[key]=textureReplacements.get(value)!;
  }
  const canonicalMaterials=new Map<string,THREE.Material>(),materialReplacements=new Map<THREE.Material,THREE.Material>();
  const allowed=new Set([THREE.MeshBasicMaterial.prototype,THREE.MeshStandardMaterial.prototype,THREE.MeshPhysicalMaterial.prototype]);
  for(const m of materials){
    if(!allowed.has(Object.getPrototypeOf(m)))continue;
    const state=stateKey(m,identityFields);if(state===undefined)continue;
    const key=JSON.stringify([m.type,state]);
    const existing=canonicalMaterials.get(key);
    if(existing)materialReplacements.set(m,existing);else canonicalMaterials.set(key,m);
  }
  for(const mesh of meshes){
    const resolve=(m:THREE.Material)=>materialReplacements.get(m)??m;
    mesh.material=Array.isArray(mesh.material)?mesh.material.map(resolve):resolve(mesh.material);
  }
  const retainedImages=new Set([...textures].filter(t=>!textureReplacements.has(t)).map(t=>t.source.data));
  const closed=new Set<unknown>();
  for(const t of textureReplacements.keys()){
    t.dispose();
    const image=t.source.data;
    if(typeof ImageBitmap!=="undefined"&&image instanceof ImageBitmap&&!retainedImages.has(image)&&!closed.has(image)){
      image.close();closed.add(image);
    }
  }
  for(const m of materialReplacements.keys())m.dispose();
  return {materials_removed:materialReplacements.size,textures_removed:textureReplacements.size};
}
