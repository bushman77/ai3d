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
function stateKey(resource:THREE.Material|THREE.Texture,ignored:Set<string>):string|undefined{
  try{
    if(Object.getOwnPropertySymbols(resource).length||Reflect.ownKeys(resource.userData).length)return;
    return JSON.stringify(Object.keys(resource).filter(k=>!ignored.has(k)).sort().map(k=>[k,comparable((resource as unknown as Record<string,unknown>)[k])]));
  }catch{return undefined;}
}
const identityFields=new Set(["id","uuid","name","version"]);
const textureFields=new Set([...identityFields,"source"]);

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
    if(Object.getPrototypeOf(t)!==THREE.Texture.prototype||!t.source.data||t.isRenderTargetTexture||t.mipmaps?.length)continue;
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
