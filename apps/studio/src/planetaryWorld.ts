import {invoke} from "@tauri-apps/api/core";
import * as THREE from "three";
import {OrbitControls} from "three/addons/controls/OrbitControls.js";

const faces=["px","nx","py","ny","pz","nz"] as const;
type Face=typeof faces[number];
type Index={body_id:string;revision:string;datum:string;max_level:number;zone_level:number;zone_count:number;source_tiles:number;raw_bytes:number;nodata_samples:number};
type Preview={index:Index;faces:{face:Face;samples:number[]}[]};
const side=33,radius=6371000,nodata=-2147483648;
function direction(face:Face,u:number,v:number):THREE.Vector3{
  // Matches scripts/import_global_earth.py (geographic XYZ -> Three X,Z,-Y).
  const xyz:Record<Face,[number,number,number]>={px:[1,u,v],nx:[-1,-u,v],py:[-u,1,v],ny:[u,-1,v],pz:[-v,u,1],nz:[v,u,-1]};
  const [x,y,z]=xyz[face];return new THREE.Vector3(x,z,-y).normalize();
}
function angles(p:THREE.Vector3){
  return {lat:THREE.MathUtils.radToDeg(Math.asin(THREE.MathUtils.clamp(p.y,-1,1))),lon:THREE.MathUtils.radToDeg(Math.atan2(-p.z,p.x))};
}
function address(p:THREE.Vector3,n:number):{face:Face;x:number;y:number}{
  const x=p.x,y=-p.z,z=p.y,m=Math.max(Math.abs(x),Math.abs(y),Math.abs(z));
  let face:Face,u:number,v:number;
  if(Math.abs(x)===m){face=x>=0?"px":"nx";u=x>=0?y/m:-y/m;v=z/m;}
  else if(Math.abs(y)===m){face=y>=0?"py":"ny";u=y>=0?-x/m:x/m;v=z/m;}
  else{face=z>=0?"pz":"nz";u=y/m;v=z>=0?-x/m:x/m;}
  const cell=(t:number)=>Math.min(n-1,Math.max(0,Math.floor((t+1)*n/2)));
  return {face,x:cell(u),y:cell(v)};
}
function geometry(face:Face,samples:number[]){
  if(samples.length!==side*side)throw Error("Invalid preview sample count");
  const pos:number[]=[],colors:number[]=[],indices:number[]=[];
  const color=new THREE.Color();
  for(let j=0;j<side;j++)for(let i=0;i<side;i++){
    const raw=samples[j*side+i],h=raw===nodata?0:raw/10;
    // 15x vertical exaggeration for orbit preview only, never export geometry.
    const p=direction(face,2*i/(side-1)-1,2*j/(side-1)-1).multiplyScalar(1+h*15/radius);
    pos.push(p.x,p.y,p.z);
    if(raw===nodata)color.set(0x777777);
    else if(h<0)color.setRGB(.08,.25+Math.max(-.12,h/70000),.43);
    else color.setRGB(.18+Math.min(.62,h/9000),.38+Math.min(.35,h/16000),.18+Math.min(.65,h/8500));
    colors.push(color.r,color.g,color.b);
  }
  for(let j=0;j<side-1;j++)for(let i=0;i<side-1;i++){
    const a=j*side+i,b=a+1,c=a+side,d=c+1;indices.push(a,b,c,b,d,c);
  }
  const g=new THREE.BufferGeometry();g.setAttribute("position",new THREE.Float32BufferAttribute(pos,3));
  g.setAttribute("color",new THREE.Float32BufferAttribute(colors,3));g.setIndex(indices);g.computeVertexNormals();return g;
}

export function mountPlanet(root:HTMLElement,project:{name:string;path:string}):()=>void{
  let disposed=false,cleanup=()=>{};
  root.innerHTML='<div class="editor-toolbar"><button data-action="close-editor">‹ Back to Worlds</button><div class="editor-name"><strong></strong><small>SpaceNova planetary terrain</small></div></div>'+
    '<div class="editor-status" role="status">Validating imported globe preview…</div>'+
    '<div class="planet-controls panel" hidden><div class="actions"><label>Face <select class="planet-face"></select></label>'+
    '<label>Column <input class="planet-x" type="number" min="0" value="0"></label><label>Row <input class="planet-y" type="number" min="0" value="0"></label></div>'+
    '<p class="planet-zone"></p><p class="muted">Click the globe to select a zone; drag to orbit and scroll to zoom. Colors represent elevation, not a water or land-cover classification.</p></div>'+
    '<div class="editor-viewport"></div>';
  root.querySelector("strong")!.textContent=project.name;
  const status=root.querySelector<HTMLElement>(".editor-status")!;
  const panel=root.querySelector<HTMLElement>(".planet-controls")!;
  const host=root.querySelector<HTMLElement>(".editor-viewport")!;
  const face=root.querySelector<HTMLSelectElement>(".planet-face")!;
  const x=root.querySelector<HTMLInputElement>(".planet-x")!,y=root.querySelector<HTMLInputElement>(".planet-y")!;
  const zone=root.querySelector<HTMLElement>(".planet-zone")!;
  function say(s:string,error=false){if(!disposed){status.textContent=s;status.classList.toggle("error",error);}}
  void (async()=>{
    try{
      const data=await invoke<Preview>("planetary_preview",{project:project.path});
      if(disposed)return;
      const index=data.index,n=2**index.zone_level;
      if(data.faces.length!==6||new Set(data.faces.map(f=>f.face)).size!==6||!data.faces.every(f=>faces.includes(f.face)&&f.samples.length===side*side))throw Error("Incomplete globe preview");
      const scene=new THREE.Scene();scene.background=new THREE.Color(0x101820);
      const camera=new THREE.PerspectiveCamera(45,1,.01,100);camera.position.set(2.5,1.3,2.5);
      const renderer=new THREE.WebGLRenderer({antialias:true});renderer.setPixelRatio(Math.min(window.devicePixelRatio||1,1.5));
      renderer.outputColorSpace=THREE.SRGBColorSpace;host.replaceChildren(renderer.domElement);
      const controls=new OrbitControls(camera,renderer.domElement);controls.enableDamping=true;controls.enablePan=false;controls.minDistance=1.12;controls.maxDistance=10;
      const mat=new THREE.MeshBasicMaterial({vertexColors:true});
      const globe=new THREE.Group();scene.add(globe);
      const lineMat=new THREE.LineBasicMaterial({color:0xffcc66,depthTest:false});
      const line=new THREE.LineLoop(new THREE.BufferGeometry(),lineMat);scene.add(line);
      const observer=new ResizeObserver(()=>{
        const w=Math.max(1,host.clientWidth),h=Math.max(1,host.clientHeight);
        renderer.setSize(w,h,false);camera.aspect=w/h;camera.updateProjectionMatrix();
      });observer.observe(host);
      const w=Math.max(1,host.clientWidth),h=Math.max(1,host.clientHeight);
      renderer.setSize(w,h,false);camera.aspect=w/h;camera.updateProjectionMatrix();
      cleanup=()=>{
        renderer.setAnimationLoop(null);observer.disconnect();controls.dispose();
        globe.traverse(node=>{if(node instanceof THREE.Mesh)node.geometry.dispose();});
        line.geometry.dispose();lineMat.dispose();mat.dispose();renderer.dispose();renderer.forceContextLoss();host.replaceChildren();
      };
      for(const f of data.faces)globe.add(new THREE.Mesh(geometry(f.face,f.samples),mat));
      face.replaceChildren(...faces.map(f=>new Option(f,f)));face.value="px";
      x.max=y.max=String(n-1);x.value=y.value=String(Math.floor(n/2));
      const update=()=>{
        const f=face.value as Face,i=Number(x.value),j=Number(y.value);
        if(!faces.includes(f)||!x.value||!y.value||!Number.isInteger(i)||!Number.isInteger(j)||i<0||j<0||i>=n||j>=n){zone.textContent="Enter a valid row and column (0–"+(n-1)+").";line.visible=false;return;}
        const u0=2*i/n-1,u1=2*(i+1)/n-1,v0=2*j/n-1,v1=2*(j+1)/n-1;
        const points:THREE.Vector3[]=[];
        for(let k=0;k<16;k++){const t=k/16;points.push(direction(f,u0+(u1-u0)*t,v0).multiplyScalar(1.025));}
        for(let k=0;k<16;k++){const t=k/16;points.push(direction(f,u1,v0+(v1-v0)*t).multiplyScalar(1.025));}
        for(let k=0;k<16;k++){const t=k/16;points.push(direction(f,u1-(u1-u0)*t,v1).multiplyScalar(1.025));}
        for(let k=0;k<16;k++){const t=k/16;points.push(direction(f,u0,v1-(v1-v0)*t).multiplyScalar(1.025));}
        line.geometry.dispose();line.geometry=new THREE.BufferGeometry().setFromPoints(points);line.visible=true;
        const center=angles(direction(f,(u0+u1)/2,(v0+v1)/2));
        const parentLevel=Math.min(index.max_level,index.zone_level),div=2**(index.zone_level-parentLevel);
        const source=f+"/L"+parentLevel+"/"+Math.floor(i/div)+"/"+Math.floor(j/div);
        zone.textContent="Zone earth/"+f+"/L"+index.zone_level+"/"+i+"/"+j+
          " · center "+center.lat.toFixed(5)+"°, "+center.lon.toFixed(5)+"° · source tile "+source+
          (index.zone_level>index.max_level?" · virtual subdivision; no new elevation detail":"");
      };
      face.onchange=x.onchange=y.onchange=update;
      const ray=new THREE.Raycaster();let down:[number,number]|null=null;
      renderer.domElement.addEventListener("pointerdown",e=>{down=[e.clientX,e.clientY];});
      renderer.domElement.addEventListener("pointerup",e=>{
        if(!down||Math.hypot(e.clientX-down[0],e.clientY-down[1])>5){down=null;return;}down=null;
        const r=renderer.domElement.getBoundingClientRect();
        ray.setFromCamera(new THREE.Vector2((e.clientX-r.left)/r.width*2-1,1-(e.clientY-r.top)/r.height*2),camera);
        const hit=ray.intersectObjects(globe.children,false)[0];if(!hit)return;
        const a=address(hit.point,n);face.value=a.face;x.value=String(a.x);y.value=String(a.y);update();
      });
      panel.hidden=false;update();
      say(index.zone_count.toLocaleString()+" indexed zones · L"+index.zone_level+
        " · "+index.source_tiles.toLocaleString()+" source tiles · "+(index.raw_bytes/1048576).toFixed(2)+" MiB · "+
        "L0 globe preview, elevation exaggerated 15× · "+index.datum+(index.nodata_samples?" · "+index.nodata_samples.toLocaleString()+" missing samples":""));
      renderer.setAnimationLoop(()=>{controls.update();renderer.render(scene,camera);});
    }catch(e){cleanup();say(String(e),true);}
  })();
  return ()=>{disposed=true;cleanup();};
}
