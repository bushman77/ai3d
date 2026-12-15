import test from "node:test";
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import ts from "typescript";
const source=await readFile(new URL("../src/workspaceNavigation.ts",import.meta.url),"utf8");
const js=ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText;
const {groups,groupFor}=await import("data:text/javascript;base64,"+Buffer.from(js).toString("base64"));
test("six primary destinations retain every previous workspace exactly once",()=>{
  assert.deepEqual(groups.map(g=>g.id),["Home","Projects","Create","Library","Export","System"]);
  const children=groups.flatMap(g=>g.children.map(c=>c.id));
  assert.equal(new Set(children).size,children.length);
  assert.deepEqual([...children].sort(),["Characters","Architecture","Worlds","Spacecraft","Stations","Industrial Equipment","Materials","Asset library","Exports","Publishing Sources","Model Hub","Job manager","Settings"].sort());
  for(const g of groups){assert.equal(groupFor(g.id),g.id);for(const c of g.children)assert.equal(groupFor(c.id),g.id);}
});
