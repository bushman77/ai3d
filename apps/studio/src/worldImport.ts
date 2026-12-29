import { invoke } from "@tauri-apps/api/core";

type SteamGame={appid:string;name:string;install_dir:string;library:string;build_id:string|null};
type SteamScan={games:SteamGame[];libraries:string[];warnings:string[]};
type ContainerFolder={path:string;pak:number;utoc:number;ucas:number;bytes:number};
type AssetScan={engine:string;profile:string|null;folders:ContainerFolder[];warnings:string[]};
type MapScan={maps:string[];diagnostics:string;mounted_containers:number|null};

const escape=(value:unknown)=>String(value??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"} as Record<string,string>)[c]);
let open=false,scanning=false,report:SteamScan|null=null,filter="",selectedIndex:number|null=null,error="";
let epoch=0;
let assets:AssetScan|null=null,folderIndex:number|null=null,maps:MapScan|null=null,mapFilter="",mapLimit=100,selectedMap:string|null=null,adapterMessage="",operation="";
function resetAssets(){assets=null;folderIndex=null;maps=null;mapFilter="";mapLimit=100;selectedMap=null;adapterMessage="";operation="";}
export const worldImportOpen=()=>open;
export function openWorldImport(){open=true;}
export function closeWorldImport(){open=false;epoch++;scanning=false;report=null;filter="";selectedIndex=null;error="";resetAssets();}
function filteredGames(){
  return (report?.games||[]).map((game,index)=>({game,index})).filter(({game})=>[game.name,game.appid,game.install_dir].join(" ").toLowerCase().includes(filter.toLowerCase()));
}
function gameRows(){
  const rows=filteredGames();
  return rows.length?rows.map(({game,index})=>
    '<button type="button" class="steam-game-row" data-world-import-game="'+index+'" aria-pressed="'+String(index===selectedIndex)+'" '+(scanning?"disabled":"")+'><span class="steam-game-icon" aria-hidden="true">▣</span><span><strong>'+escape(game.name)+'</strong><small>Steam · App ID '+escape(game.appid)+(game.build_id?' · Build '+escape(game.build_id):"")+'</small><small class="path">'+escape(game.install_dir)+'</small></span><span class="steam-game-arrow" aria-hidden="true">›</span></button>').join("")
    :'<p class="muted">'+(report?.games.length?"No installed games match this filter.":"No verified game installations found. Try Browse Steam Library.")+'</p>';
}
function filteredMaps(){return (maps?.maps||[]).filter(p=>p.toLowerCase().includes(mapFilter.trim().toLowerCase()));}
function mapRows(){
  const filtered=filteredMaps();
  return filtered.slice(0,mapLimit).map(path=>'<button class="steam-game-row" data-world-import-map="'+escape(path)+'" aria-pressed="'+String(selectedMap===path)+'" '+(scanning?"disabled":"")+'><span aria-hidden="true">▧</span><span><strong>'+escape(path.split("/").pop())+'</strong><small class="path">'+escape(path)+'</small></span><span>›</span></button>').join("")+(filtered.length>mapLimit?'<button data-world-import-action="more-maps">Show 100 more</button>':"");
}
function mapPanel(){
  if(!maps)return "";
  return '<section class="panel"><h2>Mounted map packages</h2><p>'+maps.maps.length+' actual .umap paths'+(maps.mounted_containers===null?"":" · "+maps.mounted_containers+" mounted containers")+'. These are package candidates, not confirmed complete playable worlds.</p><input id="world-map-filter" aria-label="Filter map packages" placeholder="Filter by map name or package path…" value="'+escape(mapFilter)+'"><p id="world-map-count" class="muted">'+filteredMaps().length+' matching packages</p><div id="world-map-list" class="steam-game-list">'+mapRows()+'</div><details><summary>Index diagnostics</summary><pre class="path" style="white-space:pre-wrap">'+escape(maps.diagnostics)+'</pre></details>'+(selectedMap?'<div class="world-import-selection"><h3>Selected map candidate</h3><p class="path">'+escape(selectedMap)+'</p><p class="muted">Next: inspect world dependencies before reconstruction. No geometry has been imported.</p></div>':"")+'</section>';
}
function selection(){
  const game=selectedIndex===null?null:report?.games[selectedIndex];
  if(!game)return "";
  return '<section class="panel world-import-selection"><h2>Step 2 · Scan game assets</h2><strong>'+escape(game.name)+'</strong><p class="path">'+escape(game.install_dir)+'</p><p class="muted">Steam library: '+escape(game.library)+'</p><button class="primary" data-world-import-action="assets" '+(scanning?"disabled":"")+'>'+(operation==="assets"?"Scanning game assets…":"Scan Game Assets")+'</button>'+
    (assets?'<h3>'+escape(assets.engine)+'</h3><p>Adapter profile: '+escape(assets.profile||"No verified compatible profile")+'</p><h3>Detected container folders</h3>'+assets.folders.map((folder,i)=>'<button class="steam-game-row" data-world-import-folder="'+i+'" aria-pressed="'+String(folderIndex===i)+'" '+(scanning?"disabled":"")+'><span>▣</span><span><strong class="path">'+escape(folder.path)+'</strong><small>'+folder.pak+' PAK · '+folder.utoc+' UTOC · '+folder.ucas+' UCAS · '+(folder.bytes/1073741824).toFixed(2)+' GiB</small></span><span>›</span></button>').join("")+(assets.folders.length?"":'<p class="muted">No cooked Unreal container folders detected.</p>')+assets.warnings.map(w=>'<p class="muted">'+escape(w)+'</p>').join("")+
    (assets.profile&&folderIndex!==null?'<h3>Step 3 · Discover maps</h3><p class="muted">Index readable mounted packages using the existing Unreal adapter. Only inspect assets you have permission to use.</p><div class="actions"><button class="primary" data-world-import-action="maps" '+(scanning?"disabled":"")+'>'+(operation==="maps"?"Indexing maps…":"Discover Maps")+'</button><button data-world-import-action="prepare" '+(scanning?"disabled":"")+'>'+(operation==="prepare"?"Building adapter…":"Prepare Unreal Adapter")+'</button></div>':''):'')+
    (adapterMessage?'<p role="status">'+escape(adapterMessage)+'</p>':"")+'</section>'+mapPanel();
}
export function renderWorldImport(){
  return '<div class="section-head"><h1>Import World</h1><button data-world-import-action="close">Back to Worlds</button></div><p class="lead">Step 1 · Find a game installation</p>'+
    '<section class="panel world-import-source"><h2>Game source</h2><p>Discover local Steam installations and registered libraries. Only local installation metadata is read.</p><div class="actions"><button class="primary" data-world-import-action="scan" '+(scanning?"disabled":"")+'>'+ (scanning?"Scanning Steam…":"Scan Steam Games")+'</button><button data-world-import-action="browse" '+(scanning?"disabled":"")+'>Browse Steam Library</button></div>'+
    (error?'<p class="notice error" role="alert">'+escape(error)+'</p>':"")+
    (report?'<p role="status">'+report.games.length+' game installation(s) · '+report.libraries.length+' Steam library location(s)</p><details><summary>Scanned libraries'+(report.warnings.length?' · '+report.warnings.length+' warning(s)':"")+'</summary>'+report.libraries.map(path=>'<p class="path">'+escape(path)+'</p>').join("")+report.warnings.map(w=>'<p class="muted">'+escape(w)+'</p>').join("")+'</details>': '<p class="muted">'+(scanning?"Reading local Steam manifests…":"Press Scan Steam Games to find your installed games.")+'</p>')+'</section>'+
    (report?'<section class="panel"><h2>Installed games</h2><input id="steam-game-filter" aria-label="Filter installed games" placeholder="Filter games…" value="'+escape(filter)+'"><p id="steam-game-count" class="muted">'+filteredGames().length+' matching installation(s)</p><div id="steam-game-list" class="steam-game-list">'+gameRows()+'</div></section>':"")+selection();
}
export function bindWorldImport(root:HTMLElement){
  const input=root.querySelector<HTMLInputElement>("#steam-game-filter");
  const mapInput=root.querySelector<HTMLInputElement>("#world-map-filter");
  if(mapInput)mapInput.oninput=()=>{mapFilter=mapInput.value;mapLimit=100;const list=root.querySelector("#world-map-list"),count=root.querySelector("#world-map-count");if(list)list.innerHTML=mapRows();if(count)count.textContent=filteredMaps().length+" matching packages";};
  if(input)input.oninput=()=>{
    filter=input.value;
    const rows=root.querySelector("#steam-game-list"),count=root.querySelector("#steam-game-count");
    if(rows)rows.innerHTML=gameRows();
    if(count)count.textContent=filteredGames().length+" matching installation(s)";
  };
}
export async function handleWorldImportClick(target:HTMLElement,render:()=>void,repository:string):Promise<boolean>{
  const action=target.dataset.worldImportAction;
  const index=target.dataset.worldImportGame;
  if(action==="close"){closeWorldImport();render();return true;}
  if(target.dataset.worldImportMap!==undefined){if(!scanning&&maps?.maps.includes(target.dataset.worldImportMap)){selectedMap=target.dataset.worldImportMap;render();}return true;}
  if(target.dataset.worldImportFolder!==undefined){const i=Number(target.dataset.worldImportFolder);if(!scanning&&assets?.folders[i]){folderIndex=i;maps=null;selectedMap=null;mapFilter="";mapLimit=100;render();}return true;}
  if(action==="more-maps"){mapLimit+=100;render();return true;}
  if(index!==undefined){
    const n=Number(index);
    if(!scanning&&Number.isInteger(n)&&report?.games[n]){selectedIndex=n;resetAssets();error="";render();document.querySelector(".world-import-selection")?.scrollIntoView({block:"start"});}
    return true;
  }
  if(action==="assets"||action==="maps"||action==="prepare"){
    const game=selectedIndex===null?null:report?.games[selectedIndex];
    if(scanning||!game)return true;
    const folder=folderIndex===null?null:assets?.folders[folderIndex];
    if(action==="maps"&&(!folder||!assets?.profile))return true;
    if(action==="maps"&&!window.confirm("Confirm you have authorization to inspect the selected game assets. This only indexes readable map packages; no geometry is extracted."))return true;
    if(action==="prepare"&&!window.confirm("Build the Unreal adapter using the local .NET SDK? Package restore may require internet access."))return true;
    const version=++epoch;
    const source={library:game.library,appid:game.appid,installation:game.install_dir};
    scanning=true;operation=action;error="";adapterMessage="";
    if(action==="assets"){assets=null;folderIndex=null;maps=null;selectedMap=null;}
    if(action==="maps"){maps=null;selectedMap=null;mapFilter="";mapLimit=100;}
    render();
    try{
      if(action==="assets"){const result=await invoke<AssetScan>("scan_game_assets",source);if(version===epoch){assets=result;folderIndex=result.folders.length===1?0:null;}}
      else if(action==="prepare"){const result=await invoke<string>("prepare_unreal_adapter",{repository});if(version===epoch)adapterMessage=result;}
      else {const result=await invoke<MapScan>("scan_game_maps",{repository,...source,container:folder!.path,confirmed:true});if(version===epoch)maps=result;}
    }catch(e){if(version===epoch)error=String(e);}
    finally{if(version===epoch){scanning=false;operation="";render();document.querySelector(action==="maps"&&maps?"#world-map-filter":".world-import-selection")?.scrollIntoView({block:"start"});}}
    return true;
  }
  if(action!=="scan"&&action!=="browse")return false;
  if(scanning)return true;
  const version=++epoch;
  scanning=true;error="";render();
  try{
    const next=await invoke<SteamScan|null>(action==="scan"?"scan_steam_games":"browse_steam_library");
    if(version===epoch&&next!==null){report=next;selectedIndex=null;filter="";resetAssets();}
  }catch(e){if(version===epoch)error=String(e);}
  finally{if(version===epoch){scanning=false;render();}}
  return true;
}
