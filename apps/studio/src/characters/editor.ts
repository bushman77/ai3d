import * as THREE from "three";
import {OrbitControls} from "three/addons/controls/OrbitControls.js";
import {GLTFLoader} from "three/addons/loaders/GLTFLoader.js";
import {GLTFExporter} from "three/addons/exporters/GLTFExporter.js";
import {invoke, isTauri} from "@tauri-apps/api/core";
import {bindAppearance, defaults, features, keys, palettes, readPreset} from "./appearance";
import starter from "./transit.glb?inline&url";
import "./editor.css";

async function saveModel(bytes: ArrayBuffer) {
  if (isTauri()) {
    const data = new Uint8Array(bytes);
    let binary = "";
    for (let i=0; i<data.length; i+=16384) binary += String.fromCharCode(...data.subarray(i, i+16384));
    const path = await invoke<string | null>("save_creator_glb", {encoded: btoa(binary)});
    return path ? "Saved " + path : "Export cancelled.";
  }
  const a = document.createElement("a");
  a.download = "earth_transit.glb";
  a.href = URL.createObjectURL(new Blob([bytes], {type:"model/gltf-binary"}));
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 30000);
  return "GLB download requested.";
}

function markup() {
  const rows = keys.map(k => `<label><span>${features[k]}<output data-value="${k}"></output></span>
    <input type="range" min="-100" max="100" step="1" value="0" data-feature="${k}"></label>`).join("");
  const swatches = (type: keyof typeof palettes, names:string[]) =>
    `<div class="cc-options" role="group" aria-label="${type}"><span>${type}</span>` +
    palettes[type].map((hex,i) => `<button type="button" style="--swatch:${hex}" data-palette="${type}" data-index="${i}"
      aria-label="${type} · ${names[i]}" title="${names[i]}"></button>`).join("") + "</div>";
  return `<div class="cc-bar"><button data-page="Characters">← Characters</button>
      <h1>Character creator</h1><button class="primary" data-export disabled>Export GLB</button></div>
    <div class="cc-layout">
      <section class="cc-stage">
        <div class="cc-view" aria-label="3D preview of the transit attendant"></div>
        <div class="cc-title">EARTH FORWARD BASE <strong>Transit attendant</strong></div>
        <div class="cc-camera"><button data-closeup aria-pressed="true">Face</button>
          <button data-full aria-pressed="false">Full body</button>
          <label><input type="checkbox" data-idle checked> Idle</label></div>
      </section>
      <section class="cc-tools">
        <div class="cc-row"><h2>Face</h2><button data-random>Randomize face</button><button data-reset>Reset</button></div>
        <div class="cc-sliders">${rows}</div>
        <h2>Appearance</h2>
        ${swatches("Skin", ["Sand","Honey","Copper","Chestnut","Umber","Espresso"])}
        ${swatches("Uniform", ["Transit blue","Teal","Freight orange","Burgundy","Slate","Violet"])}
        <label><input type="checkbox" data-comms> Communications headset</label>
        <h2>Local presets</h2>
        <div class="cc-row"><select aria-label="Local character presets" data-presets><option value="">Choose preset…</option></select>
          <button data-load>Load</button></div>
        <div class="cc-row"><input type="text" aria-label="New preset name" maxlength="48" placeholder="New preset name" data-name>
          <button data-save>Save as new</button></div>
      </section>
    </div><div class="cc-status" role="status">Loading the transit attendant…</div>`;
}

const prefix = "ai3d.transit.v1:";
export function mountCreator(root: HTMLElement) {
  root.classList.add("cc-editor");
  root.innerHTML = markup();
  const get = <T extends HTMLElement = HTMLElement>(q:string) => root.querySelector<T>(q)!;
  const note = (message:string) => {if (!disposed) get(".cc-status").textContent = message;};
  const warn = (error:unknown) => note(error instanceof Error ? error.message : String(error));
  const host = get(".cc-view");
  const presets = get<HTMLSelectElement>("[data-presets]");
  const name = get<HTMLInputElement>("[data-name]");
  const headset = get<HTMLInputElement>("[data-comms]");
  const idle = get<HTMLInputElement>("[data-idle]");
  const save = get<HTMLButtonElement>("[data-export]");
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(32, 1, .01, 30);
  const clock = new THREE.Clock();
  let renderer: THREE.WebGLRenderer | undefined, controls: OrbitControls | undefined;
  let mixer: THREE.AnimationMixer | undefined, disposed = false;
  let state = defaults();
  let apply: ReturnType<typeof bindAppearance> | undefined;

  const frame = (portrait:boolean) => {
    get("[data-closeup]").setAttribute("aria-pressed", String(portrait));
    get("[data-full]").setAttribute("aria-pressed", String(!portrait));
    const y = portrait ? 1.548 : .88;
    const distance = portrait ? .94 : 4.04;
    camera.position.set(-distance*.24,y+.036,distance);
    controls?.target.set(0,y,0);
    controls?.update();
  };
  function refresh() {
    apply?.(state);
    for (const k of keys) {
      const value = state.face[k];
      get<HTMLInputElement>('[data-feature="'+k+'"]').value = String(value);
      get('[data-value="'+k+'"]').textContent = (value>0?"+":"")+value;
    }
    headset.checked = state.headset;
    for (const b of root.querySelectorAll<HTMLElement>("[data-palette]")) {
      b.setAttribute("aria-pressed", String(Number(b.dataset.index) === (b.dataset.palette==="Skin" ? state.skin : state.uniform)));
    }
  }
  for (const k of keys) {
    const range = get<HTMLInputElement>('[data-feature="'+k+'"]');
    range.oninput = () => {state.face[k]=range.valueAsNumber; refresh();};
  }
  for (const b of root.querySelectorAll<HTMLElement>("[data-palette]")) {
    b.onclick = () => {state[b.dataset.palette==="Skin" ? "skin":"uniform"]=Number(b.dataset.index); refresh();};
  }
  headset.onchange = () => {state.headset=headset.checked; refresh();};
  get("[data-reset]").onclick = () => {state=defaults(); refresh();};
  get("[data-random]").onclick = () => {
    for (const k of keys) state.face[k] = Math.round(Math.random()*160-80);
    refresh();
  };
  get("[data-closeup]").onclick = () => frame(true);
  get("[data-full]").onclick = () => frame(false);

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
  });

  async function start() {
    const bytes = Uint8Array.from(atob(starter.split(",")[1]), c => c.charCodeAt(0));
    const gltf = await new GLTFLoader().parseAsync(bytes.buffer,"");
    const model=gltf.scene;
    if (disposed) {release(model); return;}
    scene.add(model);
    apply=bindAppearance(model);
    refresh();
    const clip=gltf.animations[0];
    clip.name="idle";
    mixer=new THREE.AnimationMixer(model);
    mixer.clipAction(clip).play();
    save.disabled=false;
    save.onclick=async () => {
      save.disabled=true;
      try {
        // Snapshot just this character, with its authored rest pose. Keep preview lights out.
        const copy=model.clone(true);
        const reset=new THREE.AnimationMixer(copy);
        reset.clipAction(clip).play();
        reset.setTime(0);
        const data=await new GLTFExporter().parseAsync(copy, {binary:true,animations:[clip],onlyVisible:true});
        if (!(data instanceof ArrayBuffer)) throw Error("No binary model was produced.");
        if (!disposed) note(await saveModel(data));
      } catch (error) {warn(error);} finally {save.disabled=false;}
    };
    note("Drag to orbit · Scroll to zoom");
    try {listPresets();} catch(error) {warn(error);}
    renderer=new THREE.WebGLRenderer({antialias:true,alpha:true});
    renderer.setPixelRatio(Math.min(window.devicePixelRatio,2));
    host.append(renderer.domElement);
    controls=new OrbitControls(camera,renderer.domElement);
    controls.minDistance=.27;
    controls.maxDistance=7;
    frame(true);
    resize.observe(host);
    const key=new THREE.DirectionalLight(0xffead6,2.35);
    key.position.set(-3,4,4);
    const rim=new THREE.DirectionalLight(0x8fd7ff,3.5);
    rim.position.set(2,2,-2);
    scene.add(new THREE.HemisphereLight(0xf1f8ff,0xc6b0a8,1.55),key,rim);
    renderer.setAnimationLoop(()=>{
      const delta=Math.min(clock.getDelta(),.1);
      if (idle.checked) mixer?.update(delta);
      renderer?.render(scene,camera);
    });
  }
  function release(object:THREE.Object3D) {
    // The bundled template has solid materials, no texture or skeleton resources.
    object.traverse(child=>{
      if (child instanceof THREE.Mesh) {
        child.geometry.dispose();
        for (const m of Array.isArray(child.material)?child.material:[child.material]) m.dispose();
      }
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
