import * as THREE from "three";

export const features = {
  ChinWidth: "Chin width", ChinHeight: "Chin height", JawDrop: "Jaw height",
  Cheekbones: "Cheekbones", NoseWidth: "Nose width", NoseDepth: "Nose projection",
  MouthWidth: "Mouth width", LipVolume: "Lip fullness",
};
export const eyes = {
  EyeWidth: "Eye width", EyeOpen: "Lid opening", EyeTilt: "Corner tilt",
  EyeSpacing: "Eye spacing", EyeCrease: "Lid crease",
  BrowHeight: "Brow height", BrowAngle: "Brow angle", BrowWeight: "Brow thickness",
};
export const body = {
  HeadSize: "Head size", Shoulders: "Shoulder width", Chest: "Chest depth",
  Waist: "Waist and hips", Arms: "Arm build", Torso: "Torso length", Legs: "Leg length",
};
export const groups = {body, eyes, face: features};
export type Section = keyof typeof groups;
export type Feature = keyof typeof features;
export const keys = Object.keys(features) as Feature[];
export const palettes = {
  skin: ["#f0bf97", "#d89973", "#b97552", "#945233", "#663924", "#45281f"],
  uniform: ["#226499", "#167671", "#bb5727", "#8d3345", "#53617b", "#563d87"],
  iris: ["#67422a", "#3b291f", "#ac803d", "#647343", "#387b83", "#487cae", "#869397"],
  hair: ["#302526", "#191718", "#74432d", "#aa5833", "#ad865d", "#877f77", "#d8d3c7"],
};
export type Palette = keyof typeof palettes;
export const paletteNames = Object.keys(palettes) as Palette[];
type Sliders = {[K in Section]: Record<keyof typeof groups[K],number>};
export type Appearance = Sliders & Record<Palette,number> & {version:2; headset:boolean};
export function defaults(): Appearance {
  const zero = <K extends string>(labels: Record<K,string>) =>
    Object.fromEntries(Object.keys(labels).map(k => [k,0])) as Record<K,number>;
  return {version:2, skin:2, uniform:0, iris:0, hair:0, headset:true,
    face:zero(features), eyes:zero(eyes), body:zero(body)};
}

export function readPreset(raw: string): Appearance {
  const saved = JSON.parse(raw);
  const a = saved?.version === 1 ? {...defaults(), face:saved.face, skin:saved.skin,
    uniform:saved.uniform, headset:saved.headset} : saved;
  if (a?.version !== 2 || typeof a.headset !== "boolean" ||
      !paletteNames.every(k => Number.isInteger(a[k]) && a[k]>=0 && a[k]<palettes[k].length) ||
      !Object.entries(groups).every(([section,labels]) => Object.keys(labels).every(k => {
        const value = a[section]?.[k];
        return Number.isInteger(value) && Math.abs(value)<=100;
      }))) throw Error("Invalid transit character preset.");
  return a;
}

// Distances in metres from the starter's boot soles. The head scales around the collar.
export function proportions({body:b}: Appearance) {
  const head = 1.135 + b.HeadSize*.00175;
  const torso = 1 + b.Torso*.00115;
  const belt = .9672 + .00093*b.Legs;
  const neck = belt + .513*torso;
  return {head,torso,belt,neck, height:neck+.2655*head};
}

export function bindAppearance(scene: THREE.Object3D) {
  function node(name:string) {
    const part=scene.getObjectByName(name);
    if (!part) throw Error("Starter is missing " + name);
    return part;
  }
  const comms=node("Comms"), head=node("Head"), breathing=node("Breathing"), suit=node("Suit");
  const pair = ["R","L"].map((side,i) => {
    const eye=node("Eye"+side), brow=node("Brow"+side);
    return {eye, brow, sign:i===0?-1:1, center:eye.position.clone(), rest:brow.position.clone()};
  });
  const materials = new Map<string, THREE.MeshStandardMaterial>();
  scene.traverse(obj => {
    if (!(obj instanceof THREE.Mesh)) return;
    for (const m of Array.isArray(obj.material) ? obj.material : [obj.material]) {
      if (m instanceof THREE.MeshStandardMaterial) materials.set(m.name, m);
    }
  });
  for (const name of ["Skin","Lips","Iris","Hair","Uniform"]) {
    if (!materials.has(name)) throw Error("Starter is missing material " + name);
  }
  const bindings: ((a:Appearance)=>void)[] = [];
  function bind<S extends Section>(part:string,section:S,names:(keyof Sliders[S] & string)[]) {
    let count=0;
    node(part).traverse(mesh=>{
      if (!(mesh instanceof THREE.Mesh)) return;
      count++;
      for (const name of names) {
        const up=mesh.morphTargetDictionary?.[name+"_incr"];
        const down=mesh.morphTargetDictionary?.[name+"_decr"];
        const weights=mesh.morphTargetInfluences;
        if (!weights || up===undefined || down===undefined) throw Error("Starter is missing " + name);
        bindings.push(a=>{
          const w=Number(a[section][name])/100;
          weights[up]=Math.max(0,w);
          weights[down]=Math.max(0,-w);
        });
      }
    });
    if (!count) throw Error("Starter is missing meshes for "+part);
  }
  bind("Face","face",keys);
  bind("Face","eyes",["EyeWidth","EyeOpen","EyeTilt","EyeSpacing","EyeCrease"]);
  bind("Suit","body",["Shoulders","Chest","Waist","Arms"]);
  bind("Lower","body",["Legs","Waist"]);
  return (a:Appearance)=>{
    for (const update of bindings) update(a);
    const {head:size,torso,belt}=proportions(a);
    head.scale.setScalar(size);
    head.position.y=.513*torso;
    suit.scale.y=torso;
    breathing.position.y=belt-.8372;
    for (const {eye,brow,sign,center,rest} of pair) {
      const shift=sign*.00345*a.eyes.EyeSpacing/100;
      eye.position.x=center.x+shift;
      brow.position.x=rest.x+shift*.62;
      brow.position.y=rest.y+a.eyes.BrowHeight*.000042;
      brow.rotation.z=sign*a.eyes.BrowAngle*.0021;
      brow.scale.y=1+a.eyes.BrowWeight*.0044;
    }
    const skin=materials.get("Skin")!.color.set(palettes.skin[a.skin]);
    materials.get("Lips")!.color.copy(skin).multiply(new THREE.Color(.74,.55,.61));
    materials.get("Uniform")!.color.set(palettes.uniform[a.uniform]);
    materials.get("Iris")!.color.set(palettes.iris[a.iris]);
    materials.get("Hair")!.color.set(palettes.hair[a.hair]);
    comms.visible=a.headset;
  };
}
