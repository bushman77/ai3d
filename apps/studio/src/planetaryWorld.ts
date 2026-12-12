import {invoke} from "@tauri-apps/api/core";
import * as THREE from "three";
import {OrbitControls} from "three/addons/controls/OrbitControls.js";
import {faces,type Face,type Vec,radius,direction,angles,address,geographic,zoneDirection,localPoint,lodForDistance} from "./planetaryMath";

type DraftStatus={state:"undeveloped"|"draft"|"stale";draft:{region_id:string;parent_tile:string;terrain_revision:string;source_layout_digest:string;bounds_m:number[]}|null};
type Index={body_id:string;revision:string;datum:string;max_level:number;zone_level:number;zone_count:number;source_tiles:number;raw_bytes:number;nodata_samples:number};
import {groupContentZones,zoneKey,zoneLabel,type ContentSite,type ContentZone} from "./planetaryContent";
import {buildRegional,type RegionalEnvironment} from "./regionalEnvironment";
type FaceData={face:Face;samples:number[]};
type Preview={index:Index;faces:FaceData[]};
type GlobeDetail={revision:string;level:number;side:number;faces:FaceData[]};
type ZoneDetail={revision:string;face:Face;level:number;x:number;y:number;source_level:number;source_x:number;source_y:number;heights_m:number[]};
const nodata=-2147483648,exaggeration=15;
const vector=(p:Vec)=>new THREE.Vector3(...p);
function elevationColor(h:number,missing:boolean,color:THREE.Color){
  if(missing)color.set(0x777777);
  else if(h<0)color.setRGB(.08,.25+Math.max(-.12,h/70000),.43);
  else color.setRGB(.18+Math.min(.62,h/9000),.38+Math.min(.35,h/16000),.18+Math.min(.65,h/8500));
}
function indices(side:number){
  const out=side*side>65535?new Uint32Array((side-1)**2*6):new Uint16Array((side-1)**2*6);
  let k=0;
  for(let j=0;j<side-1;j++)for(let i=0;i<side-1;i++){
    const a=j*side+i,b=a+1,c=a+side,d=c+1;
    out[k++]=a;out[k++]=b;out[k++]=c;out[k++]=b;out[k++]=d;out[k++]=c;
  }
  return out;
}
function surface(pos:Float32Array,colors:Float32Array,side:number,normals=false){
  const g=new THREE.BufferGeometry();
  g.setAttribute("position",new THREE.BufferAttribute(pos,3));
  g.setAttribute("color",new THREE.BufferAttribute(colors,3));
  g.setIndex(new THREE.BufferAttribute(indices(side),1));
  if(normals)g.computeVertexNormals();
  return g;
}
function globeGeometry(face:Face,samples:number[],side:number){
  if(samples.length!==side*side)throw Error("Invalid globe sample count.");
  const pos=new Float32Array(side*side*3),colors=new Float32Array(pos.length),color=new THREE.Color();
  for(let j=0;j<side;j++)for(let i=0;i<side;i++){
    const k=j*side+i,raw=samples[k],h=raw===nodata?0:raw/10;
    if(!Number.isInteger(raw)||(raw!==nodata&&Math.abs(raw)>1000000))throw Error("Invalid globe elevation.");
    const p=direction(face,2*i/(side-1)-1,2*j/(side-1)-1);
    const r=1+h*exaggeration/radius;
    pos.set([p[0]*r,p[1]*r,p[2]*r],k*3);
    elevationColor(h,raw===nodata,color);colors.set([color.r,color.g,color.b],k*3);
  }
  return surface(pos,colors,side);
}
function zoneGeometry(data:ZoneDetail){
  const side=33,n=2**data.level,center=zoneDirection(data.face,n,data.x,data.y,.5,.5);
  if(data.heights_m.length!==side*side)throw Error("Invalid zone sample count.");
  const pos=new Float32Array(side*side*3),colors=new Float32Array(pos.length),color=new THREE.Color();
  for(let j=0;j<side;j++)for(let i=0;i<side;i++){
    const k=j*side+i,h=data.heights_m[k];
    if(!Number.isFinite(h)||Math.abs(h)>100000)throw Error("Unavailable zone elevation.");
    const point=localPoint(zoneDirection(data.face,n,data.x,data.y,i/32,j/32),h,center);
    // Scene units are kilometres, equal horizontal and vertical scale.
    pos.set(point.map(v=>v/1000),k*3);
    elevationColor(h,false,color);colors.set([color.r,color.g,color.b],k*3);
  }
  return surface(pos,colors,side,true);
}
function gridGeometry(level:number){
  const n=2**level,steps=Math.max(32,n),points:number[]=[];
  for(const face of faces)for(let k=0;k<=n;k++)for(let j=0;j<steps;j++){
    const t=2*k/n-1,a=2*j/steps-1,b=2*(j+1)/steps-1;
    for(const p of [direction(face,t,a),direction(face,t,b),direction(face,a,t),direction(face,b,t)])
      points.push(p[0]*1.026,p[1]*1.026,p[2]*1.026);
  }
  const g=new THREE.BufferGeometry();g.setAttribute("position",new THREE.Float32BufferAttribute(points,3));return g;
}
export function mountPlanet(root:HTMLElement,project:{name:string;path:string}):()=>void{
  let disposed=false,cleanup=()=>{};
  root.innerHTML='<div class="editor-toolbar"><button data-action="close-editor">‹ Back to Worlds</button><div class="editor-name"><strong></strong><small>SpaceNova planetary terrain</small></div>'+
    '<button class="planet-back" hidden>Return to globe</button><button class="planet-fit" hidden>Fit zone</button></div>'+
    '<div class="editor-status" role="status">Validating imported globe preview…</div>'+
    '<div class="planet-controls panel" hidden><div class="actions planet-primary">'+
    '<label>View <select class="planet-view"><option value="content">Content zones only</option><option value="all">All terrain zones</option></select></label>'+
    '<label>Content zone <select class="planet-sites" disabled><option value="">Checking local content…</option></select></label>'+
    '<label>Settlement <select class="planet-settlement" disabled><option value="">No settlement selected</option></select></label>'+
    '<button class="planet-open primary" disabled>Open selected zone</button><label class="planet-perspective-label" hidden>Perspective <select class="planet-perspective"><option value="zone">Geographic zone</option><option value="region">Regional terrain</option><option value="settlement">Settlement</option></select></label>'+
    '<label class="planet-wire-label" hidden><input class="planet-wire" type="checkbox"> Wireframe</label>'+
    '<button class="planet-retry" hidden>Retry globe detail</button></div>'+
    '<details class="planet-advanced"><summary>Advanced navigation &amp; content sources</summary><div class="actions">'+
    '<label>Face <select class="planet-face"></select></label>'+
    '<label>Column <input class="planet-x" type="number" min="0" value="0"></label><label>Row <input class="planet-y" type="number" min="0" value="0"></label>'+
    '<label>Latitude <input class="planet-lat" type="number" min="-90" max="90" step="any"></label>'+
    '<label>Longitude <input class="planet-lon" type="number" min="-180" max="180" step="any"></label><button class="planet-go">Go</button>'+
    '<button class="planet-locate">Locate settlement assets</button></div></details>'+
    '<div class="planet-layer-controls actions" hidden><label><input type="checkbox" class="planet-layer-terrain" checked> Terrain</label><label><input type="checkbox" class="planet-layer-buildings" checked> Buildings &amp; infrastructure</label><label><input type="checkbox" class="planet-layer-trees" checked> Vegetation</label><button class="planet-focus-settlement">Focus settlement</button></div><div class="planet-publication actions"><span class="planet-draft-status" role="status">Not published · player access closed under publication policy</span><button class="planet-register-draft" disabled>Register development zone</button></div><p class="planet-zone"></p><p class="planet-content muted" role="status"></p><p class="planet-info muted"></p><p class="planet-region-warnings muted" hidden></p></div>'+
    '<div class="editor-viewport"></div>';
  root.querySelector("strong")!.textContent=project.name;
  const $=<T extends HTMLElement>(selector:string)=>root.querySelector<T>(selector)!;
  const status=$<HTMLElement>(".editor-status"),panel=$<HTMLElement>(".planet-controls"),host=$<HTMLElement>(".editor-viewport");
  const face=$<HTMLSelectElement>(".planet-face"),x=$<HTMLInputElement>(".planet-x"),y=$<HTMLInputElement>(".planet-y");
  const lat=$<HTMLInputElement>(".planet-lat"),lon=$<HTMLInputElement>(".planet-lon");
  const go=$<HTMLButtonElement>(".planet-go"),open=$<HTMLButtonElement>(".planet-open"),back=$<HTMLButtonElement>(".planet-back"),fit=$<HTMLButtonElement>(".planet-fit");
  const view=$<HTMLSelectElement>(".planet-view"),zoneMenu=$<HTMLSelectElement>(".planet-sites"),settlementMenu=$<HTMLSelectElement>(".planet-settlement"),wire=$<HTMLInputElement>(".planet-wire"),wireLabel=$<HTMLElement>(".planet-wire-label"),retry=$<HTMLButtonElement>(".planet-retry");
  const zone=$<HTMLElement>(".planet-zone"),info=$<HTMLElement>(".planet-info"),contentStatus=$<HTMLElement>(".planet-content");
  const locate=$<HTMLButtonElement>(".planet-locate"),draftButton=$<HTMLButtonElement>(".planet-register-draft"),draftLabel=$<HTMLElement>(".planet-draft-status");
  const perspective=$<HTMLSelectElement>(".planet-perspective"),perspectiveLabel=$<HTMLElement>(".planet-perspective-label"),layers=$<HTMLElement>(".planet-layer-controls"),regionWarnings=$<HTMLElement>(".planet-region-warnings");
  const terrainToggle=$<HTMLInputElement>(".planet-layer-terrain"),buildingToggle=$<HTMLInputElement>(".planet-layer-buildings"),treeToggle=$<HTMLInputElement>(".planet-layer-trees"),focusSettlement=$<HTMLButtonElement>(".planet-focus-settlement");
  function say(s:string,error=false){if(!disposed){status.textContent=s;status.classList.toggle("error",error);}}
  void (async()=>{
    try{
      const data=await invoke<Preview>("planetary_preview",{project:project.path});
      if(disposed)return;
      const index=data.index,n=2**index.zone_level;
      const scene=new THREE.Scene();scene.background=new THREE.Color(0x101820);
      const camera=new THREE.PerspectiveCamera(45,1,.001,100);camera.position.set(2.5,1.3,2.5);
      const renderer=new THREE.WebGLRenderer({antialias:true});renderer.setPixelRatio(Math.min(window.devicePixelRatio||1,1.5));
      renderer.outputColorSpace=THREE.SRGBColorSpace;host.replaceChildren(renderer.domElement);
      const controls=new OrbitControls(camera,renderer.domElement);controls.enableDamping=true;controls.enablePan=false;controls.minDistance=1.08;controls.maxDistance=10;
      const mat=new THREE.MeshBasicMaterial({vertexColors:true});
      const localMat=new THREE.MeshStandardMaterial({vertexColors:true,roughness:1});
      scene.add(new THREE.HemisphereLight(0xe2ecff,0x536070,2.2));
      const sunlight=new THREE.DirectionalLight(0xffeddb,2.2);sunlight.position.set(1,2,1);scene.add(sunlight);
      const globe=new THREE.Group();scene.add(globe);
      const lineMat=new THREE.LineBasicMaterial({color:0xffcc66});
      const line=new THREE.LineLoop(new THREE.BufferGeometry(),lineMat);scene.add(line);
      const gridLevel=Math.min(index.zone_level,5);
      const gridMat=new THREE.LineBasicMaterial({color:0x94b2c5,transparent:true,opacity:.42});
      const grid=new THREE.LineSegments(gridGeometry(gridLevel),gridMat);grid.visible=false;scene.add(grid);
      let sites:ContentSite[]=[],contentZones:ContentZone[]=[],siteLoading=false;
      let draftState:DraftStatus|null=null,draftBusy=false,draftError="",draftRequest=0,draftSource="";
      const allTerrain=()=>view.value==="all";
      const siteMat=new THREE.LineBasicMaterial({color:0x56d7a0});
      const contentOverlay=new THREE.Group();scene.add(contentOverlay);
      const markerMat=new THREE.MeshBasicMaterial({color:0x56d7a0});
      const markerGeometry=new THREE.SphereGeometry(1,12,8);
      function contentAt(a:{face:Face;x:number;y:number}|null){
        return a?contentZones.find(z=>z.key===zoneKey(a,index.zone_level)):undefined;
      }
      function isContent(a:{face:Face;x:number;y:number}|null){return !!contentAt(a);}
      function allowed(a:{face:Face;x:number;y:number}|null){return !!a&&(allTerrain()||isContent(a));}
      function refreshSiteVisibility(){contentOverlay.visible=mode==="globe";}
      function clearContentOverlay(){
        for(const child of [...contentOverlay.children]){
          contentOverlay.remove(child);
          if(child instanceof THREE.LineLoop)child.geometry.dispose();
        }
      }
      function rebuildContentOverlay(){
        clearContentOverlay();
        for(const z of contentZones){
          contentOverlay.add(new THREE.LineLoop(outline(z,1.03),siteMat));
          for(const site of z.sites){
            const marker=new THREE.Mesh(markerGeometry,markerMat);
            marker.position.copy(vector(geographic(site.latitude,site.longitude))).multiplyScalar(1.031);
            marker.scale.setScalar(.002);contentOverlay.add(marker);
          }
        }
        refreshSiteVisibility();
      }
      function outline(a:{face:Face;x:number;y:number},scale:number){
        const points:THREE.Vector3[]=[];
        for(let k=0;k<16;k++)points.push(vector(zoneDirection(a.face,n,a.x,a.y,k/16,0)).multiplyScalar(scale));
        for(let k=0;k<16;k++)points.push(vector(zoneDirection(a.face,n,a.x,a.y,1,k/16)).multiplyScalar(scale));
        for(let k=0;k<16;k++)points.push(vector(zoneDirection(a.face,n,a.x,a.y,1-k/16,1)).multiplyScalar(scale));
        for(let k=0;k<16;k++)points.push(vector(zoneDirection(a.face,n,a.x,a.y,0,1-k/16)).multiplyScalar(scale));
        return new THREE.BufferGeometry().setFromPoints(points);
      }
      let local:THREE.Mesh<THREE.BufferGeometry,THREE.MeshStandardMaterial>|null=null;
      let regional:RegionalEnvironment|null=null,regionalRequest=0,regionalLoading=false,localInfo="";
      let perspectiveMode:"zone"|"region"|"settlement"="zone";
      function clearRegional(){
        regionalRequest++;regionalLoading=false;
        if(regional){scene.remove(regional.group);regional.dispose();regional=null;}
        perspectiveMode="zone";perspective.value="zone";perspective.disabled=false;layers.hidden=true;regionWarnings.hidden=true;
      }
      let mode:"globe"|"zone"="globe",zoneLoading=false,zoneRequest=0,level=0,lodLoading=false,failedLevel:number|null=null;
      let wanted=0,wantedSince=performance.now(),savedCamera=camera.position.clone();
      const observer=new ResizeObserver(resize);observer.observe(host);
      function resize(){
        if(disposed)return;
        const w=Math.max(1,host.clientWidth),h=Math.max(1,host.clientHeight);
        renderer.setSize(w,h,false);camera.aspect=w/h;camera.updateProjectionMatrix();
      }
      resize();
      function clearGlobe(){
        for(const child of [...globe.children]){globe.remove(child);(child as THREE.Mesh).geometry.dispose();}
      }
      cleanup=()=>{
        renderer.setAnimationLoop(null);observer.disconnect();controls.dispose();clearGlobe();clearRegional();
        if(local){scene.remove(local);local.geometry.dispose();local=null;}
        line.geometry.dispose();lineMat.dispose();grid.geometry.dispose();gridMat.dispose();mat.dispose();localMat.dispose();
        clearContentOverlay();siteMat.dispose();markerGeometry.dispose();markerMat.dispose();
        renderer.dispose();renderer.forceContextLoss();host.replaceChildren();
      };
      function replaceGlobe(list:FaceData[],side:number){
        if(list.length!==6||new Set(list.map(f=>f.face)).size!==6||!list.every(f=>faces.includes(f.face)&&f.samples.length===side*side))throw Error("Incomplete globe detail.");
        const meshes:THREE.Mesh[]=[];
        try{for(const f of list)meshes.push(new THREE.Mesh(globeGeometry(f.face,f.samples,side),mat));}
        catch(e){for(const mesh of meshes)mesh.geometry.dispose();throw e;}
        clearGlobe();globe.add(...meshes);
      }
      replaceGlobe(data.faces,33);
      function globeStatus(){
        say(index.zone_count.toLocaleString()+" indexed zones · L"+index.zone_level+
          " · "+index.source_tiles.toLocaleString()+" source tiles · "+(index.raw_bytes/1048576).toFixed(2)+" MiB · "+
          "Globe L"+level+(lodLoading?" (loading detail…)":"")+" · global preview capped at L"+Math.min(3,index.max_level)+
          " · elevation exaggerated 15× · "+index.datum+(index.nodata_samples?" · "+index.nodata_samples.toLocaleString()+" missing samples":""));
      }
      async function loadLod(target:number){
        lodLoading=true;retry.hidden=true;globeStatus();
        try{
          const next=await invoke<GlobeDetail>("planetary_globe",{project:project.path,revision:index.revision,level:target});
          if(disposed)return;
          if(next.revision!==index.revision||next.level!==target||next.side!==32*2**target+1)throw Error("Stale or invalid globe detail.");
          if(mode==="globe"&&wanted===target){replaceGlobe(next.faces,next.side);level=target;failedLevel=null;}
        }catch(e){if(!disposed){failedLevel=target;retry.hidden=mode!=="globe";if(mode==="globe")say("Globe detail unavailable; previous level retained. "+String(e),true);}}
        finally{lodLoading=false;if(!disposed&&mode==="globe"&&failedLevel===null)globeStatus();}
      }
      retry.onclick=()=>{failedLevel=null;retry.hidden=true;wantedSince=0;};
      face.replaceChildren(...faces.map(f=>new Option(f,f)));face.value="px";
      x.max=y.max=String(n-1);x.value=y.value=String(Math.floor(n/2));
      function selection(){
        const f=face.value as Face,i=Number(x.value),j=Number(y.value);
        if(!faces.includes(f)||!x.value||!y.value||!Number.isInteger(i)||!Number.isInteger(j)||i<0||j<0||i>=n||j>=n)return null;
        return {face:f,x:i,y:j};
      }
      function syncMenus(a:{face:Face;x:number;y:number}|null){
        const z=contentAt(a);
        zoneMenu.value=z?.key||"";
        const previous=settlementMenu.value;
        settlementMenu.replaceChildren(...(z?z.sites.map(s=>new Option(s.name+" · "+s.building_count+" buildings",s.id)):[new Option("No settlement selected","")]));
        if(z?.sites.some(s=>s.id===previous))settlementMenu.value=previous;
        zoneMenu.disabled=mode!=="globe"||contentZones.length===0;
        settlementMenu.disabled=mode!=="globe"||!z;
        renderDraft();
      }
      function rebuildMenu(){
        zoneMenu.replaceChildren(new Option(contentZones.length?"Choose a content zone…":"No content zones detected",""),
          ...contentZones.map(z=>new Option(zoneLabel(z),z.key)));
        syncMenus(selection());
      }
      function update(syncCoordinates=true){
        const a=selection();syncMenus(a);
        if(!a){zone.textContent="Enter a valid row and column (0–"+(n-1)+").";line.visible=false;open.disabled=true;return;}
        const f=a.face,i=a.x,j=a.y;
        line.geometry.dispose();line.geometry=outline(a,1.028);line.visible=mode==="globe"&&allowed(a);
        const center=angles(zoneDirection(f,n,i,j,.5,.5));
        if(syncCoordinates){lat.value=center.lat.toFixed(6);lon.value=center.lon.toFixed(6);}
        const parentLevel=Math.min(index.max_level,index.zone_level),div=2**(index.zone_level-parentLevel);
        const source=f+"/L"+parentLevel+"/"+Math.floor(i/div)+"/"+Math.floor(j/div);
        zone.textContent="Zone earth/"+f+"/L"+index.zone_level+"/"+i+"/"+j+
          " · center "+center.lat.toFixed(5)+"°, "+center.lon.toFixed(5)+"° · source tile "+source+
          (index.zone_level>index.max_level?" · virtual subdivision; no new elevation detail":"");
        info.textContent=allTerrain()?"All terrain grid L"+gridLevel+(gridLevel<index.zone_level?" (coarse display)":"")+" · Any zone can be inspected.":isContent(a)?"Content zone · Open selected zone to inspect base terrain. Buildings not imported yet.":"Terrain-only zone hidden by the content filter. Choose All terrain zones in View to inspect it.";
        open.disabled=zoneLoading||mode!=="globe"||!allowed(a);
      }
      face.onchange=x.onchange=y.onchange=()=>update();
      x.oninput=y.oninput=()=>update(false);
      view.onchange=()=>{grid.visible=mode==="globe"&&allTerrain();update(false);};
      wire.onchange=()=>{localMat.wireframe=wire.checked;if(regional)for(const mesh of regional.terrain)for(const mat of Array.isArray(mesh.material)?mesh.material:[mesh.material])if(mat instanceof THREE.MeshStandardMaterial)mat.wireframe=wire.checked;};
      function setSelection(a:{face:Face;x:number;y:number},sync=true){
        face.value=a.face;x.value=String(a.x);y.value=String(a.y);update(sync);
      }
      function focusSite(site?:ContentSite){
        if(!site||!isGlobe())return;
        const p=geographic(site.latitude,site.longitude);
        setSelection(address(p,n));settlementMenu.value=site.id;
        lat.value=String(site.latitude);lon.value=String(site.longitude);
        camera.position.copy(vector(p)).multiplyScalar(2.15);controls.target.set(0,0,0);controls.update();
      }
      zoneMenu.onchange=()=>{
        const z=contentZones.find(z=>z.key===zoneMenu.value);
        if(z)focusSite(z.sites[0]);else syncMenus(selection());
      };
      function chosenSite(){return sites.find(s=>s.id===settlementMenu.value);}
      function renderDraft(){
        const site=chosenSite();
        const applicable=site?.id==="continental_gateway";
        const current=applicable&&draftSource===site.source+"|"+site.digest;
        const state=current?draftState?.state:undefined;
        draftButton.hidden=!applicable;
        draftButton.disabled=!current||draftBusy||state!=="undeveloped";
        draftButton.textContent=state==="draft"?"Development zone registered":"Register development zone";
        const text=state==="draft"?"Under development · registered 16 × 16 km candidate footprint":state==="stale"?"Source changed · draft preserved; rebuild required":state==="undeveloped"?"Undeveloped · source package detected":draftBusy?"Checking development registry…":current&&draftError?draftError:applicable?"Development registry not verified":"Undeveloped terrain";
        draftLabel.textContent=text+" · Not published · player access closed under publication policy";
      }
      async function refreshDraft(site:ContentSite,register=false){
        const request=++draftRequest;draftBusy=true;draftState=null;draftError="";draftSource=site.source+"|"+site.digest;renderDraft();
        try{
          const state=await invoke<DraftStatus>(register?"planetary_register_draft":"planetary_draft_status",{project:project.path,revision:index.revision,source:site.source});
          if(!disposed&&request===draftRequest)draftState=state;
        }catch(e){if(!disposed&&request===draftRequest)draftError="Registry error: "+String(e);}
        finally{if(!disposed&&request===draftRequest){draftBusy=false;renderDraft();}}
      }
      draftButton.onclick=()=>{const site=chosenSite();if(site&&!draftBusy&&draftState?.state==="undeveloped")void refreshDraft(site,true);};
      settlementMenu.onchange=()=>focusSite(chosenSite());
      async function detectSite(browse:boolean){
        if(siteLoading||!isGlobe())return;
        siteLoading=true;locate.disabled=true;
        contentStatus.textContent="Checking local settlement package…";
        try{
          const next=await invoke<ContentSite|null>("planetary_gateway_site",{project:project.path,revision:index.revision,browse});
          if(disposed)return;
          if(next){
            sites=[...sites.filter(s=>s.id!==next.id),next];
            contentZones=groupContentZones(sites,index.zone_level,(lat,lon,n)=>address(geographic(lat,lon),n));
            rebuildContentOverlay();rebuildMenu();
            contentStatus.textContent=contentZones.length+" content zone"+(contentZones.length===1?"":"s")+" · "+sites.length+" settlement"+(sites.length===1?"":"s")+" · "+sites.reduce((sum,s)=>sum+s.building_count,0)+" packaged buildings · assets detected, not imported.";
            contentStatus.title=next.source+" · layout "+next.digest;
            if(isGlobe())focusSite(next);
            void refreshDraft(next);
          }else if(!sites.length){
            rebuildMenu();contentStatus.textContent="No local Gateway package detected. Locate settlement assets under Advanced navigation.";
          }else{
            contentStatus.textContent=contentZones.length+" content zone"+(contentZones.length===1?"":"s")+" · assets detected, not imported.";
          }
        }catch(e){if(!disposed){rebuildMenu();contentStatus.textContent="Could not verify settlement package: "+String(e)+(sites.length?" · previous sites retained for this session.":"");}}
        finally{siteLoading=false;if(!disposed){locate.disabled=!isGlobe();if(isGlobe())update(false);}}
      }
      locate.onclick=()=>void detectSite(true);
      go.onclick=()=>{
        if(mode!=="globe")return;
        try{
          if(!lat.value||!lon.value)throw Error("Enter latitude and longitude.");
          const p=geographic(Number(lat.value),Number(lon.value));
          setSelection(address(p,n),false);
          camera.position.copy(vector(p)).multiplyScalar(2.15);controls.target.set(0,0,0);controls.update();globeStatus();
        }catch(e){say(String(e),true);}
      };
      const isGlobe=()=>mode==="globe";
      function setMode(next:"globe"|"zone"){
        mode=next;
        const isZone=mode==="zone";
        globe.visible=!isZone;line.visible=!isZone&&allowed(selection());grid.visible=!isZone&&allTerrain();
        refreshSiteVisibility();locate.disabled=isZone||siteLoading;syncMenus(selection());
        open.hidden=isZone;back.hidden=!isZone;fit.hidden=!isZone;wireLabel.hidden=!isZone;perspectiveLabel.hidden=!isZone;
        perspective.options[1].disabled=perspective.options[2].disabled=!isContent(selection());
        if(!isZone){layers.hidden=true;regionWarnings.hidden=true;}
        retry.hidden=isZone||failedLevel===null;
        for(const el of [face,x,y,lat,lon,go,view])el.disabled=isZone;
      }
      function fitZone(){
        if(!local)return;
        const box=new THREE.Box3().setFromObject(local),center=box.getCenter(new THREE.Vector3()),size=box.getSize(new THREE.Vector3());
        const extent=Math.max(size.length(),.001),distance=extent/Math.tan(THREE.MathUtils.degToRad(camera.fov/2))*.72/Math.min(1,camera.aspect);
        controls.target.copy(center);
        camera.position.copy(center).add(new THREE.Vector3(1,.85,1).normalize().multiplyScalar(distance));
        camera.near=Math.max(.00001,extent/100000);camera.far=distance+extent*30;camera.updateProjectionMatrix();
        controls.minDistance=extent*.001;controls.maxDistance=extent*20;controls.enablePan=true;controls.update();
      }
      function setCamera(target:THREE.Vector3,offset:THREE.Vector3,near:number,far:number,min:number,max:number){
        controls.target.copy(target);camera.position.copy(target).add(offset);
        camera.near=near;camera.far=far;camera.updateProjectionMatrix();
        controls.minDistance=min;controls.maxDistance=max;controls.enablePan=true;controls.update();
      }
      function fitRegional(){
        if(perspectiveMode==="settlement"){
          setCamera(new THREE.Vector3(0,8,0),new THREE.Vector3(170,110,190),.05,40000,2,35000);
        }else{
          setCamera(new THREE.Vector3(0,0,0),new THREE.Vector3(12500,12500,12500),1,100000,2,60000);
        }
      }
      function updateLayers(){
        if(!regional)return;
        for(const mesh of regional.terrain){
          mesh.visible=terrainToggle.checked;
          for(const mat of Array.isArray(mesh.material)?mesh.material:[mesh.material])if(mat instanceof THREE.MeshStandardMaterial)mat.wireframe=wire.checked;
        }
        regional.buildings.visible=buildingToggle.checked;
        regional.trees.visible=treeToggle.checked;
      }
      terrainToggle.onchange=buildingToggle.onchange=treeToggle.onchange=updateLayers;
      function showRegional(next:"region"|"settlement"){
        if(!regional)return;
        perspectiveMode=next;perspective.value=next;
        contentStatus.textContent="Continental Gateway · 6 buildings + infrastructure loaded for local preview; source files unchanged.";
        if(local)local.visible=false;
        regional.group.visible=true;layers.hidden=false;updateLayers();fitRegional();
        info.textContent="Continental Gateway · 16 × 16 km terrain · 6 buildings + infrastructure · "+regional.treeCount.toLocaleString()+" tree impostor placements · "+regional.triangleCount.toLocaleString()+" terrain triangles · source datum "+regional.datum.toFixed(2)+" m EGM2008.";
        regionWarnings.textContent=regional.warnings.join(" | ");regionWarnings.hidden=!regional.warnings.length;
        say("Regional reconstruction · metres · "+(next==="settlement"?"settlement focus":"regional overview")+" · read-only source preview; no EQG export yet.");
      }
      async function changePerspective(next:string){
        if(isGlobe()||!local)return;
        if(next==="zone"){
          regionalRequest++;regionalLoading=false;perspective.disabled=false;
          perspectiveMode="zone";perspective.value="zone";
          if(regional)regional.group.visible=false;
          if(regional)contentStatus.textContent="Continental Gateway · regional scene available through Perspective.";
          local.visible=true;layers.hidden=true;regionWarnings.hidden=true;
          fitZone();info.textContent=localInfo;
          say("Local zone mesh · EGM2008 elevations treated as radial offsets · display only, no EQG export yet.");return;
        }
        if(next!=="region"&&next!=="settlement")return;
        if(regional){showRegional(next);return;}
        const site=contentAt(selection())?.sites.find(s=>s.id==="continental_gateway");
        if(!site||regionalLoading){perspective.value=perspectiveMode;return;}
        const request=++regionalRequest;
        regionalLoading=true;perspective.disabled=true;
        say("Reconstructing Continental Gateway from local DEM and settlement assets…");
        try{
          const environment=await buildRegional(project.path,index.revision,site.source);
          if(disposed||isGlobe()||request!==regionalRequest){environment.dispose();return;}
          regional=environment;scene.add(regional.group);showRegional(next);
        }catch(e){
          if(!disposed&&!isGlobe()&&request===regionalRequest){
            perspectiveMode="zone";perspective.value="zone";if(local)local.visible=true;
            say("Regional reconstruction failed; base zone retained. "+String(e),true);
          }
        }finally{
          if(!disposed&&request===regionalRequest){regionalLoading=false;perspective.disabled=false;}
        }
      }
      perspective.onchange=()=>void changePerspective(perspective.value);
      focusSettlement.onclick=()=>void changePerspective("settlement");
      fit.onclick=()=>{if(perspectiveMode==="zone")fitZone();else fitRegional();};
      open.onclick=async()=>{
        const a=selection();if(!a||!allowed(a)||zoneLoading||!isGlobe())return;
        const request=++zoneRequest;zoneLoading=true;open.disabled=true;
        say("Reading validated zone elevation samples…");
        try{
          const next=await invoke<ZoneDetail>("planetary_zone",{project:project.path,revision:index.revision,face:a.face,x:a.x,y:a.y});
          if(disposed||request!==zoneRequest)return;
          const current=selection();
          if(!current||current.face!==a.face||current.x!==a.x||current.y!==a.y){globeStatus();return;}
          if(next.revision!==index.revision||next.face!==a.face||next.level!==index.zone_level||next.x!==a.x||next.y!==a.y)throw Error("Stale or mismatched zone response.");
          const geometry=zoneGeometry(next);
          geometry.computeBoundingBox();
          const dimensions=geometry.boundingBox!.getSize(new THREE.Vector3());
          const min=Math.min(...next.heights_m),max=Math.max(...next.heights_m);
          savedCamera=camera.position.clone();
          local=new THREE.Mesh(geometry,localMat);scene.add(local);
          setMode("zone");fitZone();
          localInfo="Local extent "+dimensions.x.toFixed(2)+" km east–west × "+dimensions.z.toFixed(2)+" km north–south · elevations "+
            min.toFixed(1)+" to "+max.toFixed(1)+" m · 1,089 vertices · 2,048 triangles · source L"+next.source_level+
            " · "+(next.source_level<next.level?"interpolated, no added source detail · ":"")+"1:1 scale, spherical tangent frame.";
          info.textContent=localInfo;
          say("Local zone mesh · EGM2008 elevations treated as radial offsets · display only, no EQG export yet.");
          if(isContent(a))void changePerspective("settlement");
        }catch(e){if(!disposed&&request===zoneRequest){if(!isGlobe()){if(local){scene.remove(local);local.geometry.dispose();local=null;}controls.enablePan=false;controls.target.set(0,0,0);camera.position.copy(savedCamera);camera.near=.001;camera.far=100;controls.minDistance=1.08;controls.maxDistance=10;camera.updateProjectionMatrix();controls.update();setMode("globe");update();}say(String(e),true);}}
        finally{if(!disposed&&request===zoneRequest){zoneLoading=false;open.disabled=!isGlobe()||!allowed(selection());}}
      };
      back.onclick=()=>{
        zoneRequest++;zoneLoading=false;clearRegional();
        if(local){scene.remove(local);local.geometry.dispose();local=null;}
        controls.enablePan=false;controls.target.set(0,0,0);camera.position.copy(savedCamera);camera.near=.001;camera.far=100;
        controls.minDistance=1.08;controls.maxDistance=10;camera.updateProjectionMatrix();controls.update();
        setMode("globe");update();globeStatus();
        if(sites.length)contentStatus.textContent=contentZones.length+" content zone(s) · "+sites.length+" settlement(s) · assets detected, not imported.";
      };
      const ray=new THREE.Raycaster();let down:[number,number]|null=null;
      renderer.domElement.addEventListener("pointerdown",e=>{down=[e.clientX,e.clientY];});
      renderer.domElement.addEventListener("pointercancel",()=>{down=null;});
      renderer.domElement.addEventListener("pointerup",e=>{
        if(mode!=="globe"||!down||Math.hypot(e.clientX-down[0],e.clientY-down[1])>5){down=null;return;}down=null;
        const r=renderer.domElement.getBoundingClientRect();
        ray.setFromCamera(new THREE.Vector2((e.clientX-r.left)/r.width*2-1,1-(e.clientY-r.top)/r.height*2),camera);
        const hit=ray.intersectObjects(globe.children,false)[0];if(!hit)return;
        const picked=address([hit.point.x,hit.point.y,hit.point.z],n);
        if(allowed(picked))setSelection(picked);
      });
      panel.hidden=false;update();globeStatus();void detectSite(false);
      renderer.setAnimationLoop(()=>{
        controls.update();
        if(mode==="globe"){
          const target=lodForDistance(camera.position.length(),index.max_level,level);
          if(target!==wanted){wanted=target;wantedSince=performance.now();if(failedLevel!==target){failedLevel=null;retry.hidden=true;}}
          if(!lodLoading&&!zoneLoading&&wanted!==level&&failedLevel!==wanted&&performance.now()-wantedSince>180)void loadLod(wanted);
        }
        if(mode==="globe")for(const child of contentOverlay.children){
          if(child instanceof THREE.Mesh){const distance=camera.position.distanceTo(child.position);child.scale.setScalar(Math.max(.00005,distance*0.004));}
        }
        renderer.render(scene,camera);
      });
    }catch(e){cleanup();cleanup=()=>{};say(String(e),true);}
  })();
  return ()=>{disposed=true;cleanup();};
}
