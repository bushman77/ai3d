import {invoke} from "@tauri-apps/api/core";
import * as THREE from "three";
import {OrbitControls} from "three/addons/controls/OrbitControls.js";
import {faces,type Face,type Vec,radius,direction,angles,address,geographic,zoneDirection,localPoint,lodForDistance,adjacentTile,type TileEdge} from "./planetaryMath";

type DraftStatus={state:"undeveloped"|"draft"|"stale";draft:{region_id:string;parent_tile:string;terrain_revision:string;source_layout_digest:string;bounds_m:number[]}|null};
type TerrainDraft={schema:string;body_id:string;terrain_revision:string;face:Face;level:number;x:number;y:number;parent_tile:string;source_level:number;status:"draft";stale:boolean};
type Index={body_id:string;revision:string;datum:string;max_level:number;zone_level:number;zone_count:number;source_tiles:number;raw_bytes:number;nodata_samples:number};
import {groupContentZones,zoneKey,zoneLabel,type ContentSite,type ContentZone} from "./planetaryContent";
import {buildRegional,type RegionalEnvironment} from "./regionalEnvironment";
import {planetaryEditorMarkup,bindPlanetaryMenus} from "./planetaryMenus";
import "./planetaryMenus.css";
import {serializeScene,encodeExport,exportFilename,type SceneFormat,type SceneScope,type ExportMetadata} from "./planetaryExport";
import {buildEqgPacket} from "./planetaryEqg";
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
  root.innerHTML=planetaryEditorMarkup();
  const menus=bindPlanetaryMenus(root);
  root.querySelector("strong")!.textContent=project.name;
  const $=<T extends HTMLElement>(selector:string)=>root.querySelector<T>(selector)!;
  const status=$<HTMLElement>(".editor-status"),panel=$<HTMLElement>(".planet-controls"),host=$<HTMLElement>(".editor-viewport");
  const context=$<HTMLElement>(".planet-context"),access=$<HTMLElement>(".planet-access-indicator"),cameraHelp=$<HTMLElement>(".planet-camera-help"),layersEmpty=$<HTMLElement>(".planet-layers-empty"),warningLink=$<HTMLButtonElement>(".planet-warning-link"),fullStatus=$<HTMLElement>(".planet-status-full");
  const face=$<HTMLSelectElement>(".planet-face"),x=$<HTMLInputElement>(".planet-x"),y=$<HTMLInputElement>(".planet-y");
  const lat=$<HTMLInputElement>(".planet-lat"),lon=$<HTMLInputElement>(".planet-lon");
  const go=$<HTMLButtonElement>(".planet-go"),open=$<HTMLButtonElement>(".planet-open"),back=$<HTMLButtonElement>(".planet-back"),fit=$<HTMLButtonElement>(".planet-fit");
  const view=$<HTMLSelectElement>(".planet-view"),zoneMenu=$<HTMLSelectElement>(".planet-sites"),settlementMenu=$<HTMLSelectElement>(".planet-settlement"),wire=$<HTMLInputElement>(".planet-wire"),wireLabel=$<HTMLElement>(".planet-wire-label"),retry=$<HTMLButtonElement>(".planet-retry");
  const zone=$<HTMLElement>(".planet-zone"),info=$<HTMLElement>(".planet-info"),contentStatus=$<HTMLElement>(".planet-content");
  const sourceImport=$<HTMLButtonElement>(".planet-source-import"),sourceStatus=$<HTMLElement>(".planet-source-status");
  const locate=$<HTMLButtonElement>(".planet-locate"),draftButton=$<HTMLButtonElement>(".planet-register-draft"),draftLabel=$<HTMLElement>(".planet-draft-status");
  const tileStatus=$<HTMLElement>(".planet-tile-status"),registerTile=$<HTMLButtonElement>(".planet-register-tile"),
    savedTiles=$<HTMLSelectElement>(".planet-terrain-drafts"),tileListStatus=$<HTMLElement>(".planet-terrain-list-status");
  const neighbourButtons=[...root.querySelectorAll<HTMLButtonElement>("[data-tile-edge]")];
  const perspective=$<HTMLSelectElement>(".planet-perspective"),perspectiveLabel=$<HTMLElement>(".planet-perspective-label"),layers=$<HTMLElement>(".planet-layer-controls"),regionWarnings=$<HTMLElement>(".planet-region-warnings");
  const terrainToggle=$<HTMLInputElement>(".planet-layer-terrain"),buildingToggle=$<HTMLInputElement>(".planet-layer-buildings"),treeToggle=$<HTMLInputElement>(".planet-layer-trees"),focusSettlement=$<HTMLButtonElement>(".planet-focus-settlement");
  const exportFormat=$<HTMLSelectElement>(".planet-export-format"),exportScope=$<HTMLSelectElement>(".planet-export-scope"),exportHelp=$<HTMLElement>(".planet-export-help"),exportSave=$<HTMLButtonElement>(".planet-export-save");
  function say(s:string,error=false){if(!disposed){status.textContent=s;status.title=s;fullStatus.textContent=s;status.classList.toggle("error",error);}}
  function layerAvailability(available:boolean){layers.hidden=!available;layersEmpty.hidden=available;focusSettlement.hidden=!available;}
  function showWarnings(warnings:string[]=[]){regionWarnings.textContent=warnings.join(" | ");regionWarnings.hidden=!warnings.length;warningLink.hidden=!warnings.length;warningLink.textContent=warnings.length+" scene warning"+(warnings.length===1?"":"s");}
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
      let sourceState:"unknown"|"legacy"|"managed"|"error"="unknown",sourceBusy=false;
      let draftState:DraftStatus|null=null,draftBusy=false,draftError="",draftRequest=0,draftSource="";
      let terrainDrafts:TerrainDraft[]=[],terrainDraftsLoaded=false,tileBusy=false,tileError="";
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
      let exportBusy=false;
      function clearRegional(){
        regionalRequest++;regionalLoading=false;
        if(regional){scene.remove(regional.group);regional.dispose();regional=null;}
        perspectiveMode="zone";perspective.value="zone";perspective.disabled=false;layerAvailability(false);showWarnings();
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
        renderDraft();renderTerrainDrafts();
      }
      function rebuildMenu(){
        zoneMenu.replaceChildren(new Option(contentZones.length?"Choose a content zone…":"No content zones detected",""),
          ...contentZones.map(z=>new Option(zoneLabel(z),z.key)));
        syncMenus(selection());
      }
      function update(syncCoordinates=true){
        const a=selection();syncMenus(a);
        if(!a){context.textContent="Planetary overview · no valid zone selected";zone.textContent="Enter a valid row and column (0–"+(n-1)+").";line.visible=false;open.disabled=true;return;}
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
        if(mode==="globe")context.textContent="Planetary overview · "+(contentAt(a)?.sites.map(s=>s.name).join(", ")||zoneKey(a,index.zone_level));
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
        setSelection(address(p,n));settlementMenu.value=site.id;renderDraft();
        lat.value=String(site.latitude);lon.value=String(site.longitude);
        camera.position.copy(vector(p)).multiplyScalar(2.15);controls.target.set(0,0,0);controls.update();
      }
      zoneMenu.onchange=()=>{
        const z=contentZones.find(z=>z.key===zoneMenu.value);
        if(z)focusSite(z.sites[0]);else syncMenus(selection());
      };
      function chosenSite(){return sites.find(s=>s.id===settlementMenu.value);}
      function renderTerrainDrafts(){
        const a=selection(),key=a?zoneKey(a,index.zone_level):"";
        const existing=terrainDrafts.find(d=>d.parent_tile===key);
        savedTiles.replaceChildren(new Option(terrainDrafts.length?"Select registered tile…":"No terrain tiles registered",""),
          ...terrainDrafts.map(d=>new Option(d.parent_tile+(d.stale?" · stale":" · draft"),d.parent_tile)));
        savedTiles.value=existing?key:"";
        savedTiles.disabled=tileBusy||zoneLoading||exportBusy||!terrainDrafts.length;
        for(const button of neighbourButtons)button.disabled=!a||zoneLoading||exportBusy||tileBusy;
        registerTile.disabled=!a||tileBusy||zoneLoading||exportBusy||!terrainDraftsLoaded||!!existing;
        registerTile.textContent=existing?"Terrain tile registered":"Register terrain tile";
        tileStatus.textContent=tileError||(!a?"Select a tile.":existing?
          (existing.stale?"Stale terrain draft · retained for review":"Registered development tile · not published"):
          terrainDraftsLoaded?"Unregistered terrain tile · "+key:"Checking terrain registry…");
        tileListStatus.textContent=terrainDraftsLoaded?
          terrainDrafts.length+" terrain tile drafts · no player access granted":"Checking saved tiles…";
      }
      async function refreshTerrainDrafts(register=false){
        const a=selection();
        if(tileBusy||(register&&(!a||!terrainDraftsLoaded||zoneLoading||exportBusy)))return;
        tileBusy=true;tileError="";renderTerrainDrafts();
        try{
          if(register&&a){
            await invoke<TerrainDraft>("planetary_register_terrain_tile",{project:project.path,revision:index.revision,
              face:a.face,x:a.x,y:a.y});
          }
          const next=await invoke<TerrainDraft[]>("planetary_terrain_tiles",{project:project.path,revision:index.revision});
          if(disposed)return;
          terrainDrafts=next;terrainDraftsLoaded=true;
          if(register&&a)say("Terrain tile registered: "+zoneKey(a,index.zone_level)+" · draft only; inspect/export before game integration.");
        }catch(e){if(!disposed){tileError="Terrain registry: "+String(e);say(tileError,true);}}
        finally{tileBusy=false;if(!disposed)renderTerrainDrafts();}
      }
      registerTile.onclick=()=>void refreshTerrainDrafts(true);
      function navigateTerrain(a:{face:Face;x:number;y:number}){
        if(zoneLoading||exportBusy||tileBusy)return;
        if(!isGlobe())back.click();
        view.value="all";grid.visible=true;setSelection(a);
        camera.position.copy(vector(zoneDirection(a.face,n,a.x,a.y,.5,.5))).multiplyScalar(2.15);
        controls.target.set(0,0,0);controls.update();
        say("Selected "+zoneKey(a,index.zone_level)+" · Open selected zone to inspect terrain.");
      }
      for(const button of neighbourButtons)button.onclick=()=>{
        const a=selection();if(a)navigateTerrain(adjacentTile(a,n,button.dataset.tileEdge as TileEdge));
      };
      savedTiles.onchange=()=>{
        const d=terrainDrafts.find(d=>d.parent_tile===savedTiles.value);
        if(d&&d.level===index.zone_level)navigateTerrain(d);
        else if(d)say("Saved tile uses a different segmentation level; reopen its original world revision.",true);
      };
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
        access.textContent=state==="draft"?"Under development · not published":state==="stale"?"Draft stale · not published":"Not published";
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
            rebuildMenu();contentStatus.textContent="No local Gateway package detected. Use Sources → Locate settlement assets to select the original AI3D game pack.";
          }else{
            contentStatus.textContent=contentZones.length+" content zone"+(contentZones.length===1?"":"s")+" · assets detected, not imported.";
          }
        }catch(e){if(!disposed){rebuildMenu();contentStatus.textContent="Could not verify settlement package: "+String(e)+(sites.length?" · previous sites retained for this session.":"");say(contentStatus.textContent,true);}}
        finally{siteLoading=false;if(!disposed){locate.disabled=!isGlobe();if(isGlobe())update(false);}}
      }
      function syncSourceImport(){
        sourceImport.disabled=sourceBusy||sourceState!=="legacy"||!isGlobe();
        sourceImport.textContent=sourceState==="managed"?"Regional sources managed by AI3D":"Import regional sources into AI3D";
      }
      async function checkSources(importNow=false){
        if(sourceBusy||importNow&&(!isGlobe()||sourceState!=="legacy"))return;
        sourceBusy=true;syncSourceImport();
        sourceStatus.textContent=importNow?"Copying and verifying regional sources…":"Checking regional sources…";
        if(importNow)say("Importing regional source data into AI3D…");
        try{
          const result=await invoke<{state:"legacy"|"managed";files:number;bytes:number}>(importNow?"planetary_import_regional_sources":"planetary_regional_sources_status",{project:project.path,revision:index.revision});
          if(disposed)return;
          sourceState=result.state;
          sourceStatus.textContent=result.state==="managed"?"AI3D-managed · "+result.files+" verified files · "+(result.bytes/1048576).toFixed(2)+" MiB":"Legacy preview · regional data still read from SunRacer.";
          if(importNow){
            say("Regional sources imported into AI3D. Open Continental Gateway to verify the independent scene.");
            void detectSite(false);
          }
        }catch(e){
          if(!disposed){
            sourceState=importNow?"legacy":"error";
            sourceStatus.textContent="Regional source error: "+String(e);
            say(sourceStatus.textContent,true);
          }
        }finally{sourceBusy=false;if(!disposed)syncSourceImport();}
      }
      sourceImport.onclick=()=>void checkSources(true);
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
        menus.close();mode=next;
        const isZone=mode==="zone";
        globe.visible=!isZone;line.visible=!isZone&&allowed(selection());grid.visible=!isZone&&allTerrain();
        refreshSiteVisibility();locate.disabled=isZone||siteLoading;syncMenus(selection());syncSourceImport();
        open.hidden=isZone;back.hidden=!isZone;fit.hidden=!isZone;wireLabel.hidden=!isZone;perspectiveLabel.hidden=!isZone;
        perspective.options[1].disabled=perspective.options[2].disabled=!isContent(selection());
        if(!isZone){layerAvailability(false);showWarnings();}
        syncExport();
        cameraHelp.textContent=isZone?"Drag to orbit · right-drag to pan · scroll to zoom.":"Drag to orbit · scroll to zoom.";
        if(isZone)context.textContent="Geographic zone · "+(chosenSite()?.name||zoneKey(selection()!,index.zone_level));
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
        regional.group.visible=true;layerAvailability(true);updateLayers();fitRegional();syncExport();
        context.textContent="Continental Gateway · "+(next==="settlement"?"Settlement":"Regional terrain");
        info.textContent="Continental Gateway · 16 × 16 km terrain · 6 buildings + infrastructure · "+regional.treeCount.toLocaleString()+" tree impostor placements · "+regional.triangleCount.toLocaleString()+" terrain triangles · source datum "+regional.datum.toFixed(2)+" m EGM2008.";
        showWarnings(regional.warnings);
        say("Regional reconstruction · metres · "+(next==="settlement"?"settlement focus":"regional overview")+" · read-only source preview; Export → EQG available.");
      }
      async function changePerspective(next:string){
        if(isGlobe()||!local||exportBusy)return;
        if(next==="zone"){
          regionalRequest++;regionalLoading=false;perspective.disabled=false;
          perspectiveMode="zone";perspective.value="zone";
          if(regional)regional.group.visible=false;
          if(regional)contentStatus.textContent="Continental Gateway · regional scene available through Perspective.";
          local.visible=true;layerAvailability(false);showWarnings();
          context.textContent="Geographic zone · "+(chosenSite()?.name||zoneKey(selection()!,index.zone_level));
          fitZone();info.textContent=localInfo;syncExport();
          say("Local zone mesh · EGM2008 elevations treated as radial offsets · static terrain preview; Export → EQG available.");return;
        }
        if(next!=="region"&&next!=="settlement")return;
        if(regional){showRegional(next);return;}
        const site=contentAt(selection())?.sites.find(s=>s.id==="continental_gateway");
        if(!site||regionalLoading){perspective.value=perspectiveMode;return;}
        const request=++regionalRequest;
        regionalLoading=true;perspective.disabled=true;syncExport();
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
          if(!disposed&&request===regionalRequest){regionalLoading=false;perspective.disabled=false;syncExport();}
        }
      }
      function syncExport(){
        const available=mode==="zone"&&!!local&&!regionalLoading;
        const detailed=available&&perspectiveMode!=="zone"&&!!regional;
        exportFormat.disabled=exportBusy;
        exportScope.disabled=exportBusy||!detailed;
        const previouslyTerrainOnly=exportScope.options[0].disabled;
        exportScope.options[0].disabled=exportScope.options[1].disabled=!detailed;
        if(!detailed)exportScope.value="terrain";else if(previouslyTerrainOnly)exportScope.value="complete";
        exportSave.disabled=!available||exportBusy;
        exportSave.textContent=exportBusy?"Exporting…":"Export as "+exportFormat.value.toUpperCase()+"…";
        exportHelp.textContent=!available?"Open a zone and finish loading its geometry first.":(detailed?"16 × 16 km reconstructed region; camera zoom does not crop the export.":"Geographic tile terrain only; converted from kilometres to metres.")+
          (exportFormat.value==="eqg"?" Native EQG: diffuse PNGs, static Z-up metre geometry, no gameplay collision validation.":(exportFormat.value==="obj"||exportFormat.value==="stl")?" Geometry only; textures, materials and metadata are omitted.":" Embedded textures, materials and scene metadata; static geometry only.");
        back.disabled=exportBusy;
        if(mode==="zone")perspective.disabled=exportBusy||regionalLoading;
        renderTerrainDrafts();
      }
      exportFormat.onchange=exportScope.onchange=syncExport;
      exportSave.onclick=async()=>{
        const a=selection();if(!a||!local||mode!=="zone"||regionalLoading||exportBusy)return;
        const format=exportFormat.value as SceneFormat;
        if(!["glb","gltf","obj","stl","eqg"].includes(format))return;
        const detail=perspectiveMode!=="zone"?regional:null;
        const scope:SceneScope=detail?exportScope.value as SceneScope:"terrain";
        if(!["complete","visible","terrain"].includes(scope))return;
        let roots:THREE.Object3D[]=[];
        if(detail){
          if(scope!=="visible"||terrainToggle.checked)roots.push(...detail.terrain);
          if(scope!=="terrain"){
            if(scope==="complete"||buildingToggle.checked)roots.push(detail.buildings);
            if(scope==="complete"||treeToggle.checked)roots.push(detail.trees);
          }
        }else roots=[local];
        if(!roots.length){say("Export: no visible layers selected.",true);return;}
        const key=zoneKey(a,index.zone_level);
        const center=angles(zoneDirection(a.face,n,a.x,a.y,.5,.5));
        const metadata:ExportMetadata={
          world:index.body_id,parent_tile:key,terrain_revision:index.revision,units:"metres",scope,
          frame:detail?"local-east-up-south":"spherical-east-up-south-tangent",
          anchor_latitude:detail?45:center.lat,anchor_longitude:detail?-110:center.lon,
          vertical_datum:index.datum,source_note:detail?"Copernicus-derived regional preview; staged settlement GLBs, optional WorldCover and Poly Haven assets.":"ETOPO-derived spherical preview; EGM2008 heights treated as radial offsets.",
          warnings:detail?[...detail.warnings]:[],
          ...(detail?{region:"sol:surface:earth:arrival_site",datum_m:detail.datum}:{}),
        };
        const filename=exportFilename(detail?"continental_gateway":key,scope,format);
        exportBusy=true;syncExport();menus.close();say("Preparing "+format.toUpperCase()+" static scene export…");
        try{
          const result=format==="eqg"?await buildEqgPacket(roots,detail?1:1000):await serializeScene(roots,detail?1:1000,metadata,format);
          if(disposed)return;
          say("Choose where to save "+filename+"…"+(format==="eqg"?" Native compilation and archive checks follow.":""));
          const saved=await invoke<{path:string;bytes:number}|null>("planetary_save_export",{project:project.path,revision:index.revision,format,filename,payload:encodeExport(result.bytes)});
          if(disposed)return;
          say(saved?"Exported "+saved.path+" · "+(saved.bytes/1048576).toFixed(2)+" MiB · "+result.triangles.toLocaleString()+" triangles"+(format==="eqg"?" · PFS round-trip verified":"")+" · not published.":"Export cancelled; no file written.");
        }catch(e){if(!disposed)say("Export failed: "+String(e),true);}
        finally{exportBusy=false;if(!disposed)syncExport();}
      };
      perspective.onchange=()=>void changePerspective(perspective.value);
      focusSettlement.onclick=()=>void changePerspective("settlement");
      fit.onclick=()=>{if(perspectiveMode==="zone")fitZone();else fitRegional();};
      open.onclick=async()=>{
        const a=selection();if(!a||!allowed(a)||zoneLoading||!isGlobe())return;
        const request=++zoneRequest;zoneLoading=true;open.disabled=true;renderTerrainDrafts();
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
          say("Local zone mesh · EGM2008 elevations treated as radial offsets · static terrain preview; Export → EQG available.");
          if(isContent(a))void changePerspective("settlement");
        }catch(e){if(!disposed&&request===zoneRequest){if(!isGlobe()){if(local){scene.remove(local);local.geometry.dispose();local=null;}controls.enablePan=false;controls.target.set(0,0,0);camera.position.copy(savedCamera);camera.near=.001;camera.far=100;controls.minDistance=1.08;controls.maxDistance=10;camera.updateProjectionMatrix();controls.update();setMode("globe");update();}say(String(e),true);}}
        finally{if(!disposed&&request===zoneRequest){zoneLoading=false;open.disabled=!isGlobe()||!allowed(selection());renderTerrainDrafts();}}
      };
      back.onclick=()=>{
        if(exportBusy)return;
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
      panel.hidden=false;update();syncExport();globeStatus();void detectSite(false);void checkSources();void refreshTerrainDrafts();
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
  return ()=>{disposed=true;menus.dispose();cleanup();};
}
