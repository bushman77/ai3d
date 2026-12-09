const {test}=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs"),vm=require("node:vm");
const C=vm.runInNewContext(fs.readFileSync("tools/unreal/terrain_viewer_3d.js","utf8")+"\nWalkCollision;");
test("ray intersects a triangle, misses outside and behind",()=>{
 const a=[0,0,0],b=[1,0,0],c=[0,1,0];
 assert.equal(C.triangle([.2,.2,2],[0,0,-1],a,b,c,3).t,2);
 assert.equal(C.triangle([2,2,2],[0,0,-1],a,b,c,3),null);
 assert.equal(C.triangle([.2,.2,2],[0,0,1],a,b,c,3),null);
});
test("masked terrain quad has no collider",()=>{
 const m={axis:[0,1],xyz:new Float32Array([0,0,0,1,0,0,0,1,0,1,1,0]),minZ:0,maxZ:0,hiddenQuads:[1]};
 assert.equal(C.terrainRay([m],[.5,.5,2],[0,0,-1],3,false,()=>true).t,2);
 assert.equal(C.terrainRay([m],[.5,.5,2],[0,0,-1],3,true,()=>true),null);
});
test("translated scaled instance ray preserves world distance",()=>{
 const m=C.prepare({positions:[0,0,0,1,0,0,0,1,0],indices:[0,1,2]},[{position_m:[5,6,-10],scale:[2,3,4],rotation_xyzw:[0,0,0,1]}]);
 const near=C.nearby([{collider:m}],[5.5,6.5,-8],4);
 assert.equal(C.envRay(near,[5.5,6.5,-8],[0,0,-1],3,()=>true).t,2);
});

test("surface spawn chooses upper block terrain, not props or base terrain",()=>{
 const base={axis:[0,1],xyz:new Float32Array([0,0,-174,1,0,-174,0,1,-174,1,1,-174]),minZ:-174,maxZ:-174};
 const group=(z,source)=>({collider:Object.assign(C.prepare({positions:[0,0,0,1,0,0,0,1,0,1,1,0],indices:[0,1,2,1,3,2]},[{position_m:[0,0,z],scale:[1,1,1],rotation_xyzw:[0,0,0,1]}]),{source})});
 const upper=group(25,"block landscape"),roof=group(45,"mesh");
 const hit=C.surfaceRay([base],[upper,roof],[.25,.25],true);
 assert.equal(hit.z,25);assert.equal(hit.source,"block landscape");
 assert.equal(C.surfaceRay([base],[roof],[.25,.25],true).z,-174);
 assert.equal(C.surfaceRay([base],[upper],[4,4],true),null);
 base.hiddenQuads=[1];
 assert.equal(C.surfaceRay([base],[],[.25,.25],true),null);
 assert.equal(C.surfaceRay([base],[upper],[.25,.25],true).z,25);
 assert.equal(C.surfaceRay([base],[group(-200,"block landscape")],[.25,.25],false).z,-174);
});

test("column diagnostics distinguish masked base from deep resident geometry",()=>{
 const base={axis:[0,1],xyz:new Float32Array([0,0,10,1,0,10,0,1,10,1,1,10]),minZ:10,maxZ:10,hiddenQuads:[1]};
 const g={meshId:"m00001",pageId:"c0001p0001",collider:C.prepare({positions:[0,0,0,1,0,0,0,1,0],indices:[0,1,2]},[{position_m:[0,0,-180],scale:[1,1,1],rotation_xyzw:[0,0,0,1]}])};
 const r=C.columnHits([base],[g],[.2,.2],true);
 assert.equal(r.hit_count,2);assert.equal(r.hits[0].visible,false);
 assert.equal(r.hits[1].z,-180);assert.equal(r.hits[1].page_id,"c0001p0001");
 assert.equal(C.columnHits([base],[g],[4,4],true).hit_count,0);
});

test("masked terrain permits nearby structural spawn without snapping to distant roof",()=>{
 const base={axis:[0,1],xyz:new Float32Array([0,0,10,1,0,10,0,1,10,1,1,10]),minZ:10,maxZ:10,hiddenQuads:[1]};
 const g=z=>({collider:C.prepare({positions:[0,0,0,1,0,0,0,1,0],indices:[0,1,2]},[{position_m:[0,0,z],scale:[1,1,1],rotation_xyzw:[0,0,0,1]}])});
 assert.equal(C.spawnSurface([base],[],[g(5),g(100)],[.2,.2,6],true).z,5);
 assert.equal(C.spawnSurface([base],[],[g(100)],[.2,.2,6],true),null);
 assert.equal(C.spawnSurface([base],[],[g(5)],[.2,.2,6],false).z,10);
});

test("isolated CPU baking preserves scaled rotated world coordinates",()=>{
 const E=vm.runInNewContext(fs.readFileSync("tools/unreal/terrain_viewer_3d.js","utf8")+"\nTerrainEnvironment;");
 const mesh={id:"m1",positions:[1,2,3,0,0,0,1,0,0],indices:[0,1,2],color:[1,1,1]};
 const p={mesh:"m1",position_m:[10,20,30],scale:[2,3,4],rotation_xyzw:[0,0,Math.SQRT1_2,Math.SQRT1_2]};
 const b=E.bakePlacement(mesh,p);
 const expected=[4,22,42,10,20,30,10,22,30];
 expected.forEach((v,i)=>assert.ok(Math.abs(b.mesh.positions[i]-v)<1e-10));
 assert.equal(JSON.stringify(b.placement),JSON.stringify({mesh:"m1",position_m:[0,0,0],scale:[1,1,1],rotation_xyzw:[0,0,0,1]}));
 assert.deepEqual(mesh.positions,[1,2,3,0,0,0,1,0,0]);
});

test("facility spawn finds nearby nested terrain, not a roof or distant floor",()=>{
 const group=(z,source)=>({collider:Object.assign(C.prepare({positions:[0,0,0,1,0,0,0,1,0],indices:[0,1,2]},[{position_m:[0,0,z],scale:[1,1,1],rotation_xyzw:[0,0,0,1]}]),{source})});
 const ground=group(10,"nested landscape"),roof=group(50,"mesh"),deep=group(-100,"nested landscape");
 const hit=C.facilitySurface([roof,deep,ground],[.25,.25,11]);
 assert.equal(hit.z,10);assert.equal(hit.source,"nested landscape");
 assert.equal(C.facilitySurface([roof,deep],[.25,.25,11]),null);
});
