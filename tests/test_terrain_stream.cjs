const {test}=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs"),vm=require("node:vm");
const source=fs.readFileSync("tools/unreal/terrain_viewer_3d.js","utf8");
const stream=vm.runInNewContext(source+"\nTerrainStream;");
test("overview at distant zoom, primary and explicit candidate selection nearby",()=>{
 const index={overview:"overview",cells:[{x:0,y:0,pages:["p","c"]},{x:9,y:9,pages:["far"]}],pages:{p:{draw_triangles:1,placements:1,meshes:1},c:{candidate:true,draw_triangles:1,placements:1,meshes:1},far:{draw_triangles:1,placements:1,meshes:1}}};
 assert.deepEqual(Array.from(stream.plan(index,[500,500],9000,1016,false)),["overview"]);
 assert.deepEqual(Array.from(stream.plan(index,[500,500],100,1016,false)),["p"]);
 assert.deepEqual(Array.from(stream.plan(index,[500,500],100,1016,true)),["p","c"]);
});
test("resident triangle budget",()=>{
 const pages=Object.fromEntries(Array.from({length:12},(_,i)=>["p"+i,{draw_triangles:8000000,placements:1,meshes:1}]));
 const index={cells:[{x:0,y:0,pages:Object.keys(pages)}],pages};
 assert.equal(stream.plan(index,[500,500],100,1016,false).length,3);
});
