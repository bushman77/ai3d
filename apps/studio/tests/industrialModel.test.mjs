import test from "node:test";
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import ts from "typescript";
import * as THREE from "three";
const source=await readFile(new URL("../src/industrialModel.ts",import.meta.url),"utf8");
const js=ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText.replace(/from ["'](three(?:\/[^"']*)?)["']/g,(_,specifier)=>"from "+JSON.stringify(import.meta.resolve(specifier)));
const {buildIndustrial,disposeIndustrial,fitEquipmentMesh,applyEquipmentAppearance,hasEquipmentBaseColor}=await import("data:text/javascript;base64,"+Buffer.from(js).toString("base64"));
const design=(dimensions)=>({schema:"ai3d.industrial_design.v1",id:"territorial-claim",runtime_id:"territorial-claim",project_id:"spacenova",name:"Territorial Claim",kind:"territorial_claim",dimensions_m:dimensions,interaction_m:[0,0,.85],interaction_radius_m:.75,color:"#607d8b"});
test("territorial claim is a pedestal with an angled sealed screen, not refinery geometry",()=>{
  const model=buildIndustrial(design([.65,1.25,.55]));
  try{
    assert.ok(model.getObjectByName("ground-mounting-plate"));
    assert.ok(model.getObjectByName("weather-sealed-pedestal"));
    assert.ok(model.getObjectByName("sealed-touchscreen"));
    assert.ok(model.getObjectByName("angled-weatherproof-terminal").rotation.x>0);
    assert.equal(model.getObjectByName("processing-vessel"),undefined);
  }finally{disposeIndustrial(model);}
});
test("claim geometry stays inside the declared collision envelope across allowed dimensions",()=>{
  for(const w of [.5,.65,30])for(const h of [.5,1.25,30])for(const l of [.5,.55,30]){
    const model=buildIndustrial(design([w,h,l]));
    try{
      const b=new THREE.Box3().setFromObject(model),e=.001;
      assert.ok(b.min.x>=-w/2-e&&b.max.x<=w/2+e&&b.min.y>=-e&&b.max.y<=h+e&&b.min.z>=-l/2-e&&b.max.z<=l/2+e,JSON.stringify({w,h,l,min:b.min,max:b.max}));
    }finally{disposeIndustrial(model);}
  }
});

test("prompt-generated equipment uses arbitrary geometry, not the preset fallback",()=>{
  const d={...design([.5,.5,.5]),kind:"custom",parts:[{name:"scanner",shape:"sphere",size_m:[.2,.2,.2],center_m:[0,.2,0],rotation_deg:[0,0,0],color:"#112233"}]};
  const root=buildIndustrial(d);
  try{assert.equal(root.children.length,1);assert.equal(root.children[0].name,"scanner");assert.ok(root.children[0].geometry instanceof THREE.SphereGeometry);}
  finally{disposeIndustrial(root);}
});

test("image reconstructed mesh fits physical dimensions without distortion",()=>{
  const d={...design([.65,1.25,.55]),kind:"custom",mesh_sha256:"a".repeat(64)};
  const source=new THREE.Mesh(new THREE.BoxGeometry(1,2,1),new THREE.MeshStandardMaterial());
  source.position.set(3,4,5);
  const root=fitEquipmentMesh(d,source);
  try{
    const b=new THREE.Box3().setFromObject(root),span=b.getSize(new THREE.Vector3());
    assert.ok(Math.abs(b.min.y)<1e-9);assert.ok(Math.abs(b.min.x+b.max.x)<1e-9);
    assert.ok(Math.abs(span.x-.55)<1e-9);assert.ok(Math.abs(span.y/span.x-2)<1e-9);
    assert.ok(span.y<=1.25+1e-9);
  }finally{disposeIndustrial(root);}
});

test("textured equipment retains the baked material instead of placeholder colour",()=>{
  const d={...design([1,1,1]),mesh_sha256:"a".repeat(64),concept_sha256:"b".repeat(64),textured_mesh_sha256:"c".repeat(64)};
  const texture=new THREE.DataTexture(new Uint8Array([30,50,70,255]),1,1);
  const material=new THREE.MeshStandardMaterial({map:texture});
  const mesh=new THREE.Mesh(new THREE.BoxGeometry(.5,.5,.5),material);
  let disposed=0;texture.addEventListener("dispose",()=>disposed++);
  try{
    applyEquipmentAppearance(d,mesh);
    assert.equal(mesh.material,material);
    assert.equal(mesh.material.map,texture);
    assert.equal(hasEquipmentBaseColor(mesh),true);
    const missing=new THREE.Mesh(new THREE.BoxGeometry(),new THREE.MeshStandardMaterial());
    try{assert.throws(()=>applyEquipmentAppearance(d,missing),/base-colour/);}finally{disposeIndustrial(missing);}
  }finally{disposeIndustrial(mesh);}
  assert.equal(disposed,1);
});
