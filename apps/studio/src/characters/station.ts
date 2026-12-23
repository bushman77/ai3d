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

export type BindPose = {
  node: THREE.Object3D; position: THREE.Vector3;
  quaternion: THREE.Quaternion; scale: THREE.Vector3;
}[];

/** Snapshot the rest transform of every node, before any clip has played.
 *
 * Every node, not only bones: the built-in transit attendant is assembled from
 * plain meshes and its clip drives their node transforms directly, so a
 * bone-only snapshot would silently leave that character with no rest pose.
 */
export function captureBindPose(root: THREE.Object3D): BindPose {
  const out: BindPose = [];
  root.traverse(node => {
    out.push({node, position: node.position.clone(),
              quaternion: node.quaternion.clone(), scale: node.scale.clone()});
  });
  return out;
}

/** Put every node back to its rest transform.
 *
 * The editor's old Idle checkbox simply stopped advancing the mixer, which
 * leaves the character frozen mid-clip rather than at rest, so pausing and
 * returning to the rest pose have to be separate controls. Restoring from a
 * snapshot taken at load is also deterministic in a way that relying on
 * three.js is not: an action's cached "original" value is captured when the
 * action is first activated, so it can already carry a slider edit.
 */
export function restoreBindPose(pose: BindPose) {
  for (const entry of pose) {
    entry.node.position.copy(entry.position);
    entry.node.quaternion.copy(entry.quaternion);
    entry.node.scale.copy(entry.scale);
  }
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
