//! Native job supervision. The Linux systemd scope contains the worker and
//! all descendants; no arbitrary executable or shell command is accepted.
use super::{checked_root, load_settings, read_character_design, validate_character_name};
use serde_json::{json, Value};
use std::{fs, io::{Read, Seek, SeekFrom}, path::{Path, PathBuf}, process::{Child, Command, Stdio}, sync::Mutex, time::{SystemTime, UNIX_EPOCH}};
use base64::Engine;
const STATE:&str=".studio-job.json";
const LOG:&str=".studio-job.log";
struct Active { child:Child, root:PathBuf, name:String, unit:String, mode:String }
static ACTIVE:Mutex<Option<Active>>=Mutex::new(None);
fn now()->u64{SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_secs()}
fn home(root:&Path,name:&str)->PathBuf{root.join("outputs").join(name)}
fn read_state(dir:&Path)->Option<Value>{
    let path=dir.join(STATE);
    if !fs::symlink_metadata(&path).map(|m|m.is_file()&&m.len()<65536).unwrap_or(false){return None;}
    serde_json::from_slice(&fs::read(path).ok()?).ok()
}
// A rig file may exist before the report finishes or after a failed export.
pub(super) fn character_complete(dir:&Path)->bool{
    let Some(s)=read_state(dir) else{return false;};
    s["phase"]=="completed"&&s["stage"]=="report"
        &&s["name"].as_str()==dir.file_name().and_then(|v|v.to_str())
        &&s["completed"]==json!(["reference","views","cutout","shape","paint-mesh","paint","texture-views","game","rig","report"])
        &&fs::symlink_metadata(dir.join("07_rigged.glb")).map(|m|m.is_file()&&m.len()>0).unwrap_or(false)
}
fn write_state(dir:&Path,state:&Value)->Result<(),String>{
    let mut tmp=tempfile::NamedTempFile::new_in(dir).map_err(|e|e.to_string())?;
    serde_json::to_writer_pretty(tmp.as_file_mut(),state).map_err(|e|e.to_string())?;
    tmp.persist(dir.join(STATE)).map_err(|e|e.to_string())?;
    Ok(())
}
fn initial(a:&Active)->Value{json!({"name":a.name,"mode":a.mode,"unit":a.unit,"completed":[],"stage":"reference","phase":"running","message":"Starting worker","updated":now()})}
fn valid_unit(unit:&str)->bool{
    unit.strip_prefix("ai3d-character-").and_then(|s|s.strip_suffix(".scope"))
        .map(|s|!s.is_empty()&&s.bytes().all(|b|b.is_ascii_digit()||b==b'-')).unwrap_or(false)
}
fn scope_active(unit:&str)->bool{
    valid_unit(unit)&&Command::new("systemctl").args(["--user","is-active","--quiet",unit])
        .stdout(Stdio::null()).stderr(Stdio::null()).status().map(|s|s.success()).unwrap_or(false)
}
fn reap(slot:&mut Option<Active>){
    let Some(a)=slot.as_mut() else{return;};
    let Ok(Some(status))=a.child.try_wait() else{return;};
    let dir=home(&a.root,&a.name);
    let mut s=read_state(&dir).unwrap_or_else(||initial(a));
    let owns=s["unit"].as_str()==Some(a.unit.as_str());
    if !owns&&s["phase"]=="running"&&scope_active(s["unit"].as_str().unwrap_or("")){
        *slot=None;return;
    }
    if !owns||s["phase"]=="running"{
        s["unit"]=json!(a.unit);s["mode"]=json!(a.mode);
        let result=Command::new("systemctl").args(["--user","show",a.unit.as_str(),"--property=Result","--value"]).output().ok()
            .filter(|o|o.status.success()).map(|o|String::from_utf8_lossy(&o.stdout).trim().to_owned()).unwrap_or_default();
        let journal=Command::new("journalctl").args(["--user","--user-unit",a.unit.as_str(),"-n","20","--no-pager","-o","cat"]).output().ok()
            .filter(|o|o.status.success()).map(|o|String::from_utf8_lossy(&o.stdout).to_ascii_lowercase()).unwrap_or_default();
        let oom=result=="oom-kill"||journal.contains("oom-kill")||journal.contains("oom killer");
        s["phase"]=json!("failed");s["message"]=json!(if oom{"Systemd reported an out-of-memory kill. Review the stage memory limits and available resources before resuming.".to_owned()}else{format!("Worker exited ({status}); inspect job log.")});s["updated"]=json!(now());
        if oom{s["failure_kind"]=json!("oom");}
        let _=write_state(&dir,&s);
    }
    *slot=None;
}
// All library operations take the same workspace flock as the Python worker.
// Hold it until the move/copy finishes. Never mutate an active character.
fn lock_library_workspace(root:&Path)->Result<(PathBuf,fs::File),String>{
    let output=root.join("outputs");
    let out=output.canonicalize().map_err(|e|e.to_string())?;
    if out!=output||!out.starts_with(root){return Err("Linked output directories are not supported for library changes.".into());}
    let studio=out.join(".studio");
    fs::create_dir_all(&studio).map_err(|e|e.to_string())?;
    if studio.canonicalize().map_err(|e|e.to_string())?!=studio{
        return Err("Linked Studio metadata directory is not supported.".into());
    }
    let lock=studio.join("generation.lock");
    let mut options=fs::OpenOptions::new();options.read(true).write(true).create(true);
    #[cfg(target_os="linux")] {
        use std::os::unix::fs::OpenOptionsExt;
        options.custom_flags(libc::O_NOFOLLOW);
    }
    if fs::symlink_metadata(&lock).is_ok_and(|m|!m.is_file()){
        return Err("Invalid generation lock file.".into());
    }
    let file=options.open(lock).map_err(|e|e.to_string())?;
    #[cfg(target_os="linux")] {
        use std::os::fd::AsRawFd;
        // The worker holds an exclusive flock for its entire generation.
        if unsafe{libc::flock(file.as_raw_fd(),libc::LOCK_EX|libc::LOCK_NB)}!=0{
            return Err("A generation job owns this workspace. Finish or cancel it before changing the character library.".into());
        }
    }
    Ok((out,file))
}
fn library_action(root:&Path,name:&str,action:&str)->Result<Value,String>{
    validate_character_name(name)?;
    if !matches!(action,"delete"|"regenerate"){return Err("Unknown character library action.".into());}
    let (out,_lock)=lock_library_workspace(root)?;
    let dir=out.join(name);
    if !fs::symlink_metadata(&dir).map(|m|m.is_dir()).unwrap_or(false)
        ||dir.canonicalize().map_err(|e|e.to_string())?!=dir{
        return Err("Character must be an existing direct output directory, not a link.".into());
    }
    if ![super::DESIGN_FILE,"01_reference.png","03_shape.glb","05_painted.glb","06_game.glb","07_rigged.glb"].iter().any(|file|
        fs::symlink_metadata(dir.join(file)).map(|m|m.is_file()).unwrap_or(false)){
        return Err("This directory is not a recognized character project.".into());
    }
    if let Some(s)=read_state(&dir){
        if s["phase"]=="running"{
            return Err("This character has a running or interrupted job record. Resolve it in Job Manager before changing the library.".into());
        }
        if cfg!(target_os="linux")&&scope_active(s["unit"].as_str().unwrap_or("")){
            return Err("The character generation scope is still active.".into());
        }
    }
    if action=="regenerate"{
        let mut design=read_character_design(root,name)?;
        // Preserve the existing asset and checkpoints. A new version owns
        // independent output files and a fresh pipeline from the reference.
        for i in 2..=9999{
            let suffix=format!("_regen_{i}");
            let stem=&name[..name.len().min(80-suffix.len())];
            design.name=format!("{stem}{suffix}");
            if fs::symlink_metadata(out.join(&design.name)).is_ok(){continue;}
            super::write_character_design(root,&design,false)?;
            return Ok(json!({"design":design}));
        }
        return Err("No unused regeneration version name is available.".into());
    }
    let archive=out.join(".studio").join("character-archive");
    fs::create_dir_all(&archive).map_err(|e|e.to_string())?;
    if archive.canonicalize().map_err(|e|e.to_string())?!=archive{
        return Err("Linked archive directories are not supported.".into());
    }
    let stamp=SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_nanos();
    let backup=archive.join(format!("{name}-{stamp}"));
    fs::create_dir(&backup).map_err(|e|e.to_string())?;
    let dest=backup.join(name);
    if let Err(e)=fs::rename(&dir,&dest){
        let _=fs::remove_dir(&backup);
        return Err(format!("Could not archive character: {e}. Original remains in place."));
    }
    Ok(json!({"archive":super::display_path(&dest)}))
}
#[tauri::command]
pub async fn character_library_action(app:tauri::AppHandle,name:String,action:String)->Result<Value,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let root=checked_root(&load_settings(app)?.repository)?;
        let mut slot=ACTIVE.lock().map_err(|_|"Job lock unavailable")?;reap(&mut slot);
        if slot.is_some(){return Err("Finish or cancel the active generation job before changing the character library.".into());}
        validate_character_name(&name)?;
        if action=="delete" {
            let dir=home(&root,&name);
            crate::project_manager::with_unreferenced_output(&root,&dir,||library_action(&root,&name,&action))
        } else {library_action(&root,&name,&action)}
    }).await.map_err(|e|e.to_string())?
}
pub(super) fn launch_character_job(app:tauri::AppHandle,expected_root:&Path,name:String,mode:String,review_action:Option<String>,unit:String)->Result<String,String>{
        if !cfg!(target_os="linux"){return Err("Generation execution currently requires Linux systemd scopes. Windows job control is not yet enabled.".into());}
        if !["manual","guided","automatic"].contains(&mode.as_str()){return Err("Unknown generation mode".into());}
        let review_action=review_action.unwrap_or_else(||"continue".into());
        if !["continue","approve","front","left","back","right"].contains(&review_action.as_str()){return Err("Unknown review action".into());}
        validate_character_name(&name)?;
        let settings=load_settings(app.clone())?;
        settings.performance.validate()?;
        let root=checked_root(&settings.repository)?;
        if root!=expected_root{return Err("Workspace changed before dispatch.".into());}
        read_character_design(&root,&name)?;
        let dir=home(&root,&name);
        let mut slot=ACTIVE.lock().map_err(|_|"Job lock unavailable")?;reap(&mut slot);
        if slot.is_some(){return Err("Another character generation job is running.".into());}
        if !root.join("ai3d/studio_character_job.py").is_file()||!root.join("ai3d/studio_resources.py").is_file(){return Err("This workspace has an older pipeline. Select an updated AI3D checkout in Settings.".into());}
        if let Some(s)=read_state(&dir){
            if s["phase"]=="completed"{return Err("All stages completed.".into());}
            if review_action!="continue"&&s["phase"]!="view_review"{return Err("No current turnaround review.".into());}
            if s["phase"]=="running"&&scope_active(s["unit"].as_str().unwrap_or("")){return Err("This character already has a running job.".into());}
        }else if ["01_reference.png","03_shape.glb","05_painted.glb","06_game.glb","07_rigged.glb"].iter().any(|p|dir.join(p).exists()){
            return Err("Existing generated assets have no Studio checkpoint; create a new design.".into());
        }
        // Reject another live generation job even after an app restart.
        let mut warnings=vec![];
        for path in super::folders(&root.join("outputs"),&mut warnings){
            if let Some(s)=read_state(&path){
                if s["phase"]=="running"&&scope_active(s["unit"].as_str().unwrap_or("")){
                    return Err("Another generation scope is active in this workspace.".into());
                }
            }
        }
        let python=super::dependencies::model_hub_python(&app,&root)?;
        let runtimes=super::dependencies::character_runtime_paths(&app,&root)?;
        let runtime_json=serde_json::to_string(&runtimes).map_err(|e|e.to_string())?;
        if !valid_unit(&unit){return Err("Invalid queue scope identifier.".into());}
        let log=fs::OpenOptions::new().create(true).append(true).open(dir.join(LOG)).map_err(|e|e.to_string())?;
        let err=log.try_clone().map_err(|e|e.to_string())?;
        // A small bootstrap scope contains only the lightweight Python controller.
        // The shared governor refreshes actual availability and sets per-stage caps
        // before any model is loaded. Do not use a stale inventory for startup.
        let hardware=serde_json::to_value(super::hardware::snapshot()).map_err(|e|e.to_string())?;
        let total=hardware["total_ram_bytes"].as_u64().ok_or("Physical RAM detection unavailable")?;
        let available=hardware["available_ram_bytes"].as_u64().ok_or("Available RAM detection unavailable")?.min(total);
        let reserve=(settings.performance.system_ram_reserve_gib*1073741824.0) as u64;
        let envelope=if settings.performance.hardware_clamp{available.saturating_sub(reserve)}else{total};
        let requested=settings.performance.ram_budget_gib.map(|v|(v*1073741824.0) as u64).unwrap_or(total);
        let bootstrap=envelope.min(requested).min(2*1073741824);
        if bootstrap<1073741824{return Err("Insufficient available RAM for the generation controller; free memory or adjust Performance.".into());}
        let memory=format!("MemoryMax={bootstrap}");
        let performance_json=serde_json::to_string(&settings.performance).map_err(|e|e.to_string())?;
        let child=Command::new("systemd-run").args(["--user","--scope","--unit",unit.as_str(),"-p",memory.as_str(),"-p","MemorySwapMax=0"])
            .arg(python).args(["-u","-X","utf8","-m","ai3d.studio_character_job","--name",name.as_str(),"--mode",mode.as_str(),"--unit",unit.as_str(),"--runtimes",runtime_json.as_str(),"--performance",performance_json.as_str(),"--review-action",review_action.as_str()])
            .current_dir(&root).stdin(Stdio::null()).stdout(Stdio::from(log)).stderr(Stdio::from(err))
            .spawn().map_err(|e|format!("Cannot launch managed Linux generation scope: {e}"))?;
        let launched=unit.clone();
        *slot=Some(Active{child,root,name,unit,mode});Ok(launched)
}
// Query the user manager rather than treating a failed systemctl call as
// evidence that no inference process remains. Include scopes in other workspaces.
fn live_character_scopes()->Result<Vec<String>,String>{
    let out=Command::new("systemctl").args(["--user","list-units","--type=scope","--all","--no-legend","--plain","--no-pager","ai3d-character-*.scope"])
        .output().map_err(|e|format!("Cannot query managed generation scopes: {e}"))?;
    if !out.status.success(){return Err("Cannot verify managed generation scopes; queue will not dispatch.".into());}
    let text=String::from_utf8_lossy(&out.stdout);
    let mut units=vec![];
    for line in text.lines(){
        let fields:Vec<_>=line.split_whitespace().collect();
        if fields.len()>=4&&valid_unit(fields[0])&&!matches!(fields[2],"inactive"|"failed"){
            units.push(fields[0].to_owned());
        }
    }
    Ok(units)
}
pub(super) fn runner_busy(_root:&Path)->Result<bool,String>{
    let mut slot=ACTIVE.lock().map_err(|_|"Job lock unavailable")?;reap(&mut slot);
    if slot.is_some(){return Ok(true);}
    Ok(!live_character_scopes()?.is_empty())
}
pub(super) fn queue_run_status(root:&Path,name:&str,unit:&str)->Result<(String,String),String>{
    let mut slot=ACTIVE.lock().map_err(|_|"Job lock unavailable")?;reap(&mut slot);
    if slot.as_ref().is_some_and(|a|a.unit==unit&&a.root==root&&a.name==name)||live_character_scopes()?.iter().any(|u|u==unit){
        return Ok(("running".into(),"Managed generation scope is active.".into()));
    }
    if let Some(s)=read_state(&home(root,name)){
        if s["unit"].as_str()==Some(unit){
            let phase=s["phase"].as_str().unwrap_or("interrupted");
            let phase=if phase=="running"{"interrupted"}else{phase};
            return Ok((phase.into(),s["message"].as_str().unwrap_or("Worker exited.").into()));
        }
    }
    Ok(("interrupted".into(),"Worker no longer active; inspect checkpoints before resuming.".into()))
}
pub(super) fn cancel_owned_run(root:&Path,name:&str,unit:&str)->Result<(),String>{
    let mut slot=ACTIVE.lock().map_err(|_|"Job lock unavailable")?;reap(&mut slot);
    if !slot.as_ref().is_some_and(|a|a.root==root&&a.name==name&&a.unit==unit){
        return Err("This Studio session does not own the active generation scope.".into());
    }
    stop(&mut slot,Some(name))
}
#[tauri::command]
pub async fn start_character_job(app:tauri::AppHandle,name:String,mode:String,review_action:Option<String>)->Result<(),String>{
    super::inference_queue::enqueue_character(app,name,mode,review_action).await
}

fn stop(slot:&mut Option<Active>,name:Option<&str>)->Result<(),String>{
    reap(slot);
    let a=slot.as_mut().ok_or("No active Studio job")?;
    if name.is_some_and(|name|name!=a.name.as_str()){return Err("This character does not own the running job.".into());}
    let status=Command::new("systemctl").args(["--user","stop",a.unit.as_str()]).status().map_err(|e|e.to_string())?;
    if !status.success(){return Err("Could not stop the systemd scope. Check the job log and retry.".into());}
    a.child.wait().map_err(|e|e.to_string())?;
    let dir=home(&a.root,&a.name);
    let mut s=read_state(&dir).unwrap_or_else(||initial(a));
    if s["unit"].as_str()==Some(a.unit.as_str())&&s["phase"]=="running"{
        s["phase"]=json!("cancelled");s["message"]=json!("Generation scope stopped; completed checkpoints retained.");s["updated"]=json!(now());
        write_state(&dir,&s)?;
    }
    *slot=None;Ok(())
}
#[tauri::command]
pub async fn cancel_character_job(name:String)->Result<(),String>{
    tauri::async_runtime::spawn_blocking(move||{
        let mut slot=ACTIVE.lock().map_err(|_|"Job lock unavailable")?;
        stop(&mut slot,Some(&name))
    }).await.map_err(|e|e.to_string())?
}
pub fn stop_on_exit(){if let Ok(mut slot)=ACTIVE.try_lock(){if slot.is_some(){let _=stop(&mut slot,None);}}}
fn scope_usage(unit:&str)->Option<Value>{
    if !valid_unit(unit)||!cfg!(target_os="linux"){return None;}
    let out=Command::new("systemctl").args(["--user","show",unit,"--property=ControlGroup","--value"]).output().ok()?;
    if !out.status.success(){return None;}
    let raw=String::from_utf8_lossy(&out.stdout);
    let path=Path::new("/sys/fs/cgroup").join(raw.trim().strip_prefix('/')?);
    let real=path.canonicalize().ok()?;
    if !real.starts_with("/sys/fs/cgroup")||real.file_name()?.to_str()?!=unit{return None;}
    let mut values=serde_json::Map::new();
    for name in ["memory.current","memory.peak","memory.swap.current"]{
        if let Ok(text)=fs::read_to_string(real.join(name)){
            if let Ok(v)=text.trim().parse::<u64>(){values.insert(name.into(),json!(v));}
        }
    }
    Some(Value::Object(values))
}
fn log_tail(dir:&Path)->String{
    let Ok(mut f)=fs::File::open(dir.join(LOG)) else{return String::new();};
    let len=f.metadata().map(|m|m.len()).unwrap_or(0);
    let _=f.seek(SeekFrom::Start(len.saturating_sub(12000)));
    let mut bytes=vec![];let _=f.take(12000).read_to_end(&mut bytes);
    String::from_utf8_lossy(&bytes).into_owned()
}
fn preview(dir:&Path,state:&Value,image_name:Option<&str>)->Option<String>{
    let stage=state["stage"].as_str().unwrap_or("reference");
    let prefix=match stage{"views"=>"01_view_","texture-views"=>"01_hd_",_=>"01_reference"};
    let running=state["phase"]=="running";
    let mut candidates:Vec<_>=fs::read_dir(dir).ok()?.flatten().filter_map(|e|{
        let name=e.file_name().to_string_lossy().into_owned();
        let final_name=name=="01_reference.png"||["left","back","right"].iter().any(|v|name==format!("01_view_{v}.png"))||
            ["front","left","back","right"].iter().any(|v|name==format!("01_hd_{v}.png"));
        let live=name.starts_with(prefix)&&name.ends_with(".preview.png")&&running;
        let image_stage=if name.starts_with("01_view_"){"views"}else if name.starts_with("01_hd_"){"texture-views"}else{"reference"};
        let completed=state["completed"].as_array().is_some_and(|v|v.iter().any(|s|s.as_str()==Some(image_stage)));
        if let Some(requested)=image_name{
            if name!=requested||!final_name{return None;}
        }else if running{
            if !live{return None;}
        }else if !name.starts_with(prefix)||!final_name||!completed{return None;}
        let meta=e.metadata().ok()?;
        if !e.file_type().ok()?.is_file()||meta.len()>32*1024*1024{return None;}
        Some((meta.modified().ok()?,e.path()))
    }).collect();
    candidates.sort_by(|a,b|b.0.cmp(&a.0));
    for (_,path) in candidates{
        let Ok(bytes)=fs::read(path) else{continue;};
        let Ok(mut reader)=image::ImageReader::new(std::io::Cursor::new(bytes)).with_guessed_format() else{continue;};
        let mut limits=image::Limits::default();limits.max_image_width=Some(4096);limits.max_image_height=Some(4096);limits.max_alloc=Some(96*1024*1024);reader.limits(limits);
        let Ok(img)=reader.decode() else{continue;};
        let mut out=std::io::Cursor::new(Vec::new());
        if image::DynamicImage::ImageRgb8(img.thumbnail(768,1024).to_rgb8()).write_to(&mut out,image::ImageFormat::Jpeg).is_ok(){
            return Some(format!("data:image/jpeg;base64,{}",base64::engine::general_purpose::STANDARD.encode(out.into_inner())));
        }
    }
    None
}
#[tauri::command]
pub async fn character_jobs_snapshot(app:tauri::AppHandle,name:Option<String>,image_name:Option<String>,review_key:Option<String>)->Result<Value,String>{
    tauri::async_runtime::spawn_blocking(move||{
        let root=checked_root(&load_settings(app)?.repository)?;
        let mut slot=ACTIVE.lock().map_err(|_|"Job lock unavailable")?;reap(&mut slot);
        let mut active=slot.as_ref().map(|a|a.name.clone());
        let mut jobs=vec![];let mut warnings=vec![];
        for dir in super::folders(&root.join("outputs"),&mut warnings){
            if let Some(mut s)=read_state(&dir){
                let is_active=slot.as_ref().is_some_and(|a|a.root==root&&s["unit"].as_str()==Some(a.unit.as_str()));
                if s["phase"]=="running"&&!is_active{
                    if !scope_active(s["unit"].as_str().unwrap_or("")){
                        s["phase"]=json!("interrupted");s["message"]=json!("Previous worker is no longer active; resume from saved checkpoints.");
                    }else if active.is_none(){active=s["name"].as_str().map(str::to_owned);}
                }
                if s["phase"]=="running"{if let Some(usage)=scope_usage(s["unit"].as_str().unwrap_or("")){s["live_usage"]=usage;}}
                jobs.push(s);
            }
        }
        if let Some(a)=slot.as_ref(){
            if a.root==root&&!jobs.iter().any(|s|s["unit"].as_str()==Some(a.unit.as_str())){
                let mut s=jobs.iter().find(|s|s["name"].as_str()==Some(a.name.as_str())).cloned().unwrap_or_else(||initial(a));
                s["unit"]=json!(a.unit);s["mode"]=json!(a.mode);s["phase"]=json!("running");s["message"]=json!("Starting worker");
                jobs.retain(|s|s["name"].as_str()!=Some(a.name.as_str()));jobs.push(s);
            }
        }
        jobs.sort_by_key(|s|std::cmp::Reverse(s["updated"].as_u64().unwrap_or(0)));
        let (frame,log,images,review)=if let Some(name)=name{
            validate_character_name(&name)?;
            read_character_design(&root,&name)?;
            let dir=home(&root,&name);
            let state=jobs.iter().find(|s|s["name"].as_str()==Some(name.as_str())).cloned().unwrap_or(Value::Null);
            let completed=state["completed"].as_array();
            let has=|stage:&str|completed.is_some_and(|v|v.iter().any(|s|s.as_str()==Some(stage)));
            let mut images=vec![];
            for (stage,files) in [("reference",vec!["01_reference.png"]),("views",vec!["01_view_left.png","01_view_back.png","01_view_right.png"]),("texture-views",vec!["01_hd_front.png","01_hd_left.png","01_hd_back.png","01_hd_right.png"])]{
                if has(stage){images.extend(files.into_iter().filter(|f|dir.join(f).is_file()).map(str::to_owned));}
            }
            let requested=image_name.as_deref().filter(|n|images.iter().any(|v|v==n));
            let frame=if state.is_null(){None}else{preview(&dir,&state,requested).or_else(||if state["phase"]!="running"&&has("reference"){preview(&dir,&state,Some("01_reference.png"))}else{None})};
            let review=if state["phase"]=="view_review"{
                let stage=state["stage"].as_str().unwrap_or("");
                let files=match stage{
                    "views"=>vec!["01_reference.png","01_view_left.png","01_view_back.png","01_view_right.png"],
                    "texture-views"=>vec!["01_hd_front.png","01_hd_left.png","01_hd_back.png","01_hd_right.png"],
                    _=>vec![],
                };
                let key=format!("{}:{}:{}:{}",name,state["unit"],stage,state["updated"]);
                let frames=if review_key.as_deref()==Some(key.as_str()){None}else{
                    Some(files.iter().map(|f|json!({"file":f,"image":preview(&dir,&state,Some(f))})).collect::<Vec<_>>())
                };
                json!({"key":key,"stage":stage,"frames":frames})
            }else{Value::Null};
            (frame,log_tail(&dir),images,review)
        }else{(None,String::new(),vec![],Value::Null)};
        Ok(json!({"jobs":jobs,"active":active,"owned":slot.as_ref().map(|a|a.name.clone()),"preview":frame,"images":images,"review":review,"log":log,"warnings":warnings,"supported":cfg!(target_os="linux")}))
    }).await.map_err(|e|e.to_string())?
}

#[cfg(test)]
mod library_tests{
    use super::*;
    #[test]
    fn regeneration_versions_preserve_original_and_delete_archives(){
        let temp=tempfile::tempdir().unwrap();
        let root=temp.path().canonicalize().unwrap();
        let draft=super::super::CharacterDesign{name:"pilot".into(),positive_prompt:"A pilot.".into(),negative_prompt:"Extra fingers.".into(),generation:super::super::ImageGeneration::default()};
        super::super::write_character_design(&root,&draft,false).unwrap();
        let dir=root.join("outputs/pilot");
        fs::write(dir.join("07_rigged.glb"),b"original rig").unwrap();
        let result=library_action(&root,"pilot","regenerate").unwrap();
        assert_eq!(result["design"]["name"],"pilot_regen_2");
        let version=super::super::read_character_design(&root,"pilot_regen_2").unwrap();
        assert_eq!(version.positive_prompt,draft.positive_prompt);
        assert_eq!(version.negative_prompt,draft.negative_prompt);
        assert_eq!(version.generation.seed,draft.generation.seed);
        assert_eq!(fs::read(dir.join("07_rigged.glb")).unwrap(),b"original rig");
        assert!(!root.join("outputs/pilot_regen_2/07_rigged.glb").exists());
        assert_eq!(library_action(&root,"pilot","regenerate").unwrap()["design"]["name"],"pilot_regen_3");
        let removed=library_action(&root,"pilot","delete").unwrap();
        assert!(!dir.exists());
        let archived=PathBuf::from(removed["archive"].as_str().unwrap());
        assert_eq!(fs::read(archived.join("07_rigged.glb")).unwrap(),b"original rig");
        assert!(archived.join(super::super::DESIGN_FILE).is_file());
        assert!(!super::super::discover(&root).0.iter().any(|p|p.name=="pilot"));
        assert!(library_action(&root,"../pilot","delete").is_err());
    }
    #[test]
    fn running_or_unrecognized_projects_are_not_changed(){
        let temp=tempfile::tempdir().unwrap();
        let root=temp.path().canonicalize().unwrap();
        let dir=root.join("outputs/pilot");
        fs::create_dir_all(&dir).unwrap();
        assert!(library_action(&root,"pilot","delete").is_err());
        fs::write(dir.join("01_reference.png"),b"reference").unwrap();
        fs::write(dir.join(STATE),r#"{"phase":"running"}"#).unwrap();
        assert!(library_action(&root,"pilot","delete").is_err());
        assert!(library_action(&root,"pilot","regenerate").is_err());
        assert!(dir.join("01_reference.png").exists());
    }
    #[cfg(target_os="linux")]
    #[test]
    fn refuses_mutation_while_worker_holds_flock(){
        let temp=tempfile::tempdir().unwrap();
        let root=temp.path().canonicalize().unwrap();
        fs::create_dir_all(root.join("outputs/pilot")).unwrap();
        fs::write(root.join("outputs/pilot/01_reference.png"),b"reference").unwrap();
        let (_out,_held)=lock_library_workspace(&root).unwrap();
        assert!(library_action(&root,"pilot","delete").is_err());
        assert!(root.join("outputs/pilot/01_reference.png").exists());
    }
}
