//! Project previews and an owned, loopback-only terrain viewer session.
use super::{checked_root,load_settings,display_path};
use serde::{Deserialize,Serialize};
use std::{fs,io::{BufRead,BufReader,Cursor,Read},path::{Path,PathBuf},process::{Child,Command,Stdio},sync::{Mutex,mpsc},thread,time::Duration};
use tauri::Manager;
use base64::Engine;

static PREVIEW_LOCK:Mutex<()>=Mutex::new(());
static GENERATE_LOCK:Mutex<()>=Mutex::new(());
const PREVIEWS:&[&str]=&["studio-preview.jpg","preview.png","preview.jpg","thumbnail.png","thumbnail.jpg","screenshot.png","screenshot.jpg","01_reference.png","previews/front.png","previews/preview.png","render.png","render.jpg","overview.png","overview.jpg","previews/render.png","previews/overview.png"];
fn project_dir(root:&Path,project:&str)->Result<PathBuf,String>{
    let out=root.join("outputs").canonicalize().map_err(|e|e.to_string())?;
    let path=Path::new(project).canonicalize().map_err(|e|e.to_string())?;
    if !path.is_dir()||path==out||!path.starts_with(&out)||!out.starts_with(root){return Err("Project must be inside the selected workspace outputs.".into());}
    Ok(path)
}
fn contained_file(root:&Path,path:&Path)->Option<PathBuf>{
    let p=path.canonicalize().ok()?;
    (p.starts_with(root)&&p.is_file()).then_some(p)
}
pub fn preview_exists(project:&Path)->bool{
    PREVIEWS.iter().any(|name|contained_file(project,&project.join(name)).is_some())
}
fn thumbnail(path:&Path)->Result<Vec<u8>,String>{
    let _guard=PREVIEW_LOCK.lock().map_err(|_|"Preview decoder lock unavailable")?;
    let mut bytes=vec![];
    fs::File::open(path).map_err(|e|e.to_string())?.take(32*1024*1024+1).read_to_end(&mut bytes).map_err(|e|e.to_string())?;
    if bytes.len()>32*1024*1024{return Err("Preview image exceeds 32 MiB.".into());}
    let mut reader=image::ImageReader::new(Cursor::new(bytes)).with_guessed_format().map_err(|e|e.to_string())?;
    if !matches!(reader.format(),Some(image::ImageFormat::Png|image::ImageFormat::Jpeg)){return Err("Choose a PNG or JPEG screenshot.".into());}
    let mut limits=image::Limits::default();limits.max_image_width=Some(8192);limits.max_image_height=Some(8192);limits.max_alloc=Some(128*1024*1024);
    reader.limits(limits);
    let img=reader.decode().map_err(|e|e.to_string())?.thumbnail(640,360).to_rgb8();
    let mut out=Cursor::new(Vec::new());
    image::DynamicImage::ImageRgb8(img).write_to(&mut out,image::ImageFormat::Jpeg).map_err(|e|e.to_string())?;
    Ok(out.into_inner())
}
#[tauri::command]
pub async fn project_thumbnail(app:tauri::AppHandle,project:String)->Result<Option<String>,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let root=checked_root(&load_settings(app.clone())?.repository)?;
        let dir=project_dir(&root,&project)?;
        for name in PREVIEWS{
            if let Some(file)=contained_file(&dir,&dir.join(name)){
                if let Ok(bytes)=thumbnail(&file){
                    return Ok(Some(format!("data:image/jpeg;base64,{}",base64::engine::general_purpose::STANDARD.encode(bytes))));
                }
            }
        }
        if crate::planetary::recognized(&dir){return Ok(None);}
        // Only generate for recognized projects. Keep scans metadata-only;
        // preview generation happens on demand and is serialized.
        let kind=if dir.starts_with(root.join("outputs/unreal"))&&super::world_index(&dir){"world"}
            else if dir.starts_with(root.join("outputs/architecture")){"architecture"}
            else if dir.starts_with(root.join("outputs/eqemu")){"export"}
            else if dir.parent()==Some(root.join("outputs").as_path()){"character"}
            else{return Ok(None);};
        let _guard=GENERATE_LOCK.lock().map_err(|_|"Preview generator unavailable")?;
        let python=crate::dependencies::model_hub_python(&app,&root)?;
        let helper=include_str!("project_preview.py");
        let output=crate::hardware::run(&python,&["-I","-X","utf8","-c",helper,&display_path(&dir),kind],25)?;
        let value:serde_json::Value=serde_json::from_str(&output).map_err(|e|e.to_string())?;
        if let Some(message)=value["error"].as_str(){return Err(message.to_owned());}
        let image=value["image"].as_str().filter(|v|v.starts_with("data:image/png;base64,")&&v.len()<=1024*1024).ok_or("Invalid generated preview")?;
        Ok(Some(image.to_owned()))
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub async fn choose_project_preview(app:tauri::AppHandle,project:String)->Result<bool,String>{
    use tauri_plugin_dialog::DialogExt;
    tauri::async_runtime::spawn_blocking(move||{
        let root=checked_root(&load_settings(app.clone())?.repository)?;
        let dir=project_dir(&root,&project)?;
        let Some(file)=app.dialog().file().set_title("Choose a screenshot for this project").add_filter("Preview image",&["png","jpg","jpeg"]).blocking_pick_file() else{return Ok(false);};
        let selected=file.into_path().map_err(|e|e.to_string())?;
        let bytes=thumbnail(&selected)?;
        let target=dir.join("studio-preview.jpg");
        if fs::symlink_metadata(&target).map(|m|!m.is_file()||m.file_type().is_symlink()).unwrap_or(false){return Err("Existing preview is not a regular file.".into());}
        let tmp=dir.join(format!(".studio-preview-{}-{}.tmp",std::process::id(),std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default().as_nanos()));
        let result=(||{use std::io::Write;let mut f=fs::OpenOptions::new().create_new(true).write(true).open(&tmp).map_err(|e|e.to_string())?;f.write_all(&bytes).map_err(|e|e.to_string())?;drop(f);fs::rename(&tmp,&target).map_err(|e|e.to_string())})();
        if tmp.exists(){let _=fs::remove_file(tmp);}
        result.map(|_|true)
    }).await.map_err(|e|e.to_string())?
}

// A bounded, project-relative file list. No arbitrary file reads or
// external glTF resources are exposed to the frontend.
const MAX_ASSET_BYTES:u64=128*1024*1024;
#[derive(Serialize)]
pub struct AssetFile{path:String,kind:&'static str,bytes:u64}
fn asset_kind(path:&Path)->Option<&'static str>{
    match path.extension()?.to_str()?.to_ascii_lowercase().as_str(){
        "glb"=>Some("mesh"),"png"|"jpg"|"jpeg"=>Some("image"),_=>None,
    }
}
fn asset_files(dir:&Path)->Result<Vec<AssetFile>,String>{
    let mut stack=vec![(dir.to_path_buf(),0)];
    let mut files=vec![];let mut visited=0;
    while let Some((folder,depth))=stack.pop(){
        for entry in fs::read_dir(folder).map_err(|e|e.to_string())?{
            let entry=entry.map_err(|e|e.to_string())?;
            visited+=1;
            if visited>8192{return Err("Project asset inventory exceeds 8192 entries.".into());}
            let path=entry.path();
            let ty=entry.file_type().map_err(|e|e.to_string())?;
            if ty.is_symlink(){continue;}
            if ty.is_dir()&&depth<4{
                if path.file_name().and_then(|s|s.to_str()).is_some_and(|s|!s.starts_with('.')){
                    let canonical=path.canonicalize().map_err(|e|e.to_string())?;
                    if canonical.starts_with(dir){stack.push((canonical,depth+1));}
                }
            }else if ty.is_file(){
                if let Some(kind)=asset_kind(&path){
                    if let Some(canonical)=contained_file(dir,&path){
                        let bytes=fs::metadata(&canonical).map_err(|e|e.to_string())?.len();
                        if bytes>0&&bytes<=MAX_ASSET_BYTES{
                            files.push(AssetFile{path:canonical.strip_prefix(dir).map_err(|e|e.to_string())?.to_string_lossy().replace('\\',"/"),kind,bytes});
                        }
                    }
                }
            }
        }
    }
    let priority=|f:&AssetFile|{
        let name=f.path.rsplit('/').next().unwrap_or("");
        match name{"07_rigged.glb"=>0,"06_game.glb"=>1,"05_painted.glb"=>2,"03_shape.glb"=>3,"building.glb"|"settlement.glb"=>4,"near.glb"=>5,_ if f.kind=="mesh"=>6,"01_reference.png"=>7,_=>8}
    };
    files.sort_by(|a,b|priority(a).cmp(&priority(b)).then_with(||a.path.cmp(&b.path)));
    files.truncate(512);
    Ok(files)
}
fn asset_path(dir:&Path,relative:&str)->Result<PathBuf,String>{
    let rel=Path::new(relative);
    if relative.len()>4096||rel.is_absolute()||relative.contains('\\')||rel.components().any(|c|!matches!(c,std::path::Component::Normal(_))){
        return Err("Expected a project-relative asset path.".into());
    }
    let file=contained_file(dir,&dir.join(rel)).ok_or("Asset is missing or outside project.")?;
    if asset_kind(&file).is_none(){return Err("Only GLB and PNG/JPEG project assets can be opened.".into());}
    Ok(file)
}
fn project_kind(root:&Path,dir:&Path)->Result<&'static str,String>{
    if dir.starts_with(root.join("outputs/unreal"))&&super::world_index(dir){Ok("world")}
    else if dir.starts_with(root.join("outputs/architecture")){Ok("architecture")}
    else if dir.starts_with(root.join("outputs/eqemu")){Ok("export")}
    else if dir.parent()==Some(root.join("outputs").as_path()){Ok("character")}
    else{Err("Unsupported project type.".into())}
}
#[tauri::command]
pub async fn project_assets(app:tauri::AppHandle,project:String)->Result<Vec<AssetFile>,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let root=checked_root(&load_settings(app)?.repository)?;
        let dir=project_dir(&root,&project)?;
        let kind=project_kind(&root,&dir)?;
        if ["world","export"].contains(&kind){return Ok(vec![]);}
        asset_files(&dir)
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub async fn read_project_asset(app:tauri::AppHandle,project:String,relative:String)->Result<tauri::ipc::Response,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let root=checked_root(&load_settings(app)?.repository)?;
        let dir=project_dir(&root,&project)?;
        let kind=project_kind(&root,&dir)?;
        if ["world","export"].contains(&kind){return Err("Use the world or export viewer.".into());}
        let file=asset_path(&dir,&relative)?;
        // Decode and resize image files before returning them. GLB files
        // are transferred as raw IPC bytes, not exposed via a file URL.
        if asset_kind(&file)==Some("image"){
            return thumbnail(&file).map(tauri::ipc::Response::new);
        }
        let mut data=vec![];
        fs::File::open(file).map_err(|e|e.to_string())?.take(MAX_ASSET_BYTES+1).read_to_end(&mut data).map_err(|e|e.to_string())?;
        if data.len() as u64>MAX_ASSET_BYTES||data.len()<12||&data[..4]!=b"glTF"{return Err("Unsupported or oversized GLB (128 MiB limit).".into());}
        Ok(tauri::ipc::Response::new(data))
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub async fn project_geometry(app:tauri::AppHandle,project:String)->Result<serde_json::Value,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let root=checked_root(&load_settings(app.clone())?.repository)?;
        let dir=project_dir(&root,&project)?;
        let kind=project_kind(&root,&dir)?;
        let _guard=GENERATE_LOCK.lock().map_err(|_|"Preview generator unavailable")?;
        let python=crate::dependencies::model_hub_python(&app,&root)?;
        let output=crate::hardware::run(&python,&["-I","-X","utf8","-c",include_str!("project_preview.py"),&display_path(&dir),kind,"--geometry"],25)?;
        let value:serde_json::Value=serde_json::from_str(&output).map_err(|e|e.to_string())?;
        if let Some(error)=value["error"].as_str(){return Err(error.into());}
        Ok(value)
    }).await.map_err(|e|e.to_string())?
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Profile{
    manifest:String,audit:String,metadata:Option<String>,visibility:Option<String>,
    spatial_index:Option<String>,scene_index:Option<String>,poi_index:Option<String>,
}
fn profile(root:&Path,project:&Path)->Result<Profile,String>{
    let path=project.join("studio-viewer.json");
    if path.exists(){
        let path=contained_file(project,&path).ok_or("Invalid viewer profile path")?;
        let mut bytes=vec![];fs::File::open(path).map_err(|e|e.to_string())?.take(32769).read_to_end(&mut bytes).map_err(|e|e.to_string())?;
        if bytes.len()>32768{return Err("Viewer profile too large".into());}
        return serde_json::from_slice(&bytes).map_err(|e|format!("Invalid studio-viewer.json: {e}"));
    }
    // Exact previously used local profile; never pair a different page
    // library with these indices merely because its name is similar.
    if project==root.join("outputs/unreal/world019u_pages"){
        return Ok(Profile{
            manifest:"outputs/unreal/expanded008c_atlases/atlases.json".into(),
            audit:"outputs/unreal/inspection/expanded008c_spatial.json".into(),
            metadata:Some("outputs/unreal/inspection/expanded008b_heightmaps.json".into()),
            visibility:Some("outputs/unreal/inspection/visibility012e.json".into()),
            spatial_index:Some("outputs/unreal/inspection/spatial019u.json".into()),
            scene_index:Some("outputs/unreal/inspection/world011b_scene.json".into()),
            poi_index:Some("outputs/unreal/inspection/poi019u.json".into()),
        });
    }
    Err("No viewer profile recorded for this world. Add studio-viewer.json with its matching terrain manifest, audit and optional indices. Studio will not guess.".into())
}
fn profile_args(root:&Path,project:&Path)->Result<Vec<String>,String>{
    let p=profile(root,project)?;
    if p.spatial_index.is_some()!=p.scene_index.is_some(){return Err("Spatial and scene indices must be supplied together.".into());}
    let mut args=vec!["--world-pages".into(),display_path(project)];
    for (flag,value) in [("--manifest",Some(p.manifest)),("--audit",Some(p.audit)),("--metadata",p.metadata),("--visibility",p.visibility),("--spatial-index",p.spatial_index),("--scene-index",p.scene_index),("--poi-index",p.poi_index)]{
        if let Some(value)=value{
            let rel=Path::new(&value);
            if rel.is_absolute()||rel.components().any(|c|!matches!(c,std::path::Component::Normal(_))){return Err(format!("{flag}: expected workspace-relative file"));}
            let file=contained_file(root,&root.join(rel)).ok_or_else(||format!("{flag}: missing or outside workspace: {value}"))?;
            args.extend([flag.into(),display_path(&file)]);
        }
    }
    Ok(args)
}
pub fn viewer_available(root:&Path,path:&Path)->bool{profile_args(root,path).is_ok()}
struct Session{child:Child,project:String,url:String}
static SESSION:Mutex<Option<Session>>=Mutex::new(None);
fn stop_session(session:&mut Option<Session>){
    if let Some(mut s)=session.take(){let _=s.child.kill();let _=s.child.wait();}
}
pub fn stop(){if let Ok(mut slot)=SESSION.lock(){stop_session(&mut slot);}}
pub fn stop_on_exit(){if let Ok(mut slot)=SESSION.try_lock(){stop_session(&mut slot);}}
#[derive(Serialize)]
pub struct Viewer{project:String,url:String}
#[tauri::command]
pub async fn open_world_viewer(app:tauri::AppHandle,project:String,authorized:bool)->Result<Viewer,String>{
    if !authorized{return Err("Confirm permission to inspect this local world.".into());}
    tauri::async_runtime::spawn_blocking(move||{
        let mut slot=SESSION.try_lock().map_err(|_|"A world viewer operation is already running.")?;
        let root=checked_root(&load_settings(app.clone())?.repository)?;
        let dir=project_dir(&root,&project)?;
        if !dir.starts_with(root.join("outputs/unreal"))||!super::world_index(&dir){return Err("Select a recognized world page library.".into());}
        let args=profile_args(&root,&dir)?;
        if let Some(s)=slot.as_mut(){
            if s.project==display_path(&dir)&&matches!(s.child.try_wait(),Ok(None)){
                return Ok(Viewer{project:s.project.clone(),url:s.url.clone()});
            }
        }
        let resource=app.path().resource_dir().map_err(|e|e.to_string())?.join("pipeline-payload/tools/unreal/terrain_viewer.py");
        let script=if resource.is_file(){resource}else{root.join("tools/unreal/terrain_viewer.py")};
        if !script.is_file(){return Err("Terrain viewer source is not available in this installation.".into());}
        let python=crate::dependencies::model_hub_python(&app,&root)?;
        let logs=app.path().app_local_data_dir().map_err(|e|e.to_string())?.join("logs");
        fs::create_dir_all(&logs).map_err(|e|e.to_string())?;
        let log=fs::File::create(logs.join("world-viewer.log")).map_err(|e|e.to_string())?;
        let mut cmd=Command::new(python);
        cmd.args(["-E","-s","-u",&display_path(&script)]).args(&args)
            .args(["--port","0","--studio-session","--authorized"])
            .current_dir(display_path(&root)).stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::from(log));
        #[cfg(windows)]{use std::os::windows::process::CommandExt;cmd.creation_flags(0x08000000);}
        let mut child=cmd.spawn().map_err(|e|format!("Start terrain viewer: {e}"))?;
        let Some(stdout)=child.stdout.take()else{let _=child.kill();let _=child.wait();return Err("Viewer stdout unavailable".into());};
        let (tx,rx)=mpsc::sync_channel(1);
        thread::spawn(move||{
            let mut reader=BufReader::new(stdout);
            let mut port=None;
            for _ in 0..32{
                let mut line=String::new();
                match (&mut reader).take(4096).read_line(&mut line){
                    Ok(n) if n>0=>{
                        if let Some(p)=line.trim().strip_prefix("AI3D_STUDIO_READY ").and_then(|v|v.parse::<u16>().ok()).filter(|p|*p>=1024){port=Some(p);break;}
                    }
                    _=>break,
                }
            }
            let _=tx.send(port);
            let _=std::io::copy(&mut reader,&mut std::io::sink());
        });
        let port=match rx.recv_timeout(Duration::from_secs(90)){
            Ok(Some(port))=>port,
            _=>{let _=child.kill();let _=child.wait();return Err(format!("Viewer did not start. See {}",display_path(&logs.join("world-viewer.log"))));}
        };
        let url=format!("http://127.0.0.1:{port}/");
        stop_session(&mut slot);
        let project=display_path(&dir);
        *slot=Some(Session{child,project:project.clone(),url:url.clone()});
        Ok(Viewer{project,url})
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub async fn stop_world_viewer()->Result<(),String>{
    tauri::async_runtime::spawn_blocking(move||{stop();Ok(())}).await.map_err(|e|e.to_string())?
}


 // Only move an entire recognized direct-child page library. Do not infer
 // ownership of external profiles, inspection reports, source assets or hardlinks.
fn world_archive_source(root:&Path,project:&str)->Result<PathBuf,String>{
    let outputs=root.join("outputs");
    let parent=outputs.join("unreal");
    for folder in [&outputs,&parent]{
        let m=fs::symlink_metadata(folder).map_err(|e|e.to_string())?;
        if !m.is_dir()||m.file_type().is_symlink()||folder.canonicalize().map_err(|e|e.to_string())?!=*folder{
            return Err("World output directory must be a real workspace directory.".into());
        }
    }
    let requested=Path::new(project);
    let name=requested.file_name().ok_or("Missing world name")?;
    let dir=parent.join(name);
    // The exact discovered path is required; reject aliases and traversal.
    if project!=dir.to_string_lossy().as_ref()&&project!=display_path(&dir){
        return Err("Select a direct world library from the current workspace.".into());
    }
    let required=if crate::planetary::recognized(&dir){vec![dir.clone(),dir.join("terrain"),dir.join("index.json")]}else{vec![dir.clone(),dir.join("pages"),dir.join("meshes"),dir.join("index.json")]};
    for item in &required{
        let m=fs::symlink_metadata(item).map_err(|e|e.to_string())?;
        if m.file_type().is_symlink()||item.canonicalize().map_err(|e|e.to_string())?!=*item{
            return Err("World library contains an aliased root or required entry.".into());
        }
    }
    if !super::world_index(&dir){return Err("Not a recognized world page library.".into());}
    Ok(dir)
}
fn archive_world(root:&Path,project:&str)->Result<PathBuf,String>{
    let dir=world_archive_source(root,project)?;
    let archive=dir.parent().ok_or("Missing world parent")?.join(".studio-world-archive");
    match fs::create_dir(&archive){
        Ok(())=>{},
        Err(e) if e.kind()==std::io::ErrorKind::AlreadyExists=>{},
        Err(e)=>return Err(e.to_string())
    }
    let m=fs::symlink_metadata(&archive).map_err(|e|e.to_string())?;
    if !m.is_dir()||m.file_type().is_symlink()||archive.canonicalize().map_err(|e|e.to_string())?!=archive{
        return Err("Unsafe world archive directory.".into());
    }
    let stamp=std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_err(|e|e.to_string())?.as_nanos();
    let container=archive.join(format!("{}-{}",std::process::id(),stamp));
    // Exclusive directory creation makes the destination collision-safe.
    fs::create_dir(&container).map_err(|e|e.to_string())?;
    let destination=container.join(dir.file_name().ok_or("Missing world name")?);
    if let Err(e)=fs::rename(&dir,&destination){
        let _=fs::remove_dir(&container);
        return Err(format!("World was not archived: {e}"));
    }
    Ok(destination)
}
#[tauri::command]
pub async fn archive_world_project(app:tauri::AppHandle,repository:String,project:String,confirmed:bool)->Result<String,String>{
    if !confirmed{return Err("Confirm removal of this world from the library.".into());}
    tauri::async_runtime::spawn_blocking(move||{
        // Serialize against opening/stopping the embedded viewer.
        let mut slot=SESSION.try_lock().map_err(|_|"A world viewer operation is already running.")?;
        let root=checked_root(&load_settings(app.clone())?.repository)?;
        if checked_root(&repository)?!=root{return Err("Workspace changed; refresh and retry.".into());}
        let dir=world_archive_source(&root,&project)?;
        if slot.as_ref().is_some_and(|s|s.project==display_path(&dir)){stop_session(&mut slot);}
        crate::project_manager::with_unreferenced_output(&root,&dir,||
            archive_world(&root,&project).map(|p|display_path(&p)))
    }).await.map_err(|e|e.to_string())?
}


#[derive(Serialize)]
pub struct ArchivedWorld{ id:String,name:String,logical_bytes:u64,exclusive_allocated_bytes:Option<u64>,files:u64 }
fn real_directory(path:&Path)->Result<(),String>{
    let m=fs::symlink_metadata(path).map_err(|e|e.to_string())?;
    if !m.is_dir()||m.file_type().is_symlink()||path.canonicalize().map_err(|e|e.to_string())?!=path{
        return Err("Unsafe or aliased directory.".into());
    }
    #[cfg(windows)] {
        use std::os::windows::fs::MetadataExt;
        if m.file_attributes()&0x400!=0{return Err("Reparse-point directories are not supported.".into());}
    }
    Ok(())
}
fn archive_parent(root:&Path)->Result<PathBuf,String>{
    let outputs=root.join("outputs");let worlds=outputs.join("unreal");
    real_directory(&outputs)?;real_directory(&worlds)?;
    let archive=worlds.join(".studio-world-archive");
    real_directory(&archive)?;
    Ok(archive)
}
fn archive_id(id:&str)->bool{
    let Some((pid,stamp))=id.split_once('-') else{return false;};
    !pid.is_empty()&&!stamp.is_empty()&&id.len()<=64&&pid.bytes().all(|b|b.is_ascii_digit())&&stamp.bytes().all(|b|b.is_ascii_digit())
}
fn archived_path(root:&Path,id:&str)->Result<PathBuf,String>{
    if !archive_id(id){return Err("Invalid world archive identifier.".into());}
    let entry=archive_parent(root)?.join(id);
    real_directory(&entry)?;
    let mut children=fs::read_dir(&entry).map_err(|e|e.to_string())?;
    let child=children.next().ok_or("Empty archive entry")?.map_err(|e|e.to_string())?.path();
    if children.next().is_some(){return Err("Archive entry has unexpected extra files.".into());}
    real_directory(&child)?;
    if crate::planetary::recognized(&child){real_directory(&child.join("terrain"))?;}else{real_directory(&child.join("pages"))?;real_directory(&child.join("meshes"))?;}
    let index=child.join("index.json");
    let meta=fs::symlink_metadata(&index).map_err(|e|e.to_string())?;
    if !meta.is_file()||meta.file_type().is_symlink()||!super::world_index(&child){return Err("Unrecognized archived world.".into());}
    Ok(child)
}
fn archive_size(dir:&Path)->Result<(u64,Option<u64>,u64),String>{
    let mut pending=vec![dir.to_path_buf()];let mut logical=0u64;let mut files=0u64;let mut entries=0u64;
    #[cfg(unix)] use std::os::unix::fs::MetadataExt;
    #[cfg(unix)] let dev=fs::metadata(dir).map_err(|e|e.to_string())?.dev();
    let mut exclusive:Option<u64>=if cfg!(unix){Some(0)}else{None};
    while let Some(folder)=pending.pop(){
        real_directory(&folder)?;
        for entry in fs::read_dir(&folder).map_err(|e|e.to_string())?{
            let path=entry.map_err(|e|e.to_string())?.path();
            entries+=1;if entries>2_000_000{return Err("Archive inventory exceeds safety limit.".into());}
            let m=fs::symlink_metadata(&path).map_err(|e|e.to_string())?;
            #[cfg(unix)] if m.dev()!=dev{return Err("Mounted filesystem inside archive; refused.".into());}
            #[cfg(windows)] {
                use std::os::windows::fs::MetadataExt;
                if m.file_attributes()&0x400!=0{return Err("Reparse point inside archive; refused.".into());}
            }
            if m.file_type().is_symlink(){return Err("Symbolic link inside archive; refused.".into());}
            if m.is_dir(){pending.push(path);}
            else if m.is_file(){
                files+=1;logical=logical.saturating_add(m.len());
                #[cfg(unix)] if m.nlink()==1{exclusive=exclusive.map(|n|n.saturating_add(m.blocks().saturating_mul(512)));}
            }else{return Err("Unexpected special file inside archive.".into());}
        }
    }
    Ok((logical,exclusive,files))
}
fn archived_worlds(root:&Path)->Result<Vec<ArchivedWorld>,String>{
    let path=root.join("outputs/unreal/.studio-world-archive");
    match fs::symlink_metadata(&path){
        Err(e) if e.kind()==std::io::ErrorKind::NotFound=>return Ok(vec![]),
        Err(e)=>return Err(e.to_string()),Ok(_)=>{}
    }
    let archive=archive_parent(root)?;
    let mut result=vec![];
    for entry in fs::read_dir(archive).map_err(|e|e.to_string())?{
        let entry=entry.map_err(|e|e.to_string())?;
        let id=entry.file_name().to_string_lossy().into_owned();
        if !archive_id(&id){continue;}
        if result.len()>=5000{return Err("Too many archived worlds.".into());}
        // Do not silently omit malformed archives.
        let dir=archived_path(root,&id)?;
        let (logical_bytes,exclusive_allocated_bytes,files)=archive_size(&dir)?;
        result.push(ArchivedWorld{id,name:dir.file_name().unwrap_or_default().to_string_lossy().into_owned(),logical_bytes,exclusive_allocated_bytes,files});
    }
    result.sort_by(|a,b|a.name.cmp(&b.name).then(a.id.cmp(&b.id)));
    Ok(result)
}
fn restore_archived_world(root:&Path,id:&str)->Result<String,String>{
    let source=archived_path(root,id)?;
    let dest=root.join("outputs/unreal").join(source.file_name().ok_or("Missing world name")?);
    match fs::symlink_metadata(&dest){
        Ok(_)=>return Err("A world with this name already exists; nothing overwritten.".into()),
        Err(e) if e.kind()==std::io::ErrorKind::NotFound=>{},
        Err(e)=>return Err(e.to_string())
    }
    // Create the destination as an exclusive reservation before renaming.
    // On Windows rename cannot replace a directory; use a collision check
    // and no-overwrite rename there. The native session lock serializes Studio.
    #[cfg(not(windows))]
    fs::create_dir(&dest).map_err(|e|e.to_string())?;
    if let Err(e)=fs::rename(&source,&dest){
        #[cfg(not(windows))] {let _=fs::remove_dir(&dest);}
        return Err(format!("Restore failed: {e}"));
    }
    let _=fs::remove_dir(source.parent().ok_or("Missing archive entry")?);
    Ok(display_path(&dest))
}
fn purge_archived_world(root:&Path,id:&str)->Result<(),String>{
    let source=archived_path(root,id)?;
    archive_size(&source)?; // Refuse links, mounts and special files before mutation.
    // remove_dir_all does not follow symlinks. Other hard links remain intact.
    fs::remove_dir_all(&source).map_err(|e|format!("Purge did not finish; archive may be partially removed: {e}"))?;
    let _=fs::remove_dir(source.parent().ok_or("Missing archive entry")?);
    Ok(())
}
#[tauri::command]
pub async fn list_archived_worlds(app:tauri::AppHandle,repository:String)->Result<Vec<ArchivedWorld>,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let _slot=SESSION.try_lock().map_err(|_|"World operation already running.")?;
        let root=checked_root(&load_settings(app.clone())?.repository)?;
        if checked_root(&repository)?!=root{return Err("Workspace changed; refresh and retry.".into());}
        archived_worlds(&root)
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub async fn archived_world_action(app:tauri::AppHandle,repository:String,id:String,action:String,confirmation:String)->Result<(),String>{
    tauri::async_runtime::spawn_blocking(move||{
        let _slot=SESSION.try_lock().map_err(|_|"World operation already running.")?;
        let root=checked_root(&load_settings(app.clone())?.repository)?;
        if checked_root(&repository)?!=root{return Err("Workspace changed; refresh and retry.".into());}
        match action.as_str(){
            "restore" if confirmation=="RESTORE"=>restore_archived_world(&root,&id).map(|_|()),
            "purge" if confirmation=="DELETE"=>purge_archived_world(&root,&id),
            _=>Err("Invalid or unconfirmed archive action.".into())
        }
    }).await.map_err(|e|e.to_string())?
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test] fn planetary_world_archive_roundtrip(){
        let temp=tempfile::tempdir().unwrap();let root=temp.path().canonicalize().unwrap();
        let planet=root.join("outputs/unreal/Earth");
        fs::create_dir_all(planet.join("terrain")).unwrap();
        fs::write(planet.join("terrain/fixture.bin"),b"original terrain").unwrap();
        fs::write(planet.join("index.json"),r#"{"schema":"ai3d.planetary-world.v1","body_id":"earth","revision":"test","datum":"EGM2008","max_level":0,"zone_level":5,"zone_count":6144,"source_tiles":6,"raw_bytes":26136,"nodata_samples":0}"#).unwrap();
        let archived=archive_world(&root,&display_path(&planet)).unwrap();
        assert!(!planet.exists());assert!(archived.join("terrain/fixture.bin").is_file());
        let entries=archived_worlds(&root).unwrap();assert_eq!(entries.len(),1);
        restore_archived_world(&root,&entries[0].id).unwrap();
        assert_eq!(fs::read(planet.join("terrain/fixture.bin")).unwrap(),b"original terrain");
    }
    #[test] fn asset_paths_are_local_and_typed(){
        let dir=std::env::temp_dir().join(format!("ai3d-asset-path-{}-{}",std::process::id(),std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()));
        fs::create_dir_all(&dir).unwrap();
        let root=dir.canonicalize().unwrap();
        fs::write(root.join("building.glb"),b"glTF").unwrap();
        fs::write(root.join("private.txt"),b"not an asset").unwrap();
        assert_eq!(asset_files(&root).unwrap().len(),1);
        assert!(asset_path(&root,"building.glb").is_ok());
        assert!(asset_path(&root,"private.txt").is_err());
        assert!(asset_path(&root,"../building.glb").is_err());
        assert!(asset_path(&root,&display_path(&root.join("building.glb"))).is_err());
        fs::remove_dir_all(root).unwrap();
    }
    #[test] fn archive_world_preserves_other_projects_and_external_reports(){
        let tmp=std::env::temp_dir().join(format!("ai3d-world-archive-{}-{}",std::process::id(),std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()));
        fs::create_dir_all(&tmp).unwrap();
        let root=tmp.canonicalize().unwrap();
        let parent=root.join("outputs/unreal");
        let a=parent.join("world_a");
        let b=parent.join("world_b");
        for dir in [&a,&b]{
            fs::create_dir_all(dir.join("pages")).unwrap();
            fs::create_dir_all(dir.join("meshes")).unwrap();
            fs::write(dir.join("index.json"),r#"{"schema":"ai3d.world-preview-pages.v1"}"#).unwrap();
        }
        fs::write(a.join("meshes/shared.bin"),b"shared").unwrap();
        fs::hard_link(a.join("meshes/shared.bin"),b.join("meshes/shared.bin")).unwrap();
        fs::write(parent.join("shared-report.json"),b"report").unwrap();
        assert!(archive_world(&root,&display_path(&parent)).is_err());
        assert!(archive_world(&root,&display_path(&a.join("pages"))).is_err());
        let archived=archive_world(&root,&display_path(&a)).unwrap();
        assert!(!a.exists());
        assert_eq!(fs::read(archived.join("meshes/shared.bin")).unwrap(),b"shared");
        assert_eq!(fs::read(b.join("meshes/shared.bin")).unwrap(),b"shared");
        assert_eq!(fs::read(parent.join("shared-report.json")).unwrap(),b"report");
        assert!(archive_world(&root,&display_path(&a)).is_err());
        let list=archived_worlds(&root).unwrap();
        assert_eq!(list.len(),1);
        let id=list[0].id.clone();
        assert!(purge_archived_world(&root,"../world_b").is_err());
        fs::create_dir(&a).unwrap();
        assert!(restore_archived_world(&root,&id).is_err());
        fs::remove_dir(&a).unwrap();
        restore_archived_world(&root,&id).unwrap();
        assert!(a.join("meshes/shared.bin").is_file());
        assert!(archived_worlds(&root).unwrap().is_empty());
        archive_world(&root,&display_path(&a)).unwrap();
        let id=archived_worlds(&root).unwrap()[0].id.clone();
        purge_archived_world(&root,&id).unwrap();
        assert!(archived_worlds(&root).unwrap().is_empty());
        assert_eq!(fs::read(b.join("meshes/shared.bin")).unwrap(),b"shared");
        assert_eq!(fs::read(parent.join("shared-report.json")).unwrap(),b"report");
        fs::remove_dir_all(&root).unwrap();
    }
    #[test] fn refuses_to_guess_world_profiles(){
        let root=Path::new("/example");
        assert!(profile(root,&root.join("outputs/unreal/world019t_pages")).is_err());
        assert!(profile(root,&root.join("outputs/unreal/world019u_pages")).is_ok());
    }
}
