// Static scene export only. Neither these files nor their metadata constitute
// an EQG build, validation receipt or server publication.
import * as THREE from "three";
import {GLTFExporter} from "three/addons/exporters/GLTFExporter.js";
import {OBJExporter} from "three/addons/exporters/OBJExporter.js";
import {STLExporter} from "three/addons/exporters/STLExporter.js";

export type SceneFormat="glb"|"gltf"|"obj"|"stl"|"eqg";
export type SceneScope="complete"|"visible"|"terrain";
export const MAX_EXPORT_BYTES=128*1024*1024;
const MAX_TRIANGLES=2_000_000,MAX_INSTANCES=25_000;

export type ExportMetadata={
  world:string;parent_tile:string;terrain_revision:string;
  frame:string;units:"metres";region?:string;anchor_latitude?:number;
  anchor_longitude?:number;datum_m?:number;vertical_datum:string;
  source_note:string;scope:SceneScope;warnings:string[];
};
export function exportFilename(stem:string,scope:SceneScope,format:SceneFormat){
  const clean=stem.toLowerCase().replace(/[^a-z0-9_-]+/g,"_").replace(/^_+|_+$/g,"").slice(0,96)||"world";
  const suffix=scope==="terrain"?"_terrain":scope==="visible"?"_visible":"";
  const stemSafe=format==="eqg"?(/^[a-z]/.test(clean)?clean:"zone_"+clean).slice(0,32-suffix.length):clean;
  return stemSafe+suffix+"."+format;
}
export function buildExportScene(roots:readonly THREE.Object3D[],scale:number,metadata:ExportMetadata,geometryOnly:boolean){
  const group=new THREE.Group();group.name="AI3D world export";group.userData={...metadata,publication:"not_published",preview_only:true};
  group.scale.setScalar(scale);
  let triangles=0,instances=0,meshes=0;
  const materials=new Map<THREE.Material,THREE.Material>();
  const neutral=new THREE.MeshBasicMaterial();
  function material(m:THREE.Material){
    if(geometryOnly)return neutral;
    let copy=materials.get(m);
    if(!copy){
      copy=m.clone();
      if("wireframe" in copy)(copy as THREE.MeshStandardMaterial).wireframe=false;
      materials.set(m,copy);
    }
    return copy;
  }
  function visit(o:THREE.Object3D,root=false){
    if(!root&&!o.visible)return;
    if(o instanceof THREE.Mesh){
      if(o instanceof THREE.SkinnedMesh||Object.values(o.geometry.morphAttributes).some(a=>Array.isArray(a)&&a.length>0))
        throw Error("Skinned or morph-target meshes require a separate animated export.");
      const count=o.geometry.index?.count??o.geometry.getAttribute("position")?.count??0;
      if(!count||count%3!==0)throw Error("Expected triangular mesh geometry.");
      const n=o instanceof THREE.InstancedMesh?o.count:1;
      triangles+=count/3*n;
      if(triangles>MAX_TRIANGLES)throw Error("Export exceeds the 2 million triangle budget. Choose terrain only or fewer visible layers.");
      if(o instanceof THREE.InstancedMesh){instances+=n;if(instances>MAX_INSTANCES)throw Error("Export exceeds the instance budget.");}
      const mat=geometryOnly?neutral:Array.isArray(o.material)?o.material.map(material):material(o.material);
      if(o instanceof THREE.InstancedMesh&&!geometryOnly){
        if(n){
          const mesh=new THREE.InstancedMesh(o.geometry,mat,n);
          const matrix=new THREE.Matrix4();
          for(let i=0;i<n;i++){o.getMatrixAt(i,matrix);mesh.setMatrixAt(i,matrix);if(o.instanceColor){const color=new THREE.Color();o.getColorAt(i,color);mesh.setColorAt(i,color);}}
          mesh.name=o.name||"vegetation_instances";mesh.matrixAutoUpdate=false;mesh.matrix.copy(o.matrixWorld);group.add(mesh);meshes++;
        }
      }else if(o instanceof THREE.InstancedMesh){
        const instance=new THREE.Matrix4();
        for(let i=0;i<n;i++){
          o.getMatrixAt(i,instance);
          const mesh=new THREE.Mesh(o.geometry,mat);mesh.name=(o.name||"instance")+"_"+i;
          mesh.matrixAutoUpdate=false;mesh.matrix.multiplyMatrices(o.matrixWorld,instance);group.add(mesh);meshes++;
        }
      }else{
        const mesh=new THREE.Mesh(o.geometry,mat);mesh.name=o.name||"mesh";
        mesh.matrixAutoUpdate=false;mesh.matrix.copy(o.matrixWorld);group.add(mesh);meshes++;
      }
    }
    for(const child of o.children)visit(child);
  }
  const dispose=()=>{for(const child of group.children)if(child instanceof THREE.InstancedMesh)child.dispose();for(const m of materials.values())m.dispose();neutral.dispose();group.clear();};
  try{
    for(const root of roots){root.updateWorldMatrix(true,true);visit(root,true);}
    if(!meshes||!triangles)throw Error("No mesh geometry selected for export.");
    group.updateMatrixWorld(true);
    return {group,triangles,dispose};
  }catch(e){dispose();throw e;}
}

export async function serializeScene(roots:readonly THREE.Object3D[],scale:number,metadata:ExportMetadata,format:Exclude<SceneFormat,"eqg">){
  const geometryOnly=format==="obj"||format==="stl";
  const snapshot=buildExportScene(roots,scale,metadata,geometryOnly);
  try{
    let bytes:Uint8Array;
    if(format==="glb"||format==="gltf"){
      // GLTFExporter with binary=false emits embedded data URI resources.
      // Instanced meshes use EXT_mesh_gpu_instancing in the bundled exporter.
      // Use a scene hierarchy and decomposable TRS for instance nodes.
      for(const mesh of snapshot.group.children){
        mesh.matrix.decompose(mesh.position,mesh.quaternion,mesh.scale);
        // Reject shears rather than silently changing the source transform.
        const recomposed=new THREE.Matrix4().compose(mesh.position,mesh.quaternion,mesh.scale);
        if(recomposed.elements.some((v,i)=>Math.abs(v-mesh.matrix.elements[i])>1e-5*Math.max(1,Math.abs(v))))throw Error("A sheared transform requires geometry baking.");
        mesh.matrixAutoUpdate=true;
      }
      const result=await new GLTFExporter().parseAsync(snapshot.group,{binary:format==="glb",onlyVisible:false,trs:true,maxTextureSize:2048});
      if(format==="glb"){
        if(!(result instanceof ArrayBuffer))throw Error("GLB exporter returned an unexpected result.");
        bytes=new Uint8Array(result);
      }else{
        if(result instanceof ArrayBuffer)throw Error("glTF exporter returned binary data.");
        bytes=new TextEncoder().encode(JSON.stringify(result));
      }
    }else if(format==="obj"){
      const obj=new OBJExporter().parse(snapshot.group);
      bytes=new TextEncoder().encode("# AI3D static geometry; metres; no material library\n"+obj);
    }else{
      const stl=new STLExporter().parse(snapshot.group,{binary:true});
      if(typeof stl==="string")throw Error("STL exporter returned text.");
      bytes=new Uint8Array(stl.buffer,stl.byteOffset,stl.byteLength);
    }
    if(bytes.byteLength===0||bytes.byteLength>MAX_EXPORT_BYTES)throw Error("Export is empty or exceeds 128 MiB. Choose fewer layers.");
    return {bytes,triangles:snapshot.triangles};
  }finally{snapshot.dispose();}
}
export function encodeExport(bytes:Uint8Array){
  if(!bytes.length||bytes.length>MAX_EXPORT_BYTES)throw Error("Invalid export size.");
  const pieces:string[]=[];
  // Multiples of three avoid padding in intermediate base64 segments.
  for(let offset=0;offset<bytes.length;offset+=24576){
    pieces.push(btoa(String.fromCharCode(...bytes.subarray(offset,offset+24576))));
  }
  return pieces.join("");
}
