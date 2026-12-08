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
