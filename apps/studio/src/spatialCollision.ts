// GA-003: bounded, static-mesh interference diagnostics.
// Reports transverse surface crossings, not certified solid-volume collision.
import * as THREE from "three";
export type MountIntent={object:THREE.Object3D;host:string;clearance:number;source:string};
// OPT-005A: geometric classification and the relationship axis are independent.
// "kind" says what the geometry shows; "relation" says who the counterpart is.
// Ambiguity is preserved as "unresolved" rather than guessed at.
export type InterferenceKind="surface_crossing"|"containment"|"coplanar"|"negative_clearance"|"mounting_contact"|"benign_proximity"|"unresolved"|"unchecked";
export type InterferenceRelation="attachment_host"|"attachment_attachment"|"attachment_structure";
export type CollisionFinding={component:string;other:string;source:string;kind:InterferenceKind;relation:InterferenceRelation;confirmed:boolean;host_contact:boolean;overlap_m:[number,number,number];overlap_fraction:number;detail:string};
export type CollisionReport={checked_pairs:number;bounds_candidates:number;crossings:number;unresolved:number;confirmed:number;benign:number;findings:CollisionFinding[]};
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
// Coplanar faces are deliberately excluded from transverse crossing, so they
// need their own test: parallel normals, plane separation within epsilon, and
// genuine overlap once projected into the shared plane.
function triangleNormal(t:Tri){
  const n=new THREE.Vector3().crossVectors(t.b.clone().sub(t.a),t.c.clone().sub(t.a));
  return n.lengthSq()>0?n.normalize():null;
}
function overlaps2D(p:THREE.Vector2[],q:THREE.Vector2[],epsilon:number){
  for(const poly of [p,q]){
    for(let i=0;i<3;i++){
      const a=poly[i],b=poly[(i+1)%3];
      const axis=new THREE.Vector2(-(b.y-a.y),b.x-a.x);
      if(axis.lengthSq()<=epsilon**2)continue;
      axis.normalize();
      const pr=(poly2:THREE.Vector2[])=>poly2.map(v=>axis.dot(v));
      const u=pr(p),v=pr(q);
      if(Math.min(...u)>=Math.max(...v)-epsilon||Math.min(...v)>=Math.max(...u)-epsilon)return false;
    }
  }
  return true;
}
function coplanarPair(a:Tri,b:Tri,epsilon:number){
  if(!a.box.intersectsBox(b.box))return false;
  const na=triangleNormal(a),nb=triangleNormal(b);
  if(!na||!nb)return false;
  if(1-Math.abs(na.dot(nb))>1e-6)return false;
  if(Math.abs(na.dot(b.a.clone().sub(a.a)))>epsilon*10)return false;
  // Build an in-plane basis and compare the projected triangles.
  const u=new THREE.Vector3(1,0,0);
  if(Math.abs(na.dot(u))>0.9)u.set(0,1,0);
  const x=new THREE.Vector3().crossVectors(na,u).normalize();
  const y=new THREE.Vector3().crossVectors(na,x).normalize();
  const flat=(t:Tri)=>[t.a,t.b,t.c].map(v=>new THREE.Vector2(x.dot(v),y.dot(v)));
  return overlaps2D(flat(a),flat(b),epsilon);
}
function treeCoplanar(a:Node,b:Node,epsilon:number,budget:{remaining:number}):boolean|null{
  const stack:[Node,Node][]=[[a,b]];
  while(stack.length){
    if(--budget.remaining<0)return null;
    const [x,y]=stack.pop()!;
    if(!x.box.intersectsBox(y.box))continue;
    if(x.triangles&&y.triangles){
      for(const t of x.triangles)for(const u of y.triangles){
        if(--budget.remaining<0)return null;
        if(coplanarPair(t,u,epsilon))return true;
      }
    }else if(x.left&&x.right){stack.push([x.left,y],[x.right,y]);}
    else if(y.left&&y.right){stack.push([x,y.left],[x,y.right]);}
  }
  return false;
}
// Ray-parity containment. Open or non-manifold meshes cannot be decided this
// way, so an inconsistent sample yields null and the finding stays unresolved.
function insideMesh(node:Node,point:THREE.Vector3,epsilon:number,budget:{remaining:number}):boolean|null{
  const ray=new THREE.Ray(point,new THREE.Vector3(1,0,0));
  const target=new THREE.Vector3();
  const distances:number[]=[];
  const stack:Node[]=[node];
  while(stack.length){
    if(--budget.remaining<0)return null;
    const n=stack.pop()!;
    if(!ray.intersectsBox(n.box))continue;
    if(n.triangles){
      for(const t of n.triangles){
        if(--budget.remaining<0)return null;
        if(ray.intersectTriangle(t.a,t.b,t.c,false,target)){
          const d=target.distanceTo(point);
          if(d>epsilon&&!distances.some(v=>Math.abs(v-d)<=epsilon))distances.push(d);
        }
      }
    }else if(n.left&&n.right)stack.push(n.left,n.right);
  }
  return distances.length%2===1;
}
function treeContains(outer:Node,innerBox:THREE.Box3,inner:Node,epsilon:number,budget:{remaining:number}):boolean|null{
  if(!outer.box.containsBox(innerBox))return false;
  // Sample corners plus the centre; require agreement before claiming containment.
  const points=[innerBox.getCenter(new THREE.Vector3()),innerBox.min.clone(),innerBox.max.clone()];
  void inner;
  const votes:boolean[]=[];
  for(const point of points){
    const verdict=insideMesh(outer,point,epsilon,budget);
    if(verdict===null)return null;
    votes.push(verdict);
  }
  return votes.every(Boolean)?true:votes.some(Boolean)?null:false;
}
export function inspectInterference(structures:THREE.Object3D[],mounts:MountIntent[],epsilon=1e-5):CollisionReport{
  const report:CollisionReport={checked_pairs:0,bounds_candidates:0,crossings:0,unresolved:0,confirmed:0,benign:0,findings:[]};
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
      report.findings.push({component:own.name,other:mount.host,source:mount.source,kind:"negative_clearance",relation:"attachment_host",confirmed:true,host_contact:true,overlap_m:[0,0,0],overlap_fraction:0,detail:"Requested negative mounting clearance permits penetration; review intentionally embedded geometry."});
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
      const otherIsAttachment=mounts.some(m=>m.object===other);
      const relation:InterferenceRelation=other.name===mount.host?"attachment_host":otherIsAttachment?"attachment_attachment":"attachment_structure";
      // How much of the smaller participant the overlap accounts for. A thin
      // contact band at a mounting face scores far lower than a buried part.
      const volume=(b:THREE.Box3)=>{const v=b.getSize(new THREE.Vector3());return Math.max(v.x*v.y*v.z,0);};
      const smaller=Math.min(volume(ownBox),volume(otherBox));
      const overlap_fraction=smaller>0?Math.min(1,(size.x*size.y*size.z)/smaller):0;
      const base={component:own.name,other:other.name,source:mount.source,relation,host_contact,overlap_m:size.toArray() as [number,number,number],overlap_fraction};
      const at=tree(own),bt=tree(other);
      const crossing=at&&bt?treeCrosses(at,bt,epsilon,budget):null;
      const counterpart=relation==="attachment_host"?"its intended host":relation==="attachment_attachment"?"another attachment":"an unrelated structure";
      if(crossing===true){
        // A mounted host does not excuse a genuine transverse crossing.
        report.crossings++;report.confirmed++;
        report.findings.push({...base,kind:"surface_crossing",confirmed:true,detail:"Confirmed transverse mesh crossing with "+counterpart+(host_contact?"; intended mounting does not account for penetration.":".")});
        continue;
      }
      if(crossing===null){
        report.unresolved++;
        report.findings.push({...base,kind:"unchecked",confirmed:false,detail:"Mesh check unavailable or search budget exhausted; the bounding overlap with "+counterpart+" is unclassified."});
        continue;
      }
      const coplanar=at&&bt?treeCoplanar(at,bt,epsilon,budget):null;
      if(coplanar===true){
        report.confirmed++;
        report.findings.push({...base,kind:"coplanar",confirmed:true,detail:"Coplanar face overlap with "+counterpart+". Not a transverse crossing, but the surfaces share a plane and will z-fight or interpenetrate visually."});
        continue;
      }
      const contained=at&&bt?(treeContains(bt,ownBox,at,epsilon,budget)===true?"own":treeContains(at,otherBox,bt,epsilon,budget)===true?"other":null):null;
      if(contained){
        report.confirmed++;
        report.findings.push({...base,kind:"containment",confirmed:true,detail:(contained==="own"?own.name+" is enclosed by "+other.name:other.name+" is enclosed by "+own.name)+"; confirmed by ray parity, so no surface crossing is expected."});
        continue;
      }
      if(coplanar===null||contained===null&&!(at&&bt)){
        report.unresolved++;
        report.findings.push({...base,kind:"unresolved",confirmed:false,detail:"Bounds overlap with "+counterpart+" could not be classified within the search budget; containment and coplanar overlap remain possible."});
        continue;
      }
      // No crossing, no coplanar faces, nothing enclosed. Intended contact at a
      // mounting face is expected; anything else is reported as mere proximity.
      if(relation==="attachment_host"){
        report.benign++;
        report.findings.push({...base,kind:"mounting_contact",confirmed:false,detail:"Bounding overlap at the intended mounting surface with no detected crossing, coplanar overlap or containment. Expected contact."});
        continue;
      }
      if(overlap_fraction<=0.02){
        report.benign++;
        report.findings.push({...base,kind:"benign_proximity",confirmed:false,detail:"Bounding boxes overlap by "+(overlap_fraction*100).toFixed(2)+"% of the smaller part with no detected crossing. Proximity to "+counterpart+", not interference."});
        continue;
      }
      report.unresolved++;
      report.findings.push({...base,kind:"unresolved",confirmed:false,detail:"Substantial bounding overlap ("+(overlap_fraction*100).toFixed(1)+"% of the smaller part) with "+counterpart+" and no detected crossing. Geometry does not establish whether this is interference."});
    }
  }
  return report;
}
