import {test} from "node:test";
import assert from "node:assert/strict";
import * as THREE from "three";
import {buildExportScene,serializeScene,encodeExport,exportFilename} from "../src/planetaryExport.ts";
const metadata={world:"earth",parent_tile:"earth/pz/L5/0/21",terrain_revision:"fixture",frame:"local-east-up-south",units:"metres",vertical_datum:"EGM2008",source_note:"fixture",scope:"complete",warnings:[]};
test("static export preserves world position and converts km to metres without mutating source",()=>{
  const group=new THREE.Group();group.position.set(1,2,3);
  const mesh=new THREE.Mesh(new THREE.PlaneGeometry(1,1),new THREE.MeshStandardMaterial({wireframe:true}));
  mesh.position.set(2,0,0);group.add(mesh);group.visible=false;
  const copy=buildExportScene([group],1000,metadata,false);
  try{
    assert.equal(copy.triangles,2);
    assert.deepEqual(copy.group.children[0].getWorldPosition(new THREE.Vector3()).toArray(),[3000,2000,3000]);
    assert.equal(copy.group.children[0].material.wireframe,false);
    assert.equal(mesh.material.wireframe,true);
    assert.equal(group.visible,false);
    assert.equal(copy.group.userData.publication,"not_published");
  }finally{copy.dispose();mesh.geometry.dispose();mesh.material.dispose();}
});
test("geometry formats expand instances and produce real OBJ and binary STL",async()=>{
  const mesh=new THREE.InstancedMesh(new THREE.PlaneGeometry(1,1),new THREE.MeshBasicMaterial(),2);
  mesh.setMatrixAt(0,new THREE.Matrix4());mesh.setMatrixAt(1,new THREE.Matrix4().makeTranslation(10,0,0));
  try{
    const obj=await serializeScene([mesh],1,metadata,"obj");
    const str=new TextDecoder().decode(obj.bytes);
    assert.equal(obj.triangles,4);assert.equal(str.split("\n").filter(l=>l.startsWith("f ")).length,4);
    const stl=await serializeScene([mesh],1,metadata,"stl");
    assert.equal(stl.bytes.length,84+4*50);assert.equal(new DataView(stl.bytes.buffer,stl.bytes.byteOffset).getUint32(80,true),4);
  }finally{mesh.dispose();mesh.geometry.dispose();mesh.material.dispose();}
});
test("filename sanitization and chunked base64 round trip",()=>{
  assert.equal(exportFilename("earth/pz/L5/0/21","terrain","glb"),"earth_pz_l5_0_21_terrain.glb");
  const raw=Uint8Array.from({length:50003},(_,i)=>i%251);
  assert.deepEqual(Buffer.from(encodeExport(raw),"base64"),Buffer.from(raw));
});
