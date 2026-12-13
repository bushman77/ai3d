import {invoke} from "@tauri-apps/api/core";
import * as THREE from "three";
import {analyzeOrientation,type OrientationAnalysis} from "./assetOrientation";
import {OrbitControls} from "three/addons/controls/OrbitControls.js";
import {GLTFLoader} from "three/addons/loaders/GLTFLoader.js";
import {identifyTextureSource,imageFingerprint} from "./assemblyResources";

export type Kit={id:string;name:string;source_archive:string;sha256:string;files:number;bytes:number;models:string[];license_files:string[]};
export type Asset={key:string;name:string;paths:string[];preview:string|null;category:string};
const ext=(p:string)=>p.split(".").pop()?.toLowerCase()||"";
const priority=(p:string)=>ext(p)==="glb"?0:ext(p)==="gltf"?1:2;
export const html=(s:unknown)=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]!));
function category(name:string){
  if(/chair|bed|table|desk|bench|sofa|locker|shelf|cabinet/i.test(name))return "Furniture";
  if(/wall|floor|ceiling|door|window|column|stair|roof|balcony|rail|corridor|panel|beam|ramp|^bottom(?:metal|simple)|^top(?:metal|simple)/i.test(name))return "Architecture";
  if(/spaceship|fighter|freighter|shuttle|spacecraft/i.test(name))return "Spacecraft";
  if(/character|human|alien|astronaut|npc/i.test(name))return "Characters";
  return "Props & other";
}
function formatFolder(value:string){
  return /^(?:fbx|obj|gltf|glb|blend)(?:[ _-]format)?$/i.test(value)||/^fbx\s*\(unity\)$/i.test(value);
}
function formatVariant(path:string){
  return ext(path)==="fbx"&&path.split("/").some(s=>/^fbx\s*\(unity\)$/i.test(s))?"fbx-unity":ext(path);
}
export function groupAssets(kit:Kit):Asset[]{
  const groups=new Map<string,string[]>();
  for(const p of kit.models){
    const parts=p.split("/");
    const stem=parts.pop()!.replace(/\.[^.]+$/,"");
    const scope=parts.filter(s=>!formatFolder(s)).join("/");
    const key=scope+"/"+stem;
    const paths=groups.get(key)||[];
    // Keep Unity-specific FBX alongside standard FBX as a named variant.
    // Same-variant collisions remain separate rather than discarding a file.
    if(paths.some(v=>formatVariant(v)===formatVariant(p))){groups.set(key+"::"+p,[p]);continue;}
    paths.push(p);groups.set(key,paths);
  }
  return [...groups].map(([key,paths])=>{
    paths.sort((a,b)=>priority(a)-priority(b)||a.localeCompare(b));
    const name=paths[0].split("/").pop()!.replace(/\.[^.]+$/,"");
    const folders=paths[0].split("/").slice(0,-1);
    const sourceCategory=folders[folders.length-1]?.toLowerCase();
    const classified=sourceCategory==="aliens"?"Characters":
      ["walls","columns","platforms"].includes(sourceCategory)?"Architecture":
      ["decals","props"].includes(sourceCategory)?"Props & other":category(name);
    return {key,name,paths,preview:paths.find(p=>priority(p)<2)||null,category:classified};
  }).sort((a,b)=>a.name.localeCompare(b.name));
}
export function assetFormatLabel(path:string){return formatVariant(path)==="fbx-unity"?"FBX (Unity)":ext(path).toUpperCase();}
async function bytes(repository:string,kit:string,relative:string){
  return invoke<ArrayBuffer>("read_kit_preview_file",{repository,kit,relative});
}
function jsonOf(data:ArrayBuffer, path:string):any{
  if(ext(path)==="gltf")return JSON.parse(new TextDecoder().decode(data));
  const v=new DataView(data);
  if(v.byteLength<20||v.getUint32(0,true)!==0x46546c67||v.getUint32(4,true)!==2||v.getUint32(8,true)!==v.byteLength||v.getUint32(16,true)!==0x4e4f534a)throw Error("Invalid GLB");
  const n=v.getUint32(12,true);if(n>v.byteLength-20)throw Error("Invalid GLB JSON length");
  return JSON.parse(new TextDecoder().decode(new Uint8Array(data,20,n)));
}
const mime=(p:string)=>(({png:"image/png",jpg:"image/jpeg",jpeg:"image/jpeg",webp:"image/webp",ktx2:"image/ktx2"} as Record<string,string>)[ext(p)]||"application/octet-stream");
export async function loadKitModel(repository:string,kit:string,path:string,identifyResources=false){
  const data=await bytes(repository,kit,path),json=jsonOf(data,path);
  const urls=new Map<string,string>();
  const imageHashes=new Map<string,string>();
  const origin="https://kit.invalid/";
  const base=new URL(path.split("/").map(encodeURIComponent).join("/"),origin);
  const manager=new THREE.LoadingManager();
  let total=data.byteLength;
  try{
    const uris=new Set<string>();
    for(const item of [...(json.buffers||[]),...(json.images||[])])if(typeof item.uri==="string"&&!item.uri.startsWith("data:"))uris.add(item.uri);
    if(uris.size>64)throw Error("Too many external preview resources");
    for(const uri of uris){
      const normalized=uri.replace(/\\/g,"/");
      if(/^[a-z][a-z0-9+.-]*:|^\/|[?#]/i.test(normalized))throw Error("External or absolute resource URI refused: "+uri);
      const resolved=new URL(normalized,base);
      if(resolved.origin!==base.origin)throw Error("External resource refused");
      const relative=resolved.pathname.slice(1).split("/").map(decodeURIComponent).join("/");
      let resource:ArrayBuffer;
      try{resource=await bytes(repository,kit,relative);}
      catch(e){throw Error(path+" references "+uri+" (resolved as "+relative+"): "+String(e));}
      total+=resource.byteLength;if(total>128*1024*1024)throw Error("Preview exceeds 128 MiB");
      const url=URL.createObjectURL(new Blob([resource],{type:mime(relative)}));
      if(identifyResources&&(json.images||[]).some((image:any)=>image.uri===uri)){
        const fingerprint=await imageFingerprint(resource,mime(relative));
        if(fingerprint)imageHashes.set(uri,fingerprint);
      }
      urls.set(resolved.href,url);
    }
    manager.setURLModifier(url=>{
      if(url.startsWith("data:")||url.startsWith("blob:"))return url;
      const result=urls.get(new URL(url.replace(/\\/g,"/"),base).href);
      if(!result)throw Error("Unregistered preview resource");
      return result;
    });
    const result=await new GLTFLoader(manager).parseAsync(data,new URL(".",base).href);
    if(identifyResources){
      const hashes=new Map<number,string|undefined>();
      // Use actual loader associations; do not infer extension-provided images.
      for(const [object,association] of result.parser.associations){
        if(!(object instanceof THREE.Texture))continue;
        const index=(association as {textures?:number})?.textures;
        if(index===undefined)continue;
        const definition=json.textures?.[index];
        if(!definition||Object.keys(definition.extensions??{}).length)continue;
        const imageIndex=definition.source;
        if(!Number.isInteger(imageIndex))continue;
        const image=json.images?.[imageIndex];if(!image)continue;
        if(!hashes.has(imageIndex)){
          let key:string|undefined;
          try{
            if(typeof image.uri==="string"){
              if(image.uri.startsWith("data:"))
                key=await imageFingerprint(new TextEncoder().encode(image.uri).buffer,"data-uri");
              else key=imageHashes.get(image.uri);
            }else if(Number.isInteger(image.bufferView)&&typeof image.mimeType==="string"){
              const encoded=await result.parser.getDependency("bufferView",image.bufferView);
              if(encoded instanceof ArrayBuffer)key=await imageFingerprint(encoded,image.mimeType);
            }
          }catch{/* Unverifiable image: retain independent texture. */}
          hashes.set(imageIndex,key);
        }
        const key=hashes.get(imageIndex);if(key)identifyTextureSource(object,key);
      }
    }
    return result;
  }finally{for(const url of urls.values())URL.revokeObjectURL(url);}
}
function dispose(object:THREE.Object3D){
  const textures=new Set<THREE.Texture>(),materials=new Set<THREE.Material>(),geometries=new Set<THREE.BufferGeometry>();
  object.traverse(o=>{const m=o as THREE.Mesh;if(!m.isMesh)return;geometries.add(m.geometry);for(const mat of Array.isArray(m.material)?m.material:[m.material]){materials.add(mat);for(const value of Object.values(mat))if(value instanceof THREE.Texture)textures.add(value);}});
  textures.forEach(t=>{t.dispose();const image=t.source.data;if(typeof ImageBitmap!=="undefined"&&image instanceof ImageBitmap)image.close();});
  materials.forEach(m=>m.dispose());geometries.forEach(g=>g.dispose());
}
export type GeometryStats={dimensions:[number,number,number];bounds_min:[number,number,number];bounds_max:[number,number,number];triangles:number;meshes:number;materials:number;textures:number;pbr_materials:number;transparent_materials:number;skinned_meshes:number;orientation?:OrientationAnalysis|null};
export function measureGeometry(object:THREE.Object3D):GeometryStats{
  object.updateMatrixWorld(true);
  const bounds=new THREE.Box3().setFromObject(object);
  if(bounds.isEmpty())throw Error("No mesh bounds");
  const size=bounds.getSize(new THREE.Vector3());
  let triangles=0,meshes=0,skinned_meshes=0;
  const materials=new Set<THREE.Material>(),textures=new Set<THREE.Texture>();
  object.traverse(o=>{
    const m=o as THREE.Mesh;if(!m.isMesh)return;
    meshes++;if(m instanceof THREE.SkinnedMesh)skinned_meshes++;
    triangles+=Math.floor((m.geometry.index?.count??m.geometry.getAttribute("position")?.count??0)/3)*(m instanceof THREE.InstancedMesh?m.count:1);
    for(const mat of Array.isArray(m.material)?m.material:[m.material]){materials.add(mat);for(const value of Object.values(mat))if(value instanceof THREE.Texture)textures.add(value);}
  });
  if(!meshes||!triangles||![...size.toArray(),...bounds.min.toArray(),...bounds.max.toArray()].every(Number.isFinite))throw Error("No valid triangle geometry");
  return {dimensions:size.toArray(),bounds_min:bounds.min.toArray(),bounds_max:bounds.max.toArray(),triangles,meshes,materials:materials.size,textures:textures.size,pbr_materials:[...materials].filter(m=>m instanceof THREE.MeshStandardMaterial).length,transparent_materials:[...materials].filter(m=>m.transparent||m.alphaTest>0).length,skinned_meshes,orientation:analyzeOrientation(object)};
}
export async function inspectKitGeometry(repository:string,kit:string,path:string):Promise<GeometryStats>{
  const result=await loadKitModel(repository,kit,path);
  try{return measureGeometry(result.scene);}finally{dispose(result.scene);}
}
function stage(renderer:THREE.WebGLRenderer,object:THREE.Object3D,w:number,h:number){
  const scene=new THREE.Scene();scene.background=new THREE.Color(0x222c38);
  const camera=new THREE.PerspectiveCamera(38,w/h,0.01,10000);
  const box=new THREE.Box3().setFromObject(object);if(box.isEmpty())throw Error("No visible mesh bounds");
  const size=box.getSize(new THREE.Vector3()),center=box.getCenter(new THREE.Vector3()),r=Math.max(size.length()/2,0.001);
  if(!Number.isFinite(r))throw Error("Invalid mesh bounds");
  const distance=r/Math.sin(THREE.MathUtils.degToRad(camera.fov/2))*1.2/Math.min(1,w/h);
  camera.position.copy(center).add(new THREE.Vector3(1,.72,1.15).normalize().multiplyScalar(distance));
  camera.near=Math.max(r/1000,0.00001);camera.far=Math.max(distance*12,r*20);camera.updateProjectionMatrix();camera.lookAt(center);
  scene.add(new THREE.HemisphereLight(0xe5efff,0x58606d,2.2));
  const light=new THREE.DirectionalLight(0xfff4e3,3);light.position.copy(center).add(new THREE.Vector3(2,4,3).multiplyScalar(r));scene.add(light);
  scene.add(object);renderer.setSize(w,h,false);
  return {scene,camera,center,size};
}
const cache=new Map<string,string>(),failed=new Map<string,string>();
let observer:IntersectionObserver|null=null,epoch=0,queue:{img:HTMLImageElement;repository:string;kit:string;path:string;key:string;epoch:number}[]=[],running=false;
let thumbRenderer:THREE.WebGLRenderer|null=null;
export function stopAssetThumbnails(){epoch++;observer?.disconnect();observer=null;queue=[];if(!running&&thumbRenderer){thumbRenderer.dispose();thumbRenderer.forceContextLoss();thumbRenderer=null;}}
export function retryAssetThumbnails(){failed.clear();}
function paint(img:HTMLImageElement,src:string){img.src=src;img.hidden=false;img.parentElement?.classList.remove("preview-failed");img.parentElement?.classList.add("has-thumbnail");}
function markFailure(img:HTMLImageElement,reason:string){
  const art=img.parentElement;if(!art)return;
  art.classList.add("preview-failed");art.title=reason;
  const placeholder=art.querySelector(".asset-placeholder");if(placeholder)placeholder.textContent="Preview unavailable";
}
async function drain(){
  if(running)return;running=true;
  try{while(queue.length){
    const job=queue.shift()!;
    if(job.epoch!==epoch||!job.img.isConnected)continue;
    let object:THREE.Object3D|null=null;
    const placeholder=job.img.parentElement?.querySelector(".asset-placeholder");
    if(placeholder)placeholder.textContent="Rendering preview…";
    try{
      const gltf=await loadKitModel(job.repository,job.kit,job.path);object=gltf.scene;
      if(job.epoch!==epoch)continue;
      thumbRenderer??=new THREE.WebGLRenderer({antialias:true,preserveDrawingBuffer:true});
      const {scene,camera}=stage(thumbRenderer,object,240,180);
      thumbRenderer.render(scene,camera);
      const src=thumbRenderer.domElement.toDataURL("image/png");
      if(!src.startsWith("data:image/png;base64,"))throw Error("Thumbnail capture returned no image");
      cache.set(job.key,src);
      if(cache.size>160)cache.delete(cache.keys().next().value!);
      if(job.img.isConnected)paint(job.img,src);
    }catch(e){if(job.epoch===epoch){
      const reason=String(e);failed.set(job.key,reason);
      if(failed.size>512)failed.delete(failed.keys().next().value!);
      if(job.img.isConnected)markFailure(job.img,reason);
    }}
    finally{if(object)dispose(object);}
    // Let WebKit paint each completed thumbnail rather than monopolizing the UI.
    await new Promise<void>(resolve=>requestAnimationFrame(()=>resolve()));
  }}finally{running=false;if(thumbRenderer){thumbRenderer.dispose();thumbRenderer.forceContextLoss();thumbRenderer=null;}}
}
export function hydrateAssetThumbnails(root:HTMLElement,repository:string){
  stopAssetThumbnails();
  const generation=epoch;
  const images=[...root.querySelectorAll<HTMLImageElement>("img[data-kit][data-preview]")];
  const schedule=(img:HTMLImageElement)=>{
    if(generation!==epoch||!img.isConnected)return;
    const kit=img.dataset.kit!,path=img.dataset.preview!,key=JSON.stringify([repository,kit,path]);
    const src=cache.get(key);if(src){paint(img,src);return;}
    const reason=failed.get(key);if(reason){markFailure(img,reason);return;}
    queue.push({img,repository,kit,path,key,epoch:generation});
  };
  // Observe the visible card artwork, NOT its hidden image. A hidden img has
  // no layout box and never intersects, leaving every preview pending.
  if(typeof IntersectionObserver!=="undefined"){
    const next=new IntersectionObserver(entries=>{
      if(generation!==epoch)return;
      for(const e of entries){
        if(!e.isIntersecting)continue;
        next.unobserve(e.target);
        const img=e.target.querySelector<HTMLImageElement>("img[data-kit][data-preview]");
        if(img)schedule(img);
      }
      void drain();
    },{rootMargin:"150px"});
    observer=next;
    for(const img of images){
      const art=img.parentElement;
      if(art)next.observe(art);
    }
  }else{
    images.forEach(schedule);void drain();
  }
}

export function mountAssetInspector(host:HTMLElement,repository:string,kit:Kit,asset:Asset){
  let closed=false,renderer:THREE.WebGLRenderer|null=null,controls:OrbitControls|null=null,object:THREE.Object3D|null=null,frame=0,resize:ResizeObserver|null=null;
  const viewport=host.querySelector<HTMLElement>(".asset-inspector-viewport")!,status=host.querySelector<HTMLElement>(".asset-inspector-status")!,stats=host.querySelector<HTMLElement>(".asset-inspector-stats")!;
  if(!asset.preview){status.textContent="Interactive preview requires GLB or glTF. Other source formats remain available.";return ()=>{};}
  void (async()=>{try{
    const result=await loadKitModel(repository,kit.id,asset.preview!);if(closed){dispose(result.scene);return;}object=result.scene;
    renderer=new THREE.WebGLRenderer({antialias:true});renderer.setPixelRatio(Math.min(window.devicePixelRatio||1,1.5));
    const w=Math.max(viewport.clientWidth,1),h=Math.max(viewport.clientHeight,1);
    const {scene,camera,center}=stage(renderer,object,w,h);viewport.append(renderer.domElement);
    controls=new OrbitControls(camera,renderer.domElement);controls.target.copy(center);controls.enableDamping=true;controls.update();
    const measured=measureGeometry(object);
    stats.textContent="Dimensions (source units): "+measured.dimensions.map(n=>n.toFixed(3)).join(" × ")+" · "+measured.triangles.toLocaleString()+" triangles · "+measured.meshes+" meshes · "+measured.materials+" materials · "+measured.textures+" textures"+(measured.skinned_meshes?" · "+measured.skinned_meshes+" skinned meshes":"");
    if(measured.orientation){const o=measured.orientation;stats.textContent+=" · "+o.shape+" · mount "+(o.mounting_up?o.mounting_up.map((n,j)=>n?((n>0?"+":"-")+"XYZ"[j]):"").join("")+" (heuristic)":"unresolved; source axes retained");}
    status.textContent="Drag to orbit · scroll to zoom · right-drag to pan";
    resize=new ResizeObserver(()=>{if(!renderer)return;const w=Math.max(viewport.clientWidth,1),h=Math.max(viewport.clientHeight,1);camera.aspect=w/h;camera.updateProjectionMatrix();renderer.setSize(w,h,false);});resize.observe(viewport);
    const tick=()=>{if(closed||!renderer)return;controls?.update();renderer.render(scene,camera);frame=requestAnimationFrame(tick);};tick();
  }catch(e){if(!closed)status.textContent="Preview unavailable: "+String(e);}})();
  return ()=>{closed=true;cancelAnimationFrame(frame);resize?.disconnect();controls?.dispose();if(object)dispose(object);if(renderer){renderer.dispose();renderer.forceContextLoss();renderer.domElement.remove();}};
}
