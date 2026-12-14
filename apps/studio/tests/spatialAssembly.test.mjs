import test from "node:test";
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import ts from "typescript";
import * as THREE from "three";

// Transpile this pure TS module with the installed TypeScript, no browser needed.
const source=await readFile(new URL("../src/spatialAssembly.ts",import.meta.url),"utf8");
const js=ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText.replace(/from ["']three["']/g, "from "+JSON.stringify(import.meta.resolve("three")));
const {findTopSurface,alignToSurface,minimumProjection,nearbyMountOffsets,footprintsConflict}=await import("data:text/javascript;base64,"+Buffer.from(js).toString("base64"));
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

const orientationSource=await readFile(new URL("../src/assetOrientation.ts",import.meta.url),"utf8");
const orientationJs=ts.transpileModule(orientationSource,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText.replace(/from ["']three["']/g,"from "+JSON.stringify(import.meta.resolve("three")));
const {analyzeOrientation,mountingCorrection}=await import("data:text/javascript;base64,"+Buffer.from(orientationJs).toString("base64"));
test("thin symmetric plate remains ambiguous rather than inventing a base",()=>{
  const o=analyzeOrientation(box(.2,3,3));
  assert.equal(o.shape,"flat");assert.equal(o.thin_axis,0);assert.equal(o.mounting_up,null);
  assert.equal(mountingCorrection(o,[0,0,0]).mode,"source_axes");
});
test("dominant base of a sideways tapered plate gives a signed mounting axis",()=>{
  const part=new THREE.Mesh(new THREE.CylinderGeometry(.5,1,.2,32),new THREE.MeshBasicMaterial());
  part.rotation.z=-Math.PI/2;
  const o=analyzeOrientation(part);
  assert.equal(o.confidence,"heuristic");assert.deepEqual(o.mounting_up,[1,0,0]);
  const {correction,mode}=mountingCorrection(o,[0,0,0]);assert.equal(mode,"heuristic_base");
  near(new THREE.Vector3(1,0,0).applyQuaternion(correction).y,1);
  const hit=findTopSurface(box(5,1,5),0,0);
  // Parent wrapper mirrors the generator's normalized imported model structure.
  const wrapper=new THREE.Group();wrapper.add(part);
  alignToSurface(wrapper,hit,correction);near(minimumProjection(wrapper,hit.point,hit.normal),0);
});
test("existing explicit rotations bypass heuristic correction",()=>{
  const part=new THREE.Mesh(new THREE.CylinderGeometry(.5,1,.2,32),new THREE.MeshBasicMaterial());part.rotation.z=-Math.PI/2;
  const {correction,mode}=mountingCorrection(analyzeOrientation(part),[0,30,0]);
  assert.equal(mode,"explicit_rotation");near(correction.w,1);
});
test("compact shapes and zero thickness surfaces do not invent a signed mounting axis",()=>{
  assert.equal(analyzeOrientation(box(1,1,1)).mounting_up,null);
  const plane=new THREE.Mesh(new THREE.PlaneGeometry(2,2),new THREE.MeshBasicMaterial());
  assert.equal(analyzeOrientation(plane).mounting_up,null);
});

const collisionSource=await readFile(new URL("../src/spatialCollision.ts",import.meta.url),"utf8");
const collisionJs=ts.transpileModule(collisionSource,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText.replace(/from ["']three["']/g,"from "+JSON.stringify(import.meta.resolve("three")));
const {inspectInterference}=await import("data:text/javascript;base64,"+Buffer.from(collisionJs).toString("base64"));
function checkPair(host,part,clearance=0){
  host.name="host";part.name="attachment";
  return inspectInterference([host],[{object:part,host:"host",source:"test",clearance}]);
}
test("flush box contact does not become a penetration warning",()=>{
  const host=box(4,1,4),part=box(1,1,1);part.position.y=1;
  assert.equal(checkPair(host,part).findings.length,0);
});
test("transverse triangle crossing is detected",()=>{
  const host=box(3,1,3),part=box(1.2,1.2,1.2);part.position.set(.17,.4,.13);part.rotation.set(.21,.37,.18);
  const r=checkPair(host,part);assert.equal(r.crossings,1);assert.equal(r.findings[0].kind,"surface_crossing");
});
test("OPT-005A: a fully enclosed mesh is classified as containment, not unresolved",()=>{
  const r=checkPair(box(4,4,4),box(1,1,1));
  assert.equal(r.crossings,0);
  assert.equal(r.unresolved,0);
  assert.equal(r.confirmed,1);
  assert.equal(r.findings[0].kind,"containment");
  assert.equal(r.findings[0].confirmed,true);
  assert.equal(r.findings[0].relation,"attachment_host");
});
test("OPT-005A: coplanar overlapping faces are reported as coplanar, not a crossing",()=>{
  const host=box(2,.01,2),part=box(2,.01,2);part.position.x=1;
  const r=checkPair(host,part);
  assert.equal(r.crossings,0);
  assert.equal(r.findings[0].kind,"coplanar");
  assert.equal(r.findings[0].confirmed,true);
});
// Parallel open sheets overlap in bounds but their surfaces never cross, which
// is the shape of a real benign near-miss between unrelated parts.
const sheets=(...heights)=>{
  const group=new THREE.Group();
  for(const y of heights){
    const sheet=new THREE.Mesh(new THREE.PlaneGeometry(2,2),new THREE.MeshBasicMaterial());
    sheet.rotation.x=-Math.PI/2;sheet.position.y=y;group.add(sheet);
  }
  group.updateMatrixWorld(true);return group;
};
test("OPT-005A: slight overlap with an unrelated structure is benign proximity",()=>{
  const host=box(8,1,8);host.name="host";
  const unrelated=sheets(.45,1.35);unrelated.name="unrelated";unrelated.position.x=1.99;
  const part=sheets(0,.9);part.name="attachment";
  const r=inspectInterference([host,unrelated],[{object:part,host:"host",source:"test",clearance:0}]);
  const finding=r.findings.find(f=>f.other==="unrelated");
  assert.ok(finding,"expected a finding against the unrelated structure");
  assert.equal(finding.kind,"benign_proximity");
  assert.equal(finding.relation,"attachment_structure");
  assert.equal(finding.confirmed,false);
  assert.ok(finding.overlap_fraction<=0.02);
});
test("OPT-005A: the same overlap at the intended host is mounting contact",()=>{
  const host=sheets(.45,1.35);host.name="host";host.position.x=1.99;
  const part=sheets(0,.9);part.name="attachment";
  const r=inspectInterference([host],[{object:part,host:"host",source:"test",clearance:0}]);
  assert.equal(r.findings[0].kind,"mounting_contact");
  assert.equal(r.findings[0].relation,"attachment_host");
  assert.equal(r.benign,1);
});
test("OPT-005A: attachment-to-attachment interference is distinguished from structure",()=>{
  const host=box(8,1,8);host.name="host";
  const a=box(1.2,1.2,1.2);a.name="attach-a";a.position.set(.17,.9,.13);a.rotation.set(.21,.37,.18);
  const b=box(1.2,1.2,1.2);b.name="attach-b";b.position.set(.6,1.1,.2);b.rotation.set(.1,.2,.3);
  const r=inspectInterference([host],[
    {object:a,host:"host",source:"test",clearance:0},
    {object:b,host:"host",source:"test",clearance:0},
  ]);
  const pair=r.findings.find(f=>f.other==="attach-b"||f.other==="attach-a");
  assert.ok(pair,"expected an attachment-to-attachment finding");
  assert.equal(pair.relation,"attachment_attachment");
});
test("OPT-005A: a crossing at the intended host is still confirmed, not excused",()=>{
  const host=box(3,1,3),part=box(1.2,1.2,1.2);part.position.set(.17,.4,.13);part.rotation.set(.21,.37,.18);
  const r=checkPair(host,part);
  assert.equal(r.findings[0].kind,"surface_crossing");
  assert.equal(r.findings[0].confirmed,true);
  assert.equal(r.findings[0].relation,"attachment_host");
  assert.match(r.findings[0].detail,/does not account for penetration/);
});
test("separated meshes produce no finding",()=>{
  const part=box(1,1,1);part.position.x=10;
  assert.equal(checkPair(box(2,2,2),part).findings.length,0);
});
test("negative clearance is explicitly reported",()=>{
  const part=box(1,1,1);part.position.x=10;
  assert.equal(checkPair(box(2,2,2),part,-.1).findings[0].kind,"negative_clearance");
});
test("attachment pairs are checked once",()=>{
  const a=box(1,1,1),b=box(1,1,1);a.name="a";b.name="b";b.position.set(.2,.2,.2);
  const r=inspectInterference([],[{object:a,host:"",source:"a",clearance:0},{object:b,host:"",source:"b",clearance:0}]);
  assert.equal(r.checked_pairs,1);assert.equal(r.bounds_candidates,1);
});

const budgetSource=await readFile(new URL("../src/assemblyBudget.ts",import.meta.url),"utf8");
const budgetJs=ts.transpileModule(budgetSource,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText.replace(/from ["']three["']/g,"from "+JSON.stringify(import.meta.resolve("three")));
const {measureAssemblyCost,evaluateBudget,enforceBudget,defaultBudget}=await import("data:text/javascript;base64,"+Buffer.from(budgetJs).toString("base64"));
test("assembly counts replicated triangles but shared materials and textures once",()=>{
  const mesh=box(1,1,1),root=new THREE.Group();
  const tex=new THREE.Texture({width:256,height:256});tex.generateMipmaps=false;mesh.material.map=tex;
  root.add(mesh,mesh.clone(),mesh.clone());
  const cost=measureAssemblyCost(root);assert.equal(cost.triangles,36);assert.equal(cost.meshes,3);assert.equal(cost.materials,1);assert.equal(cost.textures,1);near(cost.texture_mib,.25);
});
test("instanced meshes contribute per-instance triangles",()=>{
  const root=new THREE.InstancedMesh(new THREE.BoxGeometry(),new THREE.MeshBasicMaterial(),5);
  assert.equal(measureAssemblyCost(root).triangles,60);
});
test("strict budgets reject overages; warn mode preserves preview",()=>{
  const cost=measureAssemblyCost(box(1,1,1));
  assert.doesNotThrow(()=>enforceBudget(evaluateBudget(cost,{...defaultBudget,triangles:1})));
  assert.throws(()=>enforceBudget(evaluateBudget(cost,{...defaultBudget,triangles:1,mode:"strict"})),/strict performance budget/);
});
test("unknown texture dimensions prevent strict verification",()=>{
  const mesh=box(1,1,1);mesh.material.map=new THREE.Texture();
  const cost=measureAssemblyCost(mesh);assert.equal(cost.unknown_textures,1);
  assert.throws(()=>enforceBudget(evaluateBudget(cost,{...defaultBudget,mode:"strict"})),/unknown/);
});

const editorSource=await readFile(new URL("../src/placementEditor.ts",import.meta.url),"utf8");
const editorJs=ts.transpileModule(editorSource,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText.replace(/from ["']three["']/g,"from "+JSON.stringify(import.meta.resolve("three")));
const {applyPlacementGesture}=await import("data:text/javascript;base64,"+Buffer.from(editorJs).toString("base64"));
const placement={anchor:"engine_top",offset:[0,0,0],rotation_deg:[0,0,0],size_fraction:.1,mirror:false};
const gesture={mode:"translate",translation:[.12,.2,.1],quaternion:[0,0,0,1],scale:[1,1,1]};
test("viewport translation maps to normalized design offsets",()=>{
  const p=applyPlacementGesture(placement,gesture,[12,2,10],[0,1,0]);assert.deepEqual(p.offset,[.01,.1,.01]);assert.deepEqual(placement.offset,[0,0,0]);
});
test("scale gesture remains uniform and bounded",()=>{
  const p=applyPlacementGesture(placement,{...gesture,mode:"scale",scale:[1.2,1,1]},[12,2,10],[0,1,0]);near(p.size_fraction,.12);
  assert.throws(()=>applyPlacementGesture(placement,{...gesture,mode:"scale",scale:[3,3,3]},[12,2,10],[0,1,0]),/outside supported/);
});
test("rotation is converted into mount-local Euler angles",()=>{
  const normal=new THREE.Vector3(.3,1,0).normalize();
  const alignment=new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0,1,0),normal);
  const q=alignment.multiply(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0,1,0),Math.PI/6));
  const p=applyPlacementGesture(placement,{...gesture,mode:"rotate",quaternion:q.toArray()},[12,2,10],normal.toArray());
  near(p.rotation_deg[1],30);
});

test("mount candidates are bounded, deterministic and nearest-first",()=>{
  const offsets=nearbyMountOffsets(.03,-.07);
  assert.deepEqual(offsets[0],[.03,-.07]);assert.ok(offsets.length<=50);
  for(const [x,z] of offsets){assert.ok(Math.abs(x)<=.15&&Math.abs(z)<=.15);}
  assert.deepEqual(offsets,nearbyMountOffsets(.03,-.07));
});
test("horizontal footprint rejects stacked and contained details",()=>{
  const a=new THREE.Box3(new THREE.Vector3(-1,0,-1),new THREE.Vector3(1,1,1));
  const stacked=new THREE.Box3(new THREE.Vector3(-.5,3,-.5),new THREE.Vector3(.5,4,.5));
  const separate=new THREE.Box3(new THREE.Vector3(1.2,0,-1),new THREE.Vector3(2,1,1));
  assert.equal(footprintsConflict(a,stacked,.01),true);
  assert.equal(footprintsConflict(a,separate,.01),false);
  assert.equal(footprintsConflict(a,separate,.25),true);
});

const resourceSource=await readFile(new URL("../src/assemblyResources.ts",import.meta.url),"utf8");
const resourceJs=ts.transpileModule(resourceSource,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText.replace(/from ["']three["']/g,"from "+JSON.stringify(import.meta.resolve("three")));
const {deduplicateAssemblyResources,identifyTextureSource,imageFingerprint,inspectTextureIdentities,textureInventoryFingerprint,textureProfileStatus}=await import("data:text/javascript;base64,"+Buffer.from(resourceJs).toString("base64"));
const tex=()=>new THREE.Texture({width:256,height:256});
const pbr=t=>new THREE.MeshStandardMaterial({map:t,roughness:.6});
const pair=(a,b)=>new THREE.Group().add(new THREE.Mesh(new THREE.BoxGeometry(),a),new THREE.Mesh(new THREE.BoxGeometry(),b));
test("OPT-001 merges independent textures and PBR materials with verified identical image and state",()=>{
  const a=tex(),b=tex();identifyTextureSource(a,"same");identifyTextureSource(b,"same");
  const root=pair(pbr(a),pbr(b)),before=measureAssemblyCost(root);
  assert.deepEqual(deduplicateAssemblyResources(root),{materials_removed:1,textures_removed:1});
  const after=measureAssemblyCost(root);
  assert.equal(after.triangles,before.triangles);assert.equal(after.meshes,before.meshes);
  assert.equal(after.materials,1);assert.equal(after.textures,1);near(after.texture_mib,before.texture_mib/2);
  assert.equal(root.children[0].material,root.children[1].material);
  assert.deepEqual(deduplicateAssemblyResources(root),{materials_removed:0,textures_removed:0});
});
test("OPT-001 never deduplicates unverified independent images by dimensions or name",()=>{
  const a=tex(),b=tex();a.name=b.name="same";
  const root=pair(pbr(a),pbr(b));
  assert.equal(deduplicateAssemblyResources(root).textures_removed,0);
  assert.equal(measureAssemblyCost(root).materials,2);
});
test("OPT-001 preserves sampler, color space, UV and material distinctions",()=>{
  for(const change of [t=>t.wrapS=THREE.RepeatWrapping,t=>t.colorSpace=THREE.SRGBColorSpace,t=>t.offset.x=.1,t=>t.channel=1,t=>t.flipY=false]){
    const a=tex(),b=tex();identifyTextureSource(a,"same");identifyTextureSource(b,"same");change(b);
    assert.equal(deduplicateAssemblyResources(pair(pbr(a),pbr(b))).textures_removed,0);
  }
  const a=tex(),b=a.clone(),m=pbr(a),n=pbr(b);n.roughness=.8;
  const root=pair(m,n);assert.deepEqual(deduplicateAssemblyResources(root),{materials_removed:0,textures_removed:1});
  assert.equal(n.roughness,.8);assert.equal(n.map,a);
});
test("OPT-001 preserves custom metadata and ordered material slots",()=>{
  const a=pbr(null),b=pbr(null),c=pbr(null);c.userData={role:"special"};
  const root=new THREE.Group().add(new THREE.Mesh(new THREE.BoxGeometry(),[a,c,b]));
  assert.equal(deduplicateAssemblyResources(root).materials_removed,1);
  assert.deepEqual(root.children[0].material,[a,c,a]);
});
test("OPT-001 does not dispose a retained texture or material",()=>{
  const a=tex(),b=a.clone(),m=pbr(a),n=pbr(b);let kept=0,dropped=0;
  a.addEventListener("dispose",()=>kept++);m.addEventListener("dispose",()=>kept++);
  // Listener-bearing resources are conservatively excluded from interning.
  const root=pair(m,n);deduplicateAssemblyResources(root);assert.equal(kept,0);
  assert.equal(root.children[0].material,m);
});
test("OPT-001 fingerprints encoded content, not filename",async()=>{
  const a=await imageFingerprint(new Uint8Array([1,2,3]).buffer,"image/png");
  const b=await imageFingerprint(new Uint8Array([1,2,3]).buffer,"image/png");
  const c=await imageFingerprint(new Uint8Array([1,2,4]).buffer,"image/png");
  assert.ok(a);assert.equal(a,b);assert.notEqual(a,c);
});

test("OPT-001 compares environment Euler angles and rotation order",()=>{
  const a=pbr(null),b=pbr(null);a.envMapRotation.set(.2,.3,.4,"ZYX");b.envMapRotation.copy(a.envMapRotation);
  assert.equal(deduplicateAssemblyResources(pair(a,b)).materials_removed,1);
  const c=pbr(null),d=pbr(null);d.envMapRotation.y=.5;
  assert.equal(deduplicateAssemblyResources(pair(c,d)).materials_removed,0);
  const e=pbr(null),f=pbr(null);f.envMapRotation.order="ZYX";
  assert.equal(deduplicateAssemblyResources(pair(e,f)).materials_removed,0);
});
test("OPT-001 compares physical material iridescence ranges",()=>{
  const make=()=>new THREE.MeshPhysicalMaterial({iridescence:1});
  assert.equal(deduplicateAssemblyResources(pair(make(),make())).materials_removed,1);
  const a=make(),b=make();b.iridescenceThicknessRange=[100,500];
  assert.equal(deduplicateAssemblyResources(pair(a,b)).materials_removed,0);
});
test("OPT-001 preserves custom shader hooks and incompatible clipping planes",()=>{
  const a=pbr(null),b=pbr(null);b.onBeforeCompile=()=>{};
  assert.equal(deduplicateAssemblyResources(pair(a,b)).materials_removed,0);
  const c=pbr(null),d=pbr(null);d.clippingPlanes=[new THREE.Plane(new THREE.Vector3(1,0,0),0)];
  assert.equal(deduplicateAssemblyResources(pair(c,d)).materials_removed,0);
});

const optimizerSource=await readFile(new URL("../src/textureOptimizer.ts",import.meta.url),"utf8");
const optimizerJs=ts.transpileModule(optimizerSource,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText.replace(/from ["']three["']/g,"from "+JSON.stringify(import.meta.resolve("three")));
const {planTextureResizes,inventoryTexturePlan,applyTexturePlan}=await import("data:text/javascript;base64,"+Buffer.from(optimizerJs).toString("base64"));
const textureEntry=(id,opts={})=>({id,name:"texture "+id,maps:["map"],hosts:["detail_sensor"],width:2048,height:1024,mips:true,resizable:true,primary:false,unknown:false,...opts});
test("OPT-002 keeps aspect ratio, prioritizes primary surfaces, never upscales",()=>{
  const plan=planTextureResizes([textureEntry(0,{primary:true}),textureEntry(1),textureEntry(2,{width:64,height:32})],128);
  assert.deepEqual(plan.entries.map(r=>[r.targetWidth,r.targetHeight]),[[1024,512],[512,256],[64,32]]);
  assert.equal(plan.changed,2);assert.ok(plan.afterMiB<plan.beforeMiB);
});
test("OPT-002 reduces details before primary surfaces and respects budget",()=>{
  const entries=[textureEntry(0,{primary:true,width:1024,height:1024}),textureEntry(1,{width:512,height:512})];
  const plan=planTextureResizes(entries,6);
  assert.equal(plan.entries[0].targetWidth,1024);assert.ok(plan.entries[1].targetWidth<512);assert.ok(plan.afterMiB<=6);
  assert.deepEqual(plan,planTextureResizes(entries,6));
});
test("OPT-002 keeps unsupported and unknown textures and reports impossible budget",()=>{
  const entries=[textureEntry(0,{resizable:false}),textureEntry(1,{unknown:true,resizable:false,width:0,height:0}),textureEntry(2)];
  const plan=planTextureResizes(entries,.01);
  assert.equal(plan.unknown,1);assert.equal(plan.entries[0].targetWidth,2048);assert.equal(plan.entries[2].targetWidth,128);
  assert.ok(plan.afterMiB>plan.targetMiB);
  assert.throws(()=>planTextureResizes(entries,0),/Invalid texture/);
});
test("OPT-002 shared textures retain highest priority and map usage",()=>{
  const t=new THREE.Texture({width:1024,height:512});
  const core=new THREE.Mesh(new THREE.BoxGeometry(),new THREE.MeshStandardMaterial({map:t}));core.name="hull";
  const detail=new THREE.Mesh(new THREE.BoxGeometry(),new THREE.MeshStandardMaterial({normalMap:t}));detail.name="detail_sensor";
  const root=new THREE.Group().add(core,detail);
  const plan=inventoryTexturePlan(root,128);
  assert.equal(plan.entries.length,1);assert.equal(plan.entries[0].primary,true);
  assert.deepEqual(plan.entries[0].maps,["map","normalMap"]);assert.equal(plan.changed,0);
  assert.throws(()=>applyTexturePlan(root,{...plan,changed:1}),/inventory or budget changed/);
});
test("OPT-002 RGBA8 mip estimate matches assembly accounting",()=>{
  const t=new THREE.Texture({width:257,height:129});const root=pair(pbr(t),pbr(t));
  near(inventoryTexturePlan(root,128).beforeMiB,measureAssemblyCost(root).texture_mib);
});

test("OPT-003A reports exact equal fingerprints and compatible state",()=>{
  const a=tex(),b=tex();a.name="trim";b.name="other label";identifyTextureSource(a,"image/png:same");identifyTextureSource(b,"image/png:same");
  const root=pair(pbr(a),pbr(b)),report=inspectTextureIdentities(root);
  assert.equal(report.fingerprinted,2);assert.equal(report.candidatePairs,1);assert.equal(report.mergeablePairs,1);
  assert.deepEqual(report.pairs[0],{a:1,b:2,image:"same",stateDifferences:[],blocked:[],mergeable:true});
  assert.equal(measureAssemblyCost(root).textures,2);
  assert.equal(deduplicateAssemblyResources(root).textures_removed,1);
});
test("OPT-003A separates same-name distinct encoded images from missing fingerprints",()=>{
  const a=tex(),b=tex(),c=tex();a.name=b.name=c.name="trim";
  identifyTextureSource(a,"image/png:a");identifyTextureSource(b,"image/png:b");
  const root=pair(pbr(a),pbr(b));root.add(new THREE.Mesh(new THREE.BoxGeometry(),pbr(c)));
  const r=inspectTextureIdentities(root);
  assert.equal(r.distinctNames,1);assert.equal(r.fingerprinted,2);assert.equal(r.candidatePairs,3);
  assert.deepEqual(r.pairs.map(p=>p.image),["different","unverified","unverified"]);
  assert.equal(r.mergeablePairs,0);
});
test("OPT-003A identifies incompatible sampler, UV, colour space and metadata",()=>{
  const a=tex(),b=a.clone();b.wrapS=THREE.RepeatWrapping;b.offset.x=.5;b.colorSpace=THREE.SRGBColorSpace;b.userData={role:"custom"};
  const r=inspectTextureIdentities(pair(pbr(a),pbr(b)));
  assert.equal(r.pairs[0].image,"same");
  for(const field of ["wrapS","offset","colorSpace"])assert.ok(r.pairs[0].stateDifferences.includes(field),field);
  assert.ok(r.pairs[0].blocked.includes("userData"));assert.equal(r.mergeablePairs,0);
});
test("OPT-003A distinguishes shared source from independent unknown images",()=>{
  const a=tex(),b=a.clone();a.name=b.name="trim";
  const r=inspectTextureIdentities(pair(pbr(a),pbr(b)));
  assert.equal(r.fingerprinted,0);assert.equal(r.entries[0].sourceGroup,r.entries[1].sourceGroup);
  assert.equal(r.mergeablePairs,1);
});
test("OPT-003A names the exact unsupported enumerable property",()=>{
  const a=tex(),b=a.clone();b.customState={nested:{x:1}};
  const r=inspectTextureIdentities(pair(pbr(a),pbr(b)));
  assert.ok(r.pairs[0].blocked.includes("customState"));assert.equal(r.mergeablePairs,0);
});

test("OPT-003B merges identical imported images with matching glTF MIME metadata",()=>{
  const a=tex(),b=tex();
  a.userData={mimeType:"image/png"};b.userData={mimeType:"image/png"};
  identifyTextureSource(a,"image/png:same");identifyTextureSource(b,"image/png:same");
  const root=pair(pbr(a),pbr(b));
  assert.equal(inspectTextureIdentities(root).mergeablePairs,1);
  assert.deepEqual(deduplicateAssemblyResources(root),{materials_removed:1,textures_removed:1});
  assert.deepEqual(root.children[0].material.map.userData,{mimeType:"image/png"});
});
test("OPT-003B preserves mismatched MIME metadata and unknown extras",()=>{
  for(const metadata of [{mimeType:"image/jpeg"},{mimeType:"image/png",role:"custom"},{mimeType:"image/png",extras:{value:1}},{mimeType:"application/octet-stream"},{}]){
    const a=tex(),b=tex();
    a.userData={mimeType:"image/png"};b.userData=metadata;
    identifyTextureSource(a,"same");identifyTextureSource(b,"same");
    const root=pair(pbr(a),pbr(b));
    assert.equal(inspectTextureIdentities(root).mergeablePairs,0);
    assert.equal(deduplicateAssemblyResources(root).textures_removed,0);
  }
});
test("OPT-003B does not relax image identity or sampler checks",()=>{
  for(const sameImage of [true,false]){
    const a=tex(),b=tex();a.userData=b.userData={mimeType:"image/png"};
    a.name=b.name="trim";
    identifyTextureSource(a,"image/png:a");identifyTextureSource(b,sameImage?"image/png:a":"image/png:b");
    if(sameImage)b.offset.x=.25;
    const root=pair(pbr(a),pbr(b));
    assert.equal(inspectTextureIdentities(root).mergeablePairs,0);
    assert.equal(deduplicateAssemblyResources(root).textures_removed,0);
  }
});
test("OPT-003B consolidates three compatible source objects to one, not by pair count",()=>{
  const root=new THREE.Group();
  for(let i=0;i<3;i++){
    const a=tex();a.userData={mimeType:"image/png"};identifyTextureSource(a,"same");
    root.add(new THREE.Mesh(new THREE.BoxGeometry(),pbr(a)));
  }
  assert.equal(inspectTextureIdentities(root).mergeablePairs,3);
  assert.equal(deduplicateAssemblyResources(root).textures_removed,2);
  assert.equal(measureAssemblyCost(root).textures,1);
});
test("OPT-003B keeps material metadata and reports unknown texture metadata keys",()=>{
  const a=pbr(null),b=pbr(null);a.userData=b.userData={mimeType:"image/png"};
  assert.equal(deduplicateAssemblyResources(pair(a,b)).materials_removed,0);
  const x=tex(),y=x.clone();y.userData={mimeType:"image/png",custom:"keep"};
  const r=inspectTextureIdentities(pair(pbr(x),pbr(y)));
  assert.ok(r.pairs[0].blocked.includes("userData.custom"));assert.equal(r.mergeablePairs,0);
});

test("OPT-004 profile signature is stable across equivalent reload and placement-only edits",async()=>{
  const make=()=>{const t=tex();t.userData={mimeType:"image/png"};identifyTextureSource(t,"image/png:stable");return pair(pbr(t),pbr(t));};
  const a=make(),b=make();b.children[0].position.set(1,2,3);
  const plan={targetMiB:128,entries:[{targetWidth:256,targetHeight:256}]};
  const signature=await textureInventoryFingerprint(a,plan);
  assert.match(signature,/^[a-f0-9]{64}$/);
  assert.equal(signature,await textureInventoryFingerprint(b,plan));
  assert.notEqual(signature,await textureInventoryFingerprint(b,{...plan,targetMiB:64}));
});
test("OPT-004 signature changes with encoded content and sampler state",async()=>{
  const t=tex();identifyTextureSource(t,"image/png:a");const root=pair(pbr(t),pbr(t));
  const initial=await textureInventoryFingerprint(root,{targetMiB:128});
  identifyTextureSource(t,"image/png:b");const changed=await textureInventoryFingerprint(root,{targetMiB:128});
  assert.notEqual(initial,changed);
  t.offset.x=.5;assert.notEqual(changed,await textureInventoryFingerprint(root,{targetMiB:128}));
});
test("OPT-004 persistent approval fails closed on unidentified or unsupported textures",async()=>{
  const t=tex();const root=pair(pbr(t),pbr(t));
  assert.equal(await textureInventoryFingerprint(root,{}),undefined);
  identifyTextureSource(t,"image/png:a");t.userData={custom:true};
  assert.equal(await textureInventoryFingerprint(root,{}),undefined);
});
test("OPT-004 source and exported resource limits can be evaluated independently",()=>{
  const source={triangles:12036,meshes:58,materials:15,textures:13,texture_mib:256.34,unknown_textures:0};
  const runtime={...source,texture_mib:17.33};
  const authoring=evaluateBudget(source,{...defaultBudget,mode:"warn"});
  const exported=evaluateBudget(runtime,{...defaultBudget,mode:"strict"});
  assert.equal(authoring.violations.length,1);assert.equal(exported.violations.length,0);
  assert.doesNotThrow(()=>enforceBudget(exported));
  assert.throws(()=>enforceBudget(evaluateBudget(source,{...defaultBudget,mode:"strict"})),/strict performance budget/);
});

test("OPT-004 persistent profile approval survives JSON storage and exact inventory reload",async()=>{
  const make=()=>{const t=tex();t.userData={mimeType:"image/png"};identifyTextureSource(t,"image/png:stable");return pair(pbr(t),pbr(t));};
  const plan={targetMiB:128,entries:[{targetWidth:256,targetHeight:256}]};
  const signature=await textureInventoryFingerprint(make(),plan);
  const saved=JSON.parse(JSON.stringify({version:1,inventory_sha256:signature}));
  const edited=make();edited.children[0].position.set(2,3,4);
  assert.equal(textureProfileStatus(saved,await textureInventoryFingerprint(edited,plan)),"matched");
  assert.equal(textureProfileStatus(saved,await textureInventoryFingerprint(edited,{...plan,targetMiB:64})),"stale");
  assert.equal(textureProfileStatus({...saved,version:2},signature),"stale");
  assert.equal(textureProfileStatus(saved,undefined),"stale");
  assert.equal(textureProfileStatus(null,signature),"none");
});

// --- OPT-005C: deterministic correction proposals -------------------------
const correctionSource=await readFile(new URL("../src/interferenceCorrection.ts",import.meta.url),"utf8");
const correctionJs=ts.transpileModule(correctionSource,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText;
const {correctionCandidates,solveInterference,solveInterferenceAsync,componentIndexFromName,placementDeviation,defaultCorrectionLimits}=
  await import("data:text/javascript;base64,"+Buffer.from(correctionJs).toString("base64"));

const mount=(patch={})=>({anchor:"hull_top",offset:[0,.01,0],rotation_deg:[0,0,0],size_fraction:.08,mirror:true,...patch});
const cFinding={component:"detail_cabling_3_1",other:"cockpit_canopy",kind:"surface_crossing",relation:"attachment_structure"};
const cClear={valid:true,confirmed:0,unresolved:0,contact:true};
const cCrossing={valid:true,confirmed:1,unresolved:0,contact:true};

test("OPT-005C: candidates slide before lifting, rotating or remounting",()=>{
  const kinds=[...new Set(correctionCandidates(mount()).map(c=>c.kind))];
  assert.deepEqual(kinds,["offset","clearance","rotation","anchor"]);
});
test("OPT-005C: candidates never change size or mirror",()=>{
  const base=mount();
  for(const c of correctionCandidates(base)){
    assert.equal(c.placement.size_fraction,base.size_fraction);
    assert.equal(c.placement.mirror,base.mirror);
  }
});
test("OPT-005C: nothing confirmed means nothing to propose",()=>{
  assert.equal(solveInterference(cFinding,mount(),cClear,()=>cClear),null);
});
test("OPT-005C: the smallest offset that clears the crossing wins",()=>{
  const seen=[];
  const proposal=solveInterference(cFinding,mount(),cCrossing,p=>{
    seen.push(p.offset[0]+","+p.offset[2]);
    return Math.hypot(p.offset[0],p.offset[2])>=.05?cClear:cCrossing;
  });
  assert.ok(proposal,"expected a proposal");
  assert.equal(proposal.kind,"offset");
  assert.equal(proposal.resolved,true);
  assert.equal(proposal.after.confirmed,0);
  assert.ok(proposal.deviation<=.0501,"took a bigger step than needed: "+proposal.deviation);
  assert.match(proposal.reason,/Clears the confirmed surface crossing/);
});
test("OPT-005C: a correction that floats the part off its host is refused",()=>{
  // Every candidate clears the crossing but loses intended mounting contact.
  const proposal=solveInterference(cFinding,mount(),cCrossing,
    ()=>({valid:true,confirmed:0,unresolved:0,contact:false}));
  assert.equal(proposal,null);
});
test("OPT-005C: contact is not demanded when it was absent to begin with",()=>{
  const before={valid:true,confirmed:1,unresolved:0,contact:false};
  const proposal=solveInterference(cFinding,mount(),before,
    ()=>({valid:true,confirmed:0,unresolved:0,contact:false}));
  assert.ok(proposal);
  assert.equal(proposal.resolved,true);
});
test("OPT-005C: a correction that introduces new ambiguity is refused",()=>{
  const proposal=solveInterference(cFinding,mount(),cCrossing,
    ()=>({valid:true,confirmed:0,unresolved:3,contact:true}));
  assert.equal(proposal,null);
});
test("OPT-005C: an invalid surface hit is refused, not proposed",()=>{
  const proposal=solveInterference(cFinding,mount(),cCrossing,
    ()=>({valid:false,confirmed:0,unresolved:0,contact:true}));
  assert.equal(proposal,null);
});
test("OPT-005C: a thrown evaluation is treated as a failed candidate",()=>{
  const proposal=solveInterference(cFinding,mount(),cCrossing,()=>{throw Error("no upward surface");});
  assert.equal(proposal,null);
});
test("OPT-005C: a partial improvement is reported as unresolved, not as a fix",()=>{
  const before={valid:true,confirmed:2,unresolved:1,contact:true};
  const proposal=solveInterference(cFinding,mount(),before,
    ()=>({valid:true,confirmed:1,unresolved:1,contact:true}));
  assert.ok(proposal);
  assert.equal(proposal.resolved,false);
  assert.equal(proposal.after.confirmed,1);
  assert.match(proposal.reason,/from 2 to 1/);
});
test("OPT-005C: the search is bounded by maxCandidates",()=>{
  let calls=0;
  solveInterference(cFinding,mount(),cCrossing,()=>{calls++;return cCrossing;},
    {...defaultCorrectionLimits,maxCandidates:7});
  assert.equal(calls,7);
});
test("OPT-005C: identical input produces an identical proposal",()=>{
  const run=()=>solveInterference(cFinding,mount(),cCrossing,
    p=>Math.hypot(p.offset[0],p.offset[2])>=.1?cClear:cCrossing);
  assert.deepEqual(run(),run());
});
test("OPT-005C: deviation counts travel, lift, spin and remounting",()=>{
  const base=mount();
  assert.equal(placementDeviation(base,base),0);
  assert.ok(placementDeviation(base,mount({offset:[.05,.01,0]}))<placementDeviation(base,mount({offset:[.15,.01,0]})));
  assert.ok(placementDeviation(base,mount({anchor:"wing_top"}))>=1);
});

test("OPT-005B: a finding name maps back to its design component index",()=>{
  assert.equal(componentIndexFromName("detail_cabling_3_1"),3);
  assert.equal(componentIndexFromName("detail_propulsion_detail_0_2"),0);
  assert.equal(componentIndexFromName("detail_hull_detail_11_1"),11);
  // Replacement slots have generator-owned placement and are not correctable.
  assert.equal(componentIndexFromName("imported_engine_0"),null);
  assert.equal(componentIndexFromName("imported_cockpit"),null);
  assert.equal(componentIndexFromName("cockpit_canopy"),null);
  assert.equal(componentIndexFromName(""),null);
});
test("OPT-005C: the async driver matches the sync ranking",async()=>{
  const decide=p=>Math.hypot(p.offset[0],p.offset[2])>=.05?cClear:cCrossing;
  const sync=solveInterference(cFinding,mount(),cCrossing,decide);
  const async_=await solveInterferenceAsync(cFinding,mount(),cCrossing,async p=>decide(p));
  assert.deepEqual(async_,sync);
});
test("OPT-005C: the async driver treats a rejected assembly as a failed candidate",async()=>{
  const proposal=await solveInterferenceAsync(cFinding,mount(),cCrossing,
    async()=>{throw Error("No upward-facing surface on hull at requested X/Z.");});
  assert.equal(proposal,null);
});
test("OPT-005C: the async search honours the candidate ceiling",async()=>{
  let calls=0;
  await solveInterferenceAsync(cFinding,mount(),cCrossing,async()=>{calls++;return cCrossing;},
    {...defaultCorrectionLimits,maxCandidates:5});
  assert.equal(calls,5);
});

// --- OPT-006B: runtime artifact manifest ---------------------------------
const manifestSource=await readFile(new URL("../src/runtimeManifest.ts",import.meta.url),"utf8");
const manifestJs=ts.transpileModule(manifestSource,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText;
const {buildRuntimeManifest,evaluateCurrency,stableStringify,RUNTIME_MANIFEST_SCHEMA}=
  await import("data:text/javascript;base64,"+Buffer.from(manifestJs).toString("base64"));

// Deterministic stand-in for Web Crypto so manifests are reproducible in tests.
const { createHash } = await import("node:crypto");
const sha = async bytes => createHash("sha256").update(Buffer.from(bytes)).digest("hex");

const cost=(patch={})=>({triangles:12036,meshes:58,materials:15,textures:13,texture_mib:256.34,unknown_textures:0,...patch});
const collisionOf=(patch={})=>({checked_pairs:259,bounds_candidates:10,crossings:0,unresolved:9,confirmed:0,benign:3,findings:[],...patch});
const design={id:"sunracer",runtime_id:"spacenova",engines:2,components:[]};
const sources=[{kit_id:"megakit",path:"glTF/Props/Prop_Cable_3.gltf",kit_sha256:"aaa"}];
const manifestInput=(patch={})=>({
  project_id:"spacenova",design_id:"sunracer",runtime_id:"spacenova",
  design,sources,glb:new Uint8Array([1,2,3,4]),
  authoring_cost:cost(),runtime_cost:cost({texture_mib:65.33}),
  runtime_budget:{triangles:30000,materials:24,textures:16,texture_mib:128,mode:"strict"},
  runtime_report:{violations:[],unknown:[]},
  optimization_profile:{version:1,inventory_sha256:"bbb"},
  collision:collisionOf(),authorized:true,now:1765000000000,...patch,
});

test("OPT-006B: stable stringify ignores key order",()=>{
  assert.equal(stableStringify({b:1,a:[2,{d:4,c:3}]}),stableStringify({a:[2,{c:3,d:4}],b:1}));
});
test("OPT-006B: a manifest identifies the artifact that was validated",async()=>{
  const m=await buildRuntimeManifest(manifestInput(),sha);
  assert.equal(m.schema,RUNTIME_MANIFEST_SCHEMA);
  assert.equal(m.glb_bytes,4);
  assert.equal(m.glb_sha256,await sha(new Uint8Array([1,2,3,4])));
  assert.equal(m.revision,1);
  assert.equal(m.validation.glb_reimport,"passed");
  assert.equal(m.validation.runtime_budget,"satisfied");
  assert.deepEqual(m.validation.spatial,{checked_pairs:259,confirmed:0,unresolved:9,benign:3});
  assert.equal(m.provenance.authorized,true);
});
test("OPT-006B: an empty artifact is refused",async()=>{
  await assert.rejects(()=>buildRuntimeManifest(manifestInput({glb:new Uint8Array()}),sha),/empty runtime artifact/);
});
test("OPT-006B: regenerating identical bytes keeps the revision",async()=>{
  const first=await buildRuntimeManifest(manifestInput(),sha);
  const again=await buildRuntimeManifest(manifestInput({previous:first}),sha);
  assert.equal(again.revision,1);
  const changed=await buildRuntimeManifest(manifestInput({previous:first,glb:new Uint8Array([9,9])}),sha);
  assert.equal(changed.revision,2);
});
test("OPT-006B: an unconfigured runtime budget is reported as such, not as a pass",async()=>{
  const m=await buildRuntimeManifest(manifestInput({runtime_budget:null,runtime_report:undefined}),sha);
  assert.equal(m.validation.runtime_budget,"not_configured");
});
test("OPT-006A: an unchanged design and sources are current and publishable",async()=>{
  const m=await buildRuntimeManifest(manifestInput(),sha);
  const c=await evaluateCurrency(m,design,sources,new Uint8Array([1,2,3,4]),sha);
  assert.deepEqual(c,{current:true,publishable:true,reasons:[]});
});
test("OPT-006A: a changed design makes the stored artifact stale",async()=>{
  const m=await buildRuntimeManifest(manifestInput(),sha);
  const c=await evaluateCurrency(m,{...design,engines:3},sources,new Uint8Array([1,2,3,4]),sha);
  assert.equal(c.current,false);
  assert.equal(c.publishable,false);
  assert.match(c.reasons[0],/design has changed/);
});
test("OPT-006A: changed source kit content makes it stale",async()=>{
  const m=await buildRuntimeManifest(manifestInput(),sha);
  const c=await evaluateCurrency(m,design,[{...sources[0],kit_sha256:"zzz"}],new Uint8Array([1,2,3,4]),sha);
  assert.equal(c.current,false);
  assert.match(c.reasons.join(" "),/Source kit content changed/);
});
test("OPT-006A: a byte mismatch in the stored artifact is caught",async()=>{
  const m=await buildRuntimeManifest(manifestInput(),sha);
  const c=await evaluateCurrency(m,design,sources,new Uint8Array([1,2,3,5]),sha);
  assert.equal(c.current,false);
  assert.match(c.reasons.join(" "),/checksum does not match/);
});
test("OPT-006A: confirmed interference blocks publication even when current",async()=>{
  const m=await buildRuntimeManifest(manifestInput({collision:collisionOf({confirmed:1})}),sha);
  const c=await evaluateCurrency(m,design,sources,new Uint8Array([1,2,3,4]),sha);
  assert.equal(c.current,true);
  assert.equal(c.publishable,false);
  assert.match(c.reasons.join(" "),/1 confirmed interference finding/);
});
test("OPT-006A: an unsatisfied strict runtime budget blocks publication",async()=>{
  const m=await buildRuntimeManifest(manifestInput({runtime_report:{violations:["texture_mib: 200 exceeds 128"],unknown:[]}}),sha);
  const c=await evaluateCurrency(m,design,sources,new Uint8Array([1,2,3,4]),sha);
  assert.equal(c.publishable,false);
  assert.match(c.reasons.join(" "),/Strict runtime budget was not satisfied/);
});
test("OPT-006A: a missing manifest is never publishable",async()=>{
  const c=await evaluateCurrency(null,design,sources,null,sha);
  assert.equal(c.publishable,false);
  assert.match(c.reasons[0],/No runtime manifest/);
});
test("OPT-006A: a newly added source dependency is detected",async()=>{
  const m=await buildRuntimeManifest(manifestInput(),sha);
  const c=await evaluateCurrency(m,design,[...sources,{kit_id:"other",path:"a.gltf",kit_sha256:"ccc"}],null,sha);
  assert.equal(c.current,false);
  assert.match(c.reasons.join(" "),/gained a source dependency/);
});
