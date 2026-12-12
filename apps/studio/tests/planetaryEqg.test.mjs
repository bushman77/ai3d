import {test} from "node:test";
import assert from "node:assert/strict";
import * as THREE from "three";
import {buildEqgPacket,eqgCoordinates} from "../src/planetaryEqg.ts";

// Canvas is mocked for deterministic Node geometry tests. Browser texture
// conversion and actual WebView export are separate integration checks.
globalThis.document={createElement(name){
  assert.equal(name,"canvas");
  return {width:4,height:4,getContext(){return {
    fillRect(){},getImageData(){return {data:new Uint8ClampedArray(64).fill(255)};},putImageData(){}
  };},toBlob(cb){cb(new Blob([new Uint8Array([1,2,3,4])],{type:"image/png"}));}};
}};
function unpack(bytes){
  const v=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
  assert.equal(new TextDecoder().decode(bytes.subarray(0,4)),"A3EQ");
  const u=o=>v.getUint32(o,true),f=o=>v.getFloat32(o,true);
  assert.equal(u(4),1);
  const nm=u(8),nv=u(12),nt=u(16);let offset=20;
  const kinds=[];
  for(let i=0;i<nm;i++){kinds.push(u(offset));offset+=8+u(offset+4);}
  const verts=Array.from({length:nv},(_,i)=>Array.from({length:8},(_,k)=>f(offset+i*32+k*4)));
  offset+=nv*32;
  const faces=Array.from({length:nt},(_,i)=>Array.from({length:5},(_,k)=>u(offset+i*20+k*4)));
  assert.equal(offset+nt*20,bytes.length);
  return {nm,nv,nt,kinds,verts,faces};
}
test("coordinate conversion uses right handed east north up metre frame",()=>{
  assert.deepEqual(eqgCoordinates(new THREE.Vector3(1,2,3)),[1,-3,2]);
});
test("multiple material groups preserve indexed triangles and world transforms",async()=>{
  const g=new THREE.PlaneGeometry(2,2);
  g.clearGroups();g.addGroup(0,3,0);g.addGroup(3,3,1);
  const a=new THREE.MeshStandardMaterial(),b=new THREE.MeshStandardMaterial({alphaTest:.3});
  const mesh=new THREE.Mesh(g,[a,b]);mesh.position.set(2,3,4);
  const raw=await buildEqgPacket([mesh],1000),p=unpack(raw.bytes);
  assert.equal(raw.triangles,2);assert.equal(p.nm,2);assert.deepEqual(p.kinds,[0,1]);
  assert.deepEqual(p.faces.map(t=>t[3]),[0,1]);
  assert.deepEqual(p.faces.map(t=>t[4]),[65536,65537]);
  assert.ok(p.verts.every(v=>v[1]===-4000));
  assert.ok(p.verts.some(v=>v[0]===1000&&v[2]===2000));
  g.dispose();a.dispose();b.dispose();
});
test("double-sided vegetation expands instances with opposite face winding",async()=>{
  const g=new THREE.PlaneGeometry(1,1),m=new THREE.MeshBasicMaterial({side:THREE.DoubleSide,alphaTest:.28});
  const mesh=new THREE.InstancedMesh(g,m,2);
  mesh.setMatrixAt(0,new THREE.Matrix4());mesh.setMatrixAt(1,new THREE.Matrix4().makeTranslation(10,0,0));
  const p=unpack((await buildEqgPacket([mesh],1)).bytes);
  assert.equal(p.nt,8);assert.equal(p.nm,1);assert.ok(p.faces.every(t=>t[4]===65537));
  assert.ok(p.verts.some(v=>v[0]>9));
  const first=p.faces[0],back=p.faces[2];
  assert.deepEqual(back.slice(0,3),[first[0]+4,first[2]+4,first[1]+4]);
  mesh.dispose();g.dispose();m.dispose();
});
