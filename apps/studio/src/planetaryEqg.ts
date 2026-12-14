// Native compiler interchange: indexed, little-endian EQGT vertex/triangle
// records plus diffuse PNGs. Rust owns archive construction and validation.
import * as THREE from "three";
const LIMIT=128*1024*1024, MAX_TRIANGLES=2_000_000, MAX_MATERIALS=512;
type SurfaceMaterial=THREE.Material & {map?:THREE.Texture|null;color?:THREE.Color;alphaTest:number;opacity:number;transparent:boolean;side:THREE.Side;alphaMap?:THREE.Texture|null};
type MaterialRecord={material:SurfaceMaterial;kind:number;png:Uint8Array};
type Segment={mesh:THREE.Mesh;matrix:THREE.Matrix4;start:number;count:number;mat:number;material:SurfaceMaterial;flags:number};

function words(...values:number[]){
  const b=new Uint8Array(values.length*4),v=new DataView(b.buffer);values.forEach((n,i)=>v.setUint32(i*4,n,true));return b;
}
function join(parts:Uint8Array[]){
  const size=parts.reduce((n,b)=>n+b.length,0);
  if(size>LIMIT)throw Error("EQG source exceeds 128 MiB; export terrain only or fewer visible layers.");
  const result=new Uint8Array(size);let offset=0;
  for(const b of parts){result.set(b,offset);offset+=b.length;}return result;
}
async function diffuse(m:SurfaceMaterial):Promise<Uint8Array>{
  if(m.alphaMap)throw Error("Separate alpha maps require baking before EQG export.");
  const canvas=document.createElement("canvas"),image=m.map?.image;
  if(m.map){
    if(!image||m.map.channel!==0)throw Error("EQG requires a decoded diffuse image and UV0.");
    const w=image.width||image.videoWidth,h=image.height||image.videoHeight;
    if(!w||!h)throw Error("Diffuse texture has no dimensions.");
    const scale=Math.min(1,1024/Math.max(w,h));canvas.width=Math.max(1,Math.round(w*scale));canvas.height=Math.max(1,Math.round(h*scale));
  }else{canvas.width=canvas.height=4;}
  const ctx=canvas.getContext("2d",{willReadFrequently:true});
  if(!ctx)throw Error("Canvas texture conversion unavailable.");
  if(image)ctx.drawImage(image,0,0,canvas.width,canvas.height);
  else{ctx.fillStyle="#ffffff";ctx.fillRect(0,0,canvas.width,canvas.height);}
  const pixels=ctx.getImageData(0,0,canvas.width,canvas.height),p=pixels.data;
  const c=m.color??new THREE.Color(1,1,1);
  const linear=(n:number)=>n<=.04045?n/12.92:Math.pow((n+.055)/1.055,2.4);
  const srgb=(n:number)=>n<=.0031308?12.92*n:1.055*Math.pow(n,1/2.4)-.055;
  for(let i=0;i<p.length;i+=4){
    p[i]=Math.round(255*srgb(Math.max(0,linear(p[i]/255)*c.r)));
    p[i+1]=Math.round(255*srgb(Math.max(0,linear(p[i+1]/255)*c.g)));
    p[i+2]=Math.round(255*srgb(Math.max(0,linear(p[i+2]/255)*c.b)));
    const a=p[i+3]/255*m.opacity;
    p[i+3]=m.alphaTest>0?(a>=m.alphaTest?255:0):m.transparent?Math.round(a*255):255;
  }
  ctx.putImageData(pixels,0,0);
  const blob=await new Promise<Blob>((resolve,reject)=>canvas.toBlob(b=>b?resolve(b):reject(Error("PNG encoding failed.")),"image/png"));
  return new Uint8Array(await blob.arrayBuffer());
}

export function eqgCoordinates(v:THREE.Vector3){return [v.x,-v.z,v.y] as const;}
export async function buildEqgPacket(roots:readonly THREE.Object3D[],scale:number){
  const segments:Segment[]=[],materials:SurfaceMaterial[]=[],ids=new Map<THREE.Material,number>();
  let triangles=0,instances=0;
  function add(mesh:THREE.Mesh,matrix:THREE.Matrix4,permeable:boolean){
    const g=mesh.geometry,pos=g.getAttribute("position"),total=g.index?.count??pos?.count??0;
    if(!pos||!g.getAttribute("normal")||total%3!==0||!total)throw Error("EQG requires triangle positions and normals.");
    if(mesh instanceof THREE.SkinnedMesh||Object.values(g.morphAttributes).some(a=>Array.isArray(a)&&a.length>0))throw Error("Animated meshes require baking before EQG.");
    const mats=Array.isArray(mesh.material)?mesh.material:[mesh.material];
    const groups=Array.isArray(mesh.material)?g.groups:[{start:0,count:total,materialIndex:0}];
    if(!groups.length)throw Error("Mesh has no material groups.");
    const drawStart=g.drawRange.start,drawEnd=Math.min(total,drawStart+g.drawRange.count);
    if(!Number.isFinite(matrix.determinant())||Math.abs(matrix.determinant())<1e-12)throw Error("Singular mesh transform.");
    for(const group of groups){
      const start=Math.max(drawStart,group.start),end=Math.min(drawEnd,group.start+group.count);
      if(end<=start)continue;
      if(start<0||end>total||start%3||end%3)throw Error("Invalid EQG triangle group.");
      const m=mats[group.materialIndex??0] as SurfaceMaterial;
      if(!m||!m.visible)continue;
      if(m.map&&!g.getAttribute("uv"))throw Error("Textured mesh has no UV0.");
      let id=ids.get(m);
      if(id===undefined){id=materials.length;if(id>=MAX_MATERIALS)throw Error("Too many EQG materials.");ids.set(m,id);materials.push(m);}
      const count=end-start;
      triangles+=count/3*(m.side===THREE.DoubleSide?2:1);
      if(triangles>MAX_TRIANGLES)throw Error("EQG exceeds two million triangles; choose fewer layers.");
      segments.push({mesh,matrix:matrix.clone(),start,count,mat:id,material:m,flags:permeable||m.alphaTest>0||m.transparent?65537:65536});
    }
  }
  function visit(o:THREE.Object3D,root=false){
    if(!root&&!o.visible)return;
    if(o instanceof THREE.InstancedMesh){
      instances+=o.count;if(instances>25000)throw Error("EQG instance budget exceeded.");
      const instance=new THREE.Matrix4();
      for(let i=0;i<o.count;i++){o.getMatrixAt(i,instance);add(o,new THREE.Matrix4().multiplyMatrices(o.matrixWorld,instance),true);}
    }else if(o instanceof THREE.Mesh)add(o,o.matrixWorld,false);
    for(const child of o.children)visit(child);
  }
  for(const root of roots){root.updateWorldMatrix(true,true);visit(root,true);}
  if(!triangles)throw Error("No EQG triangles selected.");
  // Indexed per material group. Preserve transformed position, normal, UV,
  // material index and explicit mirrored/double-sided winding.
  const vertices:Uint8Array[]=[],faces:Uint8Array[]=[];
  let nv=0,nt=0,geometryBytes=0;
  const p=new THREE.Vector3(),normal=new THREE.Vector3(),uv=new THREE.Vector2();
  for(const seg of segments){
    const {mesh,matrix,start,count,material:m}=seg,g=mesh.geometry;
    const pos=g.getAttribute("position"),norm=g.getAttribute("normal"),tex=g.getAttribute("uv");
    const map=m.map;if(map?.matrixAutoUpdate)map.updateMatrix();
    const nmat=new THREE.Matrix3().getNormalMatrix(matrix),mirror=matrix.determinant()<0;
    const ids=new Map<number,number>(),local:number[]=[];
    const back=m.side===THREE.BackSide, both=m.side===THREE.DoubleSide;
    for(let i=start;i<start+count;i++){
      const source=g.index?g.index.getX(i):i;
      if(!Number.isInteger(source)||source<0||source>=pos.count||source>=norm.count||(tex&&source>=tex.count))throw Error("Invalid mesh index.");
      if(!ids.has(source)){ids.set(source,ids.size);local.push(source);}
    }
    const sides=both?2:1, vb=new Uint8Array(local.length*32*sides), vd=new DataView(vb.buffer);
    const tb=new Uint8Array(count/3*20*sides),td=new DataView(tb.buffer);
    geometryBytes+=vb.length+tb.length;if(geometryBytes>LIMIT)throw Error("EQG geometry exceeds transfer budget.");
    for(let side=0;side<sides;side++){
      const reverse=back||side===1;
      for(let j=0;j<local.length;j++){
        const i=local[j];
        p.fromBufferAttribute(pos,i).applyMatrix4(matrix).multiplyScalar(scale);
        normal.fromBufferAttribute(norm,i).applyNormalMatrix(nmat);if(reverse)normal.negate();
        if(tex)uv.set(tex.getX(i),tex.getY(i));else uv.set(0,0);
        if(map)uv.applyMatrix3(map.matrix);
        // EQG UVs are paired with original PNG scanlines. Keep repeated UV
        // coordinates unwrapped and account for Three's texture orientation.
        if(map&&!map.flipY)uv.y=1-uv.y;
        const values=[...eqgCoordinates(p),...eqgCoordinates(normal),uv.x,uv.y];
        if(values.some(v=>!Number.isFinite(v)||Math.abs(v)>1e9))throw Error("Nonfinite or excessive EQG vertex.");
        values.forEach((v,k)=>vd.setFloat32((side*local.length+j)*32+k*4,v,true));
      }
      for(let i=0;i<count;i+=3){
        const index=(offset:number)=>nv+side*local.length+ids.get(g.index?g.index.getX(start+i+offset):start+i+offset)!;
        const a=index(0),b=index(1),c=index(2),off=(side*count/3+i/3)*20;
        const flip=mirror!==reverse;
        [a,flip?c:b,flip?b:c,seg.mat,seg.flags].forEach((v,k)=>td.setUint32(off+k*4,v,true));
      }
    }
    nv+=local.length*sides;nt+=count/3*sides;vertices.push(vb);faces.push(tb);
  }
  const records:MaterialRecord[]=[];
  let textureBytes=0;
  for(const material of materials){
    const png=await diffuse(material);textureBytes+=png.length;
    if(textureBytes+geometryBytes>LIMIT-32-MAX_MATERIALS*8)throw Error("EQG textures exceed transfer budget.");
    records.push({material,kind:material.alphaTest>0?1:material.transparent?2:0,png});
  }
  return {bytes:join([new TextEncoder().encode("A3EQ"),words(1,records.length,nv,nt),...records.flatMap(r=>[words(r.kind,r.png.length),r.png]),...vertices,...faces]),triangles:nt};
}
