/* Local WebGL2 terrain rendering. No third-party scripts or network dependencies. */
class Terrain3D {
 constructor(info){
  this.info=info;this.cv=document.getElementById("terrain3d");this.el=id=>document.getElementById(id);
  this.gl=this.cv.getContext("webgl2",{antialias:true});
  if(!this.gl)throw Error("WebGL2 unavailable; 2D inspection remains available.");
  this.meshes=new Map();this.generation=0;this.profileGeneration=0;this.selected=null;
  this.yaw=-.65;this.pitch=.75;this.zoom=1;this.pan=[0,0];this.center=[0,0,0];this.extent=1;
  this.tileSize=(info.samples-1)*info.spacing_m;
  const gl=this.gl;
  const vs=`#version 300 es
  precision highp float;
  layout(location=0) in vec3 pos;
  uniform vec3 center;
  uniform vec2 rotation,pan,viewport;
  uniform float zoom,extent,exaggeration;
  out vec3 world;
  out float elev;
  void main(){
   vec3 p=pos-center;p.z*=exaggeration;world=p;elev=pos.z;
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
  this.uniform={};for(const k of ["center","rotation","pan","viewport","zoom","extent","exaggeration","heights","tint","lineMode"])this.uniform[k]=gl.getUniformLocation(this.program,k);
  this.line=gl.createBuffer();
  this.el("scope3d").onchange=()=>this.load();
  this.el("detail3d").onchange=()=>this.load();
  this.el("height3d").oninput=()=>{this.el("heightlabel").textContent=this.el("height3d").value+"×";this.draw();};
  this.el("seams3d").onchange=()=>this.draw();
  this.el("reset3d").onclick=()=>{this.reset();this.draw();};
  this.el("full3d").onclick=()=>{if(document.fullscreenElement)document.exitFullscreen();else this.el("scene3d").requestFullscreen().catch(e=>this.status(String(e)));};
  this.el("edge3d").onchange=()=>this.profile();
  let drag=null;
  this.cv.onpointerdown=e=>{this.cv.setPointerCapture(e.pointerId);drag=[e.clientX,e.clientY];};
  this.cv.onpointerup=this.cv.onpointercancel=()=>{drag=null;};
  this.cv.onpointermove=e=>{
   if(!drag)return;const dx=e.clientX-drag[0],dy=e.clientY-drag[1];drag=[e.clientX,e.clientY];
   if(e.shiftKey){this.pan[0]+=2*dx/this.cv.clientWidth;this.pan[1]-=2*dy/this.cv.clientHeight;}
   else{this.yaw+=dx*.008;this.pitch=Math.max(.04,Math.min(1.56,this.pitch+dy*.008));}
   this.draw();
  };
  this.cv.addEventListener("wheel",e=>{e.preventDefault();this.zoom=Math.max(.2,Math.min(60,this.zoom*Math.exp(-e.deltaY*.001)));this.draw();},{passive:false});
  this.observer=new ResizeObserver(()=>{this.draw();this.drawProfile();});this.observer.observe(this.cv);
  this.cv.addEventListener("webglcontextlost",e=>{e.preventDefault();this.status("WebGL context lost; reload the page to restore 3D.");this.lost=true;});
 }
 status(s){this.el("status3d").textContent=s;}
 async json(url){const r=await fetch(url);if(!r.ok)throw Error(url+": "+r.statusText);return r.json();}
 key(x,y){return x+","+y;}
 select(t){
  this.selected=t;
  const edge=this.el("edge3d");edge.replaceChildren();
  for(const [name,dx,dy] of [["west",-1,0],["east",1,0],["north",0,-1],["south",0,1]]){
   const x=t.x+dx,y=t.y+dy;if(x<0||y<0||x>=this.info.width||y>=this.info.height)continue;
   const opt=document.createElement("option");opt.value=name;opt.textContent=name+" → ("+x+","+y+")";edge.append(opt);
  }
  const bad=this.info.seams.find(s=>s.stats.over_tolerance>0&&(this.key(...s.a)===this.key(t.x,t.y)||this.key(...s.b)===this.key(t.x,t.y)));
  if(bad){edge.value=this.key(...bad.a)===this.key(t.x,t.y)?bad.side:({east:"west",south:"north"})[bad.side];}
  this.profile();
  if(this.el("scope3d").value!=="world"||!this.meshes.size&&!this.loading)this.load();else this.draw();
 }
 reset(){this.yaw=-.65;this.pitch=.75;this.zoom=1;this.pan=[0,0];}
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
  this.center=[(minx+maxx)*.5*this.tileSize,(miny+maxy)*.5*this.tileSize,(this.info.min_m+this.info.max_m)/2];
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
  const xyz=new Float32Array(n*n*3);
  for(let y=0;y<n;y++)for(let x=0;x<n;x++){
   const k=y*n+x;xyz[k*3]=d.tile[0]*this.tileSize+d.axis[x]*q;xyz[k*3+1]=d.tile[1]*this.tileSize+d.axis[y]*q;xyz[k*3+2]=(d.heights[k]-32768)*unit/128;
  }
  const idx=new Uint32Array((n-1)*(n-1)*6);let j=0;
  for(let y=0;y<n-1;y++)for(let x=0;x<n-1;x++){
   const a=y*n+x,b=a+1,c=a+n,e=c+1;idx.set([a,b,e,a,e,c],j);j+=6;
  }
  const vbo=gl.createBuffer(),ibo=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,vbo);gl.bufferData(gl.ARRAY_BUFFER,xyz,gl.STATIC_DRAW);
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,ibo);gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,idx,gl.STATIC_DRAW);
  const edge=(side)=>{const out=new Float32Array(n*3);for(let i=0;i<n;i++){const k=side==="west"?i*n:side==="east"?i*n+n-1:side==="north"?i:(n-1)*n+i;out.set(xyz.subarray(k*3,k*3+3),i*3);}return out;};
  this.meshes.set(this.key(...d.tile),{vbo,ibo,count:idx.length,edges:Object.fromEntries(["west","east","north","south"].map(s=>[s,edge(s)]))});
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
   gl.bindBuffer(gl.ARRAY_BUFFER,m.vbo);gl.vertexAttribPointer(0,3,gl.FLOAT,false,0,0);gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,m.ibo);gl.drawElements(gl.TRIANGLES,m.count,gl.UNSIGNED_INT,0);
  }
  // Diagnostic outlines are deliberately visible even behind surfaces.
  gl.disable(gl.DEPTH_TEST);gl.uniform1i(u.lineMode,1);
  const line=(a,color,mode=gl.LINE_STRIP)=>{if(!a||!a.length)return;gl.uniform3fv(u.tint,color);gl.bindBuffer(gl.ARRAY_BUFFER,this.line);gl.bufferData(gl.ARRAY_BUFFER,a,gl.STREAM_DRAW);gl.vertexAttribPointer(0,3,gl.FLOAT,false,0,0);gl.drawArrays(mode,0,a.length/3);};
  const sel=this.selected&&this.meshes.get(this.key(this.selected.x,this.selected.y));
  if(sel)for(const e of Object.values(sel.edges))line(e,[1,.87,.35]);
  if(this.el("seams3d").checked)for(const s of this.info.seams){
   if(s.stats.exact===s.stats.samples)continue;
   const a=this.meshes.get(this.key(...s.a))?.edges[s.side],b=this.meshes.get(this.key(...s.b))?.edges[s.side==="east"?"west":"north"];
   const col=s.stats.over_tolerance?[1,.18,.15]:[.96,.65,.22];
   line(a,col);line(b,col);
   if(a&&b&&a.length===b.length&&s.stats.over_tolerance){
    const arr=[];for(let i=0;i<a.length;i+=Math.max(1,Math.floor(a.length/3/16))*3){arr.push(a[i],a[i+1],a[i+2],b[i],b[i+1],b[i+2]);}
    line(new Float32Array(arr),col,gl.LINES);
   }
  }
 }
 async profile(){
  const gen=++this.profileGeneration,side=this.el("edge3d").value,t=this.selected;
  this.profileData=null;this.drawProfile();this.el("edgeStats").textContent="";
  if(!side||!t)return;
  try{const d=await this.json("/profile?x="+t.x+"&y="+t.y+"&side="+side);if(gen!==this.profileGeneration)return;
   this.profileData=d;this.el("edgeStats").textContent="Max difference "+d.max_abs_m.toFixed(3)+" m · mean "+d.mean_abs_m.toFixed(3)+" m";this.drawProfile();
  }catch(e){if(gen===this.profileGeneration)this.el("edgeStats").textContent=String(e);}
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
