// GA-002: conservative, axis-aligned mounting-face analysis.
// This is geometric evidence, not semantic forward/up recognition.
import * as THREE from "three";
export type OrientationAnalysis={
  axis_order:[number,number,number];shape:"flat"|"elongated"|"compact";
  thin_axis:number|null;support_area:[number,number];mounting_up:[number,number,number]|null;
  confidence:"heuristic"|"ambiguous"|"not_analyzed";
  reason:"dominant_planar_base"|"no_unique_base"|"not_flat"|"rigged_or_morphed"|"triangle_limit";
};
const MAX_TRIANGLES=250000;
export function analyzeOrientation(object:THREE.Object3D):OrientationAnalysis{
  object.updateWorldMatrix(true,true);
  const bounds=new THREE.Box3().setFromObject(object);
  const dims=bounds.getSize(new THREE.Vector3()).toArray();
  if(bounds.isEmpty()||!dims.every(Number.isFinite)||Math.max(...dims)<=0)throw Error("Invalid orientation bounds");
  const order=[0,1,2].sort((a,b)=>dims[a]-dims[b]||a-b) as [number,number,number];
  const [short,mid,long]=order;
  const flat=dims[mid]>0&&dims[short]<=dims[mid]*.35;
  const shape=flat?"flat":dims[mid]<=dims[long]*.35?"elongated":"compact";
  const result:OrientationAnalysis={axis_order:order,shape,thin_axis:flat?short:null,support_area:[0,0],mounting_up:null,confidence:"ambiguous",reason:flat?"no_unique_base":"not_flat"};
  if(!flat)return result;
  let count=0,rigged=false;
  object.traverse(o=>{
    if(!(o instanceof THREE.Mesh))return;
    if(o instanceof THREE.SkinnedMesh||o.morphTargetInfluences?.length)rigged=true;
    count+=Math.floor((o.geometry.index?.count??o.geometry.getAttribute("position")?.count??0)/3)*(o instanceof THREE.InstancedMesh?o.count:1);
  });
  if(rigged||count>MAX_TRIANGLES){result.confidence="not_analyzed";result.reason=rigged?"rigged_or_morphed":"triangle_limit";return result;}
  // Estimate planar support area at each extreme of the thin axis.
  // A surface is counted only when all three vertices lie in the end-plane band.
  const lo=bounds.min.getComponent(short),hi=bounds.max.getComponent(short);
  const tolerance=Math.max(dims[short]*.025,dims[long]*1e-6);
  if(hi-lo<=2*tolerance)return result; // zero-thickness decals have no signed base
  const v0=new THREE.Vector3(),v1=new THREE.Vector3(),v2=new THREE.Vector3(),ab=new THREE.Vector3(),ac=new THREE.Vector3(),cross=new THREE.Vector3();
  const matrix=new THREE.Matrix4(),instance=new THREE.Matrix4();
  object.traverse(o=>{
    if(!(o instanceof THREE.Mesh))return;
    const geo=o.geometry,positions=geo.getAttribute("position");if(!positions)return;
    const index=geo.index,n=index?.count??positions.count;
    const vertex=(k:number,v:THREE.Vector3)=>o.getVertexPosition(index?index.getX(k):k,v).applyMatrix4(matrix);
    for(let j=0;j<(o instanceof THREE.InstancedMesh?o.count:1);j++){
      matrix.copy(o.matrixWorld);
      if(o instanceof THREE.InstancedMesh){o.getMatrixAt(j,instance);matrix.multiply(instance);}
      for(let k=0;k+2<n;k+=3){
        vertex(k,v0);vertex(k+1,v1);vertex(k+2,v2);
        const a=v0.getComponent(short),b=v1.getComponent(short),c=v2.getComponent(short);
        const low=Math.max(a,b,c)<=lo+tolerance,high=Math.min(a,b,c)>=hi-tolerance;
        if(!low&&!high)continue;
        cross.crossVectors(ab.subVectors(v1,v0),ac.subVectors(v2,v0));
        const area=cross.length()*.5;
        if(!Number.isFinite(area)||area===0||Math.abs(cross.getComponent(short))<area*2*.95)continue;
        if(low)result.support_area[0]+=area;
        if(high)result.support_area[1]+=area;
      }
    }
  });
  const [low,high]=result.support_area,dominant=Math.max(low,high),other=Math.min(low,high);
  // A substantial, clearly dominant planar face is only a heuristic mounting candidate.
  if(dominant>=dims[mid]*dims[long]*.2&&dominant>other*1.5){
    const up:[number,number,number]=[0,0,0];up[short]=low>high?1:-1;
    result.mounting_up=up;result.confidence="heuristic";result.reason="dominant_planar_base";
  }
  return result;
}
export function mountingCorrection(analysis:OrientationAnalysis,explicitRotation:readonly number[]){
  const correction=new THREE.Quaternion();
  // Preserve the meaning of existing authored non-zero rotations.
  if(explicitRotation.some(v=>Math.abs(v)>1e-6))return {correction,mode:"explicit_rotation" as const};
  if(analysis.confidence!=="heuristic"||!analysis.mounting_up)return {correction,mode:"source_axes" as const};
  correction.setFromUnitVectors(new THREE.Vector3(...analysis.mounting_up),new THREE.Vector3(0,1,0));
  return {correction,mode:"heuristic_base" as const};
}
