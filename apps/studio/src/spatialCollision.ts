// GA-003: bounded, static-mesh interference diagnostics.
// Reports transverse surface crossings, not certified solid-volume collision.
import * as THREE from "three";
export type MountIntent={object:THREE.Object3D;host:string;clearance:number;source:string};
export type CollisionFinding={component:string;other:string;source:string;kind:"surface_crossing"|"bounds_overlap"|"unchecked"|"negative_clearance";host_contact:boolean;overlap_m:[number,number,number];detail:string};
export type CollisionReport={checked_pairs:number;bounds_candidates:number;crossings:number;unresolved:number;findings:CollisionFinding[]};
type Tri={a:THREE.Vector3;b:THREE.Vector3;c:THREE.Vector3;box:THREE.Box3;center:THREE.Vector3};
type Node={box:THREE.Box3;left?:Node;right?:Node;triangles?:Tri[]};
const MAX_TRIANGLES=30000,MAX_TOTAL_TRIANGLES=150000,MAX_CHECKS=250000;
function triangleCount(o:THREE.Object3D){
  let count=0;o.traverse(m=>{if(m instanceof THREE.Mesh)count+=Math.floor((m.geometry.index?.count??m.geometry.getAttribute("position")?.count??0)/3)*(m instanceof THREE.InstancedMesh?m.count:1);});return count;
}
function makeTree(o:THREE.Object3D):Node|null{
  const triangles:Tri[]=[];
  o.updateWorldMatrix(true,true);
  const matrix=new THREE.Matrix4(),instance=new THREE.Matrix4();
  o.traverse(m=>{
    if(!(m instanceof THREE.Mesh))return;
    const geo=m.geometry,positions=geo.getAttribute("position");if(!positions)return;
    const idx=geo.index,n=idx?.count??positions.count;
    for(let j=0;j<(m instanceof THREE.InstancedMesh?m.count:1);j++){
      matrix.copy(m.matrixWorld);if(m instanceof THREE.InstancedMesh){m.getMatrixAt(j,instance);matrix.multiply(instance);}
      const point=(k:number)=>m.getVertexPosition(idx?idx.getX(k):k,new THREE.Vector3()).applyMatrix4(matrix);
      for(let k=0;k+2<n;k+=3){
        const a=point(k),b=point(k+1),c=point(k+2);
        if(![...a.toArray(),...b.toArray(),...c.toArray()].every(Number.isFinite))throw Error("Nonfinite collision mesh");
        const box=new THREE.Box3().setFromPoints([a,b,c]);
        triangles.push({a,b,c,box,center:box.getCenter(new THREE.Vector3())});
      }
    }
  });
  function build(items:Tri[]):Node{
    const box=new THREE.Box3();for(const tri of items)box.union(tri.box);
    if(items.length<=8)return {box,triangles:items};
    const size=box.getSize(new THREE.Vector3());let axis=0;if(size.y>size.x)axis=1;if(size.z>size.getComponent(axis))axis=2;
    items.sort((a,b)=>a.center.getComponent(axis)-b.center.getComponent(axis));
    const middle=Math.floor(items.length/2);
    return {box,left:build(items.slice(0,middle)),right:build(items.slice(middle))};
  }
  return triangles.length?build(triangles):null;
}
// Intersect a triangle with a plane only if it strictly straddles that plane.
// Tangency and coplanar faces intentionally do not count as transverse crossings.
function slice(t:Tri,origin:THREE.Vector3,normal:THREE.Vector3,axis:THREE.Vector3,epsilon:number):[number,number]|null{
  const vs=[t.a,t.b,t.c],ds=vs.map(v=>normal.dot(v.clone().sub(origin)));
  if(Math.min(...ds)>=-epsilon||Math.max(...ds)<=epsilon)return null;
  const values:number[]=[];
  for(let k=0;k<3;k++){
    const l=(k+1)%3;
    if(Math.abs(ds[k])<=epsilon)values.push(axis.dot(vs[k]));
    if(ds[k]*ds[l]<0)values.push(axis.dot(vs[k].clone().lerp(vs[l],ds[k]/(ds[k]-ds[l]))));
  }
  return values.length>=2?[Math.min(...values),Math.max(...values)]:null;
}
function crosses(a:Tri,b:Tri,epsilon:number){
  if(!a.box.intersectsBox(b.box))return false;
  const na=new THREE.Vector3().crossVectors(a.b.clone().sub(a.a),a.c.clone().sub(a.a));
  const nb=new THREE.Vector3().crossVectors(b.b.clone().sub(b.a),b.c.clone().sub(b.a));
  if(na.lengthSq()<=epsilon**4||nb.lengthSq()<=epsilon**4)return false;
  na.normalize();nb.normalize();
  const axis=new THREE.Vector3().crossVectors(na,nb);
  if(axis.lengthSq()<1e-12)return false;axis.normalize();
  const sa=slice(a,b.a,nb,axis,epsilon),sb=slice(b,a.a,na,axis,epsilon);
  return !!sa&&!!sb&&Math.min(sa[1],sb[1])-Math.max(sa[0],sb[0])>epsilon;
}
function treeCrosses(a:Node,b:Node,epsilon:number,budget:{remaining:number}):boolean|null{
  const stack:[Node,Node][]=[[a,b]];
  while(stack.length){
    if(--budget.remaining<0)return null;
    const [x,y]=stack.pop()!;
    if(!x.box.intersectsBox(y.box))continue;
    if(x.triangles&&y.triangles){
      for(const t of x.triangles)for(const u of y.triangles){
        if(--budget.remaining<0)return null;
        if(crosses(t,u,epsilon))return true;
      }
    }else if(x.left&&x.right){stack.push([x.left,y],[x.right,y]);}
    else if(y.left&&y.right){stack.push([x,y.left],[x,y.right]);}
  }
  return false;
}
export function inspectInterference(structures:THREE.Object3D[],mounts:MountIntent[],epsilon=1e-5):CollisionReport{
  const report:CollisionReport={checked_pairs:0,bounds_candidates:0,crossings:0,unresolved:0,findings:[]};
  const objects=[...new Set([...structures,...mounts.map(m=>m.object)])];
  const bounds=new Map(objects.map(o=>{o.updateWorldMatrix(true,true);return [o,new THREE.Box3().setFromObject(o)] as const;}));
  const trees=new Map<THREE.Object3D,Node|null>();
  let remainingTriangles=MAX_TOTAL_TRIANGLES;
  const budget={remaining:MAX_CHECKS};
  function tree(o:THREE.Object3D){
    if(trees.has(o))return trees.get(o)!;
    const n=triangleCount(o);let result:Node|null=null;
    if(n>0&&n<=MAX_TRIANGLES&&n<=remainingTriangles){
      remainingTriangles-=n;try{result=makeTree(o);}catch{result=null;}
    }
    trees.set(o,result);return result;
  }
  const seen=new Set<string>();
  for(const mount of mounts){
    const own=mount.object,ownBox=bounds.get(own)!;
    if(mount.clearance<-epsilon){
      report.findings.push({component:own.name,other:mount.host,source:mount.source,kind:"negative_clearance",host_contact:true,overlap_m:[0,0,0],detail:"Requested negative mounting clearance permits penetration; review intentionally embedded geometry."});
    }
    for(const other of objects){
      if(other===own)continue;
      const key=[objects.indexOf(own),objects.indexOf(other)].sort((a,b)=>a-b).join(":");
      if(seen.has(key))continue;seen.add(key);
      const otherBox=bounds.get(other)!;if(ownBox.isEmpty()||otherBox.isEmpty())continue;
      report.checked_pairs++;
      const overlap=ownBox.clone().intersect(otherBox);
      if(overlap.isEmpty())continue;
      const size=overlap.getSize(new THREE.Vector3());
      // Touching bounds alone are not evidence of penetration.
      if(Math.min(size.x,size.y,size.z)<=epsilon)continue;
      report.bounds_candidates++;
      const host_contact=other.name===mount.host||mounts.some(m=>m.object===other&&m.host===own.name);
      const base={component:own.name,other:other.name,source:mount.source,host_contact,overlap_m:size.toArray() as [number,number,number]};
      const at=tree(own),bt=tree(other);
      const crossing=at&&bt?treeCrosses(at,bt,epsilon,budget):null;
      if(crossing===true){
        report.crossings++;report.findings.push({...base,kind:"surface_crossing",detail:host_contact?"Transverse mesh crossing at intended host; inspect for penetration.":"Transverse mesh crossing with another structure or attachment."});
      }else{
        report.unresolved++;
        report.findings.push({...base,kind:crossing===null?"unchecked":"bounds_overlap",detail:crossing===null?"Mesh check unavailable or budget exceeded; bounding overlap needs review.":"Bounds overlap without detected transverse crossing; containment, coplanar overlap or benign contact remain possible."});
      }
    }
  }
  return report;
}
