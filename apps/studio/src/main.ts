import { invoke } from "@tauri-apps/api/core";
import "./style.css";
import { testCompute } from "./computeSettings";
import { openInference, saveInference } from "./inferenceSettings";
import { requestPackageInstall, cancelPackageInstall, confirmPackageInstall, recordEntryToggle, saveInstallLocation, openDependencies, setDependencyFilter, setDependencyScope, recordDependencyToggle, configureDependency, findRuntimeRelease, closeRuntimeRelease } from "./dependencySettings";
import { openModelHub, renderModelHub, handleHubClick, handleHubChange, handleHubForm } from "./modelHub";
import { type Performance, defaultPerformance, initializeHardware, openSystemSettings, refreshHardware, selectSettingsSection, renderSystemSettings, parsePerformance } from "./systemSettings";

type Settings = { repository: string; last_project: string | null; performance: Performance };
type Project = { name: string; kind: string; detail: string; path: string; evidence: string; modified: number; has_preview:boolean; viewer_available:boolean };
type Runtime = { name: string; location: string | null; detail: string };
type Inventory = { projects: Project[]; runtimes: Runtime[]; warnings: string[] };
type Page = "Home" | "Projects" | "Characters" | "Architecture" | "Worlds" | "Asset library" | "Exports" | "Model Hub" | "Job manager" | "Settings";
const navigation: [Page,string][] = [
  ["Home","⌂"],["Projects","▤"],["Characters","♙"],["Architecture","▥"],["Worlds","◎"],
  ["Asset library","▦"],["Exports","⇧"],["Model Hub","◈"],["Job manager","≡"],["Settings","⚒"]
];
const descriptions: Record<string,string> = {
  Characters:"Reference generation · multiview · shape · texture · rigging",
  Architecture:"Modular kits · building families · settlements · game packs",
  Worlds:"World libraries · terrain · facilities · spatial streaming",
  Exports:"Existing EQG archives · other export adapters will be connected later",
  "Asset library":"Discovered pipeline outputs. Files stay in their original locations."
};
const app = document.querySelector<HTMLDivElement>("#app")!;
let page: Page = "Home";
let settings: Settings = {repository:"",last_project:null,performance:{...defaultPerformance}};
let inventory: Inventory | null = null;
let selected: Project | null = null;
let search = "";
let busy = false;
let starting = true;
let viewerBusy=false, activeViewer:{project:string;url:string}|null=null;
const previewCache=new Map<string,string|null>();
const previewPending=new Set<string>();
let previewEpoch=0, previewObserver:IntersectionObserver|null=null;
let message = "";
let error = "";
const escape = (value: unknown): string => String(value ?? "").replace(/[&<>"']/g, char =>
  ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"} as Record<string,string>)[char]);
const symbol = (kind: string) => ({Characters:"♙",Architecture:"▥",Worlds:"◎",Exports:"⇧"} as Record<string,string>)[kind] || "▤";
const label = (kind: string) => kind === "Exports" ? "Export center" : kind;
const projects = () => inventory?.projects || [];
const webgl = (() => {
  try {
    const gl = document.createElement("canvas").getContext("webgl2");
    if (!gl) return "WebGL2 unavailable";
    gl.getExtension("WEBGL_lose_context")?.loseContext();
    return "WebGL2 context available";
  } catch { return "WebGL2 unavailable"; }
})();
function navigate(next: Page) { page = next; search = ""; selected = null; render(); if(next==="Model Hub")openModelHub(settings.repository,render); if(next==="Settings")openSystemSettings(()=>{if(page==="Settings")render();},settings.repository); }
const previewFailures=new Map<string,string>();
function art(p:Project){
  const preview=previewCache.get(p.path),generated=preview?.startsWith("data:image/png;base64,");
  const status=preview?(generated?"Generated preview":"Project image"):previewCache.has(p.path)?"Preview unavailable":"Loading preview";
  return '<span class="project-art '+escape(p.kind.toLowerCase())+(preview?' has-preview':'')+'" data-preview-project="'+escape(p.path)+'" title="'+escape(previewFailures.get(p.path)||status)+'">'+
    (preview?'<img alt="" src="'+escape(preview)+'">':'<span>'+symbol(p.kind)+'</span>')+'<small>'+escape(p.kind)+'</small><span class="preview-state">'+escape(status)+'</span></span>';
}
let previewQueue:{path:string;epoch:number}[]=[];
let previewWorkers=0;
function paintPreview(path:string,data:string|null){
  for(const element of document.querySelectorAll<HTMLElement>("[data-preview-project]")){
    if(element.dataset.previewProject!==path)continue;
    if(data){
      const img=document.createElement("img");img.alt="";img.src=data;
      element.querySelector(":scope > span:not(.preview-state)")?.remove();
      element.querySelector("img")?.remove();
      element.prepend(img);element.classList.add("has-preview");
    }
    const status=data?(data.startsWith("data:image/png;base64,")?"Generated preview":"Project image"):"Preview unavailable";
    const label=element.querySelector(".preview-state");
    if(label)label.textContent=status;
    element.title=previewFailures.get(path)||status;
  }
}
function runPreviewQueue(){
  while(previewWorkers<2&&previewQueue.length){
    const item=previewQueue.shift()!;
    if(item.epoch!==previewEpoch||previewCache.has(item.path)){previewPending.delete(item.path);continue;}
    if(!Array.from(document.querySelectorAll<HTMLElement>("[data-preview-project]")).some(el=>el.dataset.previewProject===item.path)){
      previewPending.delete(item.path);continue;
    }
    previewWorkers++;
    void (async()=>{
      try{
        const raw=await invoke<string|null>("project_thumbnail",{project:item.path});
        const data=raw&&/^data:image\/(jpeg|png);base64,/.test(raw)?raw:null;
        if(item.epoch===previewEpoch){
          previewCache.set(item.path,data);paintPreview(item.path,data);
        }
      }catch(e){
        if(item.epoch===previewEpoch){previewFailures.set(item.path,String(e));previewCache.set(item.path,null);paintPreview(item.path,null);}
      }finally{
        previewPending.delete(item.path);previewWorkers--;runPreviewQueue();
        if(item.epoch!==previewEpoch)hydratePreviews();
      }
    })();
  }
}
function hydratePreviews(){
  previewObserver?.disconnect();
  const observer=new IntersectionObserver(entries=>{
    for(const entry of entries){
      if(!entry.isIntersecting)continue;
      observer.unobserve(entry.target);
      const path=(entry.target as HTMLElement).dataset.previewProject;
      if(!path||previewPending.has(path)||previewCache.has(path))continue;
      previewPending.add(path);previewQueue.push({path,epoch:previewEpoch});
    }
    runPreviewQueue();
  },{rootMargin:"100px"});
  previewObserver=observer;
  for(const el of document.querySelectorAll<HTMLElement>("[data-preview-project]")){
    if(!previewCache.has(el.dataset.previewProject||""))observer.observe(el);
  }
}
function card(p: Project) {
  const date = p.modified ? new Date(p.modified*1000).toLocaleDateString() : "Unknown";
  return `<button class="project-card" data-project="${escape(p.path)}">
    ${art(p)}
    <span class="project-info"><strong>${escape(p.name)}</strong><span>${escape(p.detail)}</span><small>${escape(date)}</small></span>
  </button>`;
}
function cards(rows: Project[]) {
  return rows.length ? `<div class="project-grid">${rows.map(card).join("")}</div>` :
    '<div class="empty">No matching local projects. Check your repository path or generate an output with an existing pipeline.</div>';
}
function settingsForm() {
  return `<section class="panel settings-panel"><h2>Workspace location</h2>
    <p>Installed Studio creates a local workspace automatically. Developers can optionally use an existing AI3D checkout.</p>
    <form id="settings-form"><label for="repository">Absolute directory path</label>
    <input id="repository" name="repository" value="${escape(settings.repository)}" placeholder="/home/your-user/ai3d" required>
    <button type="submit" class="primary" ${busy?"disabled":""}>Save and scan</button></form><button data-action="initialize-workspace" ${busy?"disabled":""}>Retry automatic workspace setup</button><button data-action="use-managed-workspace" ${busy?"disabled":""}>Use bundled workspace</button></section>`;
}
function details(p: Project) {
  return `<section class="panel"><div class="section-head"><h2>Selected project</h2><button data-action="clear">Close</button></div>
    <div class="project-detail-preview">${art(p)}</div><h3>${escape(p.name)}</h3><p>${escape(p.detail)}</p><dl>
    <dt>Directory</dt><dd class="path">${escape(p.path)}</dd>
    <dt>Detected artifact</dt><dd>${escape(p.evidence)}</dd>
    <dt>Availability</dt><dd>File detected; contents not fully validated</dd>
    </dl><div class="actions">${p.kind==="Worlds"?`<button class="primary" data-action="open-world-viewer" ${viewerBusy||!p.viewer_available?"disabled":""}>${viewerBusy?"Starting viewer…":"Open world viewer"}</button>`:""}<button data-action="choose-project-preview" ${busy?"disabled":""}>${p.has_preview?"Change preview":"Choose screenshot"}</button><button data-action="copy">Copy project path</button></div>${p.kind==="Worlds"&&!p.viewer_available?`<p class="muted">Viewer profile missing or incomplete. Add a studio-viewer.json with matching terrain and spatial index files; no world data will be guessed.</p>`:p.kind==="Worlds"?`<p class="muted">Opens the existing terrain viewer in your default browser. Capture preview in the viewer, then choose the screenshot here.</p>`:`<p class="muted">Generated previews use sampled local geometry or layout data. Interactive viewers for this project type are not connected yet.</p>`}${activeViewer?`<p class="muted">Active viewer: ${escape(activeViewer.project)}</p><button data-action="stop-world-viewer" ${viewerBusy?"disabled":""}>Stop viewer</button>`:""}</section>`;
}
function home() {
  const last = projects().find(p => p.path===settings.last_project);
  const recent = [...(last?[last]:[]),...projects().filter(p=>p.path!==last?.path)].slice(0,6);
  return `<div class="eyebrow">YOUR DEVELOPMENT ENVIRONMENT</div>
    <h1>Welcome to AI3D Studio.</h1><p class="lead">Create, reconstruct and export game worlds.</p>
    <div class="actions"><button class="primary" data-page="Projects">Browse projects</button>
    <button data-page="Settings">Workspace settings</button><button data-action="scan" ${busy?"disabled":""}>Refresh inventory</button></div>
    <div class="metrics">${(["Characters","Architecture","Worlds","Exports"] as const).map(k=>`<button class="metric" data-page="${k}"><span>${symbol(k)} ${label(k)}</span><strong>${projects().filter(p=>p.kind===k).length}</strong><small>Detected outputs</small></button>`).join("")}</div>
    <div class="section-head"><h2>Recent projects</h2><button data-page="Projects">View all</button></div>
    ${inventory?cards(recent):'<div class="empty">Discovering local project outputs…</div>'}
    <h2>Quick access</h2><div class="quick-grid">${(["Characters","Architecture","Worlds","Exports"] as const).map(k=>`<button data-page="${k}"><span class="quick-icon">${symbol(k)}</span><span><strong>${label(k)}</strong><small>${escape(descriptions[k])}</small></span><span>›</span></button>`).join("")}</div>
    <div class="section-head"><h2>Processing jobs</h2><button data-page="Job manager">Job manager</button></div>
    <div class="empty">Job execution is not connected in UI-001.</div>`;
}
function content() {
  if (page==="Home") return home();
  if (page==="Model Hub") return renderModelHub();
  if (page==="Settings") return renderSystemSettings(`${settingsForm()}<section class="panel"><h2>Renderer</h2><p>${escape(webgl)}. This is a context check, not a performance benchmark.</p><p class="muted">World projects with matching viewer profiles can launch the existing terrain renderer.</p></section>`,settings.performance);
  if (page==="Job manager") return '<h1>Job manager</h1><section class="panel"><h2>Processing controller</h2><p>Not connected yet. Existing CLI pipelines continue to work independently. No jobs are simulated or started by Studio.</p></section>';
  const rows = projects().filter(p=>(page==="Projects"||page==="Asset library"||p.kind===page)
    && (!search||[p.name,p.detail,p.path].join(" ").toLowerCase().includes(search.toLowerCase())));
  return `<h1>${escape(label(page))}</h1><p class="lead">${escape(descriptions[page]||"Browse all recognized local pipeline outputs.")}</p>
    <div class="actions"><input id="search" aria-label="Filter projects" placeholder="Filter projects…" value="${escape(search)}"><button data-action="scan" ${busy?"disabled":""}>Refresh</button></div>
    <p class="muted">${rows.length} matching output${rows.length===1?"":"s"}</p>${selected?details(selected):""}${cards(rows)}`;
}
function render() {
  app.innerHTML = `<div class="shell"><aside class="sidebar">
    <div class="brand"><span class="brand-mark">◇</span><div><strong>AI3D Studio</strong><small>DEVELOPMENT BUILD · 0.1</small></div></div>
    <div class="nav-label">WORKSPACES</div>
    <nav>${navigation.map(([name,icon],i)=>`${i===7?'<div class="nav-label system">SYSTEM</div>':""}<button data-page="${name}" class="${page===name?"active":""}" ${page===name?'aria-current="page"':""}><span class="nav-icon">${icon}</span>${label(name)}</button>`).join("")}</nav>
    <div class="sidebar-bottom"><small>Local workspace</small><span class="path">${escape(settings.repository||"No checkout selected")}</span></div>
    </aside><div class="main"><header><span>Workspace <span class="muted">/</span> ${escape(label(page))}</span><span class="muted">${busy?"Scanning…":"Local mode"}</span></header>
    <main>${error?`<div role="alert" class="notice error">${escape(error)} <button data-page="Settings">Settings</button></div>`:""}
    ${message?`<div role="status" class="notice">${escape(message)}</div>`:""}
    ${(inventory?.warnings||[]).map(w=>`<div class="notice">${escape(w)}</div>`).join("")}
    ${content()}</main><footer><span>${escape(webgl)}</span><span>UI-008B · All workspace previews</span></footer></div></div>`;
  hydratePreviews();
  const input = document.querySelector<HTMLInputElement>("#search");
  if (input) input.oninput = () => {
    const pos = input.selectionStart; search = input.value; render();
    const next=document.querySelector<HTMLInputElement>("#search");next?.focus();next?.setSelectionRange(pos,pos);
  };
}
async function scan() {
  if (busy) return;
  busy=true;error="";message="";render();
  try {
    inventory=await invoke<Inventory>("scan_workspace",{repository:settings.repository});
    previewEpoch++;previewCache.clear();previewFailures.clear();for(const job of previewQueue)previewPending.delete(job.path);previewQueue=[];
    selected=projects().find(p=>p.path===selected?.path)||null;
  } catch(e) { inventory=null;selected=null;error=String(e); }
  finally {busy=false;render();}
}
app.addEventListener("click",async event=>{
  const target=(event.target as Element).closest<HTMLElement>("button");if(!target)return;
  if(starting)return;
  if(target.dataset.action==="use-managed-workspace"){await initializeWorkspace(true);return;}
  if(target.dataset.action==="initialize-workspace"){await initializeWorkspace();return;}
  if(target.dataset.action==="test-compute"){await testCompute(()=>{if(page==="Settings")render();});return;}
  if(target.dataset.action==="refresh-inference"){await openInference(settings.repository,()=>{if(page==="Settings")render();},true);return;}
  if(target.dataset.packageInstall&&target.dataset.packageEnv){requestPackageInstall(target.dataset.packageEnv,target.dataset.packageInstall,render);return;}
  if(target.dataset.action==="cancel-package-install"){cancelPackageInstall(render);return;}
  if(target.dataset.action==="confirm-package-install"){await confirmPackageInstall(settings.repository,()=>{if(page==="Settings")render();});return;}
  if(target.dataset.installBrowse){
    const input=target.closest("form")?.querySelector<HTMLInputElement>('input[name="path"]');
    try{const path=await invoke<string|null>("browse_install_location");if(path&&input&&input.isConnected)input.value=path;}
    catch(e){error=String(e);render();}
    return;
  }
  if(target.dataset.dependencyBrowse){
    const form=target.closest("form");
    const input=form?.querySelector<HTMLInputElement>('input[name="path"]');
    try{const path=await invoke<string|null>("browse_dependency",{id:target.dataset.dependencyBrowse});if(path&&input&&input.isConnected)input.value=path;}
    catch(e){error=String(e);render();}
    return;
  }
  if(target.dataset.dependencyRelease){await findRuntimeRelease(target.dataset.dependencyRelease,()=>{if(page==="Settings")render();});return;}
  if(target.dataset.dependencyClose){closeRuntimeRelease(render);return;}
  if(target.dataset.settingsSection){selectSettingsSection(target.dataset.settingsSection,()=>{if(page==="Settings")render();},settings.repository);return;}
  if(target.dataset.action==="refresh-dependencies"){await openDependencies(settings.repository,()=>{if(page==="Settings")render();},true);return;}
  if(target.dataset.action==="refresh-hardware"){await refreshHardware(()=>{if(page==="Settings")render();});return;}
  if(target.dataset.hub){await handleHubClick(target,render);return;}
  const destination=target.dataset.page as Page|undefined;
  if(destination){navigate(destination);return;}
  const id=target.dataset.project;
  if(id){
    const p=projects().find(item=>item.path===id);if(!p)return;
    selected=p;page=p.kind as Page;search="";
    try{settings=await invoke<Settings>("save_settings",{settings:{...settings,last_project:p.path}});}
    catch(e){error=String(e);}
    render();return;
  }
  switch(target.dataset.action){
    case "open-world-viewer":if(selected?.viewer_available&&!viewerBusy){
      if(!window.confirm("Open this local world in the terrain viewer? Confirm you have permission to inspect its data."))break;
      viewerBusy=true;error="";message="Starting world viewer…";render();
      try{activeViewer=await invoke<{project:string;url:string}>("open_world_viewer",{project:selected.path,authorized:true});message="World viewer opened: "+activeViewer.url;}
      catch(e){error=String(e);message="";}finally{viewerBusy=false;render();}
    }break;
    case "stop-world-viewer":if(!viewerBusy){
      viewerBusy=true;try{await invoke("stop_world_viewer");activeViewer=null;message="World viewer stopped.";}catch(e){error=String(e);}finally{viewerBusy=false;render();}
    }break;
    case "choose-project-preview":if(selected&&!busy){
      const path=selected.path;
      busy=true;error="";
      try{const changed=await invoke<boolean>("choose_project_preview",{project:path});busy=false;if(changed){await scan();message="Project screenshot saved.";render();}}
      catch(e){busy=false;error=String(e);render();}
    }break;
    case "scan":await scan();break;
    case "clear":selected=null;render();break;
    case "copy":if(selected){
      try{await navigator.clipboard.writeText(selected.path);message="Project path copied.";}
      catch{message="Clipboard unavailable. Select the displayed directory path manually.";}
      render();
    }break;
  }
});
app.addEventListener("change",event=>{
  const target=event.target;
  if(target instanceof HTMLSelectElement){
    if(target.id==="dependency-filter"){setDependencyFilter(target.value,render);return;}
    if(target.id==="dependency-scope"){setDependencyScope(target.value,render);return;}
  }
  if(target instanceof HTMLInputElement||target instanceof HTMLSelectElement)handleHubChange(target,render);
});
app.addEventListener("toggle",event=>{
  const target=event.target;
  if(target instanceof HTMLDetailsElement&&target.isConnected&&target.dataset.dependencyEntry)recordEntryToggle(target.dataset.dependencyEntry,target.open);
  if(target instanceof HTMLDetailsElement&&target.isConnected&&target.dataset.dependencyCategory)
    recordDependencyToggle(target.dataset.dependencyCategory,target.open);
},true);
app.addEventListener("submit",async event=>{
  const form=event.target as HTMLFormElement;
  if(starting){event.preventDefault();return;}
  if(form.id==="inference-form"){event.preventDefault();await saveInference(form,settings.repository,()=>{if(page==="Settings")render();});return;}
  if(form.dataset.installLocation){event.preventDefault();await saveInstallLocation(form,settings.repository,()=>{if(page==="Settings")render();});return;}
  if(form.dataset.dependencyForm){event.preventDefault();await configureDependency(form,settings.repository,()=>{if(page==="Settings")render();});return;}
  if(form.dataset.hubForm){event.preventDefault();await handleHubForm(form,render);return;}
  if(form.id==="performance-form"){
    event.preventDefault();if(busy)return;
    const performance=parsePerformance(form);busy=true;error="";message="";
    try{settings=await invoke<Settings>("save_settings",{settings:{...settings,performance}});message="Resource policy saved.";}
    catch(e){error=String(e);}finally{busy=false;render();}return;
  }
  if(form.id!=="settings-form")return;
  event.preventDefault();if(busy)return;
  const repository=(document.querySelector<HTMLInputElement>("#repository")?.value||"").trim();
  busy=true;error="";message="";render();
  try{settings=await invoke<Settings>("save_settings",{settings:{...settings,repository,last_project:null}});}
  catch(e){error=String(e);busy=false;render();return;}
  busy=false;await scan();
});
async function initializeWorkspace(managed=false){
  starting=true;busy=true;error="";message="Preparing local AI3D workspace…";render();
  try {
    settings=await invoke<Settings>("initialize_workspace",{managed});
    starting=false;busy=false;void initializeHardware(()=>{if(page==="Settings")render();});await scan();
  } catch(e){starting=false;busy=false;message="";error=String(e);page="Settings";render();}
}
render();
void initializeWorkspace();
