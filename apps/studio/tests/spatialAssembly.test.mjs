import test from "node:test";
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import ts from "typescript";
import * as THREE from "three";

// Transpile this pure TS module with the installed TypeScript, no browser needed.
const source=await readFile(new URL("../src/spatialAssembly.ts",import.meta.url),"utf8");
const js=ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText.replace(/from ["']three["']/g, "from "+JSON.stringify(import.meta.resolve("three")));
const {findTopSurface,alignToSurface,minimumProjection}=await import("data:text/javascript;base64,"+Buffer.from(js).toString("base64"));
const near=(a,b)=>assert.ok(Math.abs(a-b)<1e-6,`${a} != ${b}`);
const box=(x,y,z)=>new THREE.Mesh(new THREE.BoxGeometry(x,y,z),new THREE.MeshBasicMaterial());
test("raycast uses actual host height and places a rotated attachment flush",()=>{
  const host=box(8,2,6);host.name="hull";host.position.y=3;
  const hit=findTopSurface(host,1,0);near(hit.point.y,4);near(hit.normal.y,1);
  const part=box(2,1,1);const q=new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0,0,1),Math.PI/4);
  alignToSurface(part,hit,q);
  near(minimumProjection(part,hit.point,hit.normal),0);
});
test("tilted host normal and positive clearance are respected",()=>{
  const host=box(8,2,6);host.rotation.z=.3;
  const hit=findTopSurface(host,0,0);
  near(hit.normal.x,-Math.sin(.3));near(hit.normal.y,Math.cos(.3));
  const part=box(1,.5,1);alignToSurface(part,hit,new THREE.Quaternion(),.2);
  near(minimumProjection(part,hit.point,hit.normal),.2);
  near(new THREE.Vector3(0,1,0).applyQuaternion(part.quaternion).dot(hit.normal),1);
});
test("off-host offset fails rather than inventing a mount",()=>{
  assert.throws(()=>findTopSurface(box(2,2,2),5,0),/No upward-facing surface/);
});
test("reflected attachment retains surface support",()=>{
  const host=box(4,1,4);const hit=findTopSurface(host,0,-1);
  const part=box(1,.5,1);part.scale.z=-1;
  alignToSurface(part,hit,new THREE.Quaternion());
  near(minimumProjection(part,hit.point,hit.normal),0);
});
