// GA-001: reusable static-mesh surface placement in world coordinates.
import * as THREE from "three";

export type SurfaceHit={point:THREE.Vector3;normal:THREE.Vector3;host:string};
export type SurfacePlacementReport={host:string;point:[number,number,number];normal:[number,number,number];clearance:number};

export function findTopSurface(host:THREE.Object3D,x:number,z:number):SurfaceHit{
  host.updateWorldMatrix(true,true);
  const bounds=new THREE.Box3().setFromObject(host);
  if(bounds.isEmpty()||![x,z,...bounds.min.toArray(),...bounds.max.toArray()].every(Number.isFinite))throw Error("Invalid host bounds: "+host.name);
  const padding=Math.max(bounds.getSize(new THREE.Vector3()).length()*.01,0.001);
  const ray=new THREE.Raycaster(new THREE.Vector3(x,bounds.max.y+padding,z),new THREE.Vector3(0,-1,0),0,bounds.max.y-bounds.min.y+padding*2);
  const hits=ray.intersectObject(host,true);
  for(const hit of hits){
    if(!hit.face||!(hit.object instanceof THREE.Mesh))continue;
    // Use geometric face normals rather than smoothed lighting normals.
    const normal=hit.face.normal.clone().applyNormalMatrix(new THREE.Matrix3().getNormalMatrix(hit.object.matrixWorld)).normalize();
    if(normal.y<=0.05)continue;
    return {point:hit.point.clone(),normal,host:host.name};
  }
  throw Error("No upward-facing surface on "+host.name+" at requested X/Z. Adjust attachment offset.");
}

// Signed minimum vertex projection, including mesh transforms and GPU instancing.
export function minimumProjection(component:THREE.Object3D,origin:THREE.Vector3,normal:THREE.Vector3):number{
  component.updateWorldMatrix(true,true);
  let min=Infinity;
  const v=new THREE.Vector3(),matrix=new THREE.Matrix4(),instance=new THREE.Matrix4();
  component.traverse(o=>{
    if(!(o instanceof THREE.Mesh))return;
    const count=o.geometry.getAttribute("position")?.count??0;
    const instances=o instanceof THREE.InstancedMesh?o.count:1;
    for(let j=0;j<instances;j++){
      matrix.copy(o.matrixWorld);
      if(o instanceof THREE.InstancedMesh){o.getMatrixAt(j,instance);matrix.multiply(instance);}
      for(let n=0;n<count;n++){
        o.getVertexPosition(n,v);v.applyMatrix4(matrix).sub(origin);
        min=Math.min(min,v.dot(normal));
      }
    }
  });
  if(!Number.isFinite(min))throw Error("Attachment has no finite mesh support.");
  return min;
}

// Component must be unparented or in an identity-transform assembly root.
// Its normalized local +Y is the provisional mounting up-axis.
export function alignToSurface(component:THREE.Object3D,hit:SurfaceHit,rotation:THREE.Quaternion,clearance=0):SurfacePlacementReport{
  if(!Number.isFinite(clearance))throw Error("Invalid surface clearance.");
  if(component.parent){component.parent.updateWorldMatrix(true,false);if(!component.parent.matrixWorld.equals(new THREE.Matrix4()))throw Error("Surface placement requires identity assembly coordinates.");}
  const alignment=new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0,1,0),hit.normal);
  component.quaternion.copy(alignment.multiply(rotation));
  component.position.copy(hit.point);
  const minimum=minimumProjection(component,hit.point,hit.normal);
  component.position.addScaledVector(hit.normal,clearance-minimum);
  component.updateWorldMatrix(true,true);
  return {host:hit.host,point:hit.point.toArray(),normal:hit.normal.toArray(),clearance};
}

// A bounded deterministic search around the requested horizontal offset.
// Clearance and rotation are not changed; the caller raycasts all replicas.
export function nearbyMountOffsets(x:number,z:number):[number,number][]{
  const out:[number,number][]=[[x,z]];
  const grid=[-.15,-.10,-.05,0,.05,.10,.15];
  for(const a of grid)for(const b of grid)if(Math.abs(a-x)>1e-7||Math.abs(b-z)>1e-7)out.push([a,b]);
  return out.sort((a,b)=>(a[0]-x)**2+(a[1]-z)**2-(b[0]-x)**2-(b[1]-z)**2);
}
// Conservative horizontal occupancy: prevent stacked props, including
// containment and coplanar overlap that triangle-crossing checks may miss.
export function footprintsConflict(a:THREE.Box3,b:THREE.Box3,gap:number):boolean{
  if(a.isEmpty()||b.isEmpty())return false;
  return a.min.x<b.max.x+gap&&a.max.x>b.min.x-gap&&a.min.z<b.max.z+gap&&a.max.z>b.min.z-gap;
}
