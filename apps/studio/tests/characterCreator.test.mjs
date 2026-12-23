import test from "node:test";
import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import ts from "typescript";
import {AnimationMixer} from "three";
import {GLTFLoader} from "three/addons/loaders/GLTFLoader.js";

const source = await readFile(new URL("../src/characters/appearance.ts", import.meta.url), "utf8");
const js = ts.transpileModule(source, {compilerOptions: {
  target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext,
}}).outputText.replace(/from ["']three["']/g, "from " + JSON.stringify(import.meta.resolve("three")));
const {bindAppearance, defaults, keys, readPreset, palettes} =
  await import("data:text/javascript;base64," + Buffer.from(js).toString("base64"));

async function starter() {
  const bytes = await readFile(new URL("../src/characters/transit.glb", import.meta.url));
  return new GLTFLoader().parseAsync(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.length), "");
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
  assert.equal(colors.get("Skin"), palettes.Skin[4]);
  assert.equal(colors.get("Uniform"), palettes.Uniform[2]);
  apply(defaults());
  assert.equal(scene.getObjectByName("Comms").visible, true);
  scene.getObjectByName("Comms").removeFromParent();
  assert.throws(() => bindAppearance(scene), /missing/);
});

test("local preset round trip and invalid states", () => {
  const a = defaults();
  a.face.ChinWidth = -83;
  assert.deepEqual(readPreset(JSON.stringify(a)), a);
  for (const patch of [{version: 2}, {face: {}}, {headset: 1}, {skin: -1}, {uniform: 6},
    {face: {...a.face, NoseWidth: 101}}, {face: {...a.face, JawDrop: 1.5}}]) {
    assert.throws(() => readPreset(JSON.stringify({...a, ...patch})), /Invalid/);
  }
});
