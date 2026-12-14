// OPT-002: deterministic, assembly-local preview texture planning.
import * as THREE from "three";
export type TextureEntry={id:number;name:string;maps:string[];hosts:string[];width:number;height:number;mips:boolean;resizable:boolean;primary:boolean;unknown:boolean};
export type TextureResize=TextureEntry&{targetWidth:number;targetHeight:number;beforeMiB:number;afterMiB:number};
export type TexturePlan={targetMiB:number;beforeMiB:number;afterMiB:number;unknown:number;changed:number;entries:TextureResize[]};
function mib(w:number,h:number,mips:boolean){
  let bytes=0;
  while(w>0&&h>0){bytes+=w*h*4;if(!mips||(w===1&&h===1))break;w=Math.max(1,Math.floor(w/2));h=Math.max(1,Math.floor(h/2));}
  return bytes/1048576;
}
function capped(w:number,h:number,max:number):[number,number]{
  const ratio=Math.min(1,max/Math.max(w,h));
  return [Math.max(1,Math.floor(w*ratio)),Math.max(1,Math.floor(h*ratio))];
}
export function planTextureResizes(entries:TextureEntry[],targetMiB:number):TexturePlan{
  if(!Number.isFinite(targetMiB)||targetMiB<=0)throw Error("Invalid texture optimization budget");
  const rows=entries.map(e=>{
    const [targetWidth,targetHeight]=e.resizable&&!e.unknown?capped(e.width,e.height,e.primary?1024:512):[e.width,e.height];
    return {...e,targetWidth,targetHeight,beforeMiB:e.unknown?0:mib(e.width,e.height,e.mips),afterMiB:e.unknown?0:mib(targetWidth,targetHeight,e.mips)};
  });
  let total=rows.reduce((n,r)=>n+r.afterMiB,0);
  // Reduce detail textures first, then secondary scalar maps, preserving
  // primary colour/normal maps as long as possible. Never upscale.
  const priority=(r:TextureResize)=>(r.primary?2:0)+(r.maps.some(m=>m==="map"||m==="normalMap"||m==="emissiveMap")?1:0);
  while(total>targetMiB){
    const candidates=rows.filter(r=>r.resizable&&!r.unknown&&Math.max(r.targetWidth,r.targetHeight)>(r.primary?256:128))
      .sort((a,b)=>priority(a)-priority(b)||b.afterMiB-a.afterMiB||a.id-b.id);
    const row=candidates[0];if(!row)break;
    const max=Math.max(row.primary?256:128,Math.floor(Math.max(row.targetWidth,row.targetHeight)/2));
    const [w,h]=capped(row.width,row.height,max);
    total-=row.afterMiB;row.targetWidth=w;row.targetHeight=h;row.afterMiB=mib(w,h,row.mips);total+=row.afterMiB;
  }
  return {targetMiB,beforeMiB:rows.reduce((n,r)=>n+r.beforeMiB,0),afterMiB:rows.reduce((n,r)=>n+r.afterMiB,0),unknown:rows.filter(r=>r.unknown).length,changed:rows.filter(r=>r.width!==r.targetWidth||r.height!==r.targetHeight).length,entries:rows};
}
function drawable(value:unknown):value is HTMLImageElement|HTMLCanvasElement|ImageBitmap|OffscreenCanvas{
  return (typeof HTMLImageElement!=="undefined"&&value instanceof HTMLImageElement)||
    (typeof HTMLCanvasElement!=="undefined"&&value instanceof HTMLCanvasElement)||
    (typeof ImageBitmap!=="undefined"&&value instanceof ImageBitmap)||
    (typeof OffscreenCanvas!=="undefined"&&value instanceof OffscreenCanvas);
}
function collect(root:THREE.Object3D){
  const byTexture=new Map<THREE.Texture,{maps:Set<string>;hosts:Set<string>;primary:boolean}>();
  root.traverse(o=>{
    if(!(o instanceof THREE.Mesh))return;
    let host:THREE.Object3D=o;
    while(host.parent&&host.parent!==root)host=host.parent;
    const name=host.name||o.name||"Unnamed mesh";
    const primary=!name.startsWith("detail_")&&name!=="imported_sensor";
    for(const m of Array.isArray(o.material)?o.material:[o.material]){
      for(const [key,t] of Object.entries(m)){
        if(!(t instanceof THREE.Texture))continue;
        let info=byTexture.get(t);
        if(!info){info={maps:new Set(),hosts:new Set(),primary:false};byTexture.set(t,info);}
        info.maps.add(key);info.hosts.add(name);info.primary||=primary;
      }
    }
  });
  const textures=[...byTexture.keys()];
  const entries=textures.map((t,id):TextureEntry=>{
    const info=byTexture.get(t)!;
    const data=t.source?.data as {width?:number;height?:number;depth?:number}|null;
    const w=Number(data?.width),h=Number(data?.height);
    const unknown=!Number.isSafeInteger(w)||!Number.isSafeInteger(h)||w<1||h<1||(data?.depth??1)>1||t instanceof THREE.CubeTexture||t instanceof THREE.CompressedTexture;
    const resizable=!unknown&&Object.getPrototypeOf(t)===THREE.Texture.prototype&&!t.isRenderTargetTexture&&!t.mipmaps?.length&&drawable(data);
    return {id,name:t.name||"Texture "+(id+1),maps:[...info.maps].sort(),hosts:[...info.hosts].sort(),width:unknown?0:w,height:unknown?0:h,mips:t.generateMipmaps,resizable,primary:info.primary,unknown};
  });
  return {textures,entries};
}
export function inventoryTexturePlan(root:THREE.Object3D,targetMiB:number){return planTextureResizes(collect(root).entries,targetMiB);}
export function applyTexturePlan(root:THREE.Object3D,approved:TexturePlan){
  const {textures,entries}=collect(root);
  const plan=planTextureResizes(entries,approved.targetMiB);
  if(JSON.stringify(plan)!==JSON.stringify(approved))throw Error("Texture inventory or budget changed. Regenerate and review a new plan.");
  const pending:{texture:THREE.Texture;canvas:HTMLCanvasElement}[]=[];
  // Stage every resize before changing any texture references.
  for(const row of plan.entries){
    if(row.width===row.targetWidth&&row.height===row.targetHeight)continue;
    const texture=textures[row.id],data=texture.source.data;
    if(!drawable(data))throw Error("Texture source no longer supports resizing: "+row.name);
    const canvas=document.createElement("canvas");canvas.width=row.targetWidth;canvas.height=row.targetHeight;
    const ctx=canvas.getContext("2d");if(!ctx)throw Error("Texture resampling canvas unavailable");
    ctx.imageSmoothingEnabled=true;ctx.imageSmoothingQuality="high";
    ctx.drawImage(data,0,0,canvas.width,canvas.height);
    pending.push({texture,canvas});
  }
  const oldImages=new Set<unknown>();
  for(const {texture,canvas} of pending){
    oldImages.add(texture.source.data);
    texture.source=new THREE.Source(canvas);texture.needsUpdate=true;
  }
  const retained=new Set(textures.map(t=>t.source.data));
  for(const image of oldImages)if(typeof ImageBitmap!=="undefined"&&image instanceof ImageBitmap&&!retained.has(image))image.close();
  return plan;
}
