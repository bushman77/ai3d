// Run: node --test tests/test_terrain_camera.cjs
const test=require("node:test");
const assert=require("node:assert/strict");
const cam=require("../tools/unreal/terrain_viewer_3d.js");
const close=(a,b)=>assert.ok(Math.abs(a-b)<1e-6, a+" != "+b);
const near=(a,b)=>a.forEach((v,i)=>close(v,b[i]));
const camera=()=>({center:[500,500,10],pan:[.1,-.2],yaw:-.65,pitch:.75,zoom:1.2,extent:900,aspect:.6,exaggeration:3});
function mesh(z=0){
 const axis=[0,400,1000],xyz=new Float32Array(axis.flatMap(y=>axis.flatMap(x=>[x,y,z])));
 return {axis,xyz,minZ:z,maxZ:z};
}
test("projection and ray inversion at arbitrary elevation",()=>{
 const c=camera(),p=[222,345,49],s=cam.project(p,c),r=cam.ray(s,c);
 near(cam.point(r,(p[2]-r.origin[2])/r.direction[2]),p);
});
test("wheel zoom preserves cursor anchor",()=>{
 const c=camera(),p=[120,650,22],s=cam.project(p,c);
 c.pan=cam.zoomPan(c.pan,s,c.zoom,9);c.zoom=9;
 near(cam.project(p,c),s);
});
test("pick and orbit preserve cursor anchor with no initial camera jump",()=>{
 const c=camera(),p=[333,222,0],s=cam.project(p,c),hit=cam.pick(s,c,[mesh()]);
 near(hit,p);
 const other=[100,700,29],before=cam.project(other,c);
 c.pan=cam.project(hit,c);c.center=hit;
 near(cam.project(other,c),before);
 c.yaw+=1;c.pitch=.2;
 near(cam.project(hit,c),s);
});
test("pick frontmost visible surface",()=>{
 const c=camera(),s=cam.project([400,400,50],c);
 near(cam.pick(s,c,[mesh(0),mesh(50)]),[400,400,50]);
});
test("empty-space fallback retains requested screen location",()=>{
 const c=camera(),s=[-.9,.9],p=cam.pick(s,c,[]);
 near(cam.project(p,c),s);close(p[2],c.center[2]);
});
test("pick interpolates actual triangle and final unequal grid interval",()=>{
 const c=camera(),m=mesh();
 m.xyz[8*3+2]=100;m.maxZ=100;
 const p=[850,700,50]; // final cell, u=.75 v=.5 => z=50
 near(cam.pick(cam.project(p,c),c,[m]),p);
});

test("plain drag pans and Ctrl-left drag orbits",()=>{
 assert.equal(cam.dragMode(0,false),"pan");
 assert.equal(cam.dragMode(0,true),"orbit");
 assert.equal(cam.dragMode(0,true,true),"pan");
 assert.equal(cam.dragMode(1,true),"pan");
 assert.equal(cam.dragMode(2,true),"look");
 assert.equal(cam.dragMode(2,true,true),"pan");
 assert.equal(cam.dragMode(2,false),"pan");
});

test("vertical preview offsets affect picking but not source vertices",()=>{
 const c=camera(),m=mesh(0);m.offset=30;
 const p=[400,400,30],hit=cam.pickMesh(cam.project(p,c),c,[m]);
 assert.equal(hit.mesh,m);near(hit.point,p);close(m.xyz[2],0);
});
test("native edge metrics update for both tile offsets",()=>{
 const a=[10,12,14],b=[20,22,24];
 let s=cam.offsetStats(a,b,10,0,.1);
 assert.equal(s.exact,3);assert.equal(s.max_abs_m,0);
 s=cam.offsetStats(a,b,8,1,.1);
 assert.equal(s.over_tolerance,3);assert.equal(s.mae_m,3);
 assert.deepEqual(a,[10,12,14]);assert.deepEqual(b,[20,22,24]);
});

test("normalization anchors good tiles, aligns isolated suspect and blends native seam",()=>{
 const n=5,info={samples:n,spacing_m:1,tolerance_m:.1,
 tiles:[{x:0,y:0},{x:1,y:0},{x:2,y:0}],
 seams:[{a:[0,0],b:[1,0],side:"east",stats:{over_tolerance:5}},
 {a:[1,0],b:[2,0],side:"east",stats:{over_tolerance:0}}]};
 const profiles=[{a_m:[0,1,2,3,4],b_m:[10,12,14,16,18]},
 {a_m:[20,21,22,23,24],b_m:[20,21,22,23,24]}];
 const p=cam.normalize.plan(info,profiles,new Map(),["0,0","1,0","2,0"],{align:true,stitch:true,width:2,strength:1});
 close(p.offsets.get("0,0"),12);close(p.offsets.get("1,0"),0);
 assert.equal(p.after.major,0);assert.deepEqual(p.changed,["0,0"]);
 const c=p.correction.get("0,0");
 close(cam.normalize.delta(c,4,2,4,p.width),0);
 close(cam.normalize.delta(c,4,0,4,p.width),-2);
 close(cam.normalize.delta(c,0,2,4,p.width),0);
 assert.deepEqual(profiles[0].a_m,[0,1,2,3,4]);
});
test("normalization respects scope and strength",()=>{
 const info={samples:5,spacing_m:1,tolerance_m:.1,tiles:[{x:0,y:0},{x:1,y:0}],
 seams:[{a:[0,0],b:[1,0],side:"east",stats:{over_tolerance:5}}]};
 const profiles=[{a_m:[0,0,0,0,0],b_m:[10,10,10,10,10]}];
 const p=cam.normalize.plan(info,profiles,new Map(),["0,0"],{align:false,stitch:true,width:2,strength:.5});
 close(p.after.max,5);assert.deepEqual(p.changed,["0,0"]);
 close(cam.normalize.delta(p.correction.get("0,0"),4,2,4,2),5);
});

test("shared-grid limiter bounds slopes across unequal intervals and preserves flat terrain",()=>{
 const a=Float64Array.from([0,0,100,100,0,0,100,100]);
 const p=cam.normalize.limitSurface(a,[0,8,16,20],[0,8],.75);
 assert.equal(p.stats.badBefore,2);assert.equal(p.stats.badAfter,0);
 assert.ok(p.stats.after<=.75+1e-8);assert.ok(p.stats.maxChange>0);
 assert.deepEqual([...a],[0,0,100,100,0,0,100,100]);
 const flat=cam.normalize.limitSurface([7,7,7,7],[0,8],[0,8],.75);
 assert.equal(flat.stats.changed,0);
});
test("shared grid axes and interpolated seam corrections are identical on either side",()=>{
 const axis=cam.normalize.latticeAxis(10,4,2);
 assert.deepEqual(axis.global,[0,4,8,10,14,18,20]);
 const grid={x:[0,10,20],y:[0,10],delta:[0,10,20,10,20,30]};
 close(cam.normalize.gridDelta(grid,10,5),15);
 close(cam.normalize.gridDelta(grid,10,0),10);
 close(cam.normalize.gridDelta(grid,20,10),30);
});

test("environment fixture uses one valid reusable mesh and six anchors",()=>{
 const e=require("../tools/unreal/terrain_viewer_3d.js").environment;
 const s=e.fixtureSamples(1016,1);
 const p=s.map(v=>({grid_m:[v.sx,v.sy],elevation_m:42}));
 const d=e.fixture(s,p);
 assert.equal(d.meshes.length,1);assert.equal(d.placements.length,6);
 assert.equal(d.placements[0].position_m[2],39);
 assert.ok(d.meshes[0].indices.every(i=>i<d.meshes[0].positions.length/3));
 assert.throws(()=>e.validate({...d,placements:[{...d.placements[0],rotation_xyzw:[0,0,0,2]}]}));
 assert.throws(()=>e.validate({...d,placements:[{...d.placements[0],mesh:"missing"}]}));
});

test("fit zoom frames small meshes without clipping",()=>{
 for(const aspect of [.5,2]){
  const lo=[0,0,0],hi=[24,9,18],c={center:[12,4.5,9],pan:[0,0],yaw:.8,pitch:.7,extent:7100,aspect,exaggeration:1};
  c.zoom=cam.fitZoom(lo,hi,c.extent,aspect,c.exaggeration);
  assert.ok(c.zoom>60);
  for(const x of [0,24])for(const y of [0,9])for(const z of [0,18])assert.ok(cam.project([x,y,z],c).every(v=>Math.abs(v)<=.851));
 }
});

test("stationary free look keeps the eye fixed and permits full yaw and pitch",()=>{
 const c=camera(),eye=cam.lookOrigin(c);
 close(eye[2],c.center[2]);near(cam.project(eye,c),[0,0]);
 const old=eye.slice();const a=cam.lookAngles(c.yaw,c.pitch,100,-200);
 assert.ok(a.yaw<c.yaw);assert.ok(a.pitch<c.pitch);near(eye,old);
 near(cam.lookMove(eye,a.yaw,a.pitch,0,0,0),eye);
});
test("free camera moves along the view direction at real meter scale",()=>{
 near(cam.lookMove([10,20,30],0,0,0,0,5),[10,15,30]);
 near(cam.lookMove([10,20,30],0,Math.PI/2,0,0,5),[10,20,25]);
 near(cam.lookMove([10,20,30],0,0,2,3,0),[12,20,33]);
});
