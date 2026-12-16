// World editor presentation only. Native commands, selection and rendering
// remain in planetaryWorld.ts; menus preserve the existing control classes.

const menu=(id:string,label:string,body:string)=>
  '<div class="planet-menu"><button type="button" class="planet-menu-trigger" aria-expanded="false" aria-controls="planet-menu-'+id+'">'+label+' <span aria-hidden="true">▾</span></button>'+
  '<div class="planet-menu-popover" id="planet-menu-'+id+'" hidden>'+body+'</div></div>';
const field=(label:string,control:string)=>'<label class="planet-menu-field"><span>'+label+'</span>'+control+'</label>';
export function planetaryEditorMarkup(){
  return '<div class="editor-toolbar planet-toolbar"><button data-action="close-editor">‹ Back to Worlds</button>'+
    '<div class="editor-name"><strong></strong><small class="planet-context">Planetary overview</small></div>'+
    '<button class="planet-open primary" disabled>Open selected zone</button><button class="planet-back" hidden>Return to globe</button></div>'+
    '<nav class="planet-controls planet-menubar" aria-label="World editor controls" hidden>'+
    menu("world","World",
      '<h3>World navigation</h3>'+
      field("Show",'<select class="planet-view"><option value="content">Content zones only</option><option value="all">All terrain zones</option></select>')+
      field("Content zone",'<select class="planet-sites" disabled><option value="">Checking local content…</option></select>')+
      field("Settlement",'<select class="planet-settlement" disabled><option value="">No settlement selected</option></select>')+
      '<p class="planet-menu-help">Choose a developed location or any terrain tile. Open the selection to inspect its elevation.</p>'+
      '<h3>Adjacent tiles</h3><div class="planet-neighbour-grid"><button type="button" data-tile-edge="up" aria-label="Previous row">↑ Row</button><button type="button" data-tile-edge="left" aria-label="Previous column">← Column</button><button type="button" data-tile-edge="right" aria-label="Next column">Column →</button><button type="button" data-tile-edge="down" aria-label="Next row">Row ↓</button></div>'+
      '<p class="planet-menu-help">Directions follow the current cube face; edges connect to neighbouring faces.</p>'+
      field("Saved terrain tiles",'<select class="planet-terrain-drafts"><option value="">No terrain tiles registered</option></select>')+
      '<p class="planet-terrain-list-status planet-menu-help" role="status"></p>')+
    menu("view","View",
      '<h3>Camera &amp; perspective</h3>'+
      '<label class="planet-menu-field planet-perspective-label" hidden><span>Perspective</span><select class="planet-perspective"><option value="zone">Geographic zone</option><option value="region">Regional terrain</option><option value="settlement">Settlement</option></select></label>'+
      '<label class="planet-menu-check planet-wire-label" hidden><input class="planet-wire" type="checkbox"> Wireframe</label>'+
      '<button class="planet-fit" hidden>Fit view</button><button class="planet-focus-settlement" hidden>Focus settlement</button>'+
      '<button class="planet-retry" hidden>Retry globe detail</button><p class="planet-camera-help planet-menu-help">Drag to orbit · scroll to zoom.</p>')+
    menu("layers","Layers",
      '<h3>Environmental layers</h3><p class="planet-layers-empty planet-menu-help">Open regional terrain or a settlement to manage its layers.</p>'+
      '<div class="planet-layer-controls" hidden><label class="planet-menu-check"><input type="checkbox" class="planet-layer-terrain" checked> Terrain</label>'+
      '<label class="planet-menu-check"><input type="checkbox" class="planet-layer-buildings" checked> Buildings &amp; infrastructure</label>'+
      '<label class="planet-menu-check"><input type="checkbox" class="planet-layer-trees" checked> Vegetation</label></div>')+
    menu("zone","Zone",
      '<h3>Development &amp; publication</h3><p class="planet-draft-status" role="status">Not published</p>'+
      '<button class="planet-register-draft" disabled>Register development zone</button>'+
      '<div class="planet-menu-divider"></div><h3>Terrain tile</h3><p class="planet-tile-status" role="status">Select a tile.</p><button class="planet-register-tile" disabled>Register terrain tile</button>'+
      '<div class="planet-menu-divider"></div><p class="planet-menu-help">Compile → Validate → Publish</p>'+
      '<p class="planet-menu-help">Export → EQG creates a structurally checked static archive. Release validation and publishing are not available yet. Editor previews do not grant player access.</p>')+
    menu("export","Export",
      '<h3>Export world geometry</h3>'+
      field("Format",'<select class="planet-export-format"><option value="glb">GLB — binary glTF</option><option value="gltf">glTF — embedded JSON</option><option value="obj">OBJ — Wavefront geometry</option><option value="stl">STL — binary mesh</option><option value="eqg">EQG — native static zone archive</option></select>')+
      field("Scope",'<select class="planet-export-scope"><option value="complete">Complete scene</option><option value="visible">Visible layers</option><option value="terrain">Terrain only</option></select>')+
      '<p class="planet-export-help planet-menu-help">Open a zone to export its geometry.</p>'+
      '<button class="planet-export-save" disabled>Export as GLB…</button>'+
      '<div class="planet-menu-divider"></div><p class="planet-menu-help">Static exports, including EQG, do not publish or authorize a playable zone. Export third-party assets only as permitted by their licenses.</p>')+
    menu("sources","Sources",
      '<h3>Geographic navigation</h3>'+field("Face",'<select class="planet-face"></select>')+
      '<div class="planet-coordinate-pair">'+field("Column",'<input class="planet-x" type="number" min="0" value="0">')+field("Row",'<input class="planet-y" type="number" min="0" value="0">')+'</div>'+
      '<div class="planet-coordinate-pair">'+field("Latitude",'<input class="planet-lat" type="number" min="-90" max="90" step="any">')+field("Longitude",'<input class="planet-lon" type="number" min="-180" max="180" step="any">')+'</div>'+
      '<button class="planet-go">Go to coordinates</button><div class="planet-menu-divider"></div><h3>Local content</h3><button class="planet-locate">Locate settlement assets</button><div class="planet-menu-divider"></div><h3>Regional source ownership</h3><p class="planet-source-status planet-menu-help" role="status">Checking regional sources…</p><button class="planet-source-import" disabled>Import regional sources into AI3D</button><p class="planet-menu-help">Copies and verifies the existing regional data without changing SpaceNova. Reopen the settlement after import.</p>')+
    menu("info","Info",
      '<h3>Scene information</h3><p class="planet-status-full muted">Validating imported globe preview…</p><p class="planet-zone"></p><p class="planet-content muted" role="status"></p><p class="planet-info muted"></p>'+
      '<p class="planet-region-warnings muted" hidden></p><div class="planet-menu-divider"></div>'+
      '<p class="planet-menu-help">Globe colors represent elevation, not land cover or water classification.</p>')+
    '<div class="planet-menubar-spacer"></div><span class="planet-access-indicator" title="Local authoring status only; live server status is not checked.">Not published</span>'+
    '</nav><div class="editor-viewport"></div>'+
    '<div class="planet-statusbar"><div class="editor-status" role="status">Validating imported globe preview…</div><button class="planet-warning-link" hidden>Scene warnings</button></div>';
}

// These are disclosure popovers with ordinary form controls, not ARIA
// command menus: native keyboard behavior for selects/inputs is retained.
export function bindPlanetaryMenus(root:HTMLElement){
  const bar=root.querySelector<HTMLElement>(".planet-menubar")!;
  const menus=[...bar.querySelectorAll<HTMLElement>(".planet-menu")];
  let active:HTMLElement|null=null;
  function trigger(menu:HTMLElement){return menu.querySelector<HTMLButtonElement>(".planet-menu-trigger")!;}
  function popup(menu:HTMLElement){return menu.querySelector<HTMLElement>(".planet-menu-popover")!;}
  function close(restoreFocus=false){
    if(!active)return;
    const previous=active;active=null;
    popup(previous).hidden=true;trigger(previous).setAttribute("aria-expanded","false");
    if(restoreFocus)trigger(previous).focus();
  }
  function position(){
    if(!active)return;
    const p=popup(active);
    p.style.left="0px";
    const bounds=root.getBoundingClientRect();
    p.style.maxWidth=Math.max(120,bounds.width-16)+"px";
    const b=p.getBoundingClientRect();
    const shift=Math.min(0,bounds.right-b.right-8);
    p.style.left=Math.max(bounds.left-b.left+8,shift)+"px";
    p.style.maxHeight=Math.max(80,bounds.bottom-b.top-12)+"px";
  }
  function show(menu:HTMLElement){
    close();active=menu;popup(menu).hidden=false;trigger(menu).setAttribute("aria-expanded","true");position();
  }
  const controller=new AbortController(),options={signal:controller.signal};
  for(const menu of menus){
    trigger(menu).addEventListener("click",()=>{if(active===menu)close();else show(menu);},options);
    popup(menu).addEventListener("click",event=>{
      const target=event.target;
      if(target instanceof Element&&target.closest("button:not(:disabled)"))close(true);
    },options);
  }
  document.addEventListener("pointerdown",event=>{
    if(active&&event.target instanceof Node&&!active.contains(event.target))close();
  },options);
  document.addEventListener("focusin",event=>{
    if(active&&event.target instanceof Node&&!active.contains(event.target))close();
  },options);
  document.addEventListener("keydown",event=>{
    if(event.key==="Escape"&&active&&!event.defaultPrevented){event.preventDefault();close(true);}
  },options);
  window.addEventListener("resize",position,options);
  root.querySelector<HTMLButtonElement>(".planet-warning-link")!.addEventListener("click",()=>{
    const info=menus.find(m=>popup(m).id==="planet-menu-info");
    if(info){show(info);trigger(info).focus();}
  },options);
  return {close,dispose:()=>{close();controller.abort();}};
}
