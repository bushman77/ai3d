/* Local WebGL2 terrain rendering. No third-party scripts or network dependencies. */
// These functions mirror the orthographic vertex shader. All screen
// coordinates are normalized device coordinates (NDC), with Y up.
const TerrainCamera = {
 offsetStats(a,b,da,db,tol){
  let max=0,sum=0,exact=0,over=0;
  for(let i=0;i<a.length;i++){const d=Math.abs(a[i]-b[i]+da-db);max=Math.max(max,d);sum+=d;if(d<1e-9)exact++;if(d>tol+1e-9)over++;}
  return {samples:a.length,exact,over_tolerance:over,max_abs_m:max,mae_m:sum/a.length};
 },
 dragMode(button,ctrl,shift=false){
  return button===0&&ctrl&&!shift?"orbit":"pan";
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
if(typeof module!=="undefined")module.exports=TerrainCamera;

class Terrain3D {
 constructor(info){
  this.info=info;this.cv=document.getElementById("terrain3d");this.el=id=>document.getElementById(id);
  this.gl=this.cv.getContext("webgl2",{antialias:true});
  if(!this.gl)throw Error("WebGL2 unavailable; 2D inspection remains available.");
  this.meshes=new Map();this.generation=0;this.profileGeneration=0;this.selected=null;this.offsets=new Map();this.edgeCache=new Map();this.history=[];
  this.yaw=-.65;this.pitch=.75;this.zoom=1;this.pan=[0,0];this.center=[0,0,0];this.homeCenter=[0,0,0];this.extent=1;
  this.tileSize=(info.samples-1)*info.spacing_m;
  const gl=this.gl;
  const vs=`#version 300 es
  precision highp float;
  layout(location=0) in vec3 pos;
  uniform vec3 center;
  uniform vec2 rotation,pan,viewport;
  uniform float zoom,extent,exaggeration,zOffset;
  out vec3 world;
  out float elev;
  void main(){
   vec3 p=pos+vec3(0.,0.,zOffset)-center;p.z*=exaggeration;world=p;elev=pos.z+zOffset;
   float c=cos(rotation.x),s=sin(rotation.x),cp=cos(rotation.y),sp=sin(rotation.y);
   float a=c*p.x-s*p.y,b=s*p.x+c*p.y;
   float vertical=cp*p.z-sp*b;
   float depth=cp*b+sp*p.z;
   vec2 screen=vec2(a,vertical)*zoom/extent;
   screen.x*=viewport.y/viewport.x;
   gl_Position=vec4(screen+pan,clamp(-depth/(extent*20.0),-.99,.99),1.);
  }`;
  const fs=`#version 300 es
  precision highp float;
  in vec3 world;
  in float elev;
  uniform vec2 heights;
  uniform vec3 tint;
  uniform int lineMode;
  out vec4 color;
  void main(){
   if(lineMode==1){color=vec4(tint,1.);return;}
   float t=clamp((elev-heights.x)/max(.00001,heights.y-heights.x),0.,1.);
   vec3 low=vec3(.15,.28,.40),mid=vec3(.42,.52,.33),high=vec3(.83,.72,.52);
   vec3 base=t<.5?mix(low,mid,t*2.):mix(mid,high,(t-.5)*2.);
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
  this.uniform={};for(const k of ["center","rotation","pan","viewport","zoom","extent","exaggeration","heights","tint","lineMode","zOffset"])this.uniform[k]=gl.getUniformLocation(this.program,k);
  this.line=gl.createBuffer();
  this.el("scope3d").onchange=()=>this.load();
  this.el("detail3d").onchange=()=>this.load();
  this.el("height3d").oninput=()=>{this.el("heightlabel").textContent=this.el("height3d").value+"×";this.draw();};
  this.el("seams3d").onchange=()=>this.draw();
  this.el("reset3d").onclick=()=>{this.reset();this.draw();};
  this.el("full3d").onclick=()=>{if(document.fullscreenElement)document.exitFullscreen();else this.el("scene3d").requestFullscreen().catch(e=>this.status(String(e)));};
  this.el("edge3d").onchange=()=>this.profile();
  this.el("offset3d").onchange=()=>this.setOffset(this.el("offset3d").valueAsNumber);
  const nudge=sign=>{const n=this.el("step3d").valueAsNumber;if(Number.isFinite(n)&&n>0)this.setOffset(this.offset(this.selectedKey())+sign*n);};
  this.el("raise3d").onclick=()=>nudge(1);this.el("lower3d").onclick=()=>nudge(-1);
  this.el("resetTile3d").onclick=()=>this.setOffset(0);
  this.el("undo3d").onclick=()=>{const h=this.history.pop();if(h)this.applyOffset(h.key,h.old);};
  this.el("resetAll3d").onclick=()=>{if(this.offsets.size&&confirm("Reset all temporary offsets?")){this.offsets.clear();this.history=[];for(const m of this.meshes.values())m.offset=0;this.refreshEdits();}};
  let drag=null;
  this.cv.onpointerdown=e=>{
   if(drag||![0,1,2].includes(e.button))return;
   e.preventDefault();this.cv.setPointerCapture(e.pointerId);
   drag={id:e.pointerId,x:e.clientX,y:e.clientY,button:e.button,
    mode:TerrainCamera.dragMode(e.button,e.ctrlKey,e.shiftKey),startX:e.clientX,startY:e.clientY,moved:e.ctrlKey||e.shiftKey||e.button!==0};
   if(drag.mode==="orbit"){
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
   if(click){const hit=TerrainCamera.pickMesh(this.screen(e),this.camera(),this.meshes.values());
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
    if(mode==="orbit"){
     const camera=this.camera(),point=TerrainCamera.pick(this.screen(e),camera,this.meshes.values());
     this.center=point;this.pan=TerrainCamera.project(point,camera);
    }
    this.draw();return;
   }
   if(mode==="pan"){this.pan[0]+=2*dx/this.cv.clientWidth;this.pan[1]-=2*dy/this.cv.clientHeight;}
   else{this.yaw+=dx*.008;this.pitch=Math.max(.04,Math.min(1.56,this.pitch+dy*.008));}
   this.draw();
  };
  this.cv.addEventListener("wheel",e=>{
   e.preventDefault();
   const screen=this.screen(e),delta=e.deltaY*(e.deltaMode===1?16:e.deltaMode===2?this.cv.clientHeight:1);
   const next=Math.max(.2,Math.min(60,this.zoom*Math.exp(-delta*.001)));
   this.pan=TerrainCamera.zoomPan(this.pan,screen,this.zoom,next);
   this.zoom=next;this.draw();
  },{passive:false});
  this.observer=new ResizeObserver(()=>{this.draw();this.drawProfile();});this.observer.observe(this.cv);
  this.cv.addEventListener("webglcontextlost",e=>{e.preventDefault();this.status("WebGL context lost; reload the page to restore 3D.");this.lost=true;});
 }
 status(s){this.el("status3d").textContent=s;}
 async json(url){const r=await fetch(url);if(!r.ok)throw Error(url+": "+r.statusText);return r.json();}
 key(x,y){return x+","+y;}
 selectedKey(){return this.selected?this.key(this.selected.x,this.selected.y):"";}
 offset(k){return this.offsets.get(k)||0;}
 setOffset(v){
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
  const da=this.offset(this.key(...s.a)),db=this.offset(this.key(...s.b));
  if(da===db)return s.stats;
  const d=this.edgeCache.get(this.edgeKey(s))?.data;
  return d?TerrainCamera.offsetStats(d.a_m,d.b_m,da,db,this.info.tolerance_m):null;
 }
 editUI(){
  const k=this.selectedKey(),v=this.offset(k);
  this.el("editTile").textContent=k?"Tile ("+k+")":"Select a tile";
  this.el("offset3d").value=v.toFixed(3);
  this.el("undo3d").disabled=!this.history.length;
  this.el("resetTile3d").disabled=!v;this.el("resetAll3d").disabled=!this.offsets.size;
  this.el("editCount").textContent=this.offsets.size+" modified · session preview";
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
   const x=t.x+dx,y=t.y+dy;if(x<0||y<0||x>=this.info.width||y>=this.info.height)continue;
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
 reset(){this.center=this.homeCenter.slice();this.yaw=-.65;this.pitch=.75;this.zoom=1;this.pan=[0,0];}
 clear(){
  const gl=this.gl;
  for(const m of this.meshes.values()){gl.deleteBuffer(m.vbo);gl.deleteBuffer(m.ibo);}
  this.meshes.clear();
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
   const k=y*n+x;xyz[k*3]=d.tile[0]*this.tileSize+d.axis[x]*q;xyz[k*3+1]=d.tile[1]*this.tileSize+d.axis[y]*q;xyz[k*3+2]=(d.heights[k]-32768)*unit/128;minZ=Math.min(minZ,xyz[k*3+2]);maxZ=Math.max(maxZ,xyz[k*3+2]);
  }
  const idx=new Uint32Array((n-1)*(n-1)*6);let j=0;
  for(let y=0;y<n-1;y++)for(let x=0;x<n-1;x++){
   const a=y*n+x,b=a+1,c=a+n,e=c+1;idx.set([a,b,e,a,e,c],j);j+=6;
  }
  const vbo=gl.createBuffer(),ibo=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,vbo);gl.bufferData(gl.ARRAY_BUFFER,xyz,gl.STATIC_DRAW);
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,ibo);gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,idx,gl.STATIC_DRAW);
  const edge=(side)=>{const out=new Float32Array(n*3);for(let i=0;i<n;i++){const k=side==="west"?i*n:side==="east"?i*n+n-1:side==="north"?i:(n-1)*n+i;out.set(xyz.subarray(k*3,k*3+3),i*3);}return out;};
  this.meshes.set(this.key(...d.tile),{vbo,ibo,count:idx.length,axis:d.axis,xyz,minZ,maxZ,key:this.key(...d.tile),offset:this.offset(this.key(...d.tile)),edges:Object.fromEntries(["west","east","north","south"].map(s=>[s,edge(s)]))});
 }
 draw(){
  if(this.lost)return;
  const gl=this.gl,cv=this.cv,u=this.uniform;
  const ratio=Math.min(2,window.devicePixelRatio||1),w=Math.max(1,Math.round(cv.clientWidth*ratio)),h=Math.max(1,Math.round(cv.clientHeight*ratio));
  if(cv.width!==w||cv.height!==h){cv.width=w;cv.height=h;}
  gl.viewport(0,0,w,h);gl.clearColor(.045,.07,.10,1);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
  gl.useProgram(this.program);gl.enable(gl.DEPTH_TEST);gl.disable(gl.CULL_FACE);
  gl.uniform3fv(u.center,this.center);gl.uniform2f(u.rotation,this.yaw,this.pitch);gl.uniform2fv(u.pan,this.pan);gl.uniform2f(u.viewport,w,h);
  gl.uniform1f(u.zoom,this.zoom);gl.uniform1f(u.extent,this.extent);gl.uniform1f(u.exaggeration,Number(this.el("height3d").value));gl.uniform2f(u.heights,this.info.min_m,this.info.max_m);
  gl.uniform1i(u.lineMode,0);gl.enableVertexAttribArray(0);
  for(const m of this.meshes.values()){
   gl.uniform1f(u.zOffset,m.offset||0);
   gl.bindBuffer(gl.ARRAY_BUFFER,m.vbo);gl.vertexAttribPointer(0,3,gl.FLOAT,false,0,0);gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,m.ibo);gl.drawElements(gl.TRIANGLES,m.count,gl.UNSIGNED_INT,0);
  }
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
  const s=TerrainCamera.offsetStats(d.a_m,d.b_m,da,db,this.info.tolerance_m);
  this.profileData={...d,a_m:d.a_m.map(v=>v+da),b_m:d.b_m.map(v=>v+db)};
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
