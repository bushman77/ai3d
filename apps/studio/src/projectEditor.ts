import {invoke} from "@tauri-apps/api/core";
import {mountPlanet} from "./planetaryWorld";
import * as THREE from "three";
import {OrbitControls} from "three/addons/controls/OrbitControls.js";
import {GLTFLoader} from "three/addons/loaders/GLTFLoader.js";

type Project={name:string;kind:string;detail:string;path:string;viewer_available:boolean;character_complete?:boolean};
type Asset={path:string;kind:"mesh"|"image";bytes:number};
type Viewer={project:string;url:string};
let worldOperations:Promise<unknown>=Promise.resolve();
function worldTask<T>(task:()=>Promise<T>):Promise<T>{
  const result=worldOperations.then(task,task);
  worldOperations=result.catch(()=>{});
  return result;
}
function disposeObject(object:THREE.Object3D){
  const geometries=new Set<THREE.BufferGeometry>();
  const materials=new Set<THREE.Material>();
  const textures=new Set<THREE.Texture>();
  object.traverse(node=>{
    const mesh=node as THREE.Mesh;
    if(mesh.geometry)geometries.add(mesh.geometry);
    if(mesh.material){
      for(const material of Array.isArray(mesh.material)?mesh.material:[mesh.material])materials.add(material);
    }
    if(node instanceof THREE.SkinnedMesh)node.skeleton.dispose();
  });
  for(const material of materials){
    for(const value of Object.values(material)){
      if(value instanceof THREE.Texture)textures.add(value);
    }
    material.dispose();
  }
  for(const texture of textures){
    if(typeof ImageBitmap!=="undefined"&&texture.image instanceof ImageBitmap)texture.image.close();
    texture.dispose();
  }
  for(const geometry of geometries)geometry.dispose();
}

function makeScene(host:HTMLElement){
  const scene=new THREE.Scene();
  scene.background=new THREE.Color(0x101820);
  const camera=new THREE.PerspectiveCamera(48,1,.01,1000);
  const renderer=new THREE.WebGLRenderer({antialias:true});
  renderer.setPixelRatio(Math.min(window.devicePixelRatio||1,1.5));
  renderer.outputColorSpace=THREE.SRGBColorSpace;
  const controls=new OrbitControls(camera,renderer.domElement);
  controls.enableDamping=true;
  scene.add(new THREE.HemisphereLight(0xe2ecff,0x536070,2.3));
  const key=new THREE.DirectionalLight(0xffeddb,3.2);
  key.position.set(5,9,7);scene.add(key);
  const fill=new THREE.DirectionalLight(0xc1dcff,1.7);
  fill.position.set(-5,3,-4);scene.add(fill);
  host.replaceChildren(renderer.domElement);
  let model:THREE.Object3D|null=null,grid:THREE.GridHelper|null=null;
  let mixer:THREE.AnimationMixer|null=null;
  let disposed=false;
  function resize(){
    if(disposed)return;
    const w=Math.max(1,host.clientWidth),h=Math.max(1,host.clientHeight);
    renderer.setSize(w,h,false);camera.aspect=w/h;camera.updateProjectionMatrix();
  }
  const observer=new ResizeObserver(resize);observer.observe(host);resize();
  function fit(){
    if(!model)return;
    const box=new THREE.Box3().setFromObject(model);
    if(box.isEmpty())throw Error("No renderable geometry.");
    const center=box.getCenter(new THREE.Vector3());
    const size=box.getSize(new THREE.Vector3());
    const extent=Math.max(size.length(),.01);
    if(!Number.isFinite(extent)||extent>1e13)throw Error("Invalid model bounds.");
    const distance=extent/Math.tan(THREE.MathUtils.degToRad(camera.fov/2))*.7/Math.min(1,camera.aspect);
    camera.near=Math.max(.0001,extent/10000);
    camera.far=Math.max(10,distance+extent*50);camera.updateProjectionMatrix();
    camera.position.copy(center).add(new THREE.Vector3(1,.65,1).normalize().multiplyScalar(distance));
    controls.target.copy(center);
    controls.minDistance=extent*.002;controls.maxDistance=extent*50;
    controls.update();
    if(grid){scene.remove(grid);grid.geometry.dispose();(grid.material as THREE.Material).dispose();}
    grid=new THREE.GridHelper(extent*2,20,0x425567,0x263645);
    grid.position.set(center.x,box.min.y-extent*.001,center.z);
    scene.add(grid);
  }
  let last=performance.now();
  renderer.setAnimationLoop(()=>{
    const now=performance.now();
    mixer?.update(Math.min(.05,(now-last)/1000));last=now;
    controls.update();renderer.render(scene,camera);
  });
  return {
    show(object:THREE.Object3D,clips:THREE.AnimationClip[]=[]){
      if(disposed){disposeObject(object);return;}
      if(model){mixer?.stopAllAction();mixer?.uncacheRoot(model);scene.remove(model);disposeObject(model);}
      model=object;mixer=clips.length?new THREE.AnimationMixer(object):null;scene.add(object);fit();
    },
    animate(clip:THREE.AnimationClip|null){
      mixer?.stopAllAction();if(clip)mixer?.clipAction(clip).reset().play();
    },
    fit,
    dispose(){
      if(disposed)return;disposed=true;
      renderer.setAnimationLoop(null);observer.disconnect();controls.dispose();
      mixer?.stopAllAction();if(model){mixer?.uncacheRoot(model);disposeObject(model);}
      if(grid){grid.geometry.dispose();(grid.material as THREE.Material).dispose();}
      renderer.dispose();renderer.forceContextLoss();host.replaceChildren();
    }
  };
}
type SceneView=ReturnType<typeof makeScene>;

export function mountProjectEditor(root:HTMLElement,project:Project,onPreview:()=>void):()=>void{
  if(project.kind==="Worlds"&&project.detail==="Planetary terrain")return mountPlanet(root,project);
  let disposed=false,revision=0,scene:SceneView|null=null,imageUrl:string|null=null;
  let worldRequested=false,worldStarting=false;
  let assets:Asset[]=[];
  let clips:THREE.AnimationClip[]=[];
  root.innerHTML='<div class="editor-toolbar"><button data-action="close-editor">'+(project.kind==="Characters"?"‹ Back to Characters":"‹ Back to projects")+'</button>'+
    '<div class="editor-name"><strong></strong><small></small></div>'+
    '<select class="editor-assets" aria-label="Project asset" hidden></select>'+
    '<button class="editor-geometry" hidden>Geometry overview</button>'+
    '<button class="editor-terrain" hidden>Open terrain</button>'+
    '<button class="editor-fit" hidden>Fit view</button>'+
    '<select class="editor-animation" aria-label="Animation" hidden></select>'+
    '<button class="editor-preview">Choose screenshot</button><button class="editor-copy">Copy path</button></div>'+
    '<div class="editor-status" role="status">Opening project…</div><div class="editor-viewport"></div>';
  const toolbar=root.querySelector<HTMLElement>(".editor-toolbar")!;
  toolbar.querySelector(".editor-name strong")!.textContent=project.name;
  toolbar.querySelector(".editor-name small")!.textContent=project.detail;
  const select=root.querySelector<HTMLSelectElement>(".editor-assets")!;
  const geometryButton=root.querySelector<HTMLButtonElement>(".editor-geometry")!;
  const terrainButton=root.querySelector<HTMLButtonElement>(".editor-terrain")!;
  const fitButton=root.querySelector<HTMLButtonElement>(".editor-fit")!;
  const animation=root.querySelector<HTMLSelectElement>(".editor-animation")!;
  const preview=root.querySelector<HTMLButtonElement>(".editor-preview")!;
  const copy=root.querySelector<HTMLButtonElement>(".editor-copy")!;
  const status=root.querySelector<HTMLElement>(".editor-status")!;
  const host=root.querySelector<HTMLElement>(".editor-viewport")!;
  function say(message:string,error=false){if(!disposed){status.textContent=message;status.classList.toggle("error",error);}}
  function stopWorld(){
    if(!worldRequested)return;
    worldRequested=false;
    void worldTask(()=>invoke("stop_world_viewer")).catch(e=>say(String(e),true));
  }
  function reset(){
    revision++;scene?.dispose();scene=null;
    if(imageUrl){URL.revokeObjectURL(imageUrl);imageUrl=null;}
    host.replaceChildren();fitButton.hidden=true;animation.hidden=true;
    stopWorld();
    return revision;
  }
  function alive(token:number){return !disposed&&token===revision;}
  function fail(message:unknown,token:number){
    if(!alive(token))return;
    say(String(message),true);
    const p=document.createElement("p");
    p.className="editor-empty";p.textContent="This asset could not be opened. Choose another asset or use the geometry overview if available.";
    host.replaceChildren(p);
  }
  async function showAsset(index:number){
    const asset=assets[index];if(!asset||disposed)return;
    const token=reset();say("Loading "+asset.path+"…");
    try{
      const bytes=await invoke<ArrayBuffer>("read_project_asset",{project:project.path,relative:asset.path});
      if(!alive(token))return;
      if(asset.kind==="image"){
        imageUrl=URL.createObjectURL(new Blob([bytes],{type:"image/jpeg"}));
        const img=document.createElement("img");img.className="editor-image";img.alt=asset.path;img.src=imageUrl;
        host.replaceChildren(img);say("Image preview · "+asset.path);return;
      }
      const manager=new THREE.LoadingManager();
      manager.setURLModifier(url=>{
        // Only embedded GLB textures/buffers; never fetch remote or local
        // paths referenced by a model.
        if(!url.startsWith("blob:")&&!url.startsWith("data:"))throw Error("External model resources are not supported.");
        return url;
      });
      const loader=new GLTFLoader(manager);
      const result=await loader.parseAsync(bytes,"");
      if(!alive(token)){disposeObject(result.scene);return;}
      scene=makeScene(host);scene.show(result.scene,result.animations);
      clips=result.animations;
      animation.replaceChildren(new Option("Animation: off","-1"),...clips.map((clip,i)=>new Option(clip.name||"Clip "+(i+1),String(i))));
      animation.hidden=!clips.length;fitButton.hidden=false;
      say("GLB · "+asset.path+" · Drag to orbit, right-drag to pan, scroll to zoom.");
    }catch(e){if(alive(token)){scene?.dispose();scene=null;fail(e,token);}}
  }
  async function showGeometry(){
    const token=reset();say("Reading local geometry…");
    try{
      const data=await invoke<{points:number[][]}>("project_geometry",{project:project.path});
      if(!alive(token))return;
      if(!Array.isArray(data.points)||!data.points.length||data.points.length>24000||
         data.points.some(p=>!Array.isArray(p)||p.length!==3||p.some(v=>!Number.isFinite(v))))throw Error("Invalid geometry sample.");
      // The Python preview reader returns right-handed Z-up coordinates.
      const positions=new Float32Array(data.points.length*3);
      const center=data.points[0];
      data.points.forEach((p,i)=>{positions[i*3]=p[0]-center[0];positions[i*3+1]=p[2]-center[2];positions[i*3+2]=-(p[1]-center[1]);});
      const geometry=new THREE.BufferGeometry();
      geometry.setAttribute("position",new THREE.BufferAttribute(positions,3));
      geometry.computeBoundingBox();
      const extent=geometry.boundingBox!.getSize(new THREE.Vector3()).length()||1;
      scene=makeScene(host);
      scene.show(new THREE.Points(geometry,new THREE.PointsMaterial({color:0x8ccdc4,size:extent/230,sizeAttenuation:true})));
      fitButton.hidden=false;
      say("Sampled geometry · "+data.points.length.toLocaleString()+" points · Not a textured mesh or full terrain scene.");
    }catch(e){if(alive(token)){scene?.dispose();scene=null;fail(e,token);}}
  }
  async function openTerrain(){
    if(disposed||worldStarting)return;
    if(!window.confirm("Open this local world? Confirm that you have permission to inspect its data."))return;
    const token=reset();worldRequested=true;worldStarting=true;
    terrainButton.disabled=true;say("Starting the local terrain renderer…");
    try{
      const result=await worldTask(async()=>{
        if(!alive(token))return null;
        return invoke<Viewer>("open_world_viewer",{project:project.path,authorized:true});
      });
      if(!alive(token)||!result)return;
      const url=new URL(result.url);
      if(url.protocol!=="http:"||url.hostname!=="127.0.0.1"||!url.port||url.pathname!=="/"||url.search||url.hash||url.username||url.password)throw Error("Invalid local viewer URL.");
      const frame=document.createElement("iframe");
      frame.title=project.name+" terrain editor";
      frame.setAttribute("sandbox","allow-scripts allow-same-origin allow-downloads allow-pointer-lock");
      frame.setAttribute("allow","fullscreen");
      frame.setAttribute("referrerpolicy","no-referrer");
      frame.src=url.href;host.replaceChildren(frame);
      say("Terrain viewer · Local streaming · Click inside the viewport to use its controls.");
    }catch(e){if(alive(token)){stopWorld();fail(e,token);}}
    finally{worldStarting=false;terrainButton.disabled=false;}
  }
  select.onchange=()=>void showAsset(Number(select.value));
  geometryButton.onclick=()=>void showGeometry();
  terrainButton.onclick=()=>void openTerrain();
  fitButton.onclick=()=>scene?.fit();
  animation.onchange=()=>scene?.animate(clips[Number(animation.value)]||null);
  preview.onclick=async()=>{
    preview.disabled=true;
    try{if(await invoke<boolean>("choose_project_preview",{project:project.path})){
      onPreview();say("Project screenshot saved.");
    }}catch(e){say(String(e),true);}
    finally{preview.disabled=false;}
  };
  copy.onclick=async()=>{try{await navigator.clipboard.writeText(project.path);say("Project path copied.");}catch{say(project.path);}};
  geometryButton.hidden=false;
  if(project.kind==="Worlds"&&project.viewer_available){
    terrainButton.hidden=false;
    void openTerrain();
    if(!worldStarting)say("Choose Open terrain to launch the full viewer, or Geometry overview for sampled placements.");
  }else if(project.kind==="Worlds"||project.kind==="Exports"){
    void showGeometry();
  }else{
    const token=revision;
    void (async()=>{
      try{
        assets=await invoke<Asset[]>("project_assets",{project:project.path});
        if(!alive(token))return;
        if(assets.length){
          select.replaceChildren(...assets.map((asset,i)=>new Option(asset.path,String(i))));
          select.hidden=false;
          const rig=project.kind==="Characters"?assets.findIndex(a=>a.kind==="mesh"&&a.path==="07_rigged.glb"):-1;
          if(project.character_complete&&rig<0){
            select.value="";fail("The completed character's rigged GLB is missing or exceeds the viewer's asset limits. Choose another available asset.",token);
            return;
          }
          const index=rig>=0?rig:0;select.value=String(index);void showAsset(index);
        }else if(project.character_complete){
          fail("The final rigged character is unavailable. Check the generated GLB and viewer asset limits.",token);
        }else void showGeometry();
      }catch(e){fail(e,token);}
    })();
  }
  return ()=>{disposed=true;reset();};
}
