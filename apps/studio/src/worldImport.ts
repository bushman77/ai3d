import { invoke } from "@tauri-apps/api/core";

type SteamGame={appid:string;name:string;install_dir:string;library:string;build_id:string|null};
type SteamScan={games:SteamGame[];libraries:string[];warnings:string[]};

const escape=(value:unknown)=>String(value??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"} as Record<string,string>)[c]);
let open=false,scanning=false,report:SteamScan|null=null,filter="",selectedIndex:number|null=null,error="";
let epoch=0;
export const worldImportOpen=()=>open;
export function openWorldImport(){open=true;}
export function closeWorldImport(){open=false;epoch++;scanning=false;report=null;filter="";selectedIndex=null;error="";}
function filteredGames(){
  return (report?.games||[]).map((game,index)=>({game,index})).filter(({game})=>[game.name,game.appid,game.install_dir].join(" ").toLowerCase().includes(filter.toLowerCase()));
}
function gameRows(){
  const rows=filteredGames();
  return rows.length?rows.map(({game,index})=>
    '<button type="button" class="steam-game-row" data-world-import-game="'+index+'" aria-pressed="'+String(index===selectedIndex)+'" '+(scanning?"disabled":"")+'><span class="steam-game-icon" aria-hidden="true">▣</span><span><strong>'+escape(game.name)+'</strong><small>Steam · App ID '+escape(game.appid)+(game.build_id?' · Build '+escape(game.build_id):"")+'</small><small class="path">'+escape(game.install_dir)+'</small></span><span class="steam-game-arrow" aria-hidden="true">›</span></button>').join("")
    :'<p class="muted">'+(report?.games.length?"No installed games match this filter.":"No verified game installations found. Try Browse Steam Library.")+'</p>';
}
function selection(){
  const game=selectedIndex===null?null:report?.games[selectedIndex];
  return game?'<section class="panel world-import-selection"><h2>Selected installation</h2><strong>'+escape(game.name)+'</strong><p class="path">'+escape(game.install_dir)+'</p><p class="muted">Steam library: '+escape(game.library)+'</p><p class="muted">Game selected. Engine detection, asset scanning and map discovery are the next development stage. No game assets have been extracted.</p></section>':"";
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
  if(input)input.oninput=()=>{
    filter=input.value;
    const rows=root.querySelector("#steam-game-list"),count=root.querySelector("#steam-game-count");
    if(rows)rows.innerHTML=gameRows();
    if(count)count.textContent=filteredGames().length+" matching installation(s)";
  };
}
export async function handleWorldImportClick(target:HTMLElement,render:()=>void):Promise<boolean>{
  const action=target.dataset.worldImportAction;
  const index=target.dataset.worldImportGame;
  if(action==="close"){closeWorldImport();render();return true;}
  if(index!==undefined){
    const n=Number(index);
    if(!scanning&&Number.isInteger(n)&&report?.games[n]){selectedIndex=n;render();}
    return true;
  }
  if(action!=="scan"&&action!=="browse")return false;
  if(scanning)return true;
  const version=++epoch;
  scanning=true;error="";render();
  try{
    const next=await invoke<SteamScan|null>(action==="scan"?"scan_steam_games":"browse_steam_library");
    if(version===epoch&&next!==null){report=next;selectedIndex=null;filter="";}
  }catch(e){if(version===epoch)error=String(e);}
  finally{if(version===epoch){scanning=false;render();}}
  return true;
}
