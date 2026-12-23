import * as THREE from "three";
import type {GLTF} from "three/addons/loaders/GLTFLoader.js";

export const rigControls = {
  HeadSize:"Head size", Shoulders:"Shoulder width", Neck:"Neck length",
  Torso:"Torso length", Reach:"Arm length", Hands:"Hand size",
};
export type RigValues = Record<keyof typeof rigControls, number>;
export function neutralRig(): RigValues {
  return {HeadSize:0, Shoulders:0, Neck:0, Torso:0, Reach:0, Hands:0};
}

// SpaceNova's generated characters have one texture set and Mixamo-style joints.
// Expose only the controls we can apply to their known hierarchy.
export function bindStation(gltf:GLTF) {
  const bones=new Map<string,THREE.Bone>();
  gltf.scene.traverse(obj=>{
    if (obj instanceof THREE.Bone) bones.set(obj.name,obj);
  });
  const updates: ((values:RigValues)=>void)[]=[];
  function channel(name:string, field:"scale"|"position", key:keyof RigValues, amount:number) {
    const bone=bones.get(THREE.PropertyBinding.sanitizeNodeName("mixamorig:"+name));
    if (!bone) throw Error("Choose a rigged AI3D station GLB. Missing joint "+name+".");
    const rest=bone[field].clone();
    // Generated clips include scale and position keys even for stationary joints.
    // Update all clips from their originals, so playing a gesture retains the edit.
    const tracks=gltf.animations.flatMap(clip=>clip.tracks)
      .filter(track=>track.name===bone.name+"."+field)
      .map(track=>({track,original:track.values.slice()}));
    updates.push(values=>{
      const factor=1+values[key]*amount/100;
      bone[field].copy(rest).multiplyScalar(factor);
      for (const {track,original} of tracks) {
        for(let i=0;i<original.length;i++) track.values[i]=original[i]*factor;
      }
    });
  }
  channel("Head","scale","HeadSize",.21);
  channel("Head","position","Neck",.22);
  for (const spine of ["Spine1","Spine2"]) channel(spine,"position","Torso",.18);
  for (const side of ["Left","Right"]) {
    channel(side+"Arm","position","Shoulders",.19);
    channel(side+"ForeArm","position","Reach",.11);
    channel(side+"Hand","position","Reach",.11);
    channel(side+"Hand","scale","Hands",.16);
  }
  if (!gltf.animations.some(c=>c.name==="idle")) throw Error("This GLB needs the AI3D idle clip.");
  return (v:RigValues)=>updates.forEach(update=>update(v));
}
