import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFExporter } from "three/addons/exporters/GLTFExporter.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";

export type IndustrialKind = "refinery" | "research_bench" | "fabricator" | "equipment_locker" | "territorial_claim" | "custom";
export type Vec3 = [number, number, number];
export type EquipmentPart = {name:string;shape:"box"|"cylinder"|"sphere"|"cone";size_m:Vec3;center_m:Vec3;rotation_deg:Vec3;color:string};
export type IndustrialDesign = {
  schema: "ai3d.industrial_design.v1"; id:string; project_id:string; runtime_id:string;
  name:string; kind:IndustrialKind; dimensions_m:Vec3; interaction_m:Vec3;
  interaction_radius_m:number; color:string; prompt?:string; parts?:EquipmentPart[]; mesh_sha256?:string; concept_sha256?:string; textured_mesh_sha256?:string;
};

// Generator-local space: metres, +Y up, +Z front, origin at floor center.
// All geometry stays within the authored conservative collision envelope.
export function buildIndustrial(d:IndustrialDesign):THREE.Group {
  if(d.mesh_sha256)throw Error("Load the generated equipment mesh before rendering.");
  const root=new THREE.Group();root.name=d.runtime_id;
  const [w,h,l]=d.dimensions_m;
  if(d.parts?.length){
    for(const part of d.parts){
      const geometry=part.shape==="box"?new THREE.BoxGeometry(1,1,1):
        part.shape==="sphere"?new THREE.SphereGeometry(.5,24,16):
        part.shape==="cone"?new THREE.ConeGeometry(.5,1,24):new THREE.CylinderGeometry(.5,.5,1,24);
      const mesh=new THREE.Mesh(geometry,new THREE.MeshStandardMaterial({color:part.color,metalness:.35,roughness:.6}));
      mesh.name=part.name;mesh.scale.set(...part.size_m);mesh.position.set(...part.center_m);
      mesh.rotation.set(...(part.rotation_deg.map(v=>THREE.MathUtils.degToRad(v)) as Vec3));
      root.add(mesh);
    }
    return root;
  }
  if(d.kind==="custom")return root;
  const material=(color:string,metalness=.45,roughness=.65)=>new THREE.MeshStandardMaterial({color,metalness,roughness});
  const shell=material(d.color), dark=material("#26323a"), metal=material("#9ba7aa",.8,.4), accent=material("#e0a34a");
  const screen=new THREE.MeshStandardMaterial({color:"#163946",emissive:"#36a9bc",emissiveIntensity:.65,roughness:.4});
  function box(name:string,size:Vec3,pos:Vec3,mat:THREE.Material){
    const m=new THREE.Mesh(new THREE.BoxGeometry(...size),mat);m.name=name;m.position.set(...pos);root.add(m);return m;
  }
  function cylinder(name:string,r:number,height:number,pos:Vec3,mat:THREE.Material){
    const m=new THREE.Mesh(new THREE.CylinderGeometry(r,r,height,20),mat);m.name=name;m.position.set(...pos);root.add(m);return m;
  }
  if(d.kind==="territorial_claim"){
    // A compact outdoor pedestal, not a repurposed industrial cabinet.
    const bolt=Math.min(w,l)*.027;
    box("ground-mounting-plate",[w*.96,h*.055,l*.96],[0,h*.0275,0],dark);
    box("raised-mount",[w*.54,h*.065,l*.55],[0,h*.0875,0],metal);
    for(const x of [-.37,.37])for(const z of [-.37,.37]){
      cylinder("foundation-bolt-"+x+"-"+z,bolt,h*.022,[x*w,h*.066,z*l],metal);
    }
    box("weather-sealed-pedestal",[w*.31,h*.67,l*.30],[0,h*.455,-l*.045],shell);
    box("front-service-panel",[w*.23,h*.30,l*.025],[0,h*.43,l*.116],dark);
    box("service-panel-latch",[w*.09,h*.025,l*.02],[0,h*.49,l*.138],metal);
    box("status-strip",[w*.19,h*.022,l*.022],[0,h*.66,l*.118],screen);
    box("terminal-neck",[w*.4,h*.08,l*.32],[0,h*.77,-l*.025],dark);
    const terminal=new THREE.Group();terminal.name="angled-weatherproof-terminal";
    terminal.position.set(0,h*.85,0);terminal.rotation.x=.45;root.add(terminal);
    const depth=Math.min(l*.78,h*.42),thickness=Math.min(h*.06,l*.12);
    function tabletPart(name:string,size:Vec3,pos:Vec3,mat:THREE.Material){
      const mesh=new THREE.Mesh(new THREE.BoxGeometry(...size),mat);mesh.name=name;
      mesh.position.set(...pos);terminal.add(mesh);
    }
    tabletPart("rugged-tablet-housing",[w*.88,thickness,depth],[0,0,0],shell);
    tabletPart("rubber-weather-seal",[w*.79,thickness*.18,depth*.88],[0,thickness*.55,0],dark);
    tabletPart("sealed-touchscreen",[w*.69,thickness*.09,depth*.73],[0,thickness*.68,0],screen);
    tabletPart("screen-header",[w*.61,thickness*.035,depth*.08],[0,thickness*.74,-depth*.27],metal);
    tabletPart("claim-status-line",[w*.28,thickness*.035,depth*.045],[-w*.13,thickness*.74,-depth*.13],accent);
    for(const x of [-.34,.34]){
      tabletPart("protective-corner-"+x,[w*.075,thickness*.35,depth*.12],[x*w,thickness*.62,depth*.39],dark);
    }
    return root;
  }
  box("base",[w,h*.12,l],[0,h*.06,0],dark);
  if(d.kind==="refinery"){
    box("main-housing",[w*.53,h*.65,l*.76],[-w*.19,h*.445,-l*.06],shell);
    const r=Math.min(w*.16,l*.31);
    cylinder("processing-vessel",r,h*.68,[w*.27,h*.46,-l*.05],metal);
    cylinder("vessel-cap",r*.85,h*.08,[w*.27,h*.84,-l*.05],dark);
    box("feed-hopper",[w*.35,h*.18,l*.45],[-w*.19,h*.86,-l*.06],metal);
    box("output-bin",[w*.31,h*.22,l*.29],[w*.27,h*.23,l*.34],dark);
    for(let i=0;i<4;i++)box("vent-"+i,[w*.32,h*.025,l*.025],[-w*.19,h*(.30+i*.065),l*.33],metal);
  } else if(d.kind==="research_bench"){
    box("worktop",[w*.9,h*.08,l*.8],[0,h*.58,0],metal);
    for(const x of [-.36,.36])box("support",[w*.12,h*.44,l*.65],[x*w,h*.34,0],shell);
    box("analysis-unit",[w*.38,h*.32,l*.43],[-w*.22,h*.79,-l*.12],dark);
    cylinder("sample-chamber",Math.min(w*.13,l*.2),h*.24,[w*.23,h*.74,-l*.08],metal);
  } else if(d.kind==="fabricator"){
    box("machine-frame",[w*.92,h*.8,l*.85],[0,h*.52,-l*.025],shell);
    box("chamber-door",[w*.64,h*.48,l*.04],[-w*.10,h*.53,l*.42],dark);
    box("inspection-window",[w*.43,h*.28,l*.025],[-w*.10,h*.55,l*.449],screen);
    box("output-drawer",[w*.62,h*.10,l*.04],[-w*.1,h*.22,l*.44],metal);
  } else {
    box("cabinet",[w*.90,h*.84,l*.85],[0,h*.54,-l*.025],shell);
    for(const x of [-.22,.22]){
      box("locker-door",[w*.40,h*.69,l*.04],[w*x,h*.53,l*.42],dark);
      box("handle",[w*.035,h*.16,l*.04],[w*(x+.12),h*.50,l*.46],metal);
    }
  }
  box("control-panel",[w*.23,h*.15,l*.08],[w*.31,h*.64,l*.42],dark);
  box("control-screen",[w*.15,h*.08,l*.025],[w*.31,h*.66,l*.473],screen);
  box("warning-stripe",[w*.85,h*.035,l*.02],[0,h*.14,l*.49],accent);
  return root;
}

export function disposeIndustrial(root:THREE.Object3D){
  const mats=new Set<THREE.Material>(), geos=new Set<THREE.BufferGeometry>(),textures=new Set<THREE.Texture>();
  root.traverse(o=>{if(o instanceof THREE.Mesh||o instanceof THREE.LineSegments){
    geos.add(o.geometry);for(const m of Array.isArray(o.material)?o.material:[o.material])mats.add(m);
  }});
  geos.forEach(g=>g.dispose());mats.forEach(m=>{for(const v of Object.values(m))if(v instanceof THREE.Texture)textures.add(v);m.dispose();});textures.forEach(t=>t.dispose());
}

// Keep the generated mesh's proportions; the specification is its maximum
// physical envelope in metres, not a nonuniform stretch target.
export function fitEquipmentMesh(d:IndustrialDesign,source:THREE.Object3D):THREE.Group{
  const bounds=new THREE.Box3().setFromObject(source),span=bounds.getSize(new THREE.Vector3());
  if(bounds.isEmpty()||![span.x,span.y,span.z].every(v=>Number.isFinite(v)&&v>1e-7))throw Error("Generated mesh has invalid dimensions.");
  const scale=Math.min(d.dimensions_m[0]/span.x,d.dimensions_m[1]/span.y,d.dimensions_m[2]/span.z);
  if(!Number.isFinite(scale)||scale<=0)throw Error("Invalid equipment envelope.");
  const fit=new THREE.Group();fit.scale.setScalar(scale);
  fit.position.set(-(bounds.min.x+bounds.max.x)*.5*scale,-bounds.min.y*scale,-(bounds.min.z+bounds.max.z)*.5*scale);
  fit.add(source);
  const root=new THREE.Group();root.name=d.runtime_id;root.add(fit);
  return root;
}
export function hasEquipmentBaseColor(root:THREE.Object3D):boolean{
  let found=false;
  root.traverse(o=>{if(o instanceof THREE.Mesh){
    for(const m of Array.isArray(o.material)?o.material:[o.material]){
      if(m instanceof THREE.MeshStandardMaterial&&m.map&&m.map.image&&o.geometry.hasAttribute(m.map.channel===0?"uv":"uv"+m.map.channel))found=true;
    }
  }});
  return found;
}
export function applyEquipmentAppearance(d:IndustrialDesign,root:THREE.Object3D){
  if(d.textured_mesh_sha256){
    if(!hasEquipmentBaseColor(root))throw Error("Generated textured mesh has no usable base-colour map.");
    return; // preserve the actual baked material and UV mapping
  }
  const original=new Set<THREE.Material>(),textures=new Set<THREE.Texture>();
  const material=new THREE.MeshStandardMaterial({color:d.color,metalness:.35,roughness:.6});
  let count=0;
  root.traverse(o=>{if(o instanceof THREE.Mesh){
    for(const m of Array.isArray(o.material)?o.material:[o.material])original.add(m);
    o.material=material;count++;
  }});
  original.forEach(m=>{for(const v of Object.values(m))if(v instanceof THREE.Texture)textures.add(v);m.dispose();});
  textures.forEach(t=>t.dispose());
  if(!count){material.dispose();throw Error("Generated asset contains no mesh.");}
}
export async function loadEquipmentMesh(d:IndustrialDesign,base64:string):Promise<THREE.Group>{
  const data=Uint8Array.from(atob(base64),c=>c.charCodeAt(0));
  const gltf=await new GLTFLoader().parseAsync(data.buffer,"");
  try{
    applyEquipmentAppearance(d,gltf.scene);
    return fitEquipmentMesh(d,gltf.scene);
  }catch(e){disposeIndustrial(gltf.scene);throw e;}
}
export async function exportIndustrial(d:IndustrialDesign,generated?:THREE.Group):Promise<Uint8Array>{
  const model=generated??buildIndustrial(d);
  try {
    const result=await new GLTFExporter().parseAsync(model,{binary:true});
    if(!(result instanceof ArrayBuffer))throw Error("Expected a binary glTF preview.");
    const parsed=await new GLTFLoader().parseAsync(result,"");
    try {
      if(d.textured_mesh_sha256&&!hasEquipmentBaseColor(parsed.scene))throw Error("Export lost the generated base-colour texture.");
      const bounds=new THREE.Box3().setFromObject(parsed.scene);
      const [w,h,l]=d.dimensions_m, eps=.001;
      if(bounds.isEmpty()||bounds.min.x < -w/2-eps||bounds.max.x>w/2+eps||
        bounds.min.y < -eps||bounds.max.y>h+eps||bounds.min.z< -l/2-eps||bounds.max.z>l/2+eps)
        throw Error("Re-imported preview exceeds the authored collision envelope.");
    } finally {disposeIndustrial(parsed.scene);}
    return new Uint8Array(result);
  } finally {disposeIndustrial(model);}
}

export function mountIndustrial(host:HTMLElement,d:IndustrialDesign,generated?:THREE.Group):()=>void{
  const scene=new THREE.Scene();scene.background=new THREE.Color("#17212b");
  const renderer=new THREE.WebGLRenderer({antialias:true});renderer.setPixelRatio(Math.min(window.devicePixelRatio,2));
  host.appendChild(renderer.domElement);
  const [w,h,l]=d.dimensions_m,size=Math.max(w,h,l,1);
  const camera=new THREE.PerspectiveCamera(45,1,.01,Math.max(100,size*20));
  camera.position.set(size*1.7,size*1.2,size*2.1);
  const controls=new OrbitControls(camera,renderer.domElement);controls.target.set(0,h*.45,0);controls.enableDamping=true;
  const model=generated??buildIndustrial(d);scene.add(model);
  scene.add(new THREE.HemisphereLight(0xe6f3ff,0x293443,2));
  const light=new THREE.DirectionalLight(0xffffff,3);light.position.set(size,2*size,2*size);scene.add(light);
  const grid=new THREE.GridHelper(size*4,20,0x637b8c,0x354452);scene.add(grid);
  const collider=new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(w,h,l)),new THREE.LineBasicMaterial({color:0xf5b94e}));
  collider.position.y=h/2;scene.add(collider);
  const marker=new THREE.Mesh(new THREE.SphereGeometry(size*.045,16,12),new THREE.MeshBasicMaterial({color:0x4ce2ab}));
  marker.position.set(...d.interaction_m);scene.add(marker);
  const ring=new THREE.Mesh(new THREE.RingGeometry(d.interaction_radius_m*.97,d.interaction_radius_m,40),new THREE.MeshBasicMaterial({color:0x4ce2ab,side:THREE.DoubleSide}));
  ring.rotation.x=-Math.PI/2;ring.position.set(d.interaction_m[0],.015,d.interaction_m[2]);scene.add(ring);
  const resize=()=>{const width=Math.max(host.clientWidth,1),height=Math.max(host.clientHeight,1);renderer.setSize(width,height);camera.aspect=width/height;camera.updateProjectionMatrix();};
  const observer=new ResizeObserver(resize);observer.observe(host);resize();
  renderer.setAnimationLoop(()=>{controls.update();renderer.render(scene,camera);});
  return ()=>{renderer.setAnimationLoop(null);observer.disconnect();controls.dispose();disposeIndustrial(scene);grid.geometry.dispose();(grid.material as THREE.Material).dispose();renderer.dispose();renderer.domElement.remove();};
}
