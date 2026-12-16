import {test} from "node:test";
import assert from "node:assert/strict";
import {faces,radius,direction,angles,address,geographic,zoneDirection,localPoint,localFrame,dot,lodForDistance,adjacentTile} from "../src/planetaryMath.ts";

function near(a,b,tol=1e-8){assert.ok(Math.abs(a-b)<=tol,a+" != "+b);}
function nearVec(a,b,tol=1e-8){a.forEach((v,i)=>near(v,b[i],tol));}
test("all zone centers round-trip, including face axes and virtual zones",()=>{
  for(const n of [1,32,1024])for(const f of faces)for(const x of [0,Math.floor(n/2),n-1])for(const y of [0,Math.floor(n/2),n-1]){
    const p=zoneDirection(f,n,x,y,.5,.5);
    assert.deepEqual(address(p,n),{face:f,x,y});
    const a=angles(p);nearVec(geographic(a.lat,a.lon),p);
  }
});
test("canonical geographic navigation reaches Continental Gateway",()=>{
  assert.deepEqual(address(geographic(45,-110),32),{face:"pz",x:0,y:21});
  nearVec(geographic(0,-180),geographic(0,180));
  near(angles(geographic(90,12)).lat,90);
  assert.throws(()=>geographic(91,0));assert.throws(()=>geographic(0,181));
});
test("adjacent tile edges and cube face boundaries match",()=>{
  for(const f of faces)for(let i=0;i<=32;i++){
    nearVec(zoneDirection(f,32,10,20,1,i/32),zoneDirection(f,32,11,20,0,i/32));
    nearVec(zoneDirection(f,32,10,20,i/32,1),zoneDirection(f,32,10,21,i/32,0));
    const v=2*i/32-1;nearVec(direction("px",1,v),direction("py",-1,v));
  }
  // Every sampled cube edge has an identical partner on another face.
  for(const f of faces)for(const [u,v] of [[-1,.25],[1,.25],[.25,-1],[.25,1]]){
    const p=direction(f,u,v);
    const candidates=faces.filter(g=>g!==f).flatMap(g=>[-1,-.25,.25,1].flatMap(a=>[-1,-.25,.25,1].map(b=>direction(g,a,b))));
    assert.ok(candidates.some(q=>Math.hypot(...p.map((a,i)=>a-q[i]))<1e-9));
  }
});
test("local frame is orthonormal, centered and uses metres without vertical exaggeration",()=>{
  const p=geographic(45,-110),frame=localFrame(p);
  near(dot(frame.up,frame.east),0);near(dot(frame.up,frame.south),0);near(dot(frame.east,frame.south),0);
  for(const v of Object.values(frame))near(Math.hypot(...v),1);
  nearVec(localPoint(p,2383,p),[0,2383,0],1e-6);
  const q=geographic(45,-109.999),local=localPoint(q,2383,p);
  assert.ok(local[0]>0&&local[0]<100);
  const r=localPoint(geographic(45.001,-110),2383,p);
  assert.ok(r[2]<0&&r[2]>-120);
  near(localPoint(geographic(0,0),0,geographic(0,0))[1],0);
  assert.equal(radius,6371000);
});
test("zoom detail is bounded and has hysteresis",()=>{
  assert.equal(lodForDistance(10,5,3),0);
  assert.equal(lodForDistance(3.5,5,0),1);
  assert.equal(lodForDistance(2,5,1),2);
  assert.equal(lodForDistance(1.1,5,2),3);
  assert.equal(lodForDistance(1.1,1,0),1);
  assert.equal(lodForDistance(4.6,5,1),1);
  assert.equal(lodForDistance(4.6,5,0),0);
});

test("adjacent tile navigation is reciprocal, including all cube-face seams",()=>{
  const edges=["left","right","up","down"];
  for(const n of [1,32,1024])for(const face of faces)for(const x of [0,Math.floor(n/2),n-1])for(const y of [0,Math.floor(n/2),n-1]){
    const a={face,x,y};
    const neighbours=edges.map(edge=>adjacentTile(a,n,edge));
    assert.equal(new Set(neighbours.map(b=>JSON.stringify(b))).size,4);
    for(const b of neighbours){
      assert.notDeepEqual(b,a);
      assert.ok(edges.some(edge=>JSON.stringify(adjacentTile(b,n,edge))===JSON.stringify(a)));
    }
  }
  assert.deepEqual(adjacentTile({face:"px",x:10,y:20},32,"right"),{face:"px",x:11,y:20});
  assert.throws(()=>adjacentTile({face:"px",x:-1,y:0},32,"left"));
});
