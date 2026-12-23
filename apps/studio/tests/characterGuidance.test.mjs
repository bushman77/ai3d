import test from "node:test";
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import ts from "typescript";

const source=await readFile(new URL("../src/characterGuidance.ts",import.meta.url),"utf8");
const js=ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}});
const {guidedPrompts}=await import("data:text/javascript;base64,"+Buffer.from(js.outputText).toString("base64"));

test("new character guidance keeps the description and avoids duplicate instructions",()=>{
  const a=guidedPrompts("Mining supervisor","helmet");
  assert.match(a.positive_prompt,/^Mining supervisor/);
  assert.match(a.positive_prompt,/A-pose/);
  assert.match(a.positive_prompt,/thumb/);
  assert.match(a.positive_prompt,/eyes/);
  assert.match(a.negative_prompt,/^helmet/);
  assert.match(a.negative_prompt,/fused fingers/);
  assert.deepEqual(guidedPrompts(a.positive_prompt,a.negative_prompt),a);
});

test("guidance cannot replace an empty description or silently truncate either field",()=>{
  assert.throws(()=>guidedPrompts("  ",""),/Describe/);
  assert.throws(()=>guidedPrompts("x".repeat(16000),""),/Shorten/);
  assert.throws(()=>guidedPrompts("Pilot","x".repeat(16000)),/Shorten/);
});
