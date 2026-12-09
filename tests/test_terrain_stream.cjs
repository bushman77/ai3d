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

test("block landscape pages have independent budget and ignore vertical distance",()=>{
 const pages={rock:{draw_triangles:1,placements:1,meshes:1},land:{candidate:true,block_landscape:true,draw_triangles:100,placements:4,meshes:4}};
 const index={cells:[{x:0,y:0,pages:["rock","land"]}],pages};
 const spatial={bin_m:128,broad:[],bins:{"0,0":["rock","land"]},pages:{rock:{lo:[0,0,0],hi:[10,10,10]},land:{lo:[0,0,500],hi:[10,10,600]}}};
 assert.deepEqual(Array.from(stream.spatialPlan(index,spatial,[5,5,0],50,true)),["rock"]);
 assert.deepEqual(Array.from(stream.landscapePlan(index,spatial,[5,5,0],50)),["land"]);
 assert.deepEqual(Array.from(stream.landscapePlan(index,spatial,[100,100,0],50)),[]);
});

test("landscape budget reports omitted nearby pages",()=>{
 const pages=Object.fromEntries(Array.from({length:20},(_,i)=>["land"+i,{candidate:true,block_landscape:true,draw_triangles:1,placements:1,meshes:1}]));
 const spatial={pages:Object.fromEntries(Object.keys(pages).map(id=>[id,{lo:[0,0,0],hi:[10,10,10]}]))};
 const s=stream.landscapeSelection({pages},spatial,[5,5,0],50);
 assert.equal(s.nearby,20);assert.equal(s.selected.length,16);
});

test("deep facility pages stream together in independent budget",()=>{
 const meta=(extra={})=>({draw_triangles:100,placements:10,meshes:1,...extra});
 const index={pages:{rock:meta(),land:meta({candidate:true,block_landscape:true}),a:meta({candidate:true,facility_id:"f"}),b:meta({candidate:true,facility_id:"f"}),copy:meta({candidate:true,facility_id:"f"}),far:meta({candidate:true})}};
 const box=(x,z)=>({lo:[x,0,z],hi:[x+10,10,z+10]});
 const spatial={pages:{rock:box(0,0),land:box(0,0),a:box(0,-500),b:box(100,-500),far:box(1000,0)}};
 const r=stream.candidateSelection(index,spatial,[5,5,0],50);
 assert.deepEqual(Array.from(r.selected),["a","b"]);
 assert.equal(r.nearby,2);assert.equal(r.completeGroups,1);
});
test("candidate pool reports budget omissions instead of hiding them",()=>{
 const pages=Object.fromEntries(Array.from({length:15},(_,i)=>["p"+i,{candidate:true,draw_triangles:1,placements:1,meshes:1}]));
 const spatial={pages:Object.fromEntries(Object.keys(pages).map(id=>[id,{lo:[0,0,-500],hi:[10,10,-400]}]))};
 const r=stream.candidateSelection({pages},spatial,[5,5,0],50);
 assert.equal(r.nearby,15);assert.equal(r.selected.length,12);assert.equal(r.completeGroups,12);
});

test("supplemental assembly and vegetation pools cannot consume facility slots",()=>{
 const meta=(extra={})=>({candidate:true,draw_triangles:100,placements:10,meshes:1,...extra});
 const index={pages:{f:meta(),a:meta({supplemental:true,supplemental_kind:"assembly"}),v:meta({supplemental:true,supplemental_kind:"vegetation"})}};
 const spatial={pages:Object.fromEntries(Object.keys(index.pages).map(id=>[id,{lo:[0,0,-500],hi:[10,10,-400]}]))};
 assert.deepEqual(Array.from(stream.candidateSelection(index,spatial,[5,5,0],50).selected),["f"]);
 assert.deepEqual(Array.from(stream.candidateSelection(index,spatial,[5,5,0],50,"assembly").selected),["a"]);
 assert.deepEqual(Array.from(stream.candidateSelection(index,spatial,[5,5,0],50,"vegetation").selected),["v"]);
});

test("explicit blocked Ecolab pages are excluded from open-station preview unless enabled",()=>{
 const m={candidate:true,supplemental:true,supplemental_kind:"assembly",draw_triangles:100,placements:1,meshes:1};
 const index={pages:{closed:{...m,label:"Additional: CB_Arrakis_Ecolab_M_01_BlockedEcolab"},open:{...m,label:"Additional: CB_Arrakis_Ecolab_M_01_Entrance"}}};
 const spatial={pages:Object.fromEntries(Object.keys(index.pages).map(id=>[id,{lo:[0,0,0],hi:[10,10,10]}]))};
 assert.deepEqual(Array.from(stream.candidateSelection(index,spatial,[5,5,0],50,"assembly").selected),["open"]);
 assert.deepEqual(Array.from(stream.candidateSelection(index,spatial,[5,5,0],50,"assembly",true).selected),["closed","open"]);
});

test("isolated interior streams nearby floors without selecting other variants",()=>{
 const meta={draw_triangles:8000000,placements:1,meshes:1};
 const pages=Object.fromEntries(["a","b","c","d","e","other"].map(id=>[id,meta]));
 const box=z=>({lo:[0,0,z],hi:[5,5,z+4]});
 const spatial={facility_pages:{a:box(0),b:box(5),c:box(10),d:box(80),e:box(85),other:box(85)}};
 const f={page_ids:["a","b","c","d","e"]};
 const low=stream.facilityPlan({pages},spatial,f,[2,2,0]);
 const high=stream.facilityPlan({pages},spatial,f,[2,2,86]);
 assert.deepEqual(Array.from(low.selected),["a","b","c"]);
 assert.deepEqual(Array.from(high.selected),["e","d","c"]);
 assert.equal(high.indexed,5);assert.equal(high.total,5);
 assert.ok(!high.selected.includes("other"));
});
test("interior region bounds break misleading page-wide overlap",()=>{
 const meta={draw_triangles:8000000,placements:1,meshes:1};
 const pages={a:meta,b:meta,c:meta,d:meta};
 const box=z=>({lo:[0,0,z],hi:[5,5,z+2]});
 const spatial={facility_pages:{a:{lo:[0,0,0],hi:[5,5,100],regions:[box(0),box(98)]},b:box(50),c:box(52),d:box(54)}};
 // At Z=52 both b and c touch the focus and their centres are equidistant.
 // Original page order breaks the tie; the broad but locally distant a is excluded.
 assert.deepEqual(Array.from(stream.facilityPlan({pages},spatial,{page_ids:["a","b","c","d"]},[2,2,52]).selected),["b","c","d"]);
});
test("missing isolated bounds preserve existing budgeted order",()=>{
 const pages={b:{draw_triangles:1,placements:1,meshes:1},a:{draw_triangles:1,placements:1,meshes:1}};
 const r=stream.facilityPlan({pages},null,{page_ids:["b","a"]},[0,0,0]);
 assert.deepEqual(Array.from(r.selected),["b","a"]);assert.equal(r.indexed,0);
});
