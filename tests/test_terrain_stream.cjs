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

test("nearby nested architecture gets budget before closer props",()=>{
 const meta=(layer,meshes=100)=>({nested_interior:true,label:"Interior: SE_Ecolab_Geological_060_"+layer,draw_triangles:6000000,placements:1000,meshes});
 const pages={props:meta("Props"),foliage:meta("Foliage"),art:meta("Art"),art2:meta("Art_02"),cave:meta("Cave_01"),far:meta("Art_03"),other:meta("Art")};
 const box=x=>({lo:[x,0,0],hi:[x+1,1,1]});
 const spatial={facility_pages:{props:box(0),foliage:box(1),art:box(8),art2:box(22),cave:box(64),far:box(65),other:box(0)}};
 const r=stream.facilityPlan({pages},spatial,{page_ids:["props","foliage","art","art2","cave","far"]},[0,0,0]);
 assert.deepEqual(Array.from(r.selected),["art","art2","cave"]);
 assert.equal(r.nearby_structure_pages,3);
 assert.equal(r.selected_structure_pages,3);
 assert.equal(r.used.meshes,300);
 assert.deepEqual(Array.from(r.pages.find(p=>p.id==="props").budget_reasons),["meshes"]);
 assert.equal(r.pages.find(p=>p.id==="far").priority_structure,false);
 assert.ok(!r.pages.some(p=>p.id==="other"));
});
test("structure that cannot fit reports budget reasons without preventing smaller pages",()=>{
 const meta=(layer,t,p,m)=>({nested_interior:true,label:"Interior: SE_Ecolab_Geological_060_"+layer,draw_triangles:t,placements:p,meshes:m});
 const pages={large:meta("Art",25000000,60001,385),small:meta("Art_02",1,1,1),prop:meta("Props",1,1,1)};
 const box={lo:[0,0,0],hi:[1,1,1]};
 const r=stream.facilityPlan({pages},{facility_pages:{large:box,small:box,prop:box}},{page_ids:Object.keys(pages)},[0,0,0]);
 assert.deepEqual(Array.from(r.selected),["small","prop"]);
 assert.equal(r.nearby_structure_pages,2);assert.equal(r.selected_structure_pages,1);
 assert.deepEqual(Array.from(r.pages.find(p=>p.id==="large").budget_reasons),["draw_triangles","placements","meshes"]);
});
test("facility plan reports page-cap omissions and preserves unknown-bound order",()=>{
 const pages=Object.fromEntries(Array.from({length:10},(_,i)=>["p"+i,{draw_triangles:1,placements:1,meshes:1}]));
 const r=stream.facilityPlan({pages},null,{page_ids:Object.keys(pages)},[0,0,0]);
 assert.equal(r.selected.length,8);assert.equal(r.pages.length,10);
 assert.deepEqual(Array.from(r.pages[8].budget_reasons),["pages"]);
 assert.equal(r.pages[8].distance_m,null);
 assert.equal(r.nearby_structure_pages,0);
});
test("non-nested art retains distance ordering",()=>{
 const meta={draw_triangles:24000000,placements:1,meshes:1};
 const pages={props:{...meta,label:"Props"},art:{...meta,label:"Art_02"}};
 const r=stream.facilityPlan({pages},{facility_pages:{props:{lo:[0,0,0],hi:[1,1,1]},art:{lo:[20,0,0],hi:[21,1,1]}}},{page_ids:["props","art"]},[0,0,0]);
 assert.deepEqual(Array.from(r.selected),["props"]);assert.equal(r.nearby_structure_pages,0);
});

test("bare geological layer receives the same priority as numbered art",()=>{
 const meta={nested_interior:true,draw_triangles:12000000,placements:100,meshes:100};
 const pages={props:{...meta,label:"Interior: SE_Ecolab_Geological_060_Props"},base:{...meta,label:"Interior: SE_Ecolab_Geological_060"},art:{...meta,label:"Interior: SE_Ecolab_Geological_060_Art_02"}};
 const box=x=>({lo:[x,0,0],hi:[x+1,1,1]});
 const r=stream.facilityPlan({pages},{facility_pages:{props:box(0),base:box(24),art:box(32)}},{page_ids:Object.keys(pages)},[0,0,0]);
 assert.deepEqual(Array.from(r.selected),["base","art"]);
 assert.equal(r.selected_structure_pages,2);
 assert.equal(r.pages.find(p=>p.id==="base").priority_structure,true);
 assert.deepEqual(Array.from(r.pages.find(p=>p.id==="props").budget_reasons),["draw_triangles"]);
});

test("nested terrain has a bounded pool independent of architecture",()=>{
 const meta={draw_triangles:1,placements:1,meshes:48,nested_interior:true,label:"Interior: SE_Ecolab_Geological_060_Art"};
 const pages={...Object.fromEntries(Array.from({length:9},(_,i)=>["a"+i,{...meta}])),...Object.fromEntries(Array.from({length:5},(_,i)=>["t"+i,{...meta,nested_landscape:true,meshes:16}]))};
 const box={lo:[0,0,0],hi:[1,1,1]};
 const r=stream.facilityPlan({pages},{facility_pages:Object.fromEntries(Object.keys(pages).map(id=>[id,box]))},{page_ids:Object.keys(pages)},[0,0,0]);
 assert.equal(r.terrain.selected.length,5);
 assert.equal(r.selected.filter(id=>id.startsWith("a")).length,8);
 assert.equal(r.selected.length,13);
 assert.equal(r.used.meshes,464);
 assert.ok(r.used.meshes<=r.limits.meshes);
});

test("whole nested facility stays resident across camera moves when within cap",()=>{
 const ids=Array.from({length:30},(_,i)=>"p"+i);
 const pages=Object.fromEntries([...ids,"other"].map(id=>[id,{draw_triangles:100,placements:10,meshes:10,nested_interior:true}]));
 const spatial={facility_pages:Object.fromEntries(ids.map((id,i)=>[id,{lo:[i*10,0,0],hi:[i*10+1,1,1]}]))};
 const facility={nested_interior:true,page_ids:ids};
 for(const pos of [[0,0,0],[290,0,0]]){
  const r=stream.facilityPlan({pages},spatial,facility,pos,{whole:true});
  assert.equal(r.whole_facility.active,true);assert.deepEqual(Array.from(r.selected),ids);
 }
});
test("oversized whole facility falls back to local budget",()=>{
 const ids=Array.from({length:49},(_,i)=>"p"+i);
 const pages=Object.fromEntries(ids.map(id=>[id,{draw_triangles:1,placements:1,meshes:1}]));
 const r=stream.facilityPlan({pages},null,{nested_interior:true,page_ids:ids},[0,0,0],{whole:true});
 assert.equal(r.whole_facility.active,false);assert.equal(r.selected.length,8);
 assert.deepEqual(Array.from(r.whole_facility.budget_reasons),["pages"]);
});
test("clipping sliders preserve a valid perspective interval",()=>{
 const camera=vm.runInNewContext(fs.readFileSync("tools/unreal/terrain_viewer_3d.js","utf8")+"\nTerrainCamera;");
 assert.deepEqual(Array.from(camera.clipSlider([.05,5000],1,2)),[.05,100]);
 assert.deepEqual(Array.from(camera.clipSlider([.05,5000],0,-1)),[.1,5000]);
 assert.ok(camera.clipSlider([.5,1],0,2)[0]<1);
 assert.ok(camera.clipSlider([10,100],1,-1)[1]>10);
 assert.equal(camera.clipRange(1,1),null);
 assert.equal(camera.clipRange(0,500),null);
});

test("destination directory includes nested facilities and refreshes stale POI page lists",()=>{
 const index={facilities:[{id:"old",label:"Station 1",page_ids:["a","b"],root_position_m:[0,0,0]},{id:"new",label:"Nested Geological 071",page_ids:["c"],root_position_m:[10,0,-5]},{id:"missing",label:"Dungeon 2",page_ids:[],root_position_m:[20,0,0]}]};
 const rows=stream.destinations(index,[{id:"poi1",category:"facility",facility_id:"old",position_m:[1,2,3],page_ids:["a"]},{id:"resource",category:"resource_point",position_m:[3,4,5]}]);
 assert.equal(rows.length,4);
 assert.deepEqual(Array.from(rows[0].page_ids),["a","b"]);
 assert.deepEqual(Array.from(rows[0].position_m),[1,2,3]);
 assert.equal(rows.find(r=>r.facility_id==="new").page_ids[0],"c");
 assert.equal(rows.find(r=>r.facility_id==="missing").page_ids.length,0);
});
test("automatic nearby interiors use real 3D regions and reject overlapping candidates",()=>{
 const index={facilities:[{id:"a",nested_interior:true,page_ids:["a1"]},{id:"b",nested_interior:true,page_ids:["b1"]},{id:"old",page_ids:["a1"]}]};
 const box=(x,z)=>({lo:[x,0,z],hi:[x+2,2,z+2]});
 const spatial={facility_pages:{a1:{...box(0,-50),regions:[box(0,-50)]},b1:box(100,-50)}};
 assert.equal(stream.nearbyNested(index,spatial,[1,1,0]).facility,null);
 assert.equal(stream.nearbyNested(index,spatial,[1,1,-49]).facility.id,"a");
 assert.equal(stream.nearbyNested(index,spatial,[25,1,-49]).facility,null);
 assert.equal(stream.nearbyNested(index,spatial,[25,1,-49],"a").facility.id,"a");
 assert.equal(stream.nearbyNested(index,spatial,[40,1,-49],"a").facility,null);
 spatial.facility_pages.b1=box(0,-50);
 assert.equal(stream.nearbyNested(index,spatial,[1,1,-49],"a").facility,null);
});
