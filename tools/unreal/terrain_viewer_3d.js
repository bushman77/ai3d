/* Local WebGL2 terrain rendering. No third-party scripts or network dependencies. */
// These functions mirror the orthographic vertex shader. All screen
// coordinates are normalized device coordinates (NDC), with Y up.
const TerrainCamera = {
 clipRange(near,far){
  return Number.isFinite(near)&&Number.isFinite(far)&&near>=.01&&near<=100&&far>near&&far<=50000?[near,far]:null;
 },
 clipSlider(range,axis,exponent){
  if(!Number.isFinite(exponent)||!this.clipRange(...range)||(axis!==0&&axis!==1))return null;
  const v=Number(Math.pow(10,exponent).toPrecision(4));
  const [near,far]=range;
  return axis===0?this.clipRange(Math.max(.01,Math.min(100,far*.99,v)),far):this.clipRange(near,Math.min(50000,Math.max(.02,near*1.01,v)));
 },
 clipPreset(name){return name==="near"?[.5,5000]:name==="indoor"?[.5,500]:[.05,5000];},
 offsetStats(a,b,da,db,tol){
  let max=0,sum=0,sq=0,exact=0,over=0;
  for(let i=0;i<a.length;i++){const d=Math.abs(a[i]-b[i]+da-db);max=Math.max(max,d);sum+=d;sq+=d*d;if(d<1e-9)exact++;if(d>tol+1e-9)over++;}
  return {samples:a.length,exact,over_tolerance:over,max_abs_m:max,mae_m:sum/a.length,rmse_m:Math.sqrt(sq/a.length)};
 },
 dragMode(button,ctrl,shift=false){
  return ctrl&&!shift?(button===0?"orbit":button===2?"look":"pan"):"pan";
 },
 // The fixed eye is the old view-center ray on the pivot elevation plane.
 lookOrigin(c){
  const r=this.ray([0,0],c);
  return Math.abs(r.direction[2])>.05?this.point(r,(c.center[2]-r.origin[2])/r.direction[2]):r.origin;
 },
 lookAngles(yaw,pitch,dx,dy){
  return {yaw:yaw-dx*.004,pitch:Math.max(-1.56,Math.min(1.56,pitch+dy*.004))};
 },
 lookMove(center,yaw,pitch,right,up,forward){
  const cy=Math.cos(yaw),sy=Math.sin(yaw),cp=Math.cos(pitch),sp=Math.sin(pitch);
  return [center[0]+cy*right-sy*sp*up-sy*cp*forward,
          center[1]-sy*right-cy*sp*up-cy*cp*forward,
          center[2]+cp*up-sp*forward];
 },
 project(p,c){
  const x=p[0]-c.center[0],y=p[1]-c.center[1],z=(p[2]-c.center[2])*c.exaggeration;
  const a=Math.cos(c.yaw)*x-Math.sin(c.yaw)*y,b=Math.sin(c.yaw)*x+Math.cos(c.yaw)*y;
  return [a*c.zoom/c.extent*c.aspect+c.pan[0],
   (Math.cos(c.pitch)*z-Math.sin(c.pitch)*b)*c.zoom/c.extent+c.pan[1]];
 },
 ray(screen,c){
  const a=(screen[0]-c.pan[0])*c.extent/(c.zoom*c.aspect);
  const v=(screen[1]-c.pan[1])*c.extent/c.zoom;
  const cy=Math.cos(c.yaw),sy=Math.sin(c.yaw),cp=Math.cos(c.pitch),sp=Math.sin(c.pitch);
  const b=-sp*v;
  return {origin:[c.center[0]+cy*a+sy*b,c.center[1]-sy*a+cy*b,c.center[2]+cp*v/c.exaggeration],
   direction:[sy*cp,cy*cp,sp/c.exaggeration]};
 },
 fitZoom(lo,hi,extent,aspect,exaggeration){
  const span=Math.max(.1,Math.hypot(hi[0]-lo[0],hi[1]-lo[1],(hi[2]-lo[2])*exaggeration));
  return Math.max(.02,Math.min(4096,1.7*extent/(span*Math.max(1,aspect))));
 },
 zoomPan(pan,screen,oldZoom,newZoom){
  const k=newZoom/oldZoom;
  return [screen[0]+(pan[0]-screen[0])*k,screen[1]+(pan[1]-screen[1])*k];
 },
 point(ray,t){return ray.origin.map((v,i)=>v+ray.direction[i]*t);},
 // Intersect only cells touched by the XY projection of the ray. Each tile
 // contributes at most O(axis length) cells, rather than every triangle.
 hit(ray,mesh){
  const local={origin:[ray.origin[0],ray.origin[1],ray.origin[2]-(mesh.offset||0)],direction:ray.direction};
  const {origin:o,direction:d}=local,{axis,xyz}=mesh,n=axis.length;
  const x0=xyz[0],y0=xyz[1],x1=xyz[(n-1)*3],y1=xyz[(n-1)*n*3+1];
  let lo=-Infinity,hi=Infinity;
  for(const [i,a,b] of [[0,x0,x1],[1,y0,y1],[2,mesh.minZ,mesh.maxZ]]){
   if(Math.abs(d[i])<1e-12){if(o[i]<a-1e-7||o[i]>b+1e-7)return null;continue;}
   const t0=(a-o[i])/d[i],t1=(b-o[i])/d[i];
   lo=Math.max(lo,Math.min(t0,t1));hi=Math.min(hi,Math.max(t0,t1));
  }
  if(lo>hi+1e-7||!Number.isFinite(lo)||!Number.isFinite(hi))return null;
  const cuts=[lo,hi];
  for(let i=1;i<n-1;i++)for(const [j,v] of [[0,xyz[i*3]],[1,xyz[i*n*3+1]]]){
   if(Math.abs(d[j])<1e-12)continue;
   const t=(v-o[j])/d[j];if(t>lo&&t<hi)cuts.push(t);
  }
  cuts.sort((a,b)=>b-a);
  function cell(v,start,stride,component){
   let a=0,b=n-1;
   while(b-a>1){const m=(a+b)>>1;if(xyz[start+m*stride+component]<=v)a=m;else b=m;}
   return a;
  }
  // The upload uses triangles a,b,e and a,e,c, so solve the same piecewise
  // linear surface analytically. The frontmost intersection has largest t.
  for(let i=0;i<cuts.length-1;i++){
   const upper=cuts[i],lower=cuts[i+1],p=this.point(local,(upper+lower)/2);
   const x=cell(p[0],0,3,0),y=cell(p[1],0,n*3,1),a=(y*n+x)*3;
   const b=a+3,c=a+n*3,e=c+3;
   const wx=xyz[b]-xyz[a],wy=xyz[c+1]-xyz[a+1];
   const z=xyz[a+2],u0=(o[0]-xyz[a])/wx,v0=(o[1]-xyz[a+1])/wy;
   const du=d[0]/wx,dv=d[1]/wy;
   let best=null;
   for(const [gx,gy,first] of [[xyz[b+2]-z,xyz[e+2]-xyz[b+2],true],[xyz[e+2]-xyz[c+2],xyz[c+2]-z,false]]){
    const denom=d[2]-gx*du-gy*dv,num=z+gx*u0+gy*v0-o[2];
    let t;
    if(Math.abs(denom)<1e-12){if(Math.abs(num)>1e-7)continue;t=upper;}
    else t=num/denom;
    if(t<lower-1e-6||t>upper+1e-6)continue;
    const u=u0+du*t,v=v0+dv*t;
    if(u< -1e-7||u>1+1e-7||v< -1e-7||v>1+1e-7||(first?v>u+1e-7:u>v+1e-7))continue;
    if(best===null||t>best)best=t;
   }
   if(best!==null)return best;
  }
  return null;
 },
 pickMesh(screen,c,meshes){
  const ray=this.ray(screen,c);let best=null,mesh=null;
  for(const m of meshes){const t=this.hit(ray,m);if(t!==null&&(best===null||t>best)){best=t;mesh=m;}}
  return mesh?{mesh,point:this.point(ray,best)}:null;
 },
 pick(screen,c,meshes){
  const hit=this.pickMesh(screen,c,meshes);if(hit)return hit.point;
  const ray=this.ray(screen,c);
  // Empty space: use the current pivot's horizontal plane rather than
  // jumping back to the map center.
  return this.point(ray,(c.center[2]-ray.origin[2])/ray.direction[2]);
 }
};
// Native edge registration preview. All input heights and manual offsets
// remain immutable; only sampled display vertices are regenerated.
const TerrainNormalize = {
 // Symmetric Lipschitz envelopes on a rectangular lattice, using real
 // distances even in the shorter final interval of each tile. The lower
 // envelope is the greatest slope-bounded minorant; upper is the least
 // majorant. Their midpoint meets the cardinal slope ceiling.
 limitSurface(values,xs,ys,limit){
  const w=xs.length,h=ys.length,n=w*h;
  if(n!==values.length||n>4500000||!Number.isFinite(limit)||limit<=0||
     xs.some((v,i)=>!Number.isFinite(v)||i>0&&v<=xs[i-1])||
     ys.some((v,i)=>!Number.isFinite(v)||i>0&&v<=ys[i-1]))throw Error("Invalid global slope lattice");
  const lo=Float64Array.from(values),hi=Float64Array.from(values);
  for(const v of values)if(!Number.isFinite(v))throw Error("Missing global slope sample");
  const relax=(a,b,d)=>{
   lo[a]=Math.min(lo[a],lo[b]+d*limit);
   hi[a]=Math.max(hi[a],hi[b]-d*limit);
  };
  // Separable Manhattan-distance transform, exact in four sweeps.
  for(let y=0;y<h;y++){
   const r=y*w;
   for(let x=1;x<w;x++)relax(r+x,r+x-1,xs[x]-xs[x-1]);
   for(let x=w-2;x>=0;x--)relax(r+x,r+x+1,xs[x+1]-xs[x]);
  }
  for(let x=0;x<w;x++){
   for(let y=1;y<h;y++)relax(y*w+x,(y-1)*w+x,ys[y]-ys[y-1]);
   for(let y=h-2;y>=0;y--)relax(y*w+x,(y+1)*w+x,ys[y+1]-ys[y]);
  }
  const delta=new Float64Array(n);
  let maxChange=0,changed=0,before=0,after=0,badBefore=0,badAfter=0;
  for(let i=0;i<n;i++){delta[i]=(lo[i]+hi[i])/2-values[i];maxChange=Math.max(maxChange,Math.abs(delta[i]));if(Math.abs(delta[i])>1e-7)changed++;}
  function check(a,b,d){
   const old=Math.abs(values[a]-values[b])/d;
   const now=Math.abs(values[a]+delta[a]-values[b]-delta[b])/d;
   before=Math.max(before,old);after=Math.max(after,now);
   if(old>limit+1e-8)badBefore++;if(now>limit+1e-8)badAfter++;
  }
  for(let y=0;y<h;y++)for(let x=0;x<w;x++){
   const i=y*w+x;
   if(x+1<w)check(i,i+1,xs[x+1]-xs[x]);
   if(y+1<h)check(i,i+w,ys[y+1]-ys[y]);
  }
  return {delta,stats:{before,after,badBefore,badAfter,maxChange,changed,samples:n}};
 },
 latticeAxis(q,step,tiles){
  const local=[];for(let i=0;i<q;i+=step)local.push(i);local.push(q);
  const global=[];for(let t=0;t<tiles;t++)for(let i=0;i<local.length-1;i++)global.push(t*q+local[i]);
  global.push(tiles*q);return {local,global};
 },
 gridDelta(grid,x,y){
  if(!grid)return 0;
  const bracket=(a,v)=>{
   v=Math.max(a[0],Math.min(a[a.length-1],v));
   let lo=0,hi=a.length-1;
   while(hi-lo>1){const mid=(lo+hi)>>1;if(a[mid]<=v)lo=mid;else hi=mid;}
   return [lo,(v-a[lo])/(a[hi]-a[lo])];
  };
  const [i,u]=bracket(grid.x,x),[j,v]=bracket(grid.y,y),w=grid.x.length,d=grid.delta;
  const a=j*w+i;
  return (1-v)*((1-u)*d[a]+u*d[a+1])+v*((1-u)*d[a+w]+u*d[a+w+1]);
 },
 key(p){return p.join(",");},
 opposite(side){return {east:"west",south:"north",west:"east",north:"south"}[side];},
 weight(d,width){const t=Math.max(0,Math.min(1,1-d/width));return t*t*(3-2*t);},
 plan(info,profiles,base,scope,options){
  const n=info.samples,q=n-1,spacing=info.spacing_m,tol=info.tolerance_m;
  const width=Math.max(1,Math.min(q/2,options.width/spacing));
  const strength=Math.max(0,Math.min(1,options.strength));
  const keys=info.tiles.map(t=>t.x+","+t.y),allowed=new Set(scope);
  const offsets=new Map(keys.map(k=>[k,base.get(k)||0]));
  const rows=info.seams.map((s,i)=>({s,a:this.key(s.a),b:this.key(s.b),p:profiles[i]}));
  const incident=k=>rows.filter(r=>r.a===k||r.b===k);
  // A tile with even one acceptable original edge is a vertical reference.
  // This deliberately leaves ambiguous large seams unresolved.
  const suspect=new Set(keys.filter(k=>allowed.has(k)&&incident(k).length&&
   incident(k).every(r=>r.s.stats.over_tolerance>0)));
  const mean=(a,b)=>a.reduce((s,v,i)=>s+b[i]-v,0)/a.length;
  if(options.align){
   // Anchor wholly free connected components to their first tile.
   const visited=new Set(),fixed=new Set();
   for(const start of suspect){
    if(visited.has(start))continue;
    const queue=[start];visited.add(start);let anchored=false;
    for(let i=0;i<queue.length;i++)for(const r of incident(queue[i])){
     const other=r.a===queue[i]?r.b:r.a;
     if(!suspect.has(other)){anchored=true;continue;}
     if(!visited.has(other)){visited.add(other);queue.push(other);}
    }
    if(!anchored)fixed.add(queue.sort()[0]);
   }
   for(let it=0;it<1000;it++){
    let change=0;
    for(const k of suspect){
     if(fixed.has(k))continue;
     let total=0,count=0;
     for(const r of incident(k)){
      const d=mean(r.p.a_m,r.p.b_m);
      total+=r.p.a_m.length*(k===r.a?offsets.get(r.b)+d:offsets.get(r.a)-d);
      count+=r.p.a_m.length;
     }
     const v=Math.max(-2000,Math.min(2000,total/count));
     change=Math.max(change,Math.abs(v-offsets.get(k)));offsets.set(k,v);
    }
    if(change<1e-7)break;
   }
  }
  const correction=new Map(),editable=new Set(),lockedCorners=new Map();
  const sides=["west","east","north","south"];
  const get=k=>{
   if(!correction.has(k))correction.set(k,Object.fromEntries(sides.map(s=>[s,new Float64Array(n)])));
   return correction.get(k);
  };
  // Edge blending is explicit, and only originally isolated suspects or
  // sub-tolerance residuals can be edited. Large ambiguous seams stay visible.
  if(options.stitch&&strength>0){
   for(const r of rows){
    const da=offsets.get(r.a),db=offsets.get(r.b);
    const st=TerrainCamera.offsetStats(r.p.a_m,r.p.b_m,da,db,tol);
    if(st.max_abs_m<1e-9)continue;
    const small=st.max_abs_m<=tol+1e-9;
    const ea=allowed.has(r.a)&&(small||suspect.has(r.a));
    const eb=allowed.has(r.b)&&(small||suspect.has(r.b));
    if(!ea&&!eb)continue;
    const a=ea?get(r.a)[r.s.side]:null,b=eb?get(r.b)[this.opposite(r.s.side)]:null;
    if(ea)editable.add(r.a);if(eb)editable.add(r.b);
    for(let i=0;i<n;i++){
     const d=r.p.b_m[i]+db-r.p.a_m[i]-da;
     if(a)a[i]=d*strength*(b?0.5:1);
     if(b)b[i]=-d*strength*(a?0.5:1);
    }
   }
   // Reconcile each shared corner once. Prefer untouched references, then
   // non-suspect terrain. Keep inconsistent reference corners unresolved.
   const corners=new Map();
   function add(k,side,index,z){
    const [x,y]=k.split(",").map(Number);
    const gx=x+(side==="east"||((side==="north"||side==="south")&&index===q)?1:0);
    const gy=y+(side==="south"||((side==="west"||side==="east")&&index===q)?1:0);
    const ck=gx+","+gy;
    if(!corners.has(ck))corners.set(ck,new Map());
    const group=corners.get(ck);
    if(!group.has(k))group.set(k,{z:z+offsets.get(k),ends:[]});
    group.get(k).ends.push([side,index]);
   }
   for(const r of rows)for(const i of [0,q]){
    add(r.a,r.s.side,i,r.p.a_m[i]);add(r.b,this.opposite(r.s.side),i,r.p.b_m[i]);
   }
   for(const [ck,group] of corners){
    const all=[...group],refs=all.filter(([k])=>!editable.has(k));
    const stable=refs.length?refs:all.filter(([k])=>!suspect.has(k));
    const chosen=stable.length?stable:all;
    if(refs.length&&Math.max(...refs.map(([,v])=>v.z))-Math.min(...refs.map(([,v])=>v.z))>tol){
     lockedCorners.set(ck,true);
    }
    const target=chosen.reduce((s,[,v])=>s+v.z,0)/chosen.length;
    for(const [k,v] of all){
     if(!editable.has(k))continue;
     const [x,y]=k.split(",").map(Number),[gx,gy]=ck.split(",").map(Number);
     const ends=[[gx===x?"west":"east",gy===y?0:q],[gy===y?"north":"south",gx===x?0:q]];
     const c=get(k),desired=(target-v.z)*strength;
     for(const [side,i] of ends){
      const arr=c[side],delta=desired-arr[i];
      for(let j=0;j<=Math.ceil(width)&&j<=q;j++){
       const at=i===0?j:q-j;
       arr[at]+=delta*this.weight(j,width);
      }
     }
    }
   }
  }
  const edge=(k,s,i)=>correction.get(k)?.[s][i]||0;
  const adjusted=rows.map(r=>{
   const a=r.p.a_m.map((v,i)=>v+offsets.get(r.a)+edge(r.a,r.s.side,i));
   const b=r.p.b_m.map((v,i)=>v+offsets.get(r.b)+edge(r.b,this.opposite(r.s.side),i));
   return {...r,a_m:a,b_m:b,stats:TerrainCamera.offsetStats(a,b,0,0,tol)};
  });
  const before=rows.map(r=>TerrainCamera.offsetStats(r.p.a_m,r.p.b_m,base.get(r.a)||0,base.get(r.b)||0,tol));
  const summarize=stats=>({major:stats.filter(s=>s.over_tolerance).length,
   max:Math.max(0,...stats.map(s=>s.max_abs_m)),
   rms:Math.sqrt(stats.reduce((a,s)=>a+s.rmse_m*s.rmse_m*s.samples,0)/Math.max(1,stats.reduce((a,s)=>a+s.samples,0)))});
  return {offsets,correction,width,suspect,adjusted,before:summarize(before),after:summarize(adjusted.map(r=>r.stats)),
   lockedCorners:lockedCorners.size,changed:keys.filter(k=>Math.abs(offsets.get(k)-(base.get(k)||0))>1e-8||correction.has(k))};
 },
 delta(c,x,y,q,width){
  if(!c)return 0;
  const w=this.weight(x,width),e=this.weight(q-x,width),n=this.weight(y,width),s=this.weight(q-y,width);
  return w*c.west[y]+e*c.east[y]+n*c.north[x]+s*c.south[x]
    -w*n*c.west[0]-w*s*c.west[q]-e*n*c.east[0]-e*s*c.east[q];
 }
};

// Environmental geometry is separate from heightfields. Positions are viewer-grid metres,
// Z up; quaternion is XYZW. Meshes use local coordinates, instances share GPU buffers.
const TerrainEnvironment={
 validate(d){
  if(!d||d.schema!=="ai3d.environment-preview.v1"||d.coordinate_space!=="viewer_grid_m_z_up"||
     !Array.isArray(d.meshes)||!Array.isArray(d.placements)||d.meshes.length>128||d.placements.length>20000)
   throw Error("Invalid environmental manifest");
  const ids=new Set();let vertices=0,indices=0;
  const vec=(a,n)=>Array.isArray(a)&&a.length===n&&a.every(v=>Number.isFinite(v)&&Math.abs(v)<=1e7);
  for(const m of d.meshes){
   if(typeof m.id!=="string"||!m.id||ids.has(m.id)||!Array.isArray(m.positions)||!Array.isArray(m.indices)||
      m.positions.length<9||m.positions.length%3||m.indices.length<3||m.indices.length%3||
      !m.positions.every(v=>Number.isFinite(v)&&Math.abs(v)<=1e7)||
      !m.indices.every(i=>Number.isInteger(i)&&i>=0&&i<m.positions.length/3)||
      !vec(m.color,3)||m.color.some(v=>v<0||v>1))throw Error("Invalid environmental mesh");
   ids.add(m.id);vertices+=m.positions.length/3;indices+=m.indices.length;
   if(vertices>500000||indices>3000000)throw Error("Environmental geometry budget exceeded");
  }
  for(const p of d.placements){
   if(!ids.has(p.mesh)||!vec(p.position_m,3)||!vec(p.rotation_xyzw,4)||!vec(p.scale,3)||
      p.scale.some(v=>v<=0||v>1000)||Math.abs(Math.hypot(...p.rotation_xyzw)-1)>1e-4)
    throw Error("Invalid environmental placement");
  }
  return d;
 },
 // Original procedural rock: asymmetrical, stratified rings with a wider cap.
 bakePlacement(m,p){
  const positions=[];
  for(let i=0;i<m.positions.length;i+=3){
   const v=m.positions.slice(i,i+3).map((x,k)=>x*p.scale[k]);
   const r=WalkCollision.rotate(p.rotation_xyzw,v);
   positions.push(...r.map((x,k)=>x+p.position_m[k]));
  }
  return {mesh:{...m,positions},placement:{mesh:m.id,position_m:[0,0,0],scale:[1,1,1],rotation_xyzw:[0,0,0,1]}};
 },
 fixtureMesh(){
  const positions=[],indices=[],n=16;
  const rings=[[0,.72],[.04,.87],[.14,.76],[.29,.63],[.40,.69],[.54,.53],[.67,.58],[.76,.77],[.82,1.02],[.90,.94],[.97,.62],[1,.30]];
  for(let j=0;j<rings.length;j++){
   const [z,r]=rings[j];
   for(let i=0;i<n;i++){
    const a=i*Math.PI*2/n,noise=1+.14*Math.sin(3*a+j*.55)+.10*Math.cos(5*a-j*.71);
    positions.push(12*r*noise*Math.cos(a)+3*z,10*r*noise*Math.sin(a)-2*z,95*z+Math.sin(a*3+j)*.65*(j===0?0:1));
   }
  }
  for(let j=0;j<rings.length-1;j++)for(let i=0;i<n;i++){
   const a=j*n+i,b=j*n+(i+1)%n,c=a+n,d=b+n;indices.push(a,b,d,a,d,c);
  }
  const top=positions.length/3;positions.push(3,-2,95.2);
  const bottom=positions.length/3;positions.push(0,0,0);
  for(let i=0;i<n;i++){indices.push(top,(rings.length-1)*n+i,(rings.length-1)*n+(i+1)%n);indices.push(bottom,(i+1)%n,i);}
  return {id:"original-hoodoo",positions,indices,color:[.77,.49,.29]};
 },
 fixtureSamples(q,spacing){
  const center=Math.floor(q/2), offsets=[[-70,-40],[0,0],[65,35],[-30,65],[70,-50],[-65,50]];
  return offsets.map(([dx,dy],i)=>({sx:Math.max(0,Math.min(q,center+Math.round(dx/spacing))),
   sy:Math.max(0,Math.min(q,center+Math.round(dy/spacing))),angle:i*1.17,scale:[.8+i*.10,.85+i*.07,[1.3,1.65,.85,.65,1.05,.48][i]]}));
 },
 fixture(samples,points){
  if(samples.length!==points.length||points.some(p=>!Array.isArray(p.grid_m)||p.grid_m.length!==2||!Number.isFinite(p.elevation_m)))throw Error("Invalid fixture anchors");
  return this.validate({schema:"ai3d.environment-preview.v1",coordinate_space:"viewer_grid_m_z_up",
   meshes:[this.fixtureMesh()],placements:samples.map((s,i)=>({mesh:"original-hoodoo",
    position_m:[...points[i].grid_m,points[i].elevation_m-3],
    rotation_xyzw:[0,0,Math.sin(s.angle/2),Math.cos(s.angle/2)],scale:s.scale}))});
 }
};
if(typeof module!=="undefined")module.exports=Object.assign(TerrainCamera,{normalize:TerrainNormalize,environment:TerrainEnvironment});

// Root-cell paging is an approximation, not geometry-frustum culling.
// Hard caps apply to resident pages, including candidate previews.
const TerrainStream={
 destinations(index,entries=[]){
  const facilities=new Map((index.facilities||[]).map(g=>[g.id,g]));
  const seen=new Set(),result=[];
  for(const r of entries){
   if(r.category!=="facility"){result.push(r);continue;}
   const g=facilities.get(r.facility_id);
   if(g){
    seen.add(g.id);
    result.push({...r,label:g.label,facility_id:g.id,page_ids:g.page_ids.slice(),position_m:r.position_m||g.root_position_m,root_position_m:g.root_position_m});
   }else result.push({...r,page_ids:[]});
  }
  for(const g of facilities.values())if(!seen.has(g.id)){
   result.push({id:"facility:"+g.id,category:"facility",label:g.label,facility_id:g.id,
    definition:g.definition,position_m:g.root_position_m,root_position_m:g.root_position_m,
    page_ids:g.page_ids.slice(),evidence:"registered facility root; entrance and activation unverified"});
  }
  return result;
 },
 nearbyNested(index,spatial,focus,previous=null){
  if(!spatial?.facility_pages)return {facility:null,reason:"no spatial index",candidates:[]};
  const distance=b=>Math.hypot(...focus.map((v,i)=>Math.max(b.lo[i]-v,0,v-b.hi[i])));
  const candidates=(index.facilities||[]).filter(g=>g.nested_interior&&g.page_ids.length).map(g=>{
   let near=Infinity;
   for(const id of g.page_ids){
    const b=spatial.facility_pages[id];if(!b)continue;
    for(const r of b.regions?.length?b.regions:[b])near=Math.min(near,distance(r));
   }
   return {id:g.id,near};
  }).filter(r=>r.near<=32).sort((a,b)=>a.near-b.near||a.id.localeCompare(b.id));
  const entry=candidates.filter(r=>r.near<=12);
  // Bounds are evidence of nearby geometry, not evidence of native variant activation.
  // Never automatically combine competing nested candidates.
  if(entry.length>1)return {facility:null,reason:"ambiguous nearby interiors; choose a destination",candidates};
  const retained=candidates.find(r=>r.id===previous);
  const chosen=entry[0]||retained;
  return {facility:chosen?index.facilities.find(g=>g.id===chosen.id):null,reason:chosen?"nearby candidate":"no nearby interior",candidates};
 },
 isBlockedStation(p){return !!p?.supplemental&&/(?:^|_)BlockedEcolab(?:_|$)/i.test((p.label||"").replace(/^Additional: /,""));},
 plan(index,focus,span,tileSize,includeCandidates){
  if(span>tileSize*5)return index.overview?[index.overview]:[];
  const dist=c=>Math.hypot((c.x+.5)*tileSize-focus[0],(c.y+.5)*tileSize-focus[1]);
  const near=index.cells.filter(c=>dist(c)<=Math.max(tileSize*1.25,span*.8+tileSize*.7)).sort((a,b)=>dist(a)-dist(b));
  const ordered=[];
  // Nearest cell first; interleave primary and candidate detail when opted in.
  for(const c of near){
   const primary=c.pages.filter(id=>!index.pages[id].candidate),candidate=c.pages.filter(id=>index.pages[id].candidate&&!index.pages[id].block_landscape);
   for(let i=0;i<Math.max(primary.length,includeCandidates?candidate.length:0);i++){
    if(primary[i])ordered.push(primary[i]);
    if(includeCandidates&&candidate[i])ordered.push(candidate[i]);
   }
  }
  return this.budget(index,ordered);
 },
 spatialPlan(index,spatial,focus,radius,includeCandidates){
  const bin=spatial.bin_m,ids=new Set(spatial.broad);
  for(let y=Math.floor((focus[1]-radius)/bin);y<=Math.floor((focus[1]+radius)/bin);y++)for(let x=Math.floor((focus[0]-radius)/bin);x<=Math.floor((focus[0]+radius)/bin);x++)for(const id of spatial.bins[x+","+y]||[])ids.add(id);
  const distance=id=>Math.hypot(...focus.map((v,i)=>Math.max(spatial.pages[id].lo[i]-v,0,v-spatial.pages[id].hi[i])));
  const near=[...ids].filter(id=>index.pages[id]&&spatial.pages[id]&&!index.pages[id].block_landscape&&(includeCandidates||!index.pages[id].candidate)&&distance(id)<=radius);
  near.sort((a,b)=>distance(a)-distance(b)||a.localeCompare(b));
  // Keep both kinds represented when candidate rendering is explicitly enabled.
  const p=near.filter(id=>!index.pages[id].candidate),c=near.filter(id=>index.pages[id].candidate),ordered=[];
  for(let i=0;i<Math.max(p.length,c.length);i++){if(p[i])ordered.push(p[i]);if(c[i])ordered.push(c[i]);}
  return this.budget(index,ordered);
 },
 // Candidate detail has its own pool, and is selected horizontally so a
 // deep interior is not excluded just because the player is on the surface.
 candidateSelection(index,spatial,focus,radius,pool="facility",includeBlocked=false){
  if(!spatial)return {selected:[],nearby:0,groups:0,completeGroups:0};
  const groups=new Map();
  const xy=id=>Math.hypot(...focus.slice(0,2).map((v,i)=>Math.max(spatial.pages[id].lo[i]-v,0,v-spatial.pages[id].hi[i])));
  const z=id=>Math.max(spatial.pages[id].lo[2]-focus[2],0,focus[2]-spatial.pages[id].hi[2]);
  // Only indexed world detail: facility-only copies of primary geometry
  // are deliberately absent from the spatial index.
  for(const id of Object.keys(spatial.pages)){
   const p=index.pages[id];if(!p?.candidate||p.block_landscape)continue;
   if(pool==="facility"?p.supplemental:!p.supplemental||p.supplemental_kind!==pool)continue;
   if(!includeBlocked&&this.isBlockedStation(p))continue;
   const key=p.facility_id?"facility:"+p.facility_id:"page:"+id;
   if(!groups.has(key))groups.set(key,[]);
   groups.get(key).push(id);
  }
  const near=[...groups.entries()].map(([key,ids])=>({key,ids,distance:Math.min(...ids.map(xy)),vertical:Math.min(...ids.map(z))}))
   .filter(g=>g.distance<=radius).sort((a,b)=>a.distance-b.distance||a.vertical-b.vertical||a.key.localeCompare(b.key));
  const selected=[];let triangles=0,placements=0,meshes=0,completeGroups=0;
  const limits=pool==="vegetation"?[8,6000000,20000,128]:pool==="assembly"?[8,8000000,20000,256]:[12,12000000,30000,384];
  const fits=(n,t,p,m)=>selected.length+n<=limits[0]&&triangles+t<=limits[1]&&placements+p<=limits[2]&&meshes+m<=limits[3];
  const add=id=>{const p=index.pages[id];selected.push(id);triangles+=p.draw_triangles;placements+=p.placements;meshes+=p.meshes;};
  for(const g of near){
   g.ids.sort((a,b)=>xy(a)-xy(b)||z(a)-z(b)||a.localeCompare(b));
   const sum=k=>g.ids.reduce((n,id)=>n+index.pages[id][k],0);
   if(fits(g.ids.length,sum("draw_triangles"),sum("placements"),sum("meshes"))){
    for(const id of g.ids)add(id);completeGroups++;
   }else{
    // Oversized groups can be inspected partially, with omissions reported.
    for(const id of g.ids){const p=index.pages[id];if(fits(1,p.draw_triangles,p.placements,p.meshes))add(id);}
   }
  }
  return {selected,nearby:near.reduce((n,g)=>n+g.ids.length,0),groups:near.length,completeGroups};
 },
 landscapePlan(index,spatial,focus,radius){
  return this.landscapeSelection(index,spatial,focus,radius).selected;
 },
 landscapeSelection(index,spatial,focus,radius){
  if(!spatial)return {selected:[],nearby:0};
  const near=Object.keys(index.pages).filter(id=>index.pages[id].block_landscape&&spatial.pages[id]);
  const distance=id=>Math.hypot(...focus.slice(0,2).map((v,i)=>Math.max(spatial.pages[id].lo[i]-v,0,v-spatial.pages[id].hi[i])));
  const within=near.filter(id=>distance(id)<=radius);
  within.sort((a,b)=>distance(a)-distance(b)||a.localeCompare(b));
  // Separate bounded pool. Prioritize horizontal coverage, including terrain
  // above the player; vertical distance would suppress missing supporting hills.
  const selected=[];let triangles=0,meshes=0;
  for(const id of within){
   const p=index.pages[id];
   if(selected.length>=16||triangles+p.draw_triangles>2000000||meshes+p.meshes>384)continue;
   selected.push(id);triangles+=p.draw_triangles;meshes+=p.meshes;
  }
  return {selected,nearby:within.length};
 },
 facilityPlan(index,spatial,facility,focus,options={}){
  const ids=facility.page_ids.filter(id=>index.pages[id]);
  const boxes=spatial?.facility_pages||{};
  // Use the actual eye/feet position, quantized to 2 m to reduce page churn.
  const pos=focus.map(v=>Math.round(v/2)*2),resident=new Set(options.resident||[]);
  const distance=b=>Math.hypot(...pos.map((v,i)=>Math.max(b.lo[i]-v,0,v-b.hi[i])));
  const centerDistance=b=>Math.hypot(...pos.map((v,i)=>v-(b.lo[i]+b.hi[i])/2));
  const scores=new Map(ids.map((id,i)=>{
   const b=boxes[id]||spatial?.pages?.[id];
   if(!b)return [id,[Infinity,Infinity,i]];
   const regions=b.regions?.length?b.regions:[b];
   let near=Infinity,center=Infinity;
   for(const r of regions){const a=distance(r),c=centerDistance(r);if(a<near||a===near&&c<center){near=a;center=c;}}
   // Nearby nested architecture gets first claim on the existing hard budget.
   const label=index.pages[id].label||"",dressing=/_Props|_Foliage/i.test(label)?1:0;
   const structural=!!index.pages[id].nested_interior&&/^Interior: SE_Ecolab_Geological_\d+(?:_Art(?:_\d+)?|_Cave_\d+)?$/i.test(label);
   const retained=resident.has(id)&&near<=64,rankDistance=Math.max(0,near-(retained?8:0));
   return [id,[Math.floor(rankDistance/8),dressing,rankDistance,center,i,index.pages[id].nested_landscape&&near<=8?-1:structural&&near<=64?0:1,near,retained]];
  }));
  const ordered=ids.slice().sort((a,b)=>{
   const x=scores.get(a),y=scores.get(b);
   const ax=Number.isFinite(x[0]),by=Number.isFinite(y[0]);
   if(ax!==by)return ax?-1:1;
   if(!ax)return ids.indexOf(a)-ids.indexOf(b);
   if(x[5]!==y[5])return x[5]-y[5];
   for(let i=0;i<5;i++)if(x[i]!==y[i])return x[i]-y[i];
   return 0;
  });
  const limits={pages:8,draw_triangles:24000000,placements:60000,meshes:384};
  const details={};
  const terrainLimits={pages:12,draw_triangles:2000000,placements:1024,meshes:192};
  const terrainOrder=ordered.filter(id=>index.pages[id].nested_landscape);
  const architectureOrder=ordered.filter(id=>!index.pages[id].nested_landscape);
  const wholeLimits={pages:48,draw_triangles:32000000,placements:80000,meshes:1536};
  const totalCost={pages:ids.length,draw_triangles:0,placements:0,meshes:0};
  for(const id of ids)for(const k of ["draw_triangles","placements","meshes"])totalCost[k]+=index.pages[id][k];
  const wholeRequested=!!options.whole&&!!facility.nested_interior;
  const wholeReasons=Object.keys(wholeLimits).filter(k=>!Number.isFinite(totalCost[k])||totalCost[k]>wholeLimits[k]);
  const whole=wholeRequested&&!wholeReasons.length;
  const terrainSelected=whole?terrainOrder:this.budget(index,terrainOrder,details,terrainLimits);
  const selected=whole?ids.slice():[...terrainSelected,...this.budget(index,architectureOrder,details,limits)];
  if(whole)for(const id of ids)details[id]={selected:true,budget_reasons:[]};
  const pages=ordered.map(id=>{
   const p=index.pages[id],score=scores.get(id),indexed=Number.isFinite(score[0]);
   return {id,label:p.label||"",priority_structure:indexed&&score[5]<=0,
    distance_m:indexed?score[6]:null,residency_bias:indexed&&!!score[7],draw_triangles:p.draw_triangles,placements:p.placements,meshes:p.meshes,
    selected:details[id].selected,budget_reasons:details[id].budget_reasons};
  });
  const nearby=pages.filter(p=>p.priority_structure);
  const used={pages:selected.length,draw_triangles:0,placements:0,meshes:0};
  for(const id of selected)for(const k of ["draw_triangles","placements","meshes"])used[k]+=index.pages[id][k];
  return {selected,total:ids.length,indexed:ids.filter(id=>boxes[id]||spatial?.pages?.[id]).length,
   structural_radius_m:64,nearby_structure_pages:nearby.length,
   selected_structure_pages:nearby.filter(p=>p.selected).length,limits:whole?wholeLimits:Object.fromEntries(Object.keys(limits).map(k=>[k,limits[k]+(terrainOrder.length?terrainLimits[k]:0)])),used,pages,
   whole_facility:{requested:wholeRequested,active:whole,limits:wholeLimits,total_cost:totalCost,budget_reasons:wholeRequested?wholeReasons:[]},
   terrain:{selected:terrainSelected,total:terrainOrder.length,limits:terrainLimits},architecture_limits:limits};
 },
 budget(index,ordered,details=null,limits={pages:8,draw_triangles:24000000,placements:60000,meshes:384}){
  let triangles=0,placements=0,meshes=0;const result=[];
  for(const id of ordered){
   const p=index.pages[id],reasons=[];
   if(result.length>=limits.pages)reasons.push("pages");
   if(triangles+p.draw_triangles>limits.draw_triangles)reasons.push("draw_triangles");
   if(placements+p.placements>limits.placements)reasons.push("placements");
   if(meshes+p.meshes>limits.meshes)reasons.push("meshes");
   if(details)details[id]={selected:!reasons.length,budget_reasons:reasons};
   if(reasons.length)continue;
   result.push(id);triangles+=p.draw_triangles;placements+=p.placements;meshes+=p.meshes;
  }
  return result;
 }
};
// Diagnostic collision uses displayed triangles, never inferred invisible floors.
const WalkCollision={
 sub:(a,b)=>a.map((v,i)=>v-b[i]),
 dot:(a,b)=>a.reduce((s,v,i)=>s+v*b[i],0),
 cross:(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]],
 rotate(q,v){const t=this.cross(q,v),u=this.cross(q,t.map((x,i)=>x+q[3]*v[i]));return v.map((x,i)=>x+2*u[i]);},
 triangle(o,d,a,b,c,max){
  const e=this.sub(b,a),f=this.sub(c,a),p=this.cross(d,f),det=this.dot(e,p);
  if(Math.abs(det)<1e-9)return null;
  const v=this.sub(o,a),u=this.dot(v,p)/det;if(u< -1e-7||u>1+1e-7)return null;
  const q=this.cross(v,e),w=this.dot(d,q)/det;if(w< -1e-7||u+w>1+1e-7)return null;
  const t=this.dot(f,q)/det;if(t<0||t>max)return null;
  const n=this.cross(e,f),len=Math.hypot(...n);return len>1e-10?{t,n:n.map(x=>x/len)}:null;
 },
 box(o,d,lo,hi,max){
  let a=0,b=max;
  for(let i=0;i<3;i++){
   if(Math.abs(d[i])<1e-12){if(o[i]<lo[i]||o[i]>hi[i])return false;continue;}
   const x=(lo[i]-o[i])/d[i],y=(hi[i]-o[i])/d[i];a=Math.max(a,Math.min(x,y));b=Math.min(b,Math.max(x,y));if(a>b)return false;
  }return true;
 },
 // Local-space BVH is built lazily for meshes actually approached.
 tree(mesh){
  if(mesh.tree)return mesh.tree;
  const p=mesh.p,idx=mesh.i;
  const build=(ids,depth)=>{
   const lo=[Infinity,Infinity,Infinity],hi=[-Infinity,-Infinity,-Infinity];
   for(const t of ids)for(let j=0;j<3;j++)for(let k=0;k<3;k++){const v=p[idx[t*3+j]*3+k];lo[k]=Math.min(lo[k],v);hi[k]=Math.max(hi[k],v);}
   if(ids.length<=24||depth>=24)return {lo,hi,ids};
   const k=hi.map((v,i)=>v-lo[i]).indexOf(Math.max(...hi.map((v,i)=>v-lo[i]))),mid=(lo[k]+hi[k])/2;
   const left=[],right=[];
   for(const t of ids){const c=(p[idx[t*3]*3+k]+p[idx[t*3+1]*3+k]+p[idx[t*3+2]*3+k])/3;(c<mid?left:right).push(t);}
   if(!left.length||!right.length)return {lo,hi,ids};
   return {lo,hi,left:build(left,depth+1),right:build(right,depth+1)};
  };
  return mesh.tree=build(Array.from({length:idx.length/3},(_,i)=>i),0);
 },
 meshRay(mesh,o,d,max,normalTransform,accept){
  if(!this.box(o,d,mesh.lo,mesh.hi,max))return null;
  let best=null;
  const vertex=i=>Array.from(mesh.p.subarray(i*3,i*3+3));
  const visit=node=>{
   if(!this.box(o,d,node.lo,node.hi,best?best.t:max))return;
   if(node.ids){for(const t of node.ids){
    const i=t*3,h=this.triangle(o,d,vertex(mesh.i[i]),vertex(mesh.i[i+1]),vertex(mesh.i[i+2]),best?best.t:max);
    if(h){const n=normalTransform(h.n);if(accept(n))best={t:h.t,n};}
   }}else{visit(node.left);visit(node.right);}
  };
  visit(this.tree(mesh));return best;
 },
 prepare(m,placements){
  const p=new Float32Array(m.positions),i=new Uint32Array(m.indices),lo=[Infinity,Infinity,Infinity],hi=[-Infinity,-Infinity,-Infinity];
  for(let j=0;j<p.length;j++){lo[j%3]=Math.min(lo[j%3],p[j]);hi[j%3]=Math.max(hi[j%3],p[j]);}
  const center=lo.map((v,j)=>(v+hi[j])/2),extent=hi.map((v,j)=>(v-lo[j])/2);
  const instances=placements.map(r=>{
   const q=r.rotation_xyzw,s=r.scale,t=r.position_m;
   const c=this.rotate(q,center.map((v,j)=>v*s[j])).map((v,j)=>v+t[j]);
   const radius=Math.hypot(...extent.map((v,j)=>v*s[j]));
   return {q,s,t,c,radius};
  });
  return {p,i,lo,hi,instances};
 },
 nearby(groups,pos,radius){
  const result=[];
  for(const g of groups){const m=g.collider;if(!m)continue;for(const r of m.instances)
   if(Math.abs(r.c[0]-pos[0])<=r.radius+radius&&Math.abs(r.c[1]-pos[1])<=r.radius+radius&&Math.abs(r.c[2]-pos[2])<=r.radius+radius)result.push([m,r]);}
  return result;
 },
 envRay(candidates,o,d,max,accept){
  let best=null;
  for(const [m,r] of candidates){
   const inv=[-r.q[0],-r.q[1],-r.q[2],r.q[3]],a=this.rotate(inv,this.sub(o,r.t)).map((v,i)=>v/r.s[i]),b=this.rotate(inv,d).map((v,i)=>v/r.s[i]);
   const h=this.meshRay(m,a,b,best?best.t:max,n=>{const v=this.rotate(r.q,n.map((x,i)=>x/r.s[i])),l=Math.hypot(...v);return v.map(x=>x/l);},accept);
   if(h)best={...h,source:m.source||"mesh"};
  }return best;
 },
 // Vertical surface selection spans the complete local landscape column.
 // Ordinary props, roof meshes and cave interiors are not spawn surfaces.
 surfaceRay(meshes,groups,xy,masked){
  const candidates=[];let top=-Infinity,bottom=Infinity;
  for(const m of meshes){
   const n=m.axis.length,p=m.xyz,off=m.offset||0;
   if(xy[0]<p[0]||xy[0]>p[(n-1)*3]||xy[1]<p[1]||xy[1]>p[(n-1)*n*3+1])continue;
   top=Math.max(top,m.maxZ+off);bottom=Math.min(bottom,m.minZ+off);
  }
  for(const g of groups){
   const m=g.collider;if(!m||m.source!=="block landscape")continue;
   for(const r of m.instances){
    if(Math.abs(r.c[0]-xy[0])>r.radius||Math.abs(r.c[1]-xy[1])>r.radius)continue;
    candidates.push([m,r]);top=Math.max(top,r.c[2]+r.radius);bottom=Math.min(bottom,r.c[2]-r.radius);
   }
  }
  if(!Number.isFinite(top)||!Number.isFinite(bottom))return null;
  top+=1;const o=[xy[0],xy[1],top],dir=[0,0,-1],max=top-bottom+1;
  const accept=n=>Math.abs(n[2])>1e-6;
  const a=this.terrainRay(meshes,o,dir,max,masked,accept);
  const b=this.envRay(candidates,o,dir,a?a.t:max,accept);
  const h=b||a;
  return h?{...h,z:top-h.t}:null;
 },
 // A masked landscape may be replaced by a real structural floor. Limit
 // the fallback to nearby height, so an underground pivot cannot snap to
 // a distant roof or floor. Never invent a supporting surface.
 spawnSurface(meshes,landscapes,structures,position,masked){
  const terrain=this.surfaceRay(meshes,landscapes,position,masked);
  if(terrain)return terrain;
  const o=[position[0],position[1],position[2]+2],dir=[0,0,-1],max=52;
  const candidates=[];
  for(const g of structures){
   const m=g.collider;if(!m||m.source==="block landscape")continue;
   for(const r of m.instances){
    if(Math.abs(r.c[0]-o[0])<=r.radius&&Math.abs(r.c[1]-o[1])<=r.radius&&r.c[2]+r.radius>=o[2]-max&&r.c[2]-r.radius<=o[2])candidates.push([m,r]);
   }
  }
  const hit=this.envRay(candidates,o,dir,max,n=>Math.abs(n[2])>1e-6);
  return hit?{...hit,z:o[2]-hit.t}:null;
 },
 // Indoor spawn is bounded to the current level, never the exterior roof.
 facilitySurface(groups,position){
  const o=[position[0],position[1],position[2]+2],candidates=[];
  for(const g of groups){const m=g.collider;if(!m)continue;for(const r of m.instances){if(Math.abs(r.c[0]-o[0])<=r.radius&&Math.abs(r.c[1]-o[1])<=r.radius&&r.c[2]+r.radius>=o[2]-12&&r.c[2]-r.radius<=o[2])candidates.push([m,r]);}}
  const hit=this.envRay(candidates,o,[0,0,-1],12,n=>Math.abs(n[2])>=.55);
  return hit?{...hit,z:o[2]-hit.t}:null;
 },
 // Inspect each resident mesh instance independently from above its bounds.
 // The highest hit per instance is retained; this is not an all-face ray trace.
 columnHits(meshes,groups,xy,masked){
  const hits=[];const all=()=>true;
  for(const m of meshes){
   const n=m.axis.length,p=m.xyz;
   if(xy[0]<p[0]||xy[0]>p[(n-1)*3]||xy[1]<p[1]||xy[1]>p[(n-1)*n*3+1])continue;
   const top=m.maxZ+(m.offset||0)+1,o=[...xy,top],max=m.maxZ-m.minZ+2;
   const raw=this.terrainRay([m],o,[0,0,-1],max,false,all);
   const visible=this.terrainRay([m],o,[0,0,-1],max,masked,all);
   if(raw)hits.push({source:"base terrain",z:top-raw.t,visible:!!visible,normal:raw.n,tile:m.key||null});
  }
  for(const g of groups){
   const m=g.collider;if(!m)continue;
   for(let i=0;i<m.instances.length;i++){
    const r=m.instances[i];
    if(Math.abs(r.c[0]-xy[0])>r.radius||Math.abs(r.c[1]-xy[1])>r.radius)continue;
    const top=r.c[2]+r.radius+1;
    const hit=this.envRay([[m,r]],[...xy,top],[0,0,-1],2*r.radius+2,all);
    if(hit)hits.push({source:hit.source,z:top-hit.t,visible:true,normal:hit.n,mesh_id:g.meshId||null,page_id:g.pageId||null,instance_index:i});
   }
  }
  hits.sort((a,b)=>b.z-a.z);
  return {hit_count:hits.length,hits:hits.slice(0,100),truncated:hits.length>100};
 },
 terrainRay(meshes,o,d,max,masked,accept){
  let best=null;
  for(const m of meshes){
   const n=m.axis.length,p=m.xyz,off=m.offset||0,x0=p[0],x1=p[(n-1)*3],y0=p[1],y1=p[(n-1)*n*3+1];
   if(!this.box(o,d,[x0,y0,m.minZ+off],[x1,y1,m.maxZ+off],best?best.t:max))continue;
   const cell=(v,start,stride,k)=>{let a=0,b=n-1;while(b-a>1){const i=(a+b)>>1;if(p[start+i*stride+k]<=v)a=i;else b=i;}return a;};
   const end=o.map((v,i)=>v+d[i]*max);
   const xa=cell(Math.min(o[0],end[0]),0,3,0),xb=cell(Math.max(o[0],end[0]),0,3,0);
   const ya=cell(Math.min(o[1],end[1]),0,n*3,1),yb=cell(Math.max(o[1],end[1]),0,n*3,1);
   const vert=i=>[p[i*3],p[i*3+1],p[i*3+2]+off];
   for(let y=ya;y<=yb;y++)for(let x=xa;x<=xb;x++){
    if(masked&&m.hiddenQuads?.[y*(n-1)+x])continue;
    const a=y*n+x,b=a+1,c=a+n,e=c+1;
    for(const tri of [[a,b,e],[a,e,c]]){
     const h=this.triangle(o,d,...tri.map(vert),best?best.t:max);
     if(h&&accept(h.n))best={...h,source:"terrain"};
    }
   }
  }return best;
 }
};
class Terrain3D {
 constructor(info){
  this.info=info;this.cv=document.getElementById("terrain3d");this.el=id=>document.getElementById(id);
  this.gl=this.cv.getContext("webgl2",{antialias:true});
  if(!this.gl)throw Error("WebGL2 unavailable; 2D inspection remains available.");
  this.meshes=new Map();this.generation=0;this.profileGeneration=0;this.selected=null;this.offsets=new Map();this.edgeCache=new Map();this.history=[];this.normalPlan=null;this.normalBusy=false;
  this.environmentGroups=[];this.environmentGeneration=0;this.environmentLabel="";
  this.walk=null;this.walkKeys=new Set();this.hiddenMeshGroups=new Set();this.freeLook=false;
  this.streamGroups=new Map();this.streamEpoch=0;this.streamSignature="";this.streamTimer=null;
  this.yaw=-.65;this.pitch=.75;this.zoom=1;this.pan=[0,0];this.center=[0,0,0];this.homeCenter=[0,0,0];this.extent=1;
  this.tileSize=(info.samples-1)*info.spacing_m;
  const gl=this.gl;
  const vs=`#version 300 es
  precision highp float;
  layout(location=0) in vec3 pos;
  layout(location=1) in vec3 instancePosition;
  layout(location=2) in vec3 instanceScale;
  layout(location=3) in vec4 instanceRotation;
  uniform int environmentMode,firstPerson;
  uniform vec2 depthRange;
  uniform vec3 center;
  uniform vec2 rotation,pan,viewport;
  uniform float zoom,extent,exaggeration,zOffset;
  out vec3 world;
  out float elev;
  void main(){
   vec3 v=pos;
   if(environmentMode==1){
    v*=instanceScale;
    vec3 q=instanceRotation.xyz;
    v+=2.*cross(q,cross(q,v)+instanceRotation.w*v);
    v+=instancePosition;
   }
   vec3 p=v+vec3(0.,0.,zOffset)-center;p.z*=exaggeration;world=p;elev=v.z+zOffset;
   float c=cos(rotation.x),s=sin(rotation.x),cp=cos(rotation.y),sp=sin(rotation.y);
   float a=c*p.x-s*p.y,b=s*p.x+c*p.y;
   float vertical=cp*p.z-sp*b;
   float depth=cp*b+sp*p.z;
   vec2 screen=vec2(a,vertical)*zoom/extent;
   screen.x*=viewport.y/viewport.x;
   if(firstPerson==1){float z=-depth;float near=depthRange.x,far=depthRange.y;float f=1.428148;gl_Position=vec4(a*f*viewport.y/viewport.x,vertical*f,((far+near)*z-2.*far*near)/(far-near),z);}
   else gl_Position=vec4(screen+pan,clamp(-depth/(extent*20.0),-.99,.99),1.);
  }`;
  const fs=`#version 300 es
  precision highp float;
  in vec3 world;
  in float elev;
  uniform vec2 heights;
  uniform vec3 tint;
  uniform int lineMode,unlitDiagnostic;
  out vec4 color;
  void main(){
   if(lineMode==1){color=vec4(tint,1.);return;}
   float t=clamp((elev-heights.x)/max(.00001,heights.y-heights.x),0.,1.);
   vec3 low=vec3(.15,.28,.40),mid=vec3(.42,.52,.33),high=vec3(.83,.72,.52);
   vec3 base=t<.5?mix(low,mid,t*2.):mix(mid,high,(t-.5)*2.);
   if(lineMode==2)base=tint;
   if(unlitDiagnostic==1){color=vec4(base,1.);return;}
   vec3 n=normalize(cross(dFdx(world),dFdy(world)));
   if(n.z<0.)n=-n;
   float lit=.38+.62*max(0.,dot(n,normalize(vec3(-.45,-.35,1.))));
   color=vec4(base*lit,1.);
  }`;
  const shader=(kind,src)=>{const sh=gl.createShader(kind);gl.shaderSource(sh,src);gl.compileShader(sh);if(!gl.getShaderParameter(sh,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(sh));return sh;};
  this.program=gl.createProgram();const v=shader(gl.VERTEX_SHADER,vs),f=shader(gl.FRAGMENT_SHADER,fs);
  gl.attachShader(this.program,v);gl.attachShader(this.program,f);gl.linkProgram(this.program);
  gl.deleteShader(v);gl.deleteShader(f);
  if(!gl.getProgramParameter(this.program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(this.program));
  this.uniform={};for(const k of ["center","rotation","pan","viewport","zoom","extent","exaggeration","heights","tint","lineMode","zOffset","environmentMode","firstPerson","depthRange","unlitDiagnostic"])this.uniform[k]=gl.getUniformLocation(this.program,k);
  this.line=gl.createBuffer();
  this.el("scope3d").onchange=()=>{this.exitWalk();this.load();};
  this.el("detail3d").onchange=()=>{this.exitWalk();this.load();};
  this.el("height3d").oninput=()=>{this.el("heightlabel").textContent=this.el("height3d").value+"×";this.draw();};
  this.el("seams3d").onchange=()=>this.draw();
  this.el("terrainVisible").onchange=()=>this.draw();
  this.el("environmentVisible").onchange=()=>this.draw();
  this.el("fixture3d").onclick=()=>{this.stopStream();this.makeFixture();};
  this.el("autoStream").onchange=()=>{if(this.el("autoStream").checked){this.environmentGeneration++;this.clearEnvironment();this.el("environmentVisible").checked=true;this.scheduleStream(true);}else{this.stopStream();if(this.worldPages)this.chooseWorldCell();}};
  this.el("streamCandidates").onchange=()=>this.scheduleStream(true);
  this.el("autoNested").onchange=()=>this.scheduleStream(true);
  this.el("facilityStable").onchange=()=>this.scheduleStream(true);
  this.el("streamBlockedStations").onchange=()=>{this.scheduleStream(true);this.draw();};
  this.el("streamLandscapes").onchange=()=>{this.scheduleStream(true);this.draw();};
  this.el("probeLocal").onclick=()=>this.probeLocal();
  this.el("probeFloor").onclick=()=>this.probeLocal(true);
  this.el("isolateLoad").onclick=()=>this.loadIsolatedInstance();
  this.el("isolateMode").onchange=()=>this.draw();
  this.clipPlanes=TerrainCamera.clipPreset("default");this.customClipPlanes=this.clipPlanes.slice();
  const setClip=range=>{this.clipPlanes=range.slice();this.el("clipNear").value=range[0];this.el("clipFar").value=range[1];this.el("clipNearSlider").value=Math.log10(range[0]);this.el("clipFarSlider").value=Math.log10(range[1]);this.clipError="";this.draw();};
  this.el("depthRange").onchange=()=>setClip(this.el("depthRange").value==="custom"?this.customClipPlanes:TerrainCamera.clipPreset(this.el("depthRange").value));
  this.el("applyClip").onclick=()=>{
   const range=TerrainCamera.clipRange(this.el("clipNear").valueAsNumber,this.el("clipFar").valueAsNumber);
   if(!range){this.clipError="Invalid clipping: near 0.01–100 m; far greater than near, up to 50000 m. Keeping previous range.";this.draw();return;}
   this.customClipPlanes=range.slice();this.el("depthRange").value="custom";setClip(range);
  };
  for(const id of ["clipNear","clipFar"])this.el(id).addEventListener("keydown",e=>{if(e.key==="Enter"){e.preventDefault();this.el("applyClip").click();}});
  for(const [axis,id] of ["clipNearSlider","clipFarSlider"].entries())this.el(id).oninput=()=>{
   const range=TerrainCamera.clipSlider(this.clipPlanes,axis,this.el(id).valueAsNumber);
   if(!range)return;
   this.customClipPlanes=range.slice();this.el("depthRange").value="custom";setClip(range);
  };
  this.el("resetClip").onclick=()=>{this.el("depthRange").value="default";this.customClipPlanes=TerrainCamera.clipPreset("default");setClip(this.customClipPlanes);};
  this.el("unlitDiagnostic").onchange=()=>this.draw();
  this.depthBits=gl.getParameter(gl.DEPTH_BITS);
  this.el("isolateDown").onclick=()=>{this.exitWalk();this.setFreeLook(true);this.pitch=Math.PI/2;this.draw();};
  this.el("isolateClear").onclick=()=>{this.clearIsolatedInstance();this.draw();};
  this.el("probeFloorView").onclick=()=>{
   const audit=this.lastProbe?.facility_floor_audit,hit=audit?.floor_candidates?.[0];
   if(!hit||audit.facility_id!==this.el("facilitySelect").value)return;
   this.exitWalk();this.setFreeLook(true);this.center=[audit.position_m[0],audit.position_m[1],hit.z_m+1.7];this.pan=[0,0];
   this.scheduleStream(true);this.draw();this.el("probeStatus").textContent="Viewing floor candidate (not verified walkable): "+hit.page_id;
  };
  this.el("spatialStream").onchange=()=>this.scheduleStream(true);
  this.el("probeSave").onclick=()=>{if(!this.lastProbe)return;const url=URL.createObjectURL(new Blob([JSON.stringify(this.lastProbe,null,2)],{type:"application/json"}));const a=document.createElement("a");a.href=url;a.download="ai3d-local-probe.json";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};
  document.addEventListener("keydown",e=>{if(e.code==="KeyP"&&!e.repeat&&this.walk&&document.pointerLockElement===this.cv){e.preventDefault();this.probeLocal();}});
  this.el("probeHideMesh").onclick=()=>{
   const key=this.el("probeMeshSelect").value;if(!key)return;
   this.exitWalk();this.hiddenMeshGroups.add(key);this.el("probeMeshStatus").textContent=this.hiddenMeshGroups.size+" mesh groups hidden (preview only)";
   this.draw();this.probeLocal();
  };
  this.el("probeRestoreMesh").onclick=()=>{
   this.exitWalk();this.hiddenMeshGroups.clear();this.el("probeMeshStatus").textContent="All mesh groups restored";
   this.draw();this.probeLocal();
  };
  this.el("cameraLook").onclick=()=>{if(!this.walk){this.setFreeLook(!this.freeLook);this.draw();}};
  this.el("copyCameraXYZ").onclick=()=>{
   const p=this.walk||this.freeLook?this.center:TerrainCamera.lookOrigin(this.camera());
   ["jumpX","jumpY","jumpZ"].forEach((id,i)=>{this.el(id).value=p[i].toFixed(3);});
   this.el("jumpStatus").textContent="Current camera coordinates copied into fields";
  };
  this.el("jumpCamera").onclick=()=>{
   const p=["jumpX","jumpY","jumpZ"].map(id=>this.el(id).valueAsNumber);
   if(!p.every(v=>Number.isFinite(v)&&Math.abs(v)<=1e6)){this.el("jumpStatus").textContent="Enter finite XYZ coordinates in metres";return;}
   this.exitWalk();this.setFreeLook(true);this.center=p;this.pan=[0,0];this.pitch=0;
   this.scheduleStream(true);this.draw();
   this.el("jumpStatus").textContent="Viewing "+p.map(v=>v.toFixed(3)).join(", ")+" m (clearance not verified)";
  };
  this.el("walkStart").onclick=()=>this.startWalk(false);
  this.el("walkSurface").onclick=()=>this.startWalk(true);
  this.el("walkStop").onclick=()=>this.exitWalk();
  this.el("walkRespawn").onclick=()=>{if(this.walk){const w=this.walk;w.feet=w.spawn.slice();w.vz=0;w.grounded=false;w.fell=false;w.falls=0;w.acc=0;w.surfacePending=w.surface;w.surfaceError=null;this.scheduleStream(true);}};
  document.addEventListener("keydown",e=>{if(this.walk&&document.pointerLockElement===this.cv&&["KeyW","KeyA","KeyS","KeyD","ShiftLeft","ShiftRight"].includes(e.code)){e.preventDefault();this.walkKeys.add(e.code);}});
  document.addEventListener("keyup",e=>this.walkKeys.delete(e.code));
  document.addEventListener("pointerlockchange",()=>this.walkKeys.clear());
  window.addEventListener("blur",()=>this.walkKeys.clear());
  document.addEventListener("mousemove",e=>{if(this.walk&&document.pointerLockElement===this.cv){this.yaw-=e.movementX*.002;this.pitch=Math.max(-1.5,Math.min(1.5,this.pitch+e.movementY*.002));}});
  this.el("cameraDown").onclick=()=>{if(!this.walk)this.moveCameraZ(-50);};
  this.el("cameraUp").onclick=()=>{if(!this.walk)this.moveCameraZ(50);};
  this.el("cameraZ").onchange=()=>{const z=this.el("cameraZ").valueAsNumber;if(Number.isFinite(z))this.moveCameraZ(z-this.center[2]);};
  this.cv.onkeydown=e=>{if(e.key==="PageDown"||e.key==="PageUp"){e.preventDefault();this.moveCameraZ(e.key==="PageDown"?-25:25);}};
  const vi=this.info.visibility_preview;
  if(vi){
   this.el("visibilityControl").hidden=false;this.el("visibility3d").checked=true;
   this.el("visibility3d").onchange=()=>this.draw();
   this.el("visibilityStatus").textContent=vi.mask_tiles+" mask tiles · "+vi.rejected_tiles.length+" rejected · "+vi.cross_tile_edge_mismatches+" cross-tile edge mismatches · provisional";
  }
  this.el("environmentLoad").onclick=()=>this.loadEnvironment();
  this.el("environmentFocus").onclick=()=>this.focusEnvironment();
  this.el("environmentClear").onclick=()=>{this.stopStream();this.environmentGeneration++;this.clearEnvironment();this.el("environmentStatus").textContent="No environmental layer loaded.";this.draw();};
  this.el("reset3d").onclick=()=>{this.exitWalk();this.reset();this.draw();};
  this.el("world3d").onclick=()=>{this.exitWalk();const scope=this.el("scope3d");if(scope.value!=="world"){scope.value="world";this.load();}else{this.reset();this.draw();}};
  this.el("viewOnly3d").onclick=()=>{const b=this.el("viewOnly3d"),active=this.el("scene3d").classList.toggle("view-only");b.setAttribute("aria-pressed",String(active));b.textContent=active?"Show diagnostics":"Hide diagnostics";};
  const capture=this.el("savePreview3d");
  if(capture)capture.onclick=()=>{
   try{
    this.draw();
    const preview=document.createElement("canvas");
    const scale=Math.min(1,1280/Math.max(1,this.cv.width),720/Math.max(1,this.cv.height));
    preview.width=Math.max(1,Math.round(this.cv.width*scale));preview.height=Math.max(1,Math.round(this.cv.height*scale));
    preview.getContext("2d").drawImage(this.cv,0,0,preview.width,preview.height);
    preview.toBlob(blob=>{
     if(!blob){this.status("Preview capture failed.");return;}
     const url=URL.createObjectURL(blob),a=document.createElement("a");
     a.href=url;a.download="ai3d-world-preview.png";a.click();setTimeout(()=>URL.revokeObjectURL(url),10000);
     this.status("Preview captured. In Studio choose this image as the project preview.");
    },"image/png");
   }catch(e){this.status("Preview capture failed: "+e);}
  };
  this.el("full3d").onclick=()=>{if(document.fullscreenElement)document.exitFullscreen();else this.el("scene3d").requestFullscreen().catch(e=>this.status(String(e)));};
  this.el("edge3d").onchange=()=>this.profile();
  this.el("offset3d").onchange=()=>this.setOffset(this.el("offset3d").valueAsNumber);
  const nudge=sign=>{const n=this.el("step3d").valueAsNumber;if(Number.isFinite(n)&&n>0)this.setOffset(this.offset(this.selectedKey())+sign*n);};
  this.el("raise3d").onclick=()=>nudge(1);this.el("lower3d").onclick=()=>nudge(-1);
  this.el("resetTile3d").onclick=()=>this.setOffset(0);
  this.el("undo3d").onclick=()=>{const h=this.history.pop();if(h)this.applyOffset(h.key,h.old);};
  this.el("resetAll3d").onclick=()=>{if(this.offsets.size&&confirm("Reset all temporary offsets?")){this.offsets.clear();this.history=[];for(const m of this.meshes.values())m.offset=0;this.refreshEdits();}};
  this.el("normalize3d").onclick=()=>this.normalize();
  this.el("compare3d").onchange=()=>this.showNormalization();
  this.el("discard3d").onclick=()=>{this.normalPlan=null;this.showNormalization();this.el("normalStatus").textContent="Preview discarded; manual offsets restored.";};
  let drag=null;
  this.cv.onpointerdown=e=>{
   if(this.walk){e.preventDefault();this.cv.requestPointerLock();return;}
   if(drag||![0,1,2].includes(e.button))return;
   e.preventDefault();this.cv.focus({preventScroll:true});this.cv.setPointerCapture(e.pointerId);
   drag={id:e.pointerId,x:e.clientX,y:e.clientY,button:e.button,
    mode:TerrainCamera.dragMode(e.button,e.ctrlKey,e.shiftKey),startX:e.clientX,startY:e.clientY,moved:e.ctrlKey||e.shiftKey||e.button!==0};
   if(drag.mode==="look")this.setFreeLook(true);
   if(drag.mode==="orbit")this.setFreeLook(false);
   if(drag.mode==="orbit"&&!this.el("freePivot").checked){
    const screen=this.screen(e),camera=this.camera();
    const point=TerrainCamera.pick(screen,camera,this.meshes.values());
    // Rebase the camera without any visual jump. The picked world point
    // stays exactly under the initial cursor throughout the orbit.
    this.center=point;this.pan=TerrainCamera.project(point,camera);
   }
  };
  this.cv.oncontextmenu=e=>e.preventDefault();
  this.cv.onpointerup=e=>{
   if(drag?.id!==e.pointerId)return;
   const click=!drag.moved&&drag.button===0&&!e.ctrlKey&&!e.shiftKey&&Math.hypot(e.clientX-drag.startX,e.clientY-drag.startY)<=4;
   drag=null;
   if(click&&!this.freeLook){const hit=TerrainCamera.pickMesh(this.screen(e),this.camera(),this.meshes.values());
    if(hit){const t=this.info.tiles.find(t=>this.key(t.x,t.y)===hit.mesh.key);if(t)this.onTilePick?.(t);}}
  };
  this.cv.onpointercancel=this.cv.onlostpointercapture=e=>{if(drag?.id===e.pointerId)drag=null;};
  this.cv.onpointermove=e=>{
   if(!drag||drag.id!==e.pointerId)return;
   if(!drag.moved&&Math.hypot(e.clientX-drag.startX,e.clientY-drag.startY)<=4&&!e.ctrlKey)return;
   drag.moved=true;
   const dx=e.clientX-drag.x,dy=e.clientY-drag.y;drag.x=e.clientX;drag.y=e.clientY;
   const mode=TerrainCamera.dragMode(drag.button,e.ctrlKey,e.shiftKey);
   if(mode!==drag.mode){
    // Allow Ctrl to be pressed or released during the same drag.
    // Anchor at the current pointer when entering orbit; do not apply
    // the movement delta from the previous navigation mode.
    drag.mode=mode;
    if(mode==="look")this.setFreeLook(true);
    if(mode==="orbit")this.setFreeLook(false);
    if(mode==="orbit"&&!this.el("freePivot").checked){
     const camera=this.camera(),point=TerrainCamera.pick(this.screen(e),camera,this.meshes.values());
     this.center=point;this.pan=TerrainCamera.project(point,camera);
    }
    this.draw();return;
   }
   if(mode==="look"){const a=TerrainCamera.lookAngles(this.yaw,this.pitch,dx,dy);this.yaw=a.yaw;this.pitch=a.pitch;}
   else if(mode==="pan"&&this.freeLook){
    const speed=Math.max(.02,Math.min(2,this.extent/this.zoom/Math.max(1,this.cv.clientHeight)));
    this.center=TerrainCamera.lookMove(this.center,this.yaw,this.pitch,-dx*speed,dy*speed,0);
   }
   else if(mode==="pan"){this.pan[0]+=2*dx/this.cv.clientWidth;this.pan[1]-=2*dy/this.cv.clientHeight;}
   else{this.yaw+=dx*.008;this.pitch=Math.max(this.el("freePivot").checked?-1.56:.04,Math.min(1.56,this.pitch+dy*.008));}
   this.draw();
  };
  this.cv.addEventListener("wheel",e=>{
   e.preventDefault();if(this.walk)return;
   const screen=this.screen(e),delta=e.deltaY*(e.deltaMode===1?16:e.deltaMode===2?this.cv.clientHeight:1);
   if(e.shiftKey){this.moveCameraZ(-delta*(this.freeLook ? .05 : .25));return;}
   if(this.freeLook){this.center=TerrainCamera.lookMove(this.center,this.yaw,this.pitch,0,0,-Math.max(-50,Math.min(50,delta*.05)));this.draw();return;}
   const next=Math.max(.02,Math.min(4096,this.zoom*Math.exp(-delta*.001)));
   this.pan=TerrainCamera.zoomPan(this.pan,screen,this.zoom,next);
   this.zoom=next;this.draw();
  },{passive:false});
  this.observer=new ResizeObserver(()=>{this.draw();this.drawProfile();});this.observer.observe(this.cv);
  this.cv.addEventListener("webglcontextlost",e=>{e.preventDefault();this.status("WebGL context lost; reload the page to restore 3D.");this.lost=true;});
  this.initWorldPages();
 }
 status(s){this.el("status3d").textContent=s;}
 setFreeLook(enabled){
  if(enabled===this.freeLook)return;
  if(enabled){this.center=TerrainCamera.lookOrigin(this.camera());this.pan=[0,0];this.el("freePivot").checked=true;}
  this.freeLook=enabled;
  this.el("cameraLook").textContent=enabled?"Return to orbit view":"Free look camera";
  this.el("cameraLook").setAttribute("aria-pressed",String(enabled));
 }
 meshGroupKey(g){return g.pageId&&g.meshId?g.pageId+"/"+g.meshId:null;}
 meshGroupVisible(g){return !this.hiddenMeshGroups.has(this.meshGroupKey(g))&&(!this.el("autoStream").checked||this.el("streamBlockedStations").checked||!TerrainStream.isBlockedStation(this.worldPages?.pages[g.pageId]));}
 walkGroups(){
  if(!this.el("environmentVisible").checked)return [];
  const groups=this.el("autoStream").checked?[...this.streamGroups.entries()].filter(([id])=>!this.worldPages?.pages[id]?.block_landscape||this.el("streamLandscapes").checked).flatMap(([,e])=>e.groups):this.environmentGroups;
  return groups.filter(g=>this.meshGroupVisible(g)&&(g.collider?.source==="block landscape"||g.collider?.source==="nested landscape"||this.el("walkMeshes").checked));
 }
 resolveSurface(w,ids){
  // Only use the requested resident pages, not stale pages from the previous view.
  const groups=this.el("environmentVisible").checked&&this.el("streamLandscapes").checked&&this.el("autoStream").checked?
   ids.filter(id=>this.worldPages?.pages[id]?.block_landscape).flatMap(id=>this.streamGroups.get(id)?.groups||[]):[];
  const meshes=this.el("terrainVisible").checked?[...this.meshes.values()]:[];
  const active=this.el("autoStream").checked?ids.flatMap(id=>this.streamGroups.get(id)?.groups||[]):this.environmentGroups;
  const structural=this.el("environmentVisible").checked&&this.el("walkMeshes").checked?active.filter(g=>this.meshGroupVisible(g)&&g.collider?.source!=="block landscape"&&this.worldPages?.pages[g.pageId]?.supplemental_kind!=="vegetation"):[];
  const facility=this.el("facilitySelect").value;
  const facilityPages=new Set(this.worldPages?.facilities?.find(g=>g.id===facility)?.page_ids||[]);
  const nested=active.filter(g=>this.el("environmentVisible").checked&&this.meshGroupVisible(g)&&facilityPages.has(g.pageId)&&(g.collider?.source==="nested landscape"||this.el("walkMeshes").checked&&!/_(?:Props|Foliage)(?:_|\b)/i.test(this.worldPages.pages[g.pageId].label||"")));
  const hit=facility?WalkCollision.facilitySurface(nested,w.feet):WalkCollision.spawnSurface(meshes,groups.filter(g=>this.meshGroupVisible(g)),structural,w.feet,this.el("visibility3d").checked);
  w.surfacePending=false;
  if(!hit||Math.abs(hit.n[2])<.55){
   w.surfaceError=hit?"Top surface too steep — choose another position":"No walkable surface at this position — reposition the camera or use Walk from pivot";
   return;
  }
  w.feet[2]=hit.z+.005;w.spawn=w.feet.slice();w.vz=0;w.grounded=true;w.source=hit.source;w.acc=0;
 }
 walkRay(candidates,o,d,max,accept){
  const a=this.el("terrainVisible").checked?WalkCollision.terrainRay(this.meshes.values(),o,d,max,this.el("visibility3d").checked,accept):null;
  const b=WalkCollision.envRay(candidates,o,d,a?a.t:max,accept);
  return b||a;
 }
 startWalk(surface){
  if(this.walk||this.loading||!this.meshes.size){this.el("walkStatus").textContent="Wait until terrain loading is complete, or exit the current walk.";return;}
  const c=this.camera(),ray=TerrainCamera.ray([0,0],c);
  let feet=this.center.slice();
  if(this.freeLook)feet[2]-=1.7;
  else if(Math.abs(ray.direction[2])>.05)feet=TerrainCamera.point(ray,(this.center[2]-ray.origin[2])/ray.direction[2]);
  if(surface&&this.el("facilitySelect").value&&(!this.el("autoStream").checked||!this.spatial||!this.el("environmentVisible").checked)){this.el("walkStatus").textContent="Enable automatic streaming, local bounds index and environmental geometry for facility walking.";return;}
  if(surface&&this.worldPages&&this.el("streamLandscapes").checked&&(!this.el("autoStream").checked||!this.spatial||!this.el("environmentVisible").checked)){
   this.el("walkStatus").textContent="Enable automatic streaming, local bounds index and environmental geometry for block landscape surface walking.";return;
  }
  if(!surface)feet[2]+=.08;
  this.walk={feet,spawn:feet.slice(),originalCamera:{center:this.center.slice(),pan:this.pan.slice(),pitch:this.pitch,free:this.el("freePivot").checked,look:this.freeLook},surface,surfacePending:surface,surfaceError:null,vz:0,grounded:false,fell:false,falls:0,contacts:0,source:"none",last:performance.now(),acc:0};
  const wasLooking=this.freeLook;this.setFreeLook(false);this.pan=[0,0];if(!wasLooking)this.pitch=0;this.el("freePivot").checked=true;
  this.el("walkStart").disabled=this.el("walkSurface").disabled=true;
  this.el("walkStop").disabled=this.el("walkRespawn").disabled=false;
  this.center=[feet[0],feet[1],feet[2]+1.7];
  this.cv.focus({preventScroll:true});
  try{const lock=this.cv.requestPointerLock();if(lock?.catch)lock.catch(()=>{});}catch(e){}
  this.scheduleStream(true);this.draw();
  const state=this.walk;
  const loop=now=>{
   if(this.walk!==state||this.lost)return;
   const dt=Math.min(.05,Math.max(0,(now-state.last)/1000));state.last=now;
   // Freeze while required pages are in flight, not on an invented floor.
   const ids=this.el("autoStream").checked&&this.worldPages?this.streamPlan():[];
   const ready=!this.loading&&ids.every(id=>this.streamGroups.has(id));
   if(ready&&state.surfacePending)this.resolveSurface(state,ids);
   if(state.surfaceError){const msg=state.surfaceError;const c=state.originalCamera;this.center=c.center.slice();this.pan=c.pan.slice();this.pitch=c.pitch;this.el("freePivot").checked=c.free;this.exitWalk();if(c.look)this.setFreeLook(true);this.draw();this.el("walkStatus").textContent=msg;return;}
   if(ready&&!state.surfaceError&&!state.surfacePending&&!state.fell&&document.pointerLockElement===this.cv){
    state.acc+=dt;while(state.acc>=1/60){this.walkStep(1/60);state.acc-=1/60;if(state.fell)break;}
   }else state.acc=0;
   this.center=[state.feet[0],state.feet[1],state.feet[2]+1.7];
   this.el("walkStatus").textContent=(state.surfaceError?state.surfaceError:state.fell?"FALL DETECTED — respawn":!ready?(state.surfacePending?"Waiting for surface landscape pages":"Waiting for streamed geometry"):document.pointerLockElement!==this.cv?"Paused — click view to resume":state.grounded?"Grounded: "+state.source:"Airborne")+" · XYZ "+state.feet.map(v=>v.toFixed(2)).join(", ")+" · wall contacts "+state.contacts+" · falls "+state.falls;
   this.draw();requestAnimationFrame(loop);
  };
  requestAnimationFrame(loop);
 }
 exitWalk(){
  if(!this.walk)return;
  this.walk=null;this.walkKeys.clear();
  if(document.pointerLockElement===this.cv)document.exitPointerLock();
  this.el("walkStart").disabled=this.el("walkSurface").disabled=false;
  this.el("walkStop").disabled=this.el("walkRespawn").disabled=true;
  this.el("walkStatus").textContent="Walking ended. Free camera available.";
  this.draw();
 }
 walkStep(dt){
  const w=this.walk,p=w.feet,k=this.walkKeys;
  const forward=Number(k.has("KeyW"))-Number(k.has("KeyS")),side=Number(k.has("KeyD"))-Number(k.has("KeyA")),len=Math.hypot(forward,side)||1;
  const speed=k.has("ShiftLeft")||k.has("ShiftRight")?4.5:2.2;
  const dx=(side*Math.cos(this.yaw)-forward*Math.sin(this.yaw))*speed*dt/len;
  const dy=(-side*Math.sin(this.yaw)-forward*Math.cos(this.yaw))*speed*dt/len;
  const candidates=WalkCollision.nearby(this.walkGroups(),p,4+Math.abs(w.vz)*dt);
  // Three-height forward probes with lateral offsets. Diagnostic, not a swept capsule.
  const wall=n=>Math.abs(n[2])<.75, floor=n=>Math.abs(n[2])>=.55;
  for(const [ax,ay] of [[dx,0],[0,dy]]){
   const distance=Math.hypot(ax,ay);if(!distance)continue;
   const d=[ax/distance,ay/distance,0];let blocked=false;
   for(const h of [.35,.95,1.55])for(const lateral of [-.18,0,.18]){
    const o=[p[0]-d[1]*lateral,p[1]+d[0]*lateral,p[2]+h];
    if(this.walkRay(candidates,o,d,distance+.30,wall)){blocked=true;break;}
   }
   if(blocked)w.contacts++;else{p[0]+=ax;p[1]+=ay;}
  }
  w.vz=Math.max(-55,w.vz-9.81*dt);
  const drop=-w.vz*dt,step=w.grounded ? .30 : .025;
  const origin=[p[0],p[1],p[2]+step];
  const hit=this.walkRay(candidates,origin,[0,0,-1],step+drop+(w.grounded ? .12 : .015),floor);
  if(hit){p[2]=origin[2]-hit.t+.005;w.vz=0;w.grounded=true;w.source=hit.source;}
  else{p[2]-=drop;w.grounded=false;w.source="none";}
  // Stop and report a runaway fall, without masking the opening.
  if(p[2]<Math.min(-1500,w.spawn[2]-500)){w.fell=true;w.falls++;}
 }
 async probeLocal(floorAudit=false){
  if(!this.info.local_probe)return;
  if(floorAudit&&!this.el("facilitySelect").value){this.el("probeStatus").textContent="Select an isolated facility first.";return;}
  this.el("probeFloorView").disabled=true;
  let pos=this.walk?this.walk.feet.slice():this.center.slice();
  if(!this.walk&&!this.freeLook){const ray=TerrainCamera.ray([0,0],this.camera());if(Math.abs(ray.direction[2])>.05)pos=TerrainCamera.point(ray,(this.center[2]-ray.origin[2])/ray.direction[2]);}
  const radius=this.el("probeRadius").valueAsNumber;
  if(!Number.isFinite(radius)||radius<10||radius>2000){this.el("probeStatus").textContent="Radius must be 10–2000 m";return;}
  const gen=(this.probeGeneration||0)+1;this.probeGeneration=gen;
  const resident=new Set(this.streamGroups.keys()),planned=new Set(this.worldPages&&this.el("autoStream").checked?this.streamPlan():[]);
  const candidateEnabled=this.el("streamCandidates").checked,auto=this.el("autoStream").checked,facility=this.el("facilitySelect").value;
  const facilitySelection=auto&&facility?this.facilitySelection||null:null;
  this.el("probeStatus").textContent=(floorAudit?"Auditing all facility geometry at ":"Inspecting ")+pos.map(v=>v.toFixed(1)).join(", ");
  const visibleGroups=this.el("environmentVisible").checked?(auto?[...this.streamGroups.values()].flatMap(e=>e.groups):this.environmentGroups):[];
  const column=WalkCollision.columnHits(this.el("terrainVisible").checked?[...this.meshes.values()]:[],visibleGroups.filter(g=>this.meshGroupVisible(g)),pos.slice(0,2),this.el("visibility3d").checked);
  try{
   const d=await this.json("/local-probe?x="+pos[0]+"&y="+pos[1]+"&z="+pos[2]+"&radius="+radius+(facility?"&facility="+encodeURIComponent(facility):"")+(floorAudit?"&floor=1":""));
   if(gen!==this.probeGeneration)return;
   d.viewer={auto_stream:auto,candidate_enabled:candidateEnabled,block_landscape_enabled:this.el("streamLandscapes").checked,block_landscape_nearby_pages:this.landscapeSelection?.nearby||0,environment_visible:this.el("environmentVisible").checked,facility,visibility_enabled:this.el("visibility3d").checked,
     resident_page_ids:[...resident],planned_page_ids:[...planned],facility_selection:facilitySelection,auto_nested_selection:this.autoNestedSelection||null,candidate_selection:this.candidateSelection||null,supplemental_selections:this.supplementalSelections||[],
     terrain_sample_axis:this.meshes.get(d.tile.join(","))?.axis||null,walking:!!this.walk};
   for(const p of d.page_candidates)p.viewer_status=!auto?"manual_mode_unknown":resident.has(p.id)?"resident":planned.has(p.id)?"planned_not_resident":(p.block_landscape?!this.el("streamLandscapes").checked:p.candidate&&!candidateEnabled)&&!facility?"candidate_disabled":"not_selected_by_stream_plan";
   d.viewer_column=column;
   if(d.facility_floor_audit){
    const a=d.facility_floor_audit;
    for(const h of [...a.hits,...a.floor_candidates]){h.viewer_status=resident.has(h.page_id)?"resident":planned.has(h.page_id)?"planned_not_resident":"not_selected_by_stream_plan";h.mesh_group_hidden=this.hiddenMeshGroups.has(h.page_id+"/"+h.mesh_id);}
   }
   d.viewer.hidden_mesh_groups=[...this.hiddenMeshGroups];
   d.viewer.blocked_station_variants_enabled=this.el("streamBlockedStations").checked;
   const select=this.el("probeMeshSelect");select.replaceChildren();const seen=new Set();
   for(const hit of column.hits){
    if(!hit.page_id||!hit.mesh_id||hit.source==="block landscape")continue;
    hit.mesh_reference=this.worldPages?.mesh_references?.[hit.mesh_id]||null;
    const key=hit.page_id+"/"+hit.mesh_id;if(seen.has(key))continue;seen.add(key);
    const o=document.createElement("option");o.value=key;
    o.textContent=hit.z.toFixed(2)+" m | "+(hit.mesh_reference?.split("/").pop()||hit.mesh_id)+" | "+hit.page_id;select.append(o);
   }
   this.el("probeHideMesh").disabled=!seen.size;
   const stateFor=p=>!auto?"manual_mode_unknown":resident.has(p.id)?"resident":planned.has(p.id)?"planned_not_resident":(p.block_landscape?!this.el("streamLandscapes").checked:p.candidate&&!candidateEnabled)&&!facility?"candidate_disabled":"not_selected_by_stream_plan";
   for(const p of d.column_page_candidates||[])p.viewer_status=stateFor(p);
   if(d.isolated_facility){
    for(const p of d.isolated_facility.pages)p.viewer_status=stateFor(p);
    for(const ex of d.isolated_facility.duplicate_examples)for(const r of ex.references)r.viewer_status=stateFor({id:r.page_id});
   }
   this.lastProbe=d;
   this.el("probeFloorView").disabled=!d.facility_floor_audit?.floor_candidates?.length;
   const s=d.terrain,counts={};for(const p of d.page_candidates)counts[p.viewer_status]=(counts[p.viewer_status]||0)+1;
   this.el("probeStatus").textContent=d.page_candidates.length+" nearby pages · "+(counts.resident||0)+" resident · tile "+d.tile.join(",")+" · "+(s?"native Z "+s.elevation_m.toFixed(2)+" m":"no native tile");
   const lines=["Position: "+pos.map(v=>v.toFixed(2)).join(", ")+" m","Native sample: "+(s?JSON.stringify(s):"unavailable"),"Page states: "+JSON.stringify(counts),"","Nearby page bounds (conservative):"];
   for(const p of d.page_candidates)lines.push(p.viewer_status+" | "+p.label+" | "+p.placements+" placements | "+p.distance_m.toFixed(1)+" m | "+(p.package||"primary page"));
   lines.push("","Vertical column: actual resident triangle hits (highest per instance):");
   for(const hit of column.hits)lines.push(hit.z.toFixed(2)+" m | "+hit.source+(hit.visible?"":" | MASKED")+" | "+(hit.page_id||"")+" "+(hit.mesh_id||""));
   if(!column.hit_count)lines.push("No resident triangle hit at this XY.");
   lines.push("","Vertical column page bounds (including nonresident and deep pages):");
   for(const p of d.column_page_candidates||[])lines.push(p.viewer_status+" | "+p.label+" | Z "+p.bounds_m.lo[2].toFixed(1)+" to "+p.bounds_m.hi[2].toFixed(1)+" | "+(p.package||"primary page"));
   if(d.isolated_facility){
    const f=d.isolated_facility;
    lines.push("","Selected isolated facility: "+f.label,
      f.total_pages+" total pages · "+f.exact_duplicate_groups+" exact duplicate groups · "+f.redundant_exact_placements+" redundant exact placements",
      "Interior pages (including omitted pages):");
    const plan=d.viewer.facility_selection,byId=new Map((plan?.pages||[]).map(p=>[p.id,p]));
    if(plan)lines.push("Nearby structural pages selected: "+plan.selected_structure_pages+"/"+plan.nearby_structure_pages+" within "+plan.structural_radius_m+" m",
      "Budget used: "+JSON.stringify(plan.used)+" / "+JSON.stringify(plan.limits));
    for(const p of f.pages){
     const entry=byId.get(p.id);
     lines.push(p.viewer_status+" | "+p.label+" | "+p.id+" | "+(p.distance_m===null?"bounds unavailable":p.distance_m.toFixed(2)+" m")+(p.column_bounds_overlap?" | column bounds overlap":"")+
      (entry?.priority_structure?" | priority structure":"")+(entry?.budget_reasons.length?" | budget: "+entry.budget_reasons.join(", "):""));
    }
    lines.push("Nearest exact duplicate examples:");
    for(const e of f.duplicate_examples)lines.push(e.occurrences+" copies | "+e.mesh_reference+" | "+e.distance_to_pivot_m.toFixed(2)+" m | "+e.references.map(r=>r.page_id+" "+r.viewer_status).join(", "));
    lines.push(f.caveat);
   }
   if(d.facility_floor_audit){
    const a=d.facility_floor_audit;
    lines.push("","FULL FACILITY FLOOR AUDIT (independent of streaming)",a.pages_examined+" pages · "+a.placements_examined+" placements · "+a.triangle_hit_count+" downward triangle hits · "+a.floor_candidate_count+" slope candidates",a.caveat);
    for(const h of a.floor_candidates)lines.push(h.z_m.toFixed(3)+" m | "+h.distance_m.toFixed(3)+" m below | normal Z "+h.normal_z.toFixed(3)+" | "+h.viewer_status+(h.mesh_group_hidden?" | HIDDEN":"")+" | "+h.page_id+" | "+h.mesh_reference);
    if(!a.floor_candidate_count)lines.push("No floor-slope triangle at this exact XY in the selected facility library.");
    this.el("probeStatus").textContent=a.pages_examined+" pages audited · "+a.floor_candidate_count+" floor candidates · "+(a.floor_candidates[0]?a.floor_candidates[0].distance_m.toFixed(2)+" m to nearest":"none below");
   }
   lines.push("","Nearby block roots (proximity only):");
   for(const r of d.root_inventory){lines.push(r.definition+" · "+r.distance_xy_m.toFixed(1)+" m · "+r.primary_placements+" primary / "+r.other_placements+" other placements");for(const p of r.packages)if(p.placements||!p.local_report_available)lines.push("  "+p.roles.join(",")+" | "+p.status+" | "+p.placements+" | "+p.package);}
   lines.push("",...d.caveats);
   this.el("probeText").textContent=lines.join("\n");this.el("probeDetails").hidden=false;this.el("probeDetails").open=true;this.el("probeSave").disabled=false;
  }catch(e){if(gen===this.probeGeneration)this.el("probeStatus").textContent=String(e);}
 }
 moveCameraZ(delta){
  if(this.walk||!Number.isFinite(delta))return;
  this.el("freePivot").checked=true;
  this.center[2]=Math.max(-100000,Math.min(100000,this.center[2]+delta));
  this.draw();
 }
 disposeGroups(groups){
  const gl=this.gl;for(const g of groups){gl.deleteBuffer(g.vbo);gl.deleteBuffer(g.ibo);gl.deleteBuffer(g.instances);}
 }
 stopStream(){
  this.el("autoStream").checked=false;this.el("facilitySelect").value="";this.el("facilityStatus").textContent="";this.streamEpoch++;this.streamSignature="";
  clearTimeout(this.streamTimer);this.streamTimer=null;
  for(const entry of this.streamGroups.values())this.disposeGroups(entry.groups);
  this.streamGroups.clear();this.el("streamStatus").textContent="";this.el("landscapeStatus").textContent="Automatic streaming off";this.el("candidateStatus").textContent="Automatic streaming off";
 }
 streamPlan(){
  const facility=this.worldPages.facilities?.find(g=>g.id===this.el("facilitySelect").value);

  const camera=this.camera(),ray=TerrainCamera.ray([0,0],camera);
  // Center of view at pivot elevation, falling back to the view plane near horizon.
  let focus=ray.origin;
  if(Math.abs(ray.direction[2])>.2){
   const t=(camera.center[2]-ray.origin[2])/ray.direction[2];
   focus=TerrainCamera.point(ray,t);
  }
  if(this.walk)focus=this.walk.feet;
  else if(this.freeLook)focus=this.center;
  if(facility){
   this.autoNestedSelection=null;this.autoNestedId=null;
   this.landscapeSelection={selected:[],nearby:0};this.candidateSelection=null;this.supplementalSelections=[];
   this.facilitySelection=TerrainStream.facilityPlan(this.worldPages,this.spatial,facility,focus,{whole:this.el("facilityStable").checked,resident:[...this.streamGroups.keys()]});
   return this.facilitySelection.selected;
  }
  this.facilitySelection=null;
  const span=this.walk||this.freeLook?800:2*this.extent/this.zoom/Math.min(1,Math.max(.1,camera.aspect));
  const radius=Math.min(2000,Math.max(256,span*.65));
  const separateCandidates=!!this.spatial&&span<=this.tileSize*5&&this.el("streamCandidates").checked;
  this.candidateSelection=separateCandidates?TerrainStream.candidateSelection(this.worldPages,this.spatial,focus,radius):null;
  this.supplementalSelections=separateCandidates?["assembly","vegetation"].map(k=>TerrainStream.candidateSelection(this.worldPages,this.spatial,focus,radius,k,this.el("streamBlockedStations").checked)):[];
  const autoNested=separateCandidates&&this.el("autoNested").checked?TerrainStream.nearbyNested(this.worldPages,this.spatial,focus,this.autoNestedId):{facility:null,reason:"disabled or distant view",candidates:[]};
  this.autoNestedId=autoNested.facility?.id||null;
  this.autoNestedSelection={...autoNested,plan:autoNested.facility?TerrainStream.facilityPlan(this.worldPages,this.spatial,autoNested.facility,focus,{resident:[...this.streamGroups.keys()]}):null};
  const sharedCandidates=this.el("streamCandidates").checked&&!separateCandidates;
  const ordinary=this.spatial&&this.el("spatialStream").checked&&span<=this.tileSize*5?
   TerrainStream.spatialPlan(this.worldPages,this.spatial,focus,radius,sharedCandidates):
   TerrainStream.plan(this.worldPages,focus,span,this.tileSize,sharedCandidates);
  this.landscapeSelection=this.el("streamLandscapes").checked&&span<=this.tileSize*5?
   TerrainStream.landscapeSelection(this.worldPages,this.spatial,focus,radius):{selected:[],nearby:0};
  return [...new Set([...(this.autoNestedSelection?.plan?.selected||[]),...this.landscapeSelection.selected,...(this.candidateSelection?.selected||[]),...ordinary,...this.supplementalSelections.flatMap(c=>c.selected)])].filter(id=>this.el("streamBlockedStations").checked||!TerrainStream.isBlockedStation(this.worldPages.pages[id]));
 }
 scheduleStream(force=false){
  if(!this.worldPages||this.lost||!this.el("autoStream").checked)return;
  const ids=this.streamPlan(),scope=this.el("facilitySelect").value,signature=scope+"|"+ids.slice().sort().join(",");
  if(this.streamScope!==scope){
   this.streamScope=scope;
   for(const entry of this.streamGroups.values())this.disposeGroups(entry.groups);
   this.streamGroups.clear();
  }
  if(!force&&signature===this.streamSignature){this.landscapeStatus(ids);return;}
  this.streamSignature=signature;const gen=++this.streamEpoch;
  clearTimeout(this.streamTimer);
  this.streamTimer=setTimeout(()=>this.updateStream(ids,gen),120);
 }
 async updateStream(ids,gen){
  if(gen!==this.streamEpoch||this.lost||!this.el("autoStream").checked)return;
  const keep=new Set(ids);
  for(const [id,entry] of this.streamGroups)if(!keep.has(id)){this.disposeGroups(entry.groups);this.streamGroups.delete(id);}
  this.el("streamStatus").textContent="Loading "+ids.length+" budgeted pages…";
  this.landscapeStatus(ids);
  this.draw();
  let failures=0;
  for(const id of ids){
   if(gen!==this.streamEpoch||this.lost||!this.el("autoStream").checked)return;
   if(this.streamGroups.has(id))continue;
   try{
    const data=await this.json("/world-page?id="+encodeURIComponent(id));
    if(gen!==this.streamEpoch||this.lost||!this.el("autoStream").checked)return;
    const groups=this.uploadEnvironment(data,this.worldPages.pages[id]?.nested_landscape?"nested landscape":this.worldPages.pages[id]?.block_landscape?"block landscape":"mesh");
    for(const g of groups)g.pageId=id;
    this.streamGroups.set(id,{groups,placements:data.placements.length});
    this.landscapeStatus(ids);this.draw();
   }catch(e){if(gen!==this.streamEpoch)return;failures++;this.el("streamStatus").textContent=String(e);}
  }
  if(gen!==this.streamEpoch)return;
  const total=[...this.streamGroups.values()].reduce((n,e)=>n+e.placements,0);
  this.el("streamStatus").textContent=this.streamGroups.size+"/"+ids.length+" pages · "+total+" placements · "+failures+" failures · "+(this.facilitySelection?"isolated facility detail (budgeted)":ids[0]==="overview"?"world overview subset":"nearby root-cell detail (budgeted)");
  this.el("environmentStatus").textContent="AUTOMATIC PREVIEW · registration and candidate activation unverified";
 }
 landscapeStatus(ids){
  const f=this.facilitySelection;
  if(f){
   const resident=f.selected.filter(id=>this.streamGroups.has(id)).length;
   const residentStructure=f.pages.filter(p=>p.priority_structure&&this.streamGroups.has(p.id)).length;
   this.el("facilityStatus").textContent="Isolated facility · "+resident+"/"+f.selected.length+" selected pages resident · "+(f.total-f.selected.length)+" of "+f.total+" omitted by budget · "+(f.indexed===f.total?"local XYZ streaming":f.indexed+" pages indexed; remaining order fixed")+" · nearby structure "+residentStructure+"/"+f.nearby_structure_pages+" resident; "+f.selected_structure_pages+" selected · "+(f.whole_facility?.active?"whole facility pinned":f.whole_facility?.requested?"whole facility exceeds "+f.whole_facility.budget_reasons.join(", ")+" cap; local streaming":"local streaming")+" · native terrain "+(f.terrain?.selected.filter(id=>this.streamGroups.has(id)).length||0)+"/"+(f.terrain?.total||0)+" pages resident · activation unverified";
  }
  const nested=this.autoNestedSelection;
  this.el("autoNestedStatus").textContent=f?"Explicit facility destination":nested?.facility?nested.facility.label+" · "+nested.plan.selected.filter(id=>this.streamGroups.has(id)).length+"/"+nested.plan.selected.length+" nearby interior pages resident · provisional":nested?.reason||"";
  const c=this.candidateSelection;
  const residentCandidates=c?c.selected.filter(id=>this.streamGroups.has(id)).length:0;
  this.el("candidateStatus").textContent=!this.el("streamCandidates").checked?"Facility/underground candidates off":c?
   "Facility/underground pages: "+residentCandidates+"/"+c.selected.length+" resident · "+(c.nearby-c.selected.length)+" nearby omitted by budget · "+c.completeGroups+"/"+c.groups+" groups fully selected":
   "Facility/underground detail: zoom closer for independent streaming";
  this.el("supplementalStatus").textContent=(this.supplementalSelections||[]).map((v,i)=>(i?"Vegetation":"Additional assemblies")+": "+v.selected.filter(id=>this.streamGroups.has(id)).length+"/"+v.selected.length+" resident · "+(v.nearby-v.selected.length)+" omitted by budget").join(" | ");
  const selected=ids.filter(id=>this.worldPages.pages[id]?.block_landscape);
  const resident=selected.filter(id=>this.streamGroups.has(id));
  const nearby=this.landscapeSelection?.nearby||0,omitted=Math.max(0,nearby-selected.length);
  this.el("landscapeStatus").textContent=this.el("streamLandscapes").checked?
   "Block landscapes: "+resident.length+"/"+selected.length+" selected pages resident · "+resident.reduce((n,id)=>n+this.streamGroups.get(id).placements,0)+" components"+
   " · "+omitted+" nearby pages omitted by budget"+(!selected.length?" · no selected pages (zoom closer / check spatial index)":""):"Block landscapes off";
 }
 async json(url){const r=await fetch(url);if(!r.ok)throw Error(url+": "+r.statusText);return r.json();}
 key(x,y){return x+","+y;}
 selectedKey(){return this.selected?this.key(this.selected.x,this.selected.y):"";}
 normalActive(){return this.normalPlan&&this.el("compare3d").value==="after";}
 offset(k){return this.normalActive()?this.normalPlan.offsets.get(k)||0:this.offsets.get(k)||0;}
 async normalize(){
  if(this.info.sparse_grid||this.normalBusy||this.normalPlan||!this.selected)return;
  const scope=this.el("normalScope").value,t=this.selected;
  const keys=this.info.tiles.filter(p=>scope==="all"||scope==="selected"&&p.x===t.x&&p.y===t.y||
   scope==="near"&&Math.abs(p.x-t.x)<=1&&Math.abs(p.y-t.y)<=1).map(p=>this.key(p.x,p.y));
  const width=this.el("normalWidth").valueAsNumber,strength=this.el("normalStrength").valueAsNumber/100;
  if(!Number.isFinite(width)||width<1||!Number.isFinite(strength)||strength<0||strength>1){this.el("normalStatus").textContent="Invalid width or strength.";return;}
  const options={width,strength,align:this.el("normalAlign").checked,stitch:this.el("normalStitch").checked};
  const limitEnabled=this.el("globalLimit").checked,limit=this.el("globalSlope").valueAsNumber;
  if(limitEnabled&&scope!=="all"){this.el("normalStatus").textContent="Cross-tile slope limit requires Entire grid; disable it for local edits.";return;}
  if(limitEnabled&&(!Number.isFinite(limit)||limit<.05||limit>10)){this.el("normalStatus").textContent="Global slope limit must be 0.05–10.";return;}
  const slopes=this.el("normalSlope").checked,threshold=this.el("slopeThreshold").valueAsNumber,
   radius=this.el("slopeRadius").valueAsNumber,slopeStrength=this.el("slopeStrength").valueAsNumber/100;
  if(slopes&&(!Number.isFinite(threshold)||threshold<=0||threshold>1000||!Number.isFinite(radius)||radius<=0||radius>500||
   !Number.isFinite(slopeStrength)||slopeStrength<0||slopeStrength>1)){
   this.el("normalStatus").textContent="Invalid interior slope settings.";return;
  }
  this.normalBusy=true;this.editUI();
  try{
   const profiles=[];
   for(const s of this.info.seams){
    this.el("normalStatus").textContent="Loading native edge profiles "+profiles.length+"/"+this.info.seams.length;
    profiles.push(await this.loadEdge(s));
   }
   const plan=TerrainNormalize.plan(this.info,profiles,new Map(this.offsets),keys,options);
   plan.byEdge=new Map(plan.adjusted.map(r=>[this.edgeKey(r.s),r]));
   plan.slope=new Map();
   plan.slopeSummary={tiles:0,scanned:0,pairs:0,steep:0,changed:0,max:0,radius:0};
   // Process every in-scope tile, independent of camera scope or loaded meshes.
   // Retain only compact sampled corrections; the server holds one native tile.
   if(slopes){
    const changed=new Set(plan.changed);
    for(const k of keys){
     const [x,y]=k.split(",");
     const s=plan.slopeSummary;
     this.el("normalStatus").textContent="Scanning native interior slopes "+s.tiles+"/"+keys.length+" · tile ("+k+")";
     const d=await this.json("/slope-preview?x="+x+"&y="+y+"&threshold="+threshold+"&radius="+radius+"&strength="+slopeStrength);
     s.tiles++;s.scanned+=d.native_samples;s.pairs+=d.native_neighbor_pairs;s.steep+=d.steep_pairs;
     s.max=Math.max(s.max,d.max_correction_m);s.radius=d.radius_m;
     if(d.deltas_m.length){
      if(d.deltas_m.length!==d.axis.length*d.axis.length)throw Error("Invalid slope correction grid");
      plan.slope.set(k,{index:new Map(d.axis.map((v,i)=>[v,i])),size:d.axis.length,delta:Float32Array.from(d.deltas_m)});
      changed.add(k);s.changed++;
     }
    }
    plan.changed=[...changed];
   }
   if(limitEnabled){
    if(plan.after.major>0)throw Error("Resolve major seam mismatches before applying the shared-grid slope limit.");
    await this.limitGrid(plan,limit);
   }
   this.normalPlan=plan;
   this.el("compare3d").value="after";this.showNormalization();
   const p=this.normalPlan,fmt=v=>v.toFixed(3);
   this.el("normalStatus").textContent=p.changed.length+" changed tiles · major seams "+p.before.major+" → "+p.after.major+
    " · max "+fmt(p.before.max)+" → "+fmt(p.after.max)+" m · RMS "+fmt(p.before.rms)+" → "+fmt(p.after.rms)+
    " m · blend width "+fmt(p.width*this.info.spacing_m)+" m · conflicting reference corners "+p.lockedCorners+
    (slopes?" · interior scan "+p.slopeSummary.tiles+"/"+keys.length+" tiles, "+p.slopeSummary.scanned.toLocaleString()+" native samples, "+
     p.slopeSummary.steep.toLocaleString()+" steep source pairs, "+p.slopeSummary.changed+" slope-edited tiles, max interior adjustment "+fmt(p.slopeSummary.max)+" m":"")+
    (p.global?" · shared-grid "+p.global.step*this.info.spacing_m+" m/sample · max cardinal slope "+fmt(p.global.stats.before)+" → "+fmt(p.global.stats.after)+
     " · over-limit pairs "+p.global.stats.badBefore+" → "+p.global.stats.badAfter+
     " · max additional correction "+fmt(p.global.stats.maxChange)+" m":"")+
    ". Sampled preview only; not verified original terrain.";
  }catch(e){this.normalPlan=null;this.showNormalization();this.el("normalStatus").textContent=String(e);}
  finally{this.normalBusy=false;this.editUI();}
 }
 async limitGrid(plan,limit){
  const q=this.info.samples-1,spacing=this.info.spacing_m,step=Math.max(1,Math.ceil(q/128));
  const x=TerrainNormalize.latticeAxis(q,step,this.info.width),y=TerrainNormalize.latticeAxis(q,step,this.info.height);
  const w=x.global.length,h=y.global.length,n=w*h,span=x.local.length-1;
  if(n>4500000)throw Error("Shared-grid preview exceeds sample budget");
  const sum=new Float64Array(n),count=new Uint8Array(n);
  let done=0;
  for(const t of this.info.tiles){
   this.el("normalStatus").textContent="Building shared slope lattice "+done+"/"+this.info.tiles.length;
   const d=await this.json("/mesh?x="+t.x+"&y="+t.y+"&step="+step);
   const k=this.key(t.x,t.y),c=plan.correction.get(k),s=plan.slope.get(k),axis=d.axis;
   if(axis.length!==span+1||axis.some((v,i)=>v!==x.local[i])||d.heights.length!==axis.length**2)throw Error("Shared lattice axis mismatch");
   for(let j=0;j<axis.length;j++)for(let i=0;i<axis.length;i++){
    let z=(d.heights[j*axis.length+i]-32768)*d.height_unit_m/128+(plan.offsets.get(k)||0);
    if(c)z+=TerrainNormalize.delta(c,axis[i],axis[j],q,plan.width);
    if(s){const a=s.index.get(axis[i]),b=s.index.get(axis[j]);if(a===undefined||b===undefined)throw Error("Slope axis mismatch");z+=s.delta[b*s.size+a];}
    const p=(t.y*span+j)*w+t.x*span+i;
    sum[p]+=z;count[p]++;
   }
   done++;
  }
  for(let i=0;i<n;i++){if(!count[i])throw Error("Incomplete shared lattice");sum[i]/=count[i];}
  this.el("normalStatus").textContent="Solving shared-grid slope envelopes…";
  // Yield so progress can paint before the synchronous numeric pass.
  await new Promise(resolve=>requestAnimationFrame(()=>setTimeout(resolve,0)));
  const result=TerrainNormalize.limitSurface(sum,x.global.map(v=>v*spacing),y.global.map(v=>v*spacing),limit);
  plan.global={x:x.global,y:y.global,delta:result.delta,stats:result.stats,step};
  const changed=new Set(plan.changed);
  for(const t of this.info.tiles){
   let hit=false;
   for(let j=0;j<=span&&!hit;j++)for(let i=0;i<=span;i++){
    if(Math.abs(result.delta[(t.y*span+j)*w+t.x*span+i])>1e-7){hit=true;break;}
   }
   if(hit)changed.add(this.key(t.x,t.y));
  }
  plan.changed=[...changed];
 }
 showNormalization(){
  for(const m of this.meshes.values())this.rebuildMesh(m);
  this.refreshEdits();
 }
 rebuildMesh(m){
  const c=this.normalActive()?this.normalPlan.correction.get(m.key):null;
  const slope=this.normalActive()?this.normalPlan.slope?.get(m.key):null;
  const grid=this.normalActive()?this.normalPlan.global:null;
  const was=m.xyz!==m.rawXYZ;
  m.xyz=c||slope||grid?new Float32Array(m.rawXYZ):m.rawXYZ;
  const [tx,ty]=m.key.split(",").map(Number);
  const n=m.axis.length,q=this.info.samples-1;
  m.minZ=Infinity;m.maxZ=-Infinity;
  for(let y=0;y<n;y++)for(let x=0;x<n;x++){
   const i=(y*n+x)*3+2;
   if(c)m.xyz[i]+=TerrainNormalize.delta(c,m.axis[x],m.axis[y],q,this.normalPlan.width);
   if(slope){
    const a=slope.index.get(m.axis[x]),b=slope.index.get(m.axis[y]);
    if(a===undefined||b===undefined)throw Error("Slope preview sample axis mismatch");
    m.xyz[i]+=slope.delta[b*slope.size+a];
   }
   if(grid)m.xyz[i]+=TerrainNormalize.gridDelta(grid,tx*q+m.axis[x],ty*q+m.axis[y]);
   m.minZ=Math.min(m.minZ,m.xyz[i]);m.maxZ=Math.max(m.maxZ,m.xyz[i]);
  }
  m.offset=this.offset(m.key);
  if(c||slope||grid||was){
   const gl=this.gl;gl.bindBuffer(gl.ARRAY_BUFFER,m.vbo);gl.bufferData(gl.ARRAY_BUFFER,m.xyz,gl.STATIC_DRAW);
   for(const side of ["west","east","north","south"]){
    const a=m.edges[side];for(let i=0;i<n;i++){const k=side==="west"?i*n:side==="east"?i*n+n-1:side==="north"?i:(n-1)*n+i;a.set(m.xyz.subarray(k*3,k*3+3),i*3);}
   }
  }
 }
 setOffset(v){
  if(this.normalBusy||this.normalPlan)return;
  const k=this.selectedKey();if(!k||!Number.isFinite(v)){this.editUI();return;}
  v=Math.max(-2000,Math.min(2000,Math.round(v*1000)/1000));
  const old=this.offset(k);if(old===v){this.editUI();return;}
  this.history.push({key:k,old});this.applyOffset(k,v);
 }
 applyOffset(k,v){
  if(v===0)this.offsets.delete(k);else this.offsets.set(k,v);
  const m=this.meshes.get(k);if(m)m.offset=v;
  this.refreshEdits();this.ensureEdges(k);
 }
 refreshEdits(){this.editUI();this.updateProfile();this.draw();}
 edgeKey(s){return this.key(...s.a)+"/"+s.side;}
 neighbors(k){return this.info.seams.filter(s=>this.key(...s.a)===k||this.key(...s.b)===k);}
 ensureEdges(k){
  for(const s of this.neighbors(k))this.loadEdge(s).catch(e=>{this.el("editSeams").textContent=String(e);});
 }
 loadEdge(s){
  const k=this.edgeKey(s);
  if(!this.edgeCache.has(k)){
   const promise=this.json("/profile?x="+s.a[0]+"&y="+s.a[1]+"&side="+s.side).then(d=>{
    promise.data=d;this.refreshEdits();return d;
   }).catch(e=>{this.edgeCache.delete(k);throw e;});
   this.edgeCache.set(k,promise);
  }
  return this.edgeCache.get(k);
 }
 seamStats(s){
  if(this.normalActive())return this.normalPlan.byEdge.get(this.edgeKey(s)).stats;
  const da=this.offset(this.key(...s.a)),db=this.offset(this.key(...s.b));
  if(da===db)return s.stats;
  const d=this.edgeCache.get(this.edgeKey(s))?.data;
  return d?TerrainCamera.offsetStats(d.a_m,d.b_m,da,db,this.info.tolerance_m):null;
 }
 editUI(){
  const k=this.selectedKey(),v=this.offset(k);
  this.el("editTile").textContent=k?"Tile ("+k+")":"Select a tile";
  this.el("offset3d").value=v.toFixed(3);
  const lock=this.normalBusy||!!this.normalPlan;
  for(const id of ["offset3d","step3d","raise3d","lower3d"])this.el(id).disabled=lock;
  this.el("undo3d").disabled=lock||!this.history.length;
  this.el("resetTile3d").disabled=lock||!v;this.el("resetAll3d").disabled=lock||!this.offsets.size;
  this.el("normalize3d").disabled=lock||this.info.sparse_grid;
  if(this.info.sparse_grid)this.el("normalStatus").textContent="Normalization disabled for sparse terrain; source elevations preserved.";this.el("discard3d").disabled=this.normalBusy||!this.normalPlan;
  this.el("compare3d").disabled=this.normalBusy||!this.normalPlan;
  for(const id of ["normalScope","normalAlign","normalStitch","normalWidth","normalStrength","normalSlope","slopeThreshold","slopeRadius","slopeStrength","globalLimit","globalSlope"])this.el(id).disabled=lock;
  this.el("editCount").textContent=this.normalActive()?this.normalPlan.changed.length+" normalized · preview":this.offsets.size+" modified · session preview";
  this.el("editSeams").textContent=this.neighbors(k).map(s=>{
   const st=this.seamStats(s),other=this.key(...s.a)===k?this.key(...s.b):this.key(...s.a);
   return "("+other+") "+(st?"max "+st.max_abs_m.toFixed(3)+" m · "+st.over_tolerance+"/"+st.samples+" beyond tolerance":"native edge pending");
  }).join(" | ");
 }
 select(t){
  const changed=this.selectedKey()!==this.key(t.x,t.y);
  this.selected=t;this.editUI();this.ensureEdges(this.selectedKey());
  const edge=this.el("edge3d");edge.replaceChildren();
  for(const [name,dx,dy] of [["west",-1,0],["east",1,0],["north",0,-1],["south",0,1]]){
   const x=t.x+dx,y=t.y+dy;if(!this.info.tiles.some(p=>p.x===x&&p.y===y))continue;
   const opt=document.createElement("option");opt.value=name;opt.textContent=name+" → ("+x+","+y+")";edge.append(opt);
  }
  const bad=this.info.seams.find(s=>s.stats.over_tolerance>0&&(this.key(...s.a)===this.key(t.x,t.y)||this.key(...s.b)===this.key(t.x,t.y)));
  if(bad){edge.value=this.key(...bad.a)===this.key(t.x,t.y)?bad.side:({east:"west",south:"north"})[bad.side];}
  this.profile();
  if(changed&&this.el("scope3d").value!=="world"||!this.meshes.size&&!this.loading)this.load();else this.draw();
 }
 screen(e){
  const r=this.cv.getBoundingClientRect();
  return [2*(e.clientX-r.left)/r.width-1,1-2*(e.clientY-r.top)/r.height];
 }
 camera(){
  return {center:this.center.slice(),pan:this.pan.slice(),yaw:this.yaw,pitch:this.pitch,
   zoom:this.zoom,extent:this.extent,aspect:this.cv.clientHeight/this.cv.clientWidth,
   exaggeration:Number(this.el("height3d").value)};
 }
 reset(){this.setFreeLook(false);this.center=this.homeCenter.slice();this.yaw=-.65;this.pitch=.75;this.pan=[0,0];this.zoom=this.homeBounds?TerrainCamera.fitZoom(...this.homeBounds,this.extent,this.cv.clientHeight/Math.max(1,this.cv.clientWidth),Number(this.el("height3d").value)):1;}
 clear(){
  const gl=this.gl;
  for(const m of this.meshes.values()){gl.deleteBuffer(m.vbo);gl.deleteBuffer(m.ibo);if(m.maskIbo)gl.deleteBuffer(m.maskIbo);}
  this.meshes.clear();
 }
 clearEnvironment(){
  const gl=this.gl;for(const g of this.environmentGroups){gl.deleteBuffer(g.vbo);gl.deleteBuffer(g.ibo);gl.deleteBuffer(g.instances);}
  this.environmentGroups=[];this.environmentLabel="";this.environmentFocus=null;
 }
 uploadEnvironment(data,source="mesh"){
  TerrainEnvironment.validate(data);
  const gl=this.gl,by=new Map(),groups=[];
  for(const p of data.placements){if(!by.has(p.mesh))by.set(p.mesh,[]);by.get(p.mesh).push(p);}
  for(const m of data.meshes){
   const placements=by.get(m.id)||[];if(!placements.length)continue;
   const vbo=gl.createBuffer(),ibo=gl.createBuffer(),instances=gl.createBuffer();
   gl.bindBuffer(gl.ARRAY_BUFFER,vbo);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(m.positions),gl.STATIC_DRAW);
   gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,ibo);gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,new Uint32Array(m.indices),gl.STATIC_DRAW);
   gl.bindBuffer(gl.ARRAY_BUFFER,instances);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(placements.flatMap(p=>[...p.position_m,...p.scale,...p.rotation_xyzw])),gl.STATIC_DRAW);
   groups.push({vbo,ibo,instances,meshId:m.id,count:m.indices.length,placements:placements.length,color:m.color,collider:Object.assign(WalkCollision.prepare(m,placements),{source})});
  }
  return groups;
 }
 installEnvironment(data,label){
  const groups=this.uploadEnvironment(data);this.clearEnvironment();this.environmentGroups=groups;
  this.environmentLabel=label;
  this.environmentFocus=null;
  if(data.placements.length){
   // Transform all eight local AABB corners for each instance. Conservative
   // bounds are sufficient for camera framing, not collision.
   const boxes=new Map();
   for(const m of data.meshes){
    const lo=[Infinity,Infinity,Infinity],hi=[-Infinity,-Infinity,-Infinity];
    for(let i=0;i<m.positions.length;i++) {const a=i%3;lo[a]=Math.min(lo[a],m.positions[i]);hi[a]=Math.max(hi[a],m.positions[i]);}
    boxes.set(m.id,[lo,hi]);
   }
   const lo=[Infinity,Infinity,Infinity],hi=[-Infinity,-Infinity,-Infinity];
   for(const p of data.placements){
    const box=boxes.get(p.mesh),[x,y,z,w]=p.rotation_xyzw;
    for(let i=0;i<8;i++){
     const v=[0,1,2].map(a=>box[(i>>a)&1][a]*p.scale[a]);
     const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
     const q=[x,y,z],t=cross(q,v),u=cross(q,t.map((n,j)=>n+w*v[j]));
     for(let a=0;a<3;a++){const n=v[a]+2*u[a]+p.position_m[a];lo[a]=Math.min(lo[a],n);hi[a]=Math.max(hi[a],n);}
    }
   }
   this.environmentFocus={lo,hi};
  }
  this.el("environmentVisible").checked=true;
  this.el("environmentStatus").textContent=label+" · "+this.environmentGroups.length+" unique meshes · "+data.placements.length+" placements · fixed source coordinates";
  this.draw();
 }
 async makeFixture(){
  if(!this.selected||this.lost)return;
  const gen=++this.environmentGeneration,t=this.selected;
  const samples=TerrainEnvironment.fixtureSamples(this.info.samples-1,this.info.spacing_m);
  this.el("environmentStatus").textContent="Sampling original terrain for synthetic fixture…";
  try{
   const points=[];
   for(const s of samples){
    points.push(await this.json("/sample?x="+t.x+"&y="+t.y+"&sx="+s.sx+"&sy="+s.sy));
    if(gen!==this.environmentGeneration||this.lost)return;
   }
   const data=TerrainEnvironment.fixture(samples,points);
   this.installEnvironment(data,"ORIGINAL TEST ASSEMBLY (not game geometry)");
   this.setFreeLook(false);this.center=[...points[1].grid_m,points[1].elevation_m+60];this.pan=[0,0];
   this.zoom=Math.max(.2,Math.min(60,this.extent/(210*Math.max(1,Number(this.el("height3d").value)/1.5))));
   this.draw();
  }catch(e){if(gen===this.environmentGeneration)this.el("environmentStatus").textContent=String(e);}
 }
 async initWorldPages(){
  try{
   const index=await this.json("/world-pages");
   if(!index){this.loadEnvironment(true);return;}
   this.worldPages=index;
   this.el("isolateControls").hidden=false;
   this.el("landscapeControls").hidden=!Object.values(index.pages).some(p=>p.block_landscape);
   if(this.info.local_probe){this.spatial=await this.json("/page-spatial");this.el("probeControls").hidden=false;}
   if(index.facilities?.length){
    this.el("facilityControls").hidden=false;
    const select=this.el("facilitySelect");
    for(const g of index.facilities){
     const o=document.createElement("option");o.value=g.id;o.textContent=g.label+" · "+g.page_ids.length+" pages";o.disabled=!g.page_ids.length;select.append(o);
    }
    const focus=()=>{
     this.clearIsolatedInstance();this.exitWalk();const g=index.facilities.find(g=>g.id===select.value);
     if(!g){this.el("facilityStatus").textContent="Normal world streaming";this.scheduleStream(true);return;}
     this.setFreeLook(false);this.center=g.root_position_m.slice();this.pan=[0,0];this.zoom=Math.max(.02,Math.min(4096,this.extent/600));
     this.el("freePivot").checked=true;this.el("autoStream").checked=true;this.el("environmentVisible").checked=true;
     this.environmentGeneration++;this.clearEnvironment();
     this.el("facilityStatus").textContent="Selecting nearby isolated facility pages…";
     this.scheduleStream(true);this.draw();
    };
    select.onchange=focus;this.el("facilityFocus").onclick=focus;
   }
   try{await this.initPoiLocator();}catch(e){this.el("poiControls").hidden=false;this.el("poiStatus").textContent=String(e);}
   const controls=this.el("worldPageControls"),cell=this.el("worldCell");
   controls.hidden=false;cell.replaceChildren();
   const add=(value,label)=>{const o=document.createElement("option");o.value=value;o.textContent=label;cell.append(o);};
   add("overview","World overview (subset)");
   for(const c of index.cells)if(c.pages.length)add(c.x+","+c.y,"("+c.x+","+c.y+") · "+c.pages.length+" pages");
   cell.onchange=()=>this.chooseWorldCell();
   this.el("worldPage").onchange=()=>this.loadWorldPage(this.el("worldPage").value);
   this.el("worldOverview").onclick=()=>{cell.value="overview";this.chooseWorldCell();};
   this.el("worldSelectedCell").onclick=()=>{
    if(!this.selected)return;
    const key=this.key(this.selected.x,this.selected.y);
    if(!Array.from(cell.options).some(o=>o.value===key)){this.el("worldPageStatus").textContent="No available primary geometry in this root cell.";return;}
    cell.value=key;this.chooseWorldCell();
   };
   this.el("environmentLoad").onclick=()=>this.chooseWorldCell();
   // Populate manual selectors without replacing the auto-streamed scene.
   const overviewOption=document.createElement("option");overviewOption.value=index.overview||"";overviewOption.textContent="Overview (manual)";this.el("worldPage").replaceChildren(overviewOption);
   this.el("autoStream").checked=true;this.scheduleStream(true);
  }catch(e){this.el("environmentStatus").textContent=String(e);}
 }
 async initPoiLocator(){
  let entries=[];if(this.info.poi_index){try{entries=(await this.json("/world-pois")).entries||[];}catch(e){console.warn("POI index unavailable",e);}}
  const data={entries:TerrainStream.destinations(this.worldPages,entries)};this.el("poiControls").hidden=false;
  const select=this.el("poiSelect"),filter=this.el("poiFilter"),kind=this.el("poiKind"),status=this.el("poiStatus");
  const refresh=()=>{
   const term=filter.value.trim().toLowerCase();
   const rows=data.entries.filter(r=>r.position_m&&(!kind.value||r.category===kind.value)&&(!term||(r.label+" "+(r.package||"")+" "+(r.actor_class||"")+" "+(r.definition||"")).toLowerCase().includes(term)));
   // Nearest candidates first, including when a resource filter matches thousands.
   const center=this.walk?.feet||this.center;
   if(center)rows.sort((a,b)=>Math.hypot(a.position_m[0]-center[0],a.position_m[1]-center[1])-Math.hypot(b.position_m[0]-center[0],b.position_m[1]-center[1]));
   select.replaceChildren();
   const visible=kind.value==="facility"?rows:rows.slice(0,250);
   for(const r of visible){
    const o=document.createElement("option");o.value=r.id;o.textContent=r.label+" · "+(r.category==="facility"?(r.page_ids?.length?r.page_ids.length+" interior pages · ":"location only · "):"")+r.position_m.map(v=>v.toFixed(0)).join(", ");select.append(o);
   }
   this.el("poiGo").disabled=!rows.length;
   updateInspect();
   status.textContent=rows.length+" located destinations"+(rows.length>visible.length?" · filter to narrow":"")+" · activation unverified";
  };
  const selected=()=>data.entries.find(p=>p.id===select.value);
  const updateInspect=()=>{this.el("poiInspect").disabled=selected()?.category!=="facility";};
  select.onchange=updateInspect;
  const goWorld=r=>{
   if(!r?.position_m)return;
   this.clearIsolatedInstance();this.exitWalk();this.el("facilitySelect").value="";
   this.setFreeLook(false);this.center=(r.root_position_m||r.position_m).slice();this.pan=[0,0];this.zoom=Math.max(.02,Math.min(4096,this.extent/300));
   this.el("freePivot").checked=true;this.el("environmentVisible").checked=true;this.el("autoStream").checked=true;
   this.environmentGeneration++;this.clearEnvironment();
   status.textContent=r.label+" · world location · "+(r.page_ids?.length?"interior available":"interior geometry not indexed");
   this.scheduleStream(true);this.draw();
  };
  this.el("poiInspect").onclick=()=>goWorld(selected());
  this.el("poiGo").onclick=()=>{
   const r=selected();if(!r?.position_m)return;
   const g=this.worldPages.facilities?.find(g=>g.id===r.facility_id&&g.page_ids.length);
   if(!g){goWorld(r);return;}
   const f=this.el("facilitySelect");f.value=g.id;
   if(f.value!==g.id){goWorld(r);return;}
   this.el("facilityFocus").click();
   this.center=r.position_m.slice();this.pan=[0,0];this.setFreeLook(true);
   this.scheduleStream(true);this.draw();
   status.textContent=r.label+" · interior destination · "+g.page_ids.length+" indexed pages · entrance and activation unverified";
  };
  filter.oninput=refresh;kind.onchange=refresh;
  refresh();
 }
 chooseWorldCell(){
  this.exitWalk();this.stopStream();
  const cell=this.el("worldCell").value,page=this.el("worldPage"),index=this.worldPages;
  const ids=cell==="overview"?(index.overview?[index.overview]:[]):index.cells.find(c=>c.x+","+c.y===cell)?.pages||[];
  page.replaceChildren();
  for(const [i,id] of ids.entries()){
   const o=document.createElement("option");o.value=id;
   o.textContent=(index.pages[id].label||(cell==="overview"?"Overview":(i+1)+"/"+ids.length))+" · "+index.pages[id].placements+" placements";page.append(o);
  }
  if(ids.length)this.loadWorldPage(ids[0]);
  else{this.environmentGeneration++;this.clearEnvironment();this.draw();}
 }
 async loadWorldPage(id){
  this.exitWalk();this.stopStream();
  const gen=++this.environmentGeneration;
  this.el("worldPageStatus").textContent="Loading "+id+"…";
  try{
   const data=await this.json("/world-page?id="+encodeURIComponent(id));
   if(gen!==this.environmentGeneration||this.lost)return;
   const overview=id==="overview";
   const meta=this.worldPages.pages[id];
   this.installEnvironment(data,meta.candidate?"UNDERGROUND CANDIDATE · activation and registration unverified":overview?"WORLD OVERVIEW · budgeted subset, registration unverified":"WORLD DETAIL PAGE · registration unverified");
   const s=this.worldPages.summary;
   this.el("worldPageStatus").textContent=overview?
    s.overview_cells+"/"+s.cells_with_geometry+" cells represented · "+s.paged_placements+" placements accessible in "+s.detail_pages+" pages":
    meta.candidate?meta.label+" · isolated package preview, not active world state":
    "Root-cell page "+id+" · select another page to access remaining geometry";
  }catch(e){if(gen===this.environmentGeneration)this.el("worldPageStatus").textContent=String(e);}
 }
 async loadEnvironment(quiet=false){
  const gen=++this.environmentGeneration;
  try{
   const data=await this.json("/environment");
   if(gen!==this.environmentGeneration||this.lost)return;
   if(!data){if(quiet)return;throw Error("Restart viewer with --environment path/to/authorized-preview.json");}
   const label=data.placement_status==="manual_grounded_preview_not_source_placement"?
     "IMPORTED MESH · manual preview, not source placement":"Imported mesh · user-supplied placement (unverified)";
   const assembly=data.placement_status==="provisional_assembly_local_manual_origin_not_world";
   const world=data.placement_status==="provisional_block_root_placement_streaming_unverified";
   this.installEnvironment(data,world?"BLOCK ROOT PREVIEW · streaming registration unverified":assembly?"ASSEMBLY-LOCAL PREVIEW · manual origin, not world placement":data.placement_status==="diagnostic_gallery_not_source_placement"?"DIAGNOSTIC GALLERY · not source placement":label);
  }catch(e){if(gen===this.environmentGeneration)this.el("environmentStatus").textContent=String(e);}
 }
 focusEnvironment(){
  this.exitWalk();if(!this.environmentFocus)return;
  const {lo,hi}=this.environmentFocus,ex=Number(this.el("height3d").value);
  this.setFreeLook(false);this.center=lo.map((v,i)=>(v+hi[i])/2);this.pan=[0,0];
  this.zoom=TerrainCamera.fitZoom(lo,hi,this.extent,this.cv.clientHeight/Math.max(1,this.cv.clientWidth),ex);
  this.draw();
 }
 clearIsolatedInstance(){
  this.isolateGeneration=(this.isolateGeneration||0)+1;
  if(this.isolatedInstance){this.disposeGroups(this.isolatedInstance.gpu);this.disposeGroups(this.isolatedInstance.cpu);}
  this.isolatedInstance=null;this.el("isolateStatus").textContent="Isolation off";
 }
 async loadIsolatedInstance(){
  this.clearIsolatedInstance();const gen=this.isolateGeneration;
  const pid=this.el("isolatePage").value.trim(),i=this.el("isolateIndex").valueAsNumber;
  const facility=this.worldPages?.facilities?.find(g=>g.id===this.el("facilitySelect").value);
  if(!facility?.page_ids.includes(pid)||!Number.isInteger(i)||i<0){this.el("isolateStatus").textContent="Select a facility and enter its page ID and zero-based placement index";return;}
  this.el("isolateStatus").textContent="Loading exact placement…";
  let gpu=[],cpu=[];
  try{
   const d=await this.json("/world-page?id="+encodeURIComponent(pid));
   if(gen!==this.isolateGeneration||this.lost)return;
   TerrainEnvironment.validate(d);const p=d.placements[i],m=d.meshes.find(m=>m.id===p?.mesh);
   if(!p||!m)throw Error("Placement not found");
   const b=TerrainEnvironment.bakePlacement(m,p),base={schema:d.schema,coordinate_space:d.coordinate_space};
   gpu=this.uploadEnvironment({...base,meshes:[m],placements:[p]});
   cpu=this.uploadEnvironment({...base,meshes:[b.mesh],placements:[b.placement]});
   const resident=this.streamGroups.get(pid)?.groups.find(g=>g.meshId===m.id);
   this.exitWalk();this.isolatedInstance={gpu,cpu,pid,meshId:m.id,facility:facility.id,index:i,residentAtLoad:!!resident,hiddenAtLoad:this.hiddenMeshGroups.has(pid+"/"+m.id)};
   this.el("isolateMode").value="gpu";this.draw();
  }catch(e){this.disposeGroups(gpu);this.disposeGroups(cpu);this.isolatedInstance=null;this.el("isolateStatus").textContent=String(e);}
 }
 drawEnvironment(override=null){
  const groups=override||(this.el("autoStream").checked?[...this.streamGroups.values()].flatMap(e=>e.groups):this.environmentGroups);
  if((!override&&!this.el("environmentVisible").checked)||!groups.length)return;
  const gl=this.gl,u=this.uniform;
  gl.uniform1i(u.environmentMode,1);gl.uniform1i(u.lineMode,2);gl.uniform1f(u.zOffset,0);
  for(const g of groups){
   if(!override&&!this.meshGroupVisible(g))continue;
   gl.uniform3fv(u.tint,override?[1,.35,.08]:g.color);
   gl.bindBuffer(gl.ARRAY_BUFFER,g.vbo);gl.vertexAttribPointer(0,3,gl.FLOAT,false,0,0);
   gl.bindBuffer(gl.ARRAY_BUFFER,g.instances);
   for(const [loc,size,offset] of [[1,3,0],[2,3,12],[3,4,24]]){
    gl.enableVertexAttribArray(loc);gl.vertexAttribPointer(loc,size,gl.FLOAT,false,40,offset);gl.vertexAttribDivisor(loc,1);
   }
   gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,g.ibo);
   gl.drawElementsInstanced(gl.TRIANGLES,g.count,gl.UNSIGNED_INT,0,g.placements);
  }
  for(const loc of [1,2,3]){gl.vertexAttribDivisor(loc,0);gl.disableVertexAttribArray(loc);}
  gl.uniform1i(u.environmentMode,0);
 }
 async load(){
  if(!this.selected||this.lost)return;
  const gen=++this.generation;this.loading=true;this.clear();
  const scope=this.el("scope3d").value,high=this.el("detail3d").value==="high",t=this.selected;
  const list=this.info.tiles.filter(p=>scope==="world"||scope==="near"&&Math.abs(p.x-t.x)<=1&&Math.abs(p.y-t.y)<=1||scope==="single"&&p.x===t.x&&p.y===t.y);
  const span=this.info.samples-1,target=scope==="world"?(high?128:64):scope==="near"?(high?128:64):(high?256:128);
  const step=Math.max(1,Math.ceil(span/target));
  const xs=list.map(p=>p.x),ys=list.map(p=>p.y);
  const minx=Math.min(...xs),maxx=Math.max(...xs)+1,miny=Math.min(...ys),maxy=Math.max(...ys)+1;
  this.homeCenter=[(minx+maxx)*.5*this.tileSize,(miny+maxy)*.5*this.tileSize,(this.info.min_m+this.info.max_m)/2];
  this.extent=Math.hypot(maxx-minx,maxy-miny)*this.tileSize*.62;
  this.homeBounds=[[minx*this.tileSize,miny*this.tileSize,this.info.min_m],[maxx*this.tileSize,maxy*this.tileSize,this.info.max_m]];
  this.reset();this.draw();
  try{
   for(const p of list){
    if(gen!==this.generation)return;
    this.status("Loading "+this.meshes.size+"/"+list.length+" · step "+step+" samples");
    const d=await this.json("/mesh?x="+p.x+"&y="+p.y+"&step="+step);
    if(gen!==this.generation||this.lost)return;
    this.upload(d);this.draw();
   }
   this.status(this.meshes.size+" tiles · "+step+" m/sample".replace(" m",this.info.spacing_m===1?" m":" × "+this.info.spacing_m+" m"));
  }catch(e){if(gen===this.generation)this.status(String(e));}
  finally{if(gen===this.generation)this.loading=false;}
 }
 upload(d){
  const gl=this.gl,n=d.axis.length,q=d.sample_spacing_m,unit=d.height_unit_m;
  if(n<2||n>257||d.heights.length!==n*n)throw Error("Invalid mesh response");
  const xyz=new Float32Array(n*n*3);let minZ=Infinity,maxZ=-Infinity;
  for(let y=0;y<n;y++)for(let x=0;x<n;x++){
   const k=y*n+x;xyz[k*3]=d.tile[0]*this.tileSize+d.axis[x]*q;xyz[k*3+1]=d.tile[1]*this.tileSize+d.axis[y]*q;xyz[k*3+2]=(d.heights[k]-32768)*unit/128+(d.z_offset_m||0);minZ=Math.min(minZ,xyz[k*3+2]);maxZ=Math.max(maxZ,xyz[k*3+2]);
  }
  const idx=new Uint32Array((n-1)*(n-1)*6);let j=0;
  for(let y=0;y<n-1;y++)for(let x=0;x<n-1;x++){
   const a=y*n+x,b=a+1,c=a+n,e=c+1;idx.set([a,b,e,a,e,c],j);j+=6;
  }
  const vbo=gl.createBuffer(),ibo=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,vbo);gl.bufferData(gl.ARRAY_BUFFER,xyz,gl.STATIC_DRAW);
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,ibo);gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,idx,gl.STATIC_DRAW);
  let maskIbo=null,maskCount=idx.length;
  if(d.hidden_quads){
   if(d.hidden_quads.length!==(n-1)*(n-1)||d.hidden_quads.some(v=>v!==0&&v!==1))throw Error("Invalid visibility quad mask");
   const filtered=new Uint32Array(idx.length);let k=0;
   for(let i=0;i<d.hidden_quads.length;i++)if(!d.hidden_quads[i]){filtered.set(idx.subarray(i*6,i*6+6),k);k+=6;}
   maskCount=k;maskIbo=gl.createBuffer();gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,maskIbo);gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,filtered.subarray(0,k),gl.STATIC_DRAW);
  }
  const edge=(side)=>{const out=new Float32Array(n*3);for(let i=0;i<n;i++){const k=side==="west"?i*n:side==="east"?i*n+n-1:side==="north"?i:(n-1)*n+i;out.set(xyz.subarray(k*3,k*3+3),i*3);}return out;};
  this.meshes.set(this.key(...d.tile),{vbo,ibo,count:idx.length,maskIbo,maskCount,hiddenQuads:d.hidden_quads,axis:d.axis,xyz,rawXYZ:xyz,minZ,maxZ,key:this.key(...d.tile),offset:this.offset(this.key(...d.tile)),edges:Object.fromEntries(["west","east","north","south"].map(s=>[s,edge(s)]))});
  if(this.normalActive())this.rebuildMesh(this.meshes.get(this.key(...d.tile)));
 }
 draw(){
  if(this.lost)return;
  if(document.activeElement!==this.el("cameraZ"))this.el("cameraZ").value=this.center[2].toFixed(2);
  this.scheduleStream();
  const gl=this.gl,cv=this.cv,u=this.uniform;
  const ratio=Math.min(2,window.devicePixelRatio||1),w=Math.max(1,Math.round(cv.clientWidth*ratio)),h=Math.max(1,Math.round(cv.clientHeight*ratio));
  if(cv.width!==w||cv.height!==h){cv.width=w;cv.height=h;}
  gl.viewport(0,0,w,h);gl.clearColor(.045,.07,.10,1);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
  gl.useProgram(this.program);gl.enable(gl.DEPTH_TEST);gl.disable(gl.CULL_FACE);
  gl.uniform1i(u.firstPerson,this.walk||this.freeLook?1:0);
  const range=this.clipPlanes||TerrainCamera.clipPreset("default");
  const unlit=this.el("unlitDiagnostic").checked;
  gl.uniform2fv(u.depthRange,range);gl.uniform1i(u.unlitDiagnostic,unlit?1:0);
  this.el("depthStatus").textContent=this.depthBits+"-bit depth buffer | "+(this.walk||this.freeLook?range.join("–")+" m":"orthographic (range unchanged)")+" | "+(unlit?"unlit":"lit")+(this.clipError?" | "+this.clipError:"");
  gl.uniform3fv(u.center,this.center);gl.uniform2f(u.rotation,this.yaw,this.pitch);gl.uniform2fv(u.pan,this.pan);gl.uniform2f(u.viewport,w,h);
  gl.uniform1f(u.zoom,this.zoom);gl.uniform1f(u.extent,this.extent);gl.uniform1f(u.exaggeration,this.walk||this.freeLook?1:Number(this.el("height3d").value));gl.uniform2f(u.heights,this.info.min_m,this.info.max_m);
  gl.uniform1i(u.environmentMode,0);gl.uniform1i(u.lineMode,0);gl.enableVertexAttribArray(0);
  const iso=this.isolatedInstance,mode=this.el("isolateMode").value;
  const isolated=iso&&iso.facility===this.el("facilitySelect").value&&mode!=="normal";
  if(isolated){
   this.drawEnvironment(iso[mode]);
   const pixel=new Uint8Array(4);gl.readPixels(Math.floor(w/2),Math.floor(h/2),1,1,gl.RGBA,gl.UNSIGNED_BYTE,pixel);
   const err=gl.getError();
   this.el("isolateStatus").textContent=iso.pid+" #"+iso.index+" "+iso.meshId+" | "+mode+" | resident at load "+iso.residentAtLoad+" | hidden at load "+iso.hiddenAtLoad+" | center RGBA "+[...pixel].join(",")+" | GL error "+err;
   return;
  }
  if(this.el("terrainVisible").checked)for(const m of this.meshes.values()){
   gl.uniform1f(u.zOffset,m.offset||0);
   gl.bindBuffer(gl.ARRAY_BUFFER,m.vbo);gl.vertexAttribPointer(0,3,gl.FLOAT,false,0,0);const masked=this.el("visibility3d").checked&&m.maskIbo;
   gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,masked?m.maskIbo:m.ibo);gl.drawElements(gl.TRIANGLES,masked?m.maskCount:m.count,gl.UNSIGNED_INT,0);
  }
  this.drawEnvironment();
  if(iso&&mode==="normal")this.el("isolateStatus").textContent="Normal scene | "+iso.pid+" #"+iso.index+" "+iso.meshId+" | target group resident now "+!!this.streamGroups.get(iso.pid)?.groups.some(g=>g.meshId===iso.meshId)+" | hidden now "+this.hiddenMeshGroups.has(iso.pid+"/"+iso.meshId);
  if(this.walk||this.freeLook)return;
  // Diagnostic outlines are deliberately visible even behind surfaces.
  gl.disable(gl.DEPTH_TEST);gl.uniform1i(u.lineMode,1);
  const line=(a,color,mode=gl.LINE_STRIP,offset=0)=>{if(!a||!a.length)return;gl.uniform1f(u.zOffset,offset);gl.uniform3fv(u.tint,color);gl.bindBuffer(gl.ARRAY_BUFFER,this.line);gl.bufferData(gl.ARRAY_BUFFER,a,gl.STREAM_DRAW);gl.vertexAttribPointer(0,3,gl.FLOAT,false,0,0);gl.drawArrays(mode,0,a.length/3);};
  const sel=this.selected&&this.meshes.get(this.key(this.selected.x,this.selected.y));
  if(sel)for(const e of Object.values(sel.edges))line(e,[1,.87,.35],gl.LINE_STRIP,sel.offset);
  if(this.el("seams3d").checked)for(const s of this.info.seams){
   const st=this.seamStats(s);if(st&&st.exact===st.samples)continue;
   const ka=this.key(...s.a),kb=this.key(...s.b),da=this.offset(ka),db=this.offset(kb);
   const a=this.meshes.get(ka)?.edges[s.side],b=this.meshes.get(kb)?.edges[s.side==="east"?"west":"north"];
   const col=!st?[.6,.6,.6]:st.over_tolerance?[1,.18,.15]:[.96,.65,.22];
   line(a,col,gl.LINE_STRIP,da);line(b,col,gl.LINE_STRIP,db);
   if(a&&b&&a.length===b.length&&(!st||st.over_tolerance)){
    const arr=[];for(let i=0;i<a.length;i+=Math.max(1,Math.floor(a.length/3/16))*3){arr.push(a[i],a[i+1],a[i+2]+da,b[i],b[i+1],b[i+2]+db);}
    line(new Float32Array(arr),col,gl.LINES);
   }
  }
 }
 async profile(){
  const gen=++this.profileGeneration,side=this.el("edge3d").value,t=this.selected;
  this.profileRaw=null;this.profileData=null;this.drawProfile();this.el("edgeStats").textContent="";
  if(!side||!t)return;
  try{const d=await this.json("/profile?x="+t.x+"&y="+t.y+"&side="+side);if(gen!==this.profileGeneration)return;
   this.profileRaw=d;this.updateProfile();
  }catch(e){if(gen===this.profileGeneration)this.el("edgeStats").textContent=String(e);}
 }
 updateProfile(){
  const d=this.profileRaw;if(!d)return;
  const da=this.offset(this.key(...d.tile)),db=this.offset(this.key(...d.neighbor));
  const a=this.key(...d.tile),b=this.key(...d.neighbor);
  const c=this.normalActive()?this.normalPlan.correction:null;
  const aa=c?.get(a)?.[d.side],bb=c?.get(b)?.[TerrainNormalize.opposite(d.side)];
  const grid=this.normalActive()?this.normalPlan.global:null,q=this.info.samples-1;
  const shared=i=>{
   const [x,y]=d.tile;
   return TerrainNormalize.gridDelta(grid,x*q+(d.side==="west"?0:d.side==="east"?q:i),
    y*q+(d.side==="north"?0:d.side==="south"?q:i));
  };
  const am=d.a_m.map((v,i)=>v+da+(aa?.[i]||0)+shared(i)),bm=d.b_m.map((v,i)=>v+db+(bb?.[i]||0)+shared(i));
  const s=TerrainCamera.offsetStats(am,bm,0,0,this.info.tolerance_m);
  this.profileData={...d,a_m:am,b_m:bm};
  this.el("edgeStats").textContent="Preview max "+s.max_abs_m.toFixed(3)+" m · mean "+s.mae_m.toFixed(3)+" m (raw max "+d.max_abs_m.toFixed(3)+" m)";
  this.drawProfile();
 }
 drawProfile(){
  const cv=this.el("edgeplot"),w=Math.max(1,cv.clientWidth),h=180;cv.width=w;cv.height=h;
  const ctx=cv.getContext("2d");ctx.fillStyle="#0b1219";ctx.fillRect(0,0,w,h);
  const d=this.profileData;if(!d||w<100)return;
  const lo=Math.min(...d.a_m,...d.b_m),hi=Math.max(...d.a_m,...d.b_m),range=Math.max(.01,hi-lo);
  const l=55,r=w-12,top=15,bottom=h-25;
  ctx.font="11px monospace";ctx.fillStyle="#b9c9d6";ctx.strokeStyle="#384450";
  for(let i=0;i<=4;i++){const y=top+(bottom-top)*i/4;ctx.beginPath();ctx.moveTo(l,y);ctx.lineTo(r,y);ctx.stroke();ctx.fillText((hi-range*i/4).toFixed(1)+"m",2,y+4);}
  for(const [vals,color] of [[d.a_m,"#76baff"],[d.b_m,"#f5a04b"]]){
   ctx.strokeStyle=color;ctx.lineWidth=1.5;ctx.beginPath();
   vals.forEach((v,i)=>{const x=l+(r-l)*i/(vals.length-1),y=bottom-(bottom-top)*(v-lo)/range;i?ctx.lineTo(x,y):ctx.moveTo(x,y);});ctx.stroke();
  }
  ctx.fillText("0 m",l,h-7);const label=((d.a_m.length-1)*d.spacing_m)+" m";ctx.fillText(label,r-ctx.measureText(label).width,h-7);
 }
}
