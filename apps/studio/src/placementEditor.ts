// GA-005: map viewport gestures into persistent, anchor-relative design parameters.
import * as THREE from "three";
export type EditablePlacement={anchor:"engine_top"|"hull_top"|"wing_top";offset:[number,number,number];rotation_deg:[number,number,number];size_fraction:number;mirror:boolean};
export type EditGesture={mode:"translate"|"rotate"|"scale";translation:[number,number,number];quaternion:[number,number,number,number];scale:[number,number,number]};
export function applyPlacementGesture(p:EditablePlacement,gesture:EditGesture,dimensions:[number,number,number],normal:[number,number,number]):EditablePlacement{
  const next:EditablePlacement={...p,offset:[...p.offset],rotation_deg:[...p.rotation_deg]};
  if(gesture.mode==="translate"){
    const [x,y,z]=gesture.translation;
    next.offset=[p.offset[0]+x/dimensions[0],p.offset[1]+y/dimensions[1],p.offset[2]+z/dimensions[2]];
  }else if(gesture.mode==="rotate"){
    // Convert the edited wrapper orientation back into mount-local explicit Euler angles.
    const alignment=new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0,1,0),new THREE.Vector3(...normal).normalize());
    const local=alignment.invert().multiply(new THREE.Quaternion(...gesture.quaternion).normalize());
    const e=new THREE.Euler().setFromQuaternion(local,"XYZ");
    next.rotation_deg=[e.x,e.y,e.z].map(v=>THREE.MathUtils.radToDeg(v)) as [number,number,number];
  }else{
    // Uniform size is the existing design contract; use the largest axis gesture.
    const factor=[...gesture.scale].sort((a,b)=>Math.abs(b-1)-Math.abs(a-1))[0];
    next.size_fraction=p.size_fraction*factor;
  }
  const round=(v:number)=>Math.round(v*1e6)/1e6;
  next.offset=next.offset.map(round) as [number,number,number];
  next.rotation_deg=next.rotation_deg.map(round) as [number,number,number];
  next.size_fraction=round(next.size_fraction);
  if(next.offset.some(v=>!Number.isFinite(v)||Math.abs(v)>.15)||next.rotation_deg.some(v=>!Number.isFinite(v)||Math.abs(v)>180)||!Number.isFinite(next.size_fraction)||next.size_fraction<.025||next.size_fraction>.18)throw Error("Edit outside supported mounting range: offsets ±0.15, rotations ±180°, size 0.025–0.18. Previous placement retained.");
  return next;
}
