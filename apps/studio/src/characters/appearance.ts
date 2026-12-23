import * as THREE from "three";

export const features = {
  ChinWidth: "Chin width", ChinHeight: "Chin height", JawDrop: "Jaw height",
  Cheekbones: "Cheekbones", NoseWidth: "Nose width", NoseDepth: "Nose projection",
  MouthWidth: "Mouth width", LipVolume: "Lip fullness",
};
export type Feature = keyof typeof features;
export const keys = Object.keys(features) as Feature[];
export const palettes = {
  Skin: ["#f0bf97", "#d89973", "#b97552", "#945233", "#663924", "#45281f"],
  Uniform: ["#226499", "#167671", "#bb5727", "#8d3345", "#53617b", "#563d87"],
};
export type Appearance = {
  version: 1;
  face: Record<Feature, number>;
  skin: number;
  uniform: number;
  headset: boolean;
};
export function defaults(): Appearance {
  return {version: 1, skin: 2, uniform: 0, headset: true,
    face: Object.fromEntries(keys.map(key => [key, 0])) as Appearance["face"]};
}

// Only accept a complete preset for this template. Never infer a rig from a filename.
export function readPreset(raw: string): Appearance {
  const a = JSON.parse(raw);
  const validIndex = (n: number, size: number) => Number.isInteger(n) && n >= 0 && n < size;
  if (a?.version !== 1 || typeof a.headset !== "boolean" ||
      !validIndex(a.skin, palettes.Skin.length) || !validIndex(a.uniform, palettes.Uniform.length) ||
      !keys.every(k => Number.isInteger(a.face?.[k]) && Math.abs(a.face[k]) <= 100)) {
    throw Error("Invalid transit character preset.");
  }
  return a;
}

export function bindAppearance(scene: THREE.Object3D) {
  const comms = scene.getObjectByName("Comms");
  const face = scene.getObjectByName("Face");
  const meshes: THREE.Mesh[] = [];
  const materials = new Map<string, THREE.MeshStandardMaterial>();
  scene.traverse(obj => {
    if (!(obj instanceof THREE.Mesh)) return;
    for (const m of Array.isArray(obj.material) ? obj.material : [obj.material]) {
      if (m instanceof THREE.MeshStandardMaterial) materials.set(m.name, m);
    }
  });
  face?.traverse(obj => { if (obj instanceof THREE.Mesh) meshes.push(obj); });
  if (!comms || !meshes.length || meshes.some(m => !m.morphTargetInfluences ||
      keys.some(k => ["_incr","_decr"].some(d => m.morphTargetDictionary?.[k+d] === undefined))) ||
      !["Skin", "Lips", "Uniform"].every(k => materials.has(k))) {
    throw Error("The starter is missing its face shapes, materials or headset.");
  }
  return (a: Appearance) => {
    for (const mesh of meshes) {
      const weights = mesh.morphTargetInfluences!, index = mesh.morphTargetDictionary!;
      for (const key of keys) {
        const w = a.face[key] / 100;
        weights[index[key + "_incr"]] = Math.max(0, w);
        weights[index[key + "_decr"]] = Math.max(0, -w);
      }
    }
    const skin = materials.get("Skin")!.color.set(palettes.Skin[a.skin]);
    materials.get("Lips")!.color.copy(skin).multiply(new THREE.Color(.86, .67, .77));
    materials.get("Uniform")!.color.set(palettes.Uniform[a.uniform]);
    comms.visible = a.headset;
  };
}
