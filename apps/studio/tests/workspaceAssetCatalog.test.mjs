import test from "node:test";
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import ts from "typescript";
const source=await readFile(new URL("../src/workspaceAssetCatalog.ts",import.meta.url),"utf8");
const js=ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText;
const {buildWorkspaceCatalog}=await import("data:text/javascript;base64,"+Buffer.from(js).toString("base64"));
test("Earth appears once before assignment and keeps its identity when shared",()=>{
  const earth={path:"/workspace/outputs/unreal/Earth",name:"Earth",kind:"Worlds",detail:"Planetary terrain",modified:1};
  const first=buildWorkspaceCatalog([earth],[],[],new Set(),"/workspace")[0];
  const ref={...earth,relative:"outputs/unreal/Earth",projectId:"one",projectName:"One"};
  const rows=buildWorkspaceCatalog([earth],[ref,{...ref,projectId:"two",projectName:"Two"}],[],new Set(),"/workspace");
  assert.equal(rows.length,1);assert.equal(rows[0].id,first.id);
  assert.deepEqual(rows[0].projectIds,["one","two"]);
  assert.equal(rows[0].revision,null);
  const missing=buildWorkspaceCatalog([],[ref],[],new Set(),"/workspace")[0];
  assert.equal(missing.id,first.id);assert.equal(missing.available,false);
});
test("registered kit identity and revision are preserved, archive status is explicit",()=>{
  const output={path:"/workspace/outputs/mara",name:"Mara",kind:"Characters",detail:"Rigged",modified:1};
  const kit={id:"asset-123",name:"Pine",category:"Props & other",kit_id:"kit",paths:["pine.glb"],revision:2,license_status:"review_required"};
  const rows=buildWorkspaceCatalog([output],[],[kit],new Set([output.path]),"/workspace");
  assert.equal(rows.find(r=>r.source==="output").archived,true);
  assert.equal(rows.find(r=>r.source==="kit").id,"kit:asset-123");
  assert.equal(rows.find(r=>r.source==="kit").revision,2);
});
