import {invoke} from "@tauri-apps/api/core";
import * as THREE from "three";
import {GLTFLoader} from "three/addons/loaders/GLTFLoader.js";
import {HALF,DEM_SIDE,terrainVertex,regionalTrees} from "./regionalTerrain";
type Building={id:string;building:string;position:[number,number,number];yaw_deg:number};
type Snapshot={site:{id:string;name:string;digest:string};dem:{base64:string;sha256:string;datum_m:number;attribution:string};manifest:{digest:string;buildings:Building[];assets:Record<string,{file:string}>;infrastructure:string};models:Record<string,string>;vegetation:{base64:string;attribution:string}|null;materials:Record<string,Record<string,string>>|null;trees:Record<string,string>|null;warnings:string[]};
export type RegionalEnvironment={group:THREE.Group;buildings:THREE.Group;terrain:THREE.Mesh[];trees:THREE.Group;datum:number;treeCount:number;triangleCount:number;warnings:string[];dispose:()=>void};
function bytes(value:string){return Uint8Array.from(atob(value),c=>c.charCodeAt(0));}
function terrainMesh(view:DataView,half:number,step:number,hole:number,materials:THREE.MeshStandardMaterial[]){
  const side=2*half/step+1,count=side*side;
  const pos=new Float32Array(count*3),uv=new Float32Array(count*2),color=new Float32Array(count*3);
  for(let j=0;j<side;j++)for(let i=0;i<side;i++){
    const x=-half+i*step,z=-half+j*step,k=j*side+i,h=terrainVertex(view,x,z);
    pos.set([x,h,z],k*3);uv.set([x/8,-z/8],k*2);
    const c=.8+Math.min(.2,Math.max(-.2,h/5000));color.set([c,c,c],k*3);
  }
  const groups:number[][]=[[],[]];
  for(let j=0;j<side-1;j++)for(let i=0;i<side-1;i++){
    const x=-half+(i+.5)*step,z=-half+(j+.5)*step;
    if(hole&&Math.abs(x)<hole&&Math.abs(z)<hole)continue;
    const a=j*side+i,b=a+1,c=a+side,d=c+1;
    const dx=(pos[b*3+1]+pos[d*3+1]-pos[a*3+1]-pos[c*3+1])/(2*step);
    const dz=(pos[c*3+1]+pos[d*3+1]-pos[a*3+1]-pos[b*3+1])/(2*step);
    groups[Math.hypot(dx,dz)>.55?1:0].push(a,c,b,b,c,d);
  }
  const index=new Uint32Array(groups[0].length+groups[1].length);
  index.set(groups[0]);index.set(groups[1],groups[0].length);
  const g=new THREE.BufferGeometry();
  g.setAttribute("position",new THREE.BufferAttribute(pos,3));g.setAttribute("uv",new THREE.BufferAttribute(uv,2));g.setAttribute("color",new THREE.BufferAttribute(color,3));g.setIndex(new THREE.BufferAttribute(index,1));
  g.addGroup(0,groups[0].length,0);g.addGroup(groups[0].length,groups[1].length,1);g.computeVertexNormals();g.computeBoundingSphere();
  return new THREE.Mesh(g,materials);
}
function disposeGroup(root:THREE.Object3D){
  const geometries=new Set<THREE.BufferGeometry>(),materials=new Set<THREE.Material>(),textures=new Set<THREE.Texture>();
  root.traverse(o=>{
    if(o instanceof THREE.Mesh){
      geometries.add(o.geometry);for(const m of Array.isArray(o.material)?o.material:[o.material])materials.add(m);
      if(o instanceof THREE.InstancedMesh)o.dispose();
    }
  });
  for(const m of materials){for(const v of Object.values(m))if(v instanceof THREE.Texture)textures.add(v);m.dispose();}
  for(const t of textures){const image=t.image;if(typeof ImageBitmap!=="undefined"&&image instanceof ImageBitmap)image.close();t.dispose();}
  for(const g of geometries)g.dispose();
  root.clear();
}
export async function buildRegional(project:string,revision:string,source:string):Promise<RegionalEnvironment>{
  const data=await invoke<Snapshot>("planetary_regional_scene",{project,revision,source});
  const raw=bytes(data.dem.base64);
  if(raw.length!==DEM_SIDE*DEM_SIDE*2||data.manifest.digest!==data.site.digest||data.manifest.buildings.length!==6)throw Error("Invalid regional scene response.");
  const view=new DataView(raw.buffer,raw.byteOffset,raw.byteLength);
  const group=new THREE.Group(),buildings=new THREE.Group(),trees=new THREE.Group();
  group.name="Continental Gateway • metres";group.add(buildings,trees);
  const warnings=[...data.warnings],textureLoader=new THREE.TextureLoader(),loader=new GLTFLoader();
  const ownedTextures=new Set<THREE.Texture>(),ownedMaterials=new Set<THREE.Material>();
  const dispose=()=>{disposeGroup(group);for(const m of ownedMaterials)m.dispose();for(const t of ownedTextures)t.dispose();};
  async function texture(uri:string,srgb=false,repeat=false){
    if(!/^data:image\/(png|jpeg);base64,/.test(uri))throw Error("Unexpected texture URI.");
    const t=await textureLoader.loadAsync(uri);ownedTextures.add(t);
    if(srgb)t.colorSpace=THREE.SRGBColorSpace;
    if(repeat)t.wrapS=t.wrapT=THREE.RepeatWrapping;
    t.anisotropy=4;return t;
  }
  try{
    const materials:THREE.MeshStandardMaterial[]=[];
    for(const kind of ["grass","rock"]){
      const m=new THREE.MeshStandardMaterial({color:kind==="grass"?0x72966a:0x99958d,roughness:1,vertexColors:true});
      ownedMaterials.add(m);materials.push(m);
      if(data.materials){
        try{
          const pack=data.materials[kind];
          m.map=await texture(pack.albedo,true,true);m.color.setHex(0xffffff);
          m.normalMap=await texture(pack.normal,false,true);
          m.roughnessMap=await texture(pack.roughness,false,true);
        }catch(e){warnings.push(kind+" texture: "+String(e));}
      }
    }
    // The fine patch preserves the exact 10m gameplay grading around the
    // settlement. Its seam at +/-1000m lies beyond the grading transition;
    // the source DEM is linear along each 50m edge there.
    const terrain=[terrainMesh(view,HALF,50,1000,materials),terrainMesh(view,1000,10,0,materials)];
    group.add(...terrain);
    let triangleCount=terrain.reduce((sum,m)=>sum+(m.geometry.index?.count??0)/3,0);
    async function model(name:string){
      if(!/^[a-z0-9_]+\.glb$/.test(name)||!Object.hasOwn(data.models,name))throw Error("Missing verified model "+name);
      const raw=bytes(data.models[name]);
      const gltf=await loader.parseAsync(raw.buffer as ArrayBuffer,"");
      return gltf.scene;
    }
    buildings.add(await model(data.manifest.infrastructure));
    for(const b of data.manifest.buildings){
      const holder=new THREE.Group();holder.name=b.id;
      const [x,y,z]=b.position;
      holder.position.set(x,z,-y);holder.rotation.y=THREE.MathUtils.degToRad(b.yaw_deg);
      holder.add(await model(data.manifest.assets[b.building].file));buildings.add(holder);
    }
    let treeCount=0;
    if(data.vegetation&&data.trees){
      try{
        const candidates=regionalTrees(view,bytes(data.vegetation.base64),data.dem.datum_m,3,10000);
        for(const kind of ["pine","fir"]){
          const list=candidates.filter(t=>t.type===kind);
          if(!list.length)continue;
          const map=await texture(data.trees[kind],true,false);
          const mat=new THREE.MeshBasicMaterial({map,alphaTest:.28,side:THREE.DoubleSide,toneMapped:false});ownedMaterials.add(mat);
          const geometry=new THREE.PlaneGeometry(1.08,1.08);geometry.translate(0,.5,0);
          const batch=new THREE.InstancedMesh(geometry,mat,list.length*2);
          const o=new THREE.Object3D();
          list.forEach((tree,i)=>{
            o.position.set(tree.x,tree.h,tree.z);o.scale.set(tree.size*tree.width,tree.size,tree.size*tree.width);
            o.rotation.set(0,tree.yaw,0);o.updateMatrix();batch.setMatrixAt(i*2,o.matrix);
            o.rotation.y+=Math.PI/2;o.updateMatrix();batch.setMatrixAt(i*2+1,o.matrix);
          });
          batch.instanceMatrix.needsUpdate=true;batch.computeBoundingSphere();trees.add(batch);treeCount+=list.length;
        }
      }catch(e){warnings.push("Vegetation preview: "+String(e));}
    }else warnings.push("Vegetation preview requires both WorldCover and original tree impostors.");
    return {group,buildings,terrain,trees,datum:data.dem.datum_m,treeCount,triangleCount,warnings,dispose};
  }catch(e){dispose();throw e;}
}
