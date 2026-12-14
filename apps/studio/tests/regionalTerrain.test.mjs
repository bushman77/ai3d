import {test} from "node:test";
import assert from "node:assert/strict";
import {DEM_SIDE,terrainVertex,terrainHeight,sampleDem,regionalTrees} from "../src/regionalTerrain.ts";
const fixture=()=>{
  const v=new DataView(new ArrayBuffer(DEM_SIDE*DEM_SIDE*2));
  for(let j=0;j<DEM_SIDE;j++)for(let i=0;i<DEM_SIDE;i++)v.setInt16((j*DEM_SIDE+i)*2,(i-161)*10+(j-161)*20,true);
  return v;
};
test("DEM samples and fixed diagonal interpolation preserve the local metre frame",()=>{
  const v=fixture();
  assert.equal(sampleDem(v,0,0),0);
  assert.equal(sampleDem(v,25,25),1.5);
  assert.equal(sampleDem(v,50,0),1);
  assert.equal(sampleDem(v,0,50),2);
  assert.equal(terrainVertex(v,70,70),0);
  assert.equal(terrainVertex(v,-70,-70),0);
  assert.equal(terrainHeight(v,5,5),0);
  assert.equal(terrainVertex(v,600,0),sampleDem(v,600,0));
});
test("fine/coarse patch boundary lies beyond grading and agrees at aligned edge samples",()=>{
  const v=fixture();
  for(let x=-1000;x<=1000;x+=10)assert.ok(Math.abs(terrainVertex(v,x,1000)-sampleDem(v,x,1000))<1e-8);
});
test("WorldCover placement respects classes, the pad exclusion, deterministic IDs and budget",()=>{
  const v=fixture(),cells=new Uint8Array(640000).fill(10);
  const first=regionalTrees(v,cells,2383,1,100);
  assert.equal(first.length,100);assert.deepEqual(first,regionalTrees(v,cells,2383,1,100));
  assert.ok(first.every(t=>Math.max(Math.abs(t.x),Math.abs(t.z))>=120&&Number.isFinite(t.h)));
  assert.equal(regionalTrees(v,new Uint8Array(640000).fill(20),2383,1,100).length,0);
  assert.throws(()=>regionalTrees(v,new Uint8Array(1),2383));
});
