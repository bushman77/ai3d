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
                tauri_plugin_opener::open_url(&s.url,None::<&str>).map_err(|e|e.to_string())?;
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
        if let Err(e)=tauri_plugin_opener::open_url(&url,None::<&str>){let _=child.kill();let _=child.wait();return Err(e.to_string());}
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

#[cfg(test)]
mod tests{
    use super::*;
    #[test] fn refuses_to_guess_world_profiles(){
        let root=Path::new("/example");
        assert!(profile(root,&root.join("outputs/unreal/world019t_pages")).is_err());
        assert!(profile(root,&root.join("outputs/unreal/world019u_pages")).is_ok());
    }
}
