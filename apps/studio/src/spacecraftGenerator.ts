// Original procedural geometry, independent of third-party kits.
import * as THREE from "three";
import {OrbitControls} from "three/addons/controls/OrbitControls.js";
import {GLTFExporter} from "three/addons/exporters/GLTFExporter.js";
export type Tuning={hull_height:number;hull_width:number;wing_sweep:number;engine_length:number;cockpit_length:number;detail_count:number;primary_color:string};
export const defaultTuning:Tuning={hull_height:.20,hull_width:.56,wing_sweep:.26,engine_length:.25,cockpit_length:.145,detail_count:5,primary_color:"#345d83"};
export type ShipSpec={length_m:number;width_m:number;engines:number;tuning?:Tuning};
export function buildShip(d:ShipSpec){
  if(!Number.isFinite(d.length_m)||!Number.isFinite(d.width_m)||d.length_m<0.1||d.width_m<0.1||!Number.isInteger(d.engines)||d.engines<1||d.engines>16)throw Error("Native scout generator supports 1–16 engines and positive dimensions.");
  const t=d.tuning??defaultTuning;
  const L=d.length_m,W=d.width_m,H=Math.min(L,W)*t.hull_height;
  const root=new THREE.Group();root.name="SunRacer_assembly";
  // Runtime convention: bow +X, dorsal +Y, span Z. Dimensions in metres.
  const metal=(color:number,roughness=.43)=>new THREE.MeshStandardMaterial({color,metalness:.72,roughness});
  const blue=metal(Number.parseInt(t.primary_color.slice(1),16)),silver=metal(0x98a5ad),dark=metal(0x242e38),glass=new THREE.MeshStandardMaterial({color:0x163a51,metalness:.28,roughness:.17}),glow=new THREE.MeshStandardMaterial({color:0x48bfff,emissive:0x249fff,emissiveIntensity:2});
  function add(name:string,g:THREE.BufferGeometry,mat:THREE.Material,x=0,y=0,z=0){const o=new THREE.Mesh(g,mat);o.name=name;o.position.set(x,y,z);root.add(o);return o;}
  // Closed loft with octagonal cross sections.
  const rings=[[-.41,.23,.56],[-.28,.49,.8],[.06,.50,1],[.29,.32,.72],[.48,.025,.10]];
  const profile=[[-.65,1],[.65,1],[1,.35],[1,-.35],[.65,-1],[-.65,-1],[-1,-.35],[-1,.35]];
  const vertices:number[]=[],indices:number[]=[];
  for(const [x,w,h] of rings)for(const [z,y] of profile)vertices.push(x*L,y*h*H/2,z*w*W*t.hull_width);
  for(let k=0;k<rings.length-1;k++)for(let i=0;i<8;i++){const a=k*8+i,b=k*8+(i+1)%8,c=b+8,e=a+8;indices.push(a,e,b,b,e,c);}
  for(let i=1;i<7;i++){indices.push(0,i,i+1);const a=(rings.length-1)*8;indices.push(a,a+i+1,a+i);}
  const hull=new THREE.BufferGeometry();hull.setAttribute("position",new THREE.Float32BufferAttribute(vertices,3));hull.setIndex(indices);hull.computeVertexNormals();add("hull",hull,blue);
  // Extruded swept planform, mirrored across the centreline.
  for(const sign of [-1,1]){
    const shape=new THREE.Shape();shape.moveTo(.17*L,.19*W);shape.lineTo(-t.wing_sweep*L,.5*W);shape.lineTo(-.38*L,.47*W);shape.lineTo(-.29*L,.15*W);shape.closePath();
    const g=new THREE.ExtrudeGeometry(shape,{depth:H*.10,bevelEnabled:false});g.rotateX(Math.PI/2);if(sign<0)g.scale(1,1,-1);
    if(sign<0){const p=g.getAttribute("position");const normal=g.getAttribute("normal");for(let i=0;i<p.count;i+=3){for(const a of [p,normal]){const x=a.getX(i+1),y=a.getY(i+1),z=a.getZ(i+1);a.setXYZ(i+1,a.getX(i+2),a.getY(i+2),a.getZ(i+2));a.setXYZ(i+2,x,y,z);}}g.computeVertexNormals();}
    add(sign<0?"wing_port":"wing_starboard",g,silver,0,-H*.12,0);
    for(let i=0;i<t.detail_count;i++)add("vent_"+sign+"_"+i,new THREE.BoxGeometry(L*.024,H*.045,W*.095),dark,(-.15+i*.16/Math.max(1,t.detail_count-1))*L,H*.42,sign*W*.17);
  }
  const canopy=add("cockpit_canopy",new THREE.SphereGeometry(1,24,12),glass,.18*L,H*.43,0);canopy.scale.set(L*t.cockpit_length,H*.36,W*.095);
  for(let i=0;i<d.engines;i++){
    const z=d.engines===1?0:(i/(d.engines-1)-.5)*W*.58;
    const radius=Math.min(H*.36,W*.23/d.engines);
    const e=add("engine_"+i,new THREE.CylinderGeometry(radius*.78,radius,L*t.engine_length,24),dark,(-.475+t.engine_length/2)*L,0,z);e.rotation.z=-Math.PI/2;
    const ring=add("nozzle_"+i,new THREE.TorusGeometry(radius*.83,radius*.16,8,24),silver,-.477*L,0,z);ring.rotation.y=Math.PI/2;
    const disk=add("exhaust_"+i,new THREE.CircleGeometry(radius*.68,24),glow,-.48*L,0,z);disk.rotation.y=-Math.PI/2;
    const socket=new THREE.Object3D();socket.name="socket_exhaust_"+i;socket.position.set(-.49*L,0,z);root.add(socket);
  }
  const cockpit=new THREE.Object3D();cockpit.name="socket_cockpit";cockpit.position.set(.18*L,H*.45,0);root.add(cockpit);
  return root;
}
export function disposeShip(root:THREE.Object3D){const materials=new Set<THREE.Material>();root.traverse(o=>{if(o instanceof THREE.Mesh){o.geometry.dispose();for(const m of Array.isArray(o.material)?o.material:[o.material])materials.add(m);}});materials.forEach(m=>m.dispose());}
export async function exportShip(d:ShipSpec){const root=buildShip(d);try{const data=await new GLTFExporter().parseAsync(root,{binary:true});if(!(data instanceof ArrayBuffer))throw Error("Expected binary GLB.");return new Uint8Array(data);}finally{disposeShip(root);}}
export function mountShip(host:HTMLElement,d:ShipSpec){
  const ship=buildShip(d),scene=new THREE.Scene();scene.background=new THREE.Color(0x151d28);scene.add(ship,new THREE.HemisphereLight(0xe8f2ff,0x536071,2.5));
  const light=new THREE.DirectionalLight(0xffffff,3);light.position.set(4,8,5);scene.add(light);
  const renderer=new THREE.WebGLRenderer({antialias:true});renderer.setPixelRatio(Math.min(devicePixelRatio,2));host.append(renderer.domElement);
  const size=Math.max(d.length_m,d.width_m),camera=new THREE.PerspectiveCamera(40,1,size*.001,size*100);camera.position.set(size*1.1,size*.8,size*1.1);
  const controls=new OrbitControls(camera,renderer.domElement);controls.enableDamping=true;
  const resize=()=>{const w=Math.max(1,host.clientWidth),h=Math.max(1,host.clientHeight);renderer.setSize(w,h);camera.aspect=w/h;camera.updateProjectionMatrix();};
  const observer=new ResizeObserver(resize);observer.observe(host);resize();renderer.setAnimationLoop(()=>{controls.update();renderer.render(scene,camera);});
  return ()=>{observer.disconnect();renderer.setAnimationLoop(null);controls.dispose();disposeShip(ship);renderer.dispose();renderer.domElement.remove();};
}
