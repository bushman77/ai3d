import test from "node:test";
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import ts from "typescript";
import {AnimationMixer, Bone, Group, AnimationClip, VectorKeyframeTrack, Texture} from "three";
import {GLTFLoader} from "three/addons/loaders/GLTFLoader.js";

async function loadModule(name) {
  const source = await readFile(new URL("../src/characters/"+name+".ts", import.meta.url), "utf8");
const js = ts.transpileModule(source, {compilerOptions: {
  target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext,
}}).outputText.replace(/from ["']three["']/g, "from " + JSON.stringify(import.meta.resolve("three")));
  return import("data:text/javascript;base64," + Buffer.from(js).toString("base64"));

}
const {bindAppearance, defaults, keys, readPreset, palettes,proportions}=await loadModule("appearance");
const {bindStation,neutralRig,captureBindPose,restoreBindPose}=await loadModule("station");

async function starter() {
  const bytes = await readFile(new URL("../src/characters/transit.glb", import.meta.url));
  // Test real geometry and animation data without a browser image decoder.
  const loader = new GLTFLoader().register(() => ({
    name:"testTexture", loadTexture:()=>Promise.resolve(new Texture()),
  }));
  return loader.parseAsync(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.length), "");
}

test("both directions of every slider survive idle playback on every face material", async () => {
  const {scene, animations} = await starter();
  const apply = bindAppearance(scene);
  const mixer = new AnimationMixer(scene);
  assert.equal(animations.length, 1);
  assert.deepEqual(animations[0].tracks.map(t => t.name).sort(), ["Breathing.quaternion", "Head.quaternion"]);
  mixer.clipAction(animations[0]).play();
  const meshes = [];
  scene.getObjectByName("Face").traverse(o => { if (o.isMesh) meshes.push(o); });
  assert.equal(keys.length, 8);
  assert.deepEqual(meshes.map(m => m.material.name).sort(), ["Lips", "Skin"]);
  for (const key of keys) {
    for (const value of [100, -50, 0]) {
      const preset = defaults();
      preset.face[key] = value;
      apply(preset);
      mixer.update(.5);
      for (const mesh of meshes) {
        const weight = name => mesh.morphTargetInfluences[mesh.morphTargetDictionary[name]];
        assert.equal(weight(key+"_incr"), Math.max(0, value/100));
        assert.equal(weight(key+"_decr"), Math.max(0, -value/100));
        assert.equal(mesh.morphTargetInfluences.reduce((a,b) => a + b), Math.abs(value/100));
      }
    }
  }
});

test("template fits the starter budget, changes colours and restores the radio", async () => {
  const {scene} = await starter();
  const apply = bindAppearance(scene);
  apply({...defaults(), skin: 4, uniform: 2, headset: false});
  assert.equal(scene.getObjectByName("Comms").visible, false);
  const colors = new Map();
  let triangles = 0;
  scene.traverse(o => {
    if (!o.isMesh) return;
    colors.set(o.material.name, "#" + o.material.color.getHexString());
    triangles += (o.geometry.index ?? o.geometry.attributes.position).count/3;
  });
  assert.ok(triangles > 0 && triangles <= 20000);
  assert.equal(colors.get("Skin"), palettes.skin[4]);
  assert.equal(colors.get("Uniform"), palettes.uniform[2]);
  apply(defaults());
  assert.equal(scene.getObjectByName("Comms").visible, true);
  scene.getObjectByName("Comms").removeFromParent();
  assert.throws(() => bindAppearance(scene), /missing/);
});

test("local preset round trip and invalid states", () => {
  const a = defaults();
  a.face.ChinWidth = -83;
  assert.deepEqual(readPreset(JSON.stringify(a)), a);
  for (const patch of [{version: 3}, {face: {}}, {headset: 1}, {skin: -1}, {uniform: 6},
    {face: {...a.face, NoseWidth: 101}}, {face: {...a.face, JawDrop: 1.5}}]) {
    assert.throws(() => readPreset(JSON.stringify({...a, ...patch})), /Invalid/);
  }
});

test("version one presets keep the original face, colours and headset",()=>{
  const legacy={version:1,face:defaults().face,skin:1,uniform:3,headset:false};
  legacy.face.ChinWidth=12;
  assert.deepEqual(readPreset(JSON.stringify(legacy)),{...defaults(),...legacy,version:2});
  const a=defaults();
  for(const patch of [{body:{}},{eyes:{...a.eyes,EyeSpacing:101}},{iris:7},{hair:-1},
      {body:{...a.body,HeadSize:-120}},{face:undefined}]) {
    assert.throws(()=>readPreset(JSON.stringify({...a,...patch})),/Invalid/);
  }
});

test("head and gear scale from the neck, length controls keep boots planted",async()=>{
  const {scene,animations}=await starter();
  const apply=bindAppearance(scene);
  const mixer=new AnimationMixer(scene);
  mixer.clipAction(animations[0]).play();
  const part=name=>scene.getObjectByName(name);
  for(const value of [100,-100,0]){
    const a=defaults();
    for(const key in a.body) a.body[key]=value;
    apply(a);
    mixer.update(.48);
    const p=proportions(a);
    assert.ok(Math.abs(part("Head").scale.x-(1.135+value*.00175))<1e-6);
    for(const k of ["Headwear","Comms","Face","EyeL","EyeR"]) assert.equal(part(k).parent,part("Head"));
    assert.ok(Math.abs(part("Breathing").position.y+.8372-p.belt)<1e-6);
    assert.ok(Math.abs(part("Head").position.y+p.belt-p.neck)<1e-6);
    let bottom=Infinity;
    part("Lower").traverse(mesh=>{
      if (!mesh.isMesh) return;
      const pos=mesh.geometry.attributes.position;
      for (let i=0;i<pos.count;i++) {
        bottom=Math.min(bottom,mesh.getVertexPosition(i,mesh.position.clone()).y+part("Transit").position.y);
      }
    });
    assert.ok(Math.abs(bottom)<1e-5);
    for (const [label,features] of [["Suit",["Shoulders","Arms","Waist","Chest"]],["Lower",["Legs","Waist"]]]) {
      const mesh=part(label).children[0];
      for (const key of features) {
        const index=mesh.morphTargetDictionary[key+(value>0?"_incr":"_decr")];
        assert.equal(mesh.morphTargetInfluences[index],Math.abs(value/100));
      }
    }
  }
});

test("eye shape, spacing, iris and brows are independent and reversible",async()=>{
  const {scene}=await starter();
  const apply=bindAppearance(scene);
  const left=scene.getObjectByName("EyeL"),right=scene.getObjectByName("EyeR");
  const x=left.position.x;
  for(const value of [-100,100,0]){
    const a=defaults();
    for (const key in a.eyes) a.eyes[key]=value;
    a.iris=5;
    apply(a);
    assert.ok(Math.abs(left.position.x-x-value*.0000345)<1e-6);
    assert.equal(left.position.x,-right.position.x);
    assert.ok(Math.abs(scene.getObjectByName("BrowL").scale.y-1-value*.0044)<1e-6);
    const f=scene.getObjectByName("Face").children[0];
    for (const key of ["EyeWidth","EyeOpen","EyeTilt","EyeSpacing","EyeCrease"]) {
      const w=s=>f.morphTargetInfluences[f.morphTargetDictionary[key+s]];
      assert.equal(w("_incr")-w("_decr"),value/100);
    }
    scene.traverse(m=>{
      if(m.material?.name==="Iris") assert.equal("#"+m.material.color.getHexString(),palettes.iris[5]);
    });
  }
});

test("station joints keep edits during gestures, with no cumulative scaling",()=>{
  const scene=new Group();
  const animations=["idle","shrug"].map(name=>new AnimationClip(name,1,[
    new VectorKeyframeTrack("mixamorigHead.scale",[0,1],[1,1,1,1,1,1]),
  ]));
  assert.throws(()=>bindStation({scene,animations}),/Missing joint/);
  for(const name of ["Head","Spine1","Spine2","LeftArm","LeftForeArm","LeftHand","RightArm","RightForeArm","RightHand"]){
    const bone=new Bone();
    bone.name="mixamorig"+name;
    bone.position.y=.2;
    scene.add(bone);
  }
  const apply=bindStation({scene,animations});
  const a={...neutralRig(),HeadSize:100,Shoulders:-100};
  apply(a);
  apply(a);
  assert.ok(Math.abs(scene.getObjectByName("mixamorigLeftArm").position.y-.162)<1e-6);
  for (const clip of animations) assert.ok(clip.tracks[0].values.every(v=>Math.abs(v-1.21)<1e-6));
  apply(neutralRig());
  for (const clip of animations) assert.ok(clip.tracks[0].values.every(v=>v===1));
});

test("rest restores the rest pose; pausing a clip only freezes it", async () => {
  const {scene, animations} = await starter();
  const pose = captureBindPose(scene);
  assert.ok(pose.length > 0, "the starter must expose nodes to snapshot");
  // The starter is assembled from plain meshes, so its clip drives node
  // transforms rather than bones. Find whichever node the clip actually moves.
  const target = animations[0].tracks[0].name.split(".")[0];
  const entry = pose.find(e => e.node.name === target);
  assert.ok(entry, "the clip's target must be in the snapshot: " + target);
  const node = entry.node;
  const rest = entry.quaternion.clone();

  const mixer = new AnimationMixer(scene);
  const action = mixer.clipAction(animations[0]).play();
  mixer.setTime(animations[0].duration * 0.37);
  scene.updateMatrixWorld(true);
  const moved = node.quaternion.clone();
  assert.ok(rest.angleTo(moved) > 1e-6, "the clip must actually move this node");

  // What the old Idle checkbox did: stop advancing the mixer. The pose stays
  // frozen mid-clip, which is not the rest pose.
  assert.ok(node.quaternion.angleTo(moved) < 1e-9);
  assert.ok(node.quaternion.angleTo(rest) > 1e-6,
    "merely not advancing the mixer leaves the character mid-animation");

  // Move it away again and restore from the snapshot. The snapshot is what
  // makes the result deterministic: three.js restores an action's own cached
  // original value, which is captured when the action is first activated and
  // so can already carry a slider edit, whereas the snapshot is taken from the
  // file at load.
  action.stop();
  mixer.setTime(0);
  node.quaternion.set(0.4, 0.1, 0.2, 0.887).normalize();
  node.position.addScalar(0.25);
  assert.ok(node.quaternion.angleTo(rest) > 1e-6);

  restoreBindPose(pose);
  assert.ok(node.quaternion.angleTo(rest) < 1e-9,
    "restoring the rest pose puts the node back exactly");
  for (const saved of pose) {
    assert.ok(saved.node.position.distanceTo(saved.position) < 1e-9);
    assert.ok(saved.node.scale.distanceTo(saved.scale) < 1e-9);
  }
});

test("capturing a bind pose covers every bone of a station rig", () => {
  const scene = new Group();
  const root = new Bone();
  root.name = "mixamorigHips";
  const child = new Bone();
  child.name = "mixamorigSpine";
  child.position.set(0, 1, 0);
  root.add(child);
  scene.add(root);
  const pose = captureBindPose(scene);
  // The group itself plus both bones.
  assert.equal(pose.length, 3);
  const saved = pose.find(e => e.node === child);
  child.position.set(5, 5, 5);
  child.quaternion.set(0.3, 0, 0, 0.954);
  restoreBindPose(pose);
  assert.ok(child.position.distanceTo(saved.position) < 1e-9);
  assert.ok(child.quaternion.angleTo(saved.quaternion) < 1e-9);
});
