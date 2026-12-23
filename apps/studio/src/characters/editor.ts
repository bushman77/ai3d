import * as THREE from "three";
import {OrbitControls} from "three/addons/controls/OrbitControls.js";
import {GLTFLoader} from "three/addons/loaders/GLTFLoader.js";
import {GLTFExporter} from "three/addons/exporters/GLTFExporter.js";
import {invoke, isTauri} from "@tauri-apps/api/core";
import {bindAppearance, defaults, groups, keys, palettes, proportions, readPreset, type Palette, type Section} from "./appearance";
import {bindStation,captureBindPose,neutralRig,restoreBindPose,rigControls,type BindPose} from "./station";
import type {GLTF} from "three/addons/loaders/GLTFLoader.js";
import starter from "./transit.glb?inline&url";
import "./editor.css";

async function saveModel(bytes: ArrayBuffer, filename: string) {
  if (isTauri()) {
    const data = new Uint8Array(bytes);
    let binary = "";
    for (let i=0; i<data.length; i+=16384) binary += String.fromCharCode(...data.subarray(i, i+16384));
    const path = await invoke<string | null>("save_creator_glb", {encoded: btoa(binary)});
    return path ? "Saved " + path : "Export cancelled.";
  }
  const a = document.createElement("a");
  a.download = filename;
  a.href = URL.createObjectURL(new Blob([bytes], {type:"model/gltf-binary"}));
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 30000);
  return "GLB download requested.";
}

const prefix = "ai3d.transit.v1:";
const sections = Object.keys(groups) as Section[];
const colors: Record<Palette,[string,string[]]> = {
  skin:["Skin",["Sand","Honey","Copper","Chestnut","Umber","Espresso"]],
  uniform:["Uniform",["Transit blue","Teal","Freight orange","Burgundy","Slate","Violet"]],
  iris:["Iris",["Brown","Dark brown","Amber","Hazel","Teal","Blue","Grey"]],
  hair:["Brows & hair",["Brunette","Black","Chestnut","Auburn","Blond","Grey","Silver"]],
};
function swatches(type:Palette) {
  const [title,names]=colors[type];
  return `<div class="cc-options" role="group" aria-label="${title}"><span>${title}</span>` +
    palettes[type].map((hex,i)=>`<button type="button" style="--swatch:${hex}" data-palette="${type}" data-index="${i}"
      aria-label="${title} · ${names[i]}" title="${names[i]}"></button>`).join("") + "</div>";
}
function sliders(labels:Record<string,string>) {
  return '<div class="cc-sliders">'+Object.entries(labels).map(([key,label])=>
    `<label><span>${label}<output data-value="${key}"></output></span>
      <input type="range" min="-100" max="100" step="1" value="0" data-feature="${key}"></label>`).join("")+'</div>';
}
function markup() {
  return `<div class="cc-bar"><button data-page="Characters">← Characters</button>
    <h1>Character creator</h1>
    <input type="file" accept=".glb" hidden data-file>
    <button data-import disabled>Open GLB</button><button class="primary" data-export disabled>Export GLB</button></div>
    <div class="cc-layout">
      <section class="cc-stage">
        <div class="cc-view" aria-label="3D preview"></div>
        <div class="cc-title"><span>EARTH FORWARD BASE</span><strong>Transit attendant</strong></div>
        <div class="cc-camera"><button data-closeup>Face</button><button data-full>Full body</button>
          <label class="cc-pose">Pose <select data-clip aria-label="Rest pose or animation clip"></select></label></div>
        <p class="cc-current" role="status" data-current></p>
      </section>
      <section class="cc-tools">
        <div data-starter>
          <div class="cc-tabs">${sections.map(s=>`<button data-tab="${s}">${s[0].toUpperCase()+s.slice(1)}</button>`).join("")}</div>
          <div data-section="body">${sliders(groups.body)}${swatches("uniform")}
            <label><input type="checkbox" data-comms> Communications headset</label></div>
          <div data-section="eyes" hidden>${sliders(groups.eyes)}${swatches("iris")}${swatches("hair")}</div>
          <div data-section="face" hidden>${sliders(groups.face)}${swatches("skin")}</div>
          <div class="cc-row cc-actions"><button data-random>Randomize face</button>
            <button data-clear>Reset section</button><button data-reset>Reset all</button></div>
          <h2>Local presets</h2>
          <div class="cc-row"><select aria-label="Local character presets" data-presets><option value="">Choose preset…</option></select>
            <button data-load>Load</button></div>
          <div class="cc-row"><input type="text" aria-label="New preset name" maxlength="48" placeholder="New preset name" data-name>
            <button data-save>Save as new</button></div>
        </div>
        <div data-station hidden>
          <div class="cc-row"><h2>Station character</h2><button data-restore>Reset</button></div>
          ${sliders(rigControls)}
          <p>This rig supports body adjustments. The face and eyes share a painted texture.</p>
          <button data-return>Back to transit attendant</button>
        </div>
      </section>
    </div><div class="cc-status" role="status">Loading the transit attendant…</div>`;
}

function release(object:THREE.Object3D) {
  object.traverse(child=>{
    if (child instanceof THREE.SkinnedMesh) child.skeleton.dispose();
    if (child instanceof THREE.Mesh) {
      child.geometry.dispose();
      for (const m of Array.isArray(child.material)?child.material:[child.material]) {
        for (const map of Object.values(m)) if (map instanceof THREE.Texture) {
          if (typeof ImageBitmap!=="undefined" && map.image instanceof ImageBitmap) map.image.close();
          map.dispose();
        }
        m.dispose();
      }
    }
  });
}

// The only supported imported assets are small, self-contained station GLBs.
function parse(bytes:ArrayBuffer) {
  const manager=new THREE.LoadingManager();
  manager.setURLModifier(url=>{
    if (!url.startsWith("blob:") && !url.startsWith("data:")) throw Error("Use a GLB with embedded textures.");
    return url;
  });
  return new GLTFLoader(manager).parseAsync(bytes,"");
}

export function mountCreator(root: HTMLElement) {
  root.classList.add("cc-editor");
  root.innerHTML=markup();
  const get = <T extends HTMLElement = HTMLElement>(q:string) => root.querySelector<T>(q)!;
  const note=(message:string)=>{if (!disposed) get(".cc-status").textContent=message;};
  const warn=(error:unknown)=>note(error instanceof Error ? error.message : String(error));
  const host=get(".cc-view");
  const presets=get<HTMLSelectElement>("[data-presets]");
  const name=get<HTMLInputElement>("[data-name]");
  const headset=get<HTMLInputElement>("[data-comms]");
  const clipPicker=get<HTMLSelectElement>("[data-clip]");
  const save=get<HTMLButtonElement>("[data-export]");
  const open=get<HTMLButtonElement>("[data-import]");
  const file=get<HTMLInputElement>("[data-file]");
  const scene=new THREE.Scene();
  const camera=new THREE.PerspectiveCamera(32,1,.01,30);
  const clock=new THREE.Clock();
  let renderer:THREE.WebGLRenderer|undefined,controls:OrbitControls|undefined;
  let mixer:THREE.AnimationMixer|undefined,disposed=false;
  let state=defaults(),values=neutralRig(),section:Section="body";
  let template:GLTF,apply:ReturnType<typeof bindAppearance>|undefined;
  let station:{model:GLTF; bytes:ArrayBuffer; update:ReturnType<typeof bindStation>; height:number}|undefined;
  let view:Section="body",lastFit=0;
  // Pausing an animation leaves the skeleton wherever the clip stopped. A rest
  // control has to put every bone back to its bind transform, so the bind pose
  // is captured before anything is ever played.
  const REST="__rest__";
  let bindPose:BindPose=[];
  let activeClip=REST,sourceLabel="transit.glb (built in)";
  function describe() {
    const label=activeClip===REST?"Rest pose (bind pose)":"Playing "+activeClip;
    get("[data-current]").textContent=sourceLabel+" · "+label;
  }
  function setPose(name:string) {
    const gltf=station?.model??template;
    activeClip=name;
    mixer?.stopAllAction();
    if (name===REST) {
      // Stop, then put the skeleton back; stopping alone does not.
      restoreBindPose(bindPose);
      refresh();
    } else {
      const clip=gltf.animations.find(c=>c.name===name);
      if (clip&&mixer) {mixer.clipAction(clip).reset().play();mixer.update(0);}
    }
    if (clipPicker.value!==name) clipPicker.value=name;
    describe();
  }

  function focus() {
    const p=proportions(state);
    const h=station ? station.height+.00055*values.Torso+.00024*values.Neck+.00052*values.HeadSize : p.height;
    if (view==="body") {
      // Allow room for the camera controls below the boots on short windows.
      const margin=Math.max(0, 1-host.clientHeight/660);
      return {y:h*(.475-.09*margin), d:h*(2.21+.43*margin)};
    }
    if (station) return {y:h*.902,d:h*.54};
    return view==="eyes" ? {y:p.neck+.149*p.head,d:.455*p.head} : {y:p.neck+.088*p.head,d:.933*p.head};
  }
  function frame(next:Section) {
    view=next;
    get("[data-closeup]").setAttribute("aria-pressed",String(view!=="body"));
    get("[data-full]").setAttribute("aria-pressed",String(view==="body"));
    const {y,d}=focus();
    lastFit=d;
    camera.position.set(view==="eyes"?0:-d*.148,y+(view==="eyes"?0:.026),d);
    controls?.target.set(0,y,view==="eyes"?.105:0);
    controls?.update();
  }
  function select(next:Section) {
    section=next;
    for (const key of sections) {
      get('[data-tab="'+key+'"]').setAttribute("aria-pressed",String(section===key));
      get('[data-section="'+key+'"]').hidden=section!==key;
    }
    frame(section);
  }
  function refresh() {
    if (station) station.update(values);
    else apply?.(state);
    const visible:Record<string,number>=station?values:{...state.body,...state.face,...state.eyes};
    const panel=get(station?"[data-station]":"[data-starter]");
    for (const [k,value] of Object.entries(visible)) {
      panel.querySelector<HTMLInputElement>('[data-feature="'+k+'"]')!.value=String(value);
      const display=k==="HeadSize"?Math.round(station?100+.21*value:100*proportions(state).head)+"%":
        (value>0?"+":"")+value;
      panel.querySelector('[data-value="'+k+'"]')!.textContent=display;
    }
    headset.checked=state.headset;
    for (const b of root.querySelectorAll<HTMLElement>("[data-palette]")) {
      b.setAttribute("aria-pressed",String(Number(b.dataset.index)===state[b.dataset.palette as Palette]));
    }
    refit();
  }
  function refit() {
    // Retain the user's orbit and zoom as the head moves vertically.
    if (controls) {
      const {y,d}=focus();
      const offset=y-controls.target.y;
      if (lastFit) camera.position.sub(controls.target).multiplyScalar(d/lastFit).add(controls.target);
      lastFit=d;
      controls.target.y+=offset;
      camera.position.y+=offset;
      controls.update();
    }
  }
  for (const key of sections) get('[data-tab="'+key+'"]').onclick=()=>select(key);
  for (const range of root.querySelectorAll<HTMLInputElement>("[data-feature]")) {
    range.oninput=()=>{
      const group=range.closest<HTMLElement>("[data-section]")?.dataset.section as Section|undefined;
      const fields:Record<string,number>=group?state[group]:values;
      fields[range.dataset.feature!]=range.valueAsNumber;
      refresh();
    };
  }
  for (const b of root.querySelectorAll<HTMLElement>("[data-palette]")) {
    b.onclick=()=>{state[b.dataset.palette as Palette]=Number(b.dataset.index);refresh();};
  }
  headset.onchange=()=>{state.headset=headset.checked;refresh();};
  get("[data-reset]").onclick=()=>{state=defaults();refresh();};
  get("[data-clear]").onclick=()=>{
    const original=defaults();
    Object.assign(state[section],original[section]);
    if (section==="eyes") {state.iris=original.iris;state.hair=original.hair;}
    if (section==="body") {state.uniform=original.uniform;state.headset=original.headset;}
    if (section==="face") state.skin=original.skin;
    refresh();
  };
  get("[data-random]").onclick=()=>{
    for (const k of keys) state.face[k]=Math.round(Math.random()*160-80);
    for (const k of Object.keys(groups.eyes) as (keyof typeof groups.eyes)[]) state.eyes[k]=Math.round(Math.random()*120-60);
    refresh();
  };
  clipPicker.onchange=()=>setPose(clipPicker.value);
  get("[data-closeup]").onclick=()=>frame("face");
  get("[data-full]").onclick=()=>frame("body");
  function listPresets() {
    presets.length=1;
    for (const key of Object.keys(localStorage).filter(k=>k.startsWith(prefix)).sort()) {
      const title = key.slice(prefix.length);
      presets.add(new Option(title,title));
    }
  }
  get("[data-save]").onclick = () => {
    const title = name.value.trim();
    if (!title) return note("Enter a name to save a local preset.");
    try {
      if (localStorage.getItem(prefix+title)!==null) return note("That name is taken. Choose a new preset name.");
      localStorage.setItem(prefix+title,JSON.stringify(state));
      listPresets();
      presets.value=title;
      name.value="";
      note("Saved locally in this Studio profile · "+title);
    } catch (error) {warn(error);}
  };
  get("[data-load]").onclick = () => {
    if (!presets.value) return note("Choose a saved preset first.");
    try {
      state=readPreset(localStorage.getItem(prefix+presets.value) ?? "null");
      refresh();
      note("Loaded "+presets.value);
    } catch (error) {warn(error);}
  };
  refresh();
  const resize = new ResizeObserver(() => {
    if (!host.clientWidth || !host.clientHeight) return;
    renderer?.setSize(host.clientWidth,host.clientHeight,false);
    camera.aspect=host.clientWidth/host.clientHeight;
    camera.updateProjectionMatrix();
    refit();
  });

  function activate() {
    const gltf=station?.model??template;
    mixer?.stopAllAction();
    template.scene.visible=!station;
    get("[data-starter]").hidden=!!station;
    get("[data-station]").hidden=!station;
    mixer=new THREE.AnimationMixer(gltf.scene);
    bindPose=captureBindPose(gltf.scene);
    refresh();
    // Every clip the file actually carries, plus an explicit rest entry. The
    // list is rebuilt per model so a repaired revision's gestures appear.
    clipPicker.replaceChildren();
    clipPicker.add(new Option("Rest pose (bind pose)",REST));
    for (const clip of gltf.animations) clipPicker.add(new Option(clip.name,clip.name));
    setPose(gltf.animations.some(c=>c.name==="idle")?"idle":REST);
    if(station) frame("body"); else select(section);
  }
  function discardStation() {
    if (!station) return;
    mixer?.stopAllAction();
    scene.remove(station.model.scene);
    release(station.model.scene);
    station=undefined;
  }
  const hint="Drag to orbit · Scroll to zoom · Open GLB accepts rigged AI3D station characters";
  get("[data-restore]").onclick=()=>{values=neutralRig();refresh();};
  get("[data-return]").onclick=()=>{
    discardStation();
    get(".cc-title span").textContent="EARTH FORWARD BASE";
    get(".cc-title strong").textContent="Transit attendant";
    sourceLabel="transit.glb (built in)";
    activate();
    note(hint);
  };
  open.onclick=()=>file.click();
  file.onchange=async()=>{
    const selected=file.files?.[0];
    file.value="";
    if (!selected) return;
    if (!/\.glb$/i.test(selected.name)||selected.size>5*1024*1024) return note("Choose a station GLB up to 5 MiB.");
    open.disabled=save.disabled=true;
    let candidate:GLTF|undefined;
    try {
      const bytes=await selected.arrayBuffer();
      candidate=await parse(bytes);
      if(disposed) return;
      const update=bindStation(candidate);
      const height=new THREE.Box3().setFromObject(candidate.scene,true).max.y;
      discardStation();
      station={model:candidate,bytes,height,update};
      candidate=undefined;
      values=neutralRig();
      scene.add(station.model.scene);
      get(".cc-title span").textContent="STATION CHARACTER";
      get(".cc-title strong").textContent=selected.name;
      sourceLabel=selected.name;
      activate();
      note("Export saves a separate GLB with the original animation clips.");
    } catch(error) {warn(error);}
    finally {
      if (candidate) release(candidate.scene);
      open.disabled=save.disabled=false;
    }
  };
  async function start() {
    const bytes=Uint8Array.from(atob(starter.split(",")[1]),c=>c.charCodeAt(0));
    template=await parse(bytes.buffer);
    if(disposed) {release(template.scene);return;}
    scene.add(template.scene);
    apply=bindAppearance(template.scene);
    template.animations[0].name="idle";
    save.onclick=async()=>{
      save.disabled=open.disabled=true;
      let snapshot:GLTF|undefined;
      try {
        const source=station,rig={...values};
        const filename=source ? "station_variant.glb" : "earth_transit.glb";
        const frozen=structuredClone(state);
        snapshot=await parse(source?.bytes??bytes.buffer);
        if (source) bindStation(snapshot)(rig);
        else {
          bindAppearance(snapshot.scene)(frozen);
          snapshot.animations[0].name="idle";
        }
        const data=await new GLTFExporter().parseAsync(snapshot.scene,
          {binary:true,animations:snapshot.animations,onlyVisible:true});
        if (!(data instanceof ArrayBuffer)) throw Error("No binary model was produced.");
        if (!disposed) note(await saveModel(data,filename));
      } catch(error) {warn(error);}
      finally {
        if (snapshot) release(snapshot.scene);
        open.disabled=save.disabled=false;
      }
    };
    note(hint);
    try {listPresets();} catch(error) {warn(error);}
    renderer=new THREE.WebGLRenderer({antialias:true,alpha:true});
    renderer.setPixelRatio(Math.min(window.devicePixelRatio,2));
    host.append(renderer.domElement);
    controls=new OrbitControls(camera,renderer.domElement);
    controls.enablePan=false;
    controls.minDistance=.27;
    controls.maxDistance=7;
    activate();
    save.disabled=open.disabled=false;
    resize.observe(host);
    const key=new THREE.DirectionalLight(0xffebd8,2.15);
    key.position.set(-3,4,3);
    const rim=new THREE.DirectionalLight(0xb1daff,2.15);
    rim.position.set(2,2,-2);
    // Preview-only contact shadow. The export contains only the character.
    const canvas=document.createElement("canvas");
    canvas.width=canvas.height=128;
    const ctx=canvas.getContext("2d")!;
    const falloff=ctx.createRadialGradient(64,64,0,64,64,64);
    falloff.addColorStop(0,"rgba(0,0,0,.76)");
    falloff.addColorStop(.5,"rgba(0,0,0,.38)");
    falloff.addColorStop(1,"rgba(0,0,0,0)");
    ctx.fillStyle=falloff;
    ctx.fillRect(0,0,128,128);
    const shadow=new THREE.Mesh(new THREE.PlaneGeometry(1.27,.83),
      new THREE.MeshBasicMaterial({map:new THREE.CanvasTexture(canvas),transparent:true,depthWrite:false}));
    shadow.rotation.x=-Math.PI/2;
    scene.add(shadow);
    scene.add(new THREE.HemisphereLight(0xf1f8ff,0xcdc1b8,1.59),key,rim);
    renderer.setAnimationLoop(()=>{
      const delta=Math.min(clock.getDelta(),.1);
      if(activeClip!==REST) mixer?.update(delta);
      renderer?.render(scene,camera);
    });
  }
  void start().catch(warn);
  return () => {
    disposed=true;
    resize.disconnect();
    controls?.dispose();
    mixer?.stopAllAction();
    renderer?.setAnimationLoop(null);
    release(scene);
    renderer?.dispose();
    renderer?.domElement.remove();
  };
}
