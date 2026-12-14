//! Persistent single-slot dispatcher. Character execution remains in its
//! existing owned systemd scope; no arbitrary command or model is accepted.
use super::{checked_root, load_settings, read_character_design, validate_character_name, character_jobs};
use serde::{Deserialize, Serialize};
use sha2::{Digest,Sha256};
use std::{fs, path::{Path,PathBuf}, sync::{Mutex,atomic::{AtomicBool,Ordering}}, time::{Duration,SystemTime,UNIX_EPOCH}};
use tauri::Manager;
const LIMIT:usize=1000;
static LOCK:Mutex<Option<fs::File>>=Mutex::new(None);
static RESOURCE_GATE:Mutex<()>=Mutex::new(());
static EXITING:AtomicBool=AtomicBool::new(false);
static SCHEDULER_ERROR:Mutex<String>=Mutex::new(String::new());
#[derive(Clone,Debug,Serialize,Deserialize)]
struct Job {
    id:String, workspace:PathBuf, name:String, mode:String, review_action:String,
    design_digest:String, phase:String, unit:Option<String>, message:String,
    created:u64,
}
#[derive(Debug,Serialize,Deserialize)]
struct Queue { version:u32, paused:bool, jobs:Vec<Job> }
impl Default for Queue { fn default()->Self{Self{version:1,paused:false,jobs:vec![]}} }
fn now()->u64{SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_secs()}
fn live(j:&Job)->bool{matches!(j.phase.as_str(),"queued"|"starting"|"running")}
fn active(j:&Job)->bool{matches!(j.phase.as_str(),"starting"|"running")}
fn path(app:&tauri::AppHandle)->Result<PathBuf,String>{
    Ok(app.path().app_config_dir().map_err(|e|e.to_string())?.join("inference-queue.json"))
}
fn read(p:&Path)->Result<Queue,String>{
    match fs::symlink_metadata(p){
        Ok(m) if m.is_file()&&m.len()<=8*1024*1024=>{
            let q:Queue=serde_json::from_slice(&fs::read(p).map_err(|e|e.to_string())?).map_err(|e|format!("Queue file: {e}"))?;
            if q.version!=1||q.jobs.len()>LIMIT{return Err("Unsupported or oversized queue file".into());}
            Ok(q)
        }
        Ok(_)=>Err("Invalid queue file".into()),
        Err(e) if e.kind()==std::io::ErrorKind::NotFound=>Ok(Queue::default()),
        Err(e)=>Err(e.to_string()),
    }
}
fn save(p:&Path,q:&Queue)->Result<(),String>{
    let parent=p.parent().ok_or("Queue parent missing")?;
    fs::create_dir_all(parent).map_err(|e|e.to_string())?;
    let mut tmp=tempfile::NamedTempFile::new_in(parent).map_err(|e|e.to_string())?;
    serde_json::to_writer_pretty(tmp.as_file_mut(),q).map_err(|e|e.to_string())?;
    tmp.as_file().sync_all().map_err(|e|e.to_string())?;
    tmp.persist(p).map_err(|e|e.to_string())?;
    Ok(())
}
// An app-config-wide flock prevents two Linux Studio processes from dispatching
// the same queue, including when different workspaces are selected.
fn with_queue<T>(app:&tauri::AppHandle,f:impl FnOnce(&Path,&mut Queue)->Result<T,String>)->Result<T,String>{
    let mut lock=LOCK.lock().map_err(|_|"Queue lock unavailable")?;
    let p=path(app)?;
    if lock.is_none(){
        #[cfg(target_os="linux")] {
            use std::os::fd::AsRawFd;
            use std::os::unix::fs::OpenOptionsExt;
            fs::create_dir_all(p.parent().ok_or("Queue parent missing")?).map_err(|e|e.to_string())?;
            let file=fs::OpenOptions::new().read(true).write(true).create(true)
                .custom_flags(libc::O_NOFOLLOW).open(p.with_extension("lock")).map_err(|e|e.to_string())?;
            if unsafe{libc::flock(file.as_raw_fd(),libc::LOCK_EX|libc::LOCK_NB)}!=0{
                return Err("Another Studio session owns the inference queue.".into());
            }
            let mut q=read(&p)?;
            if q.jobs.iter().any(live){
                q.paused=true;
                for j in &mut q.jobs{
                    if j.phase=="starting"{
                        if j.unit.is_some(){j.phase="running".into();j.message="Checking previous dispatch scope.".into();}
                        else{j.phase="interrupted".into();j.message="Studio exited during dispatch. Inspect character checkpoints before resuming.".into();}
                    }
                }
                save(&p,&q)?;
            }
            *lock=Some(file);
        }
        #[cfg(not(target_os="linux"))] { return Err("Managed generation queue execution currently requires Linux systemd.".into()); }
    }
    let mut q=read(&p)?;
    f(&p,&mut q)
}
fn digest(root:&Path,name:&str)->Result<String,String>{
    let design=read_character_design(root,name)?;
    let bytes=serde_json::to_vec(&design).map_err(|e|e.to_string())?;
    Ok(format!("{:x}",Sha256::digest(bytes)))
}
fn next(q:&Queue,root:&Path)->Option<usize>{
    if q.paused||q.jobs.iter().any(active){return None;}
    q.jobs.iter().position(|j|j.phase=="queued"&&j.workspace==root)
}
fn reconcile(q:&mut Queue)->Result<bool,String>{
    let mut changed=false;
    for j in &mut q.jobs{
        if !matches!(j.phase.as_str(),"running"|"starting"){continue;}
        let unit=j.unit.as_deref().ok_or("Running queue job has no scope identifier")?;
        let (phase,message)=character_jobs::queue_run_status(&j.workspace,&j.name,unit)?;
        if phase!="running"||j.phase=="starting"{
            j.phase=phase;j.message=message;changed=true;
        }
    }
    Ok(changed)
}
fn tick(app:&tauri::AppHandle)->Result<(),String>{
    let Ok(_resource)=RESOURCE_GATE.try_lock() else{return Ok(());};
    if EXITING.load(Ordering::SeqCst){return Ok(());}
    with_queue(app,|p,q|{
        if reconcile(q)?{save(p,q)?;}
        let root=checked_root(&load_settings(app.clone())?.repository)?;
        let Some(i)=next(q,&root) else{return Ok(());};
        if EXITING.load(Ordering::SeqCst)||character_jobs::runner_busy(&root)?{return Ok(());}
        let j=&mut q.jobs[i];
        let check=digest(&root,&j.name);
        if check.as_ref().ok()!=Some(&j.design_digest){
            j.phase="failed".into();j.message="Saved design changed or is unavailable; submit a new job.".into();
            return save(p,q);
        }
        let unit=format!("ai3d-character-{}.scope",j.id);
        j.unit=Some(unit.clone());
        j.phase="starting".into();j.message="Preparing managed generation scope.".into();
        save(p,q)?; // write intent before spawning; interrupted dispatch is never replayed
        let j=&mut q.jobs[i];
        match character_jobs::launch_character_job(app.clone(),&root,j.name.clone(),j.mode.clone(),Some(j.review_action.clone()),unit){
            Ok(unit)=>{j.unit=Some(unit);j.phase="running".into();j.message="Managed generation scope launched.".into();}
            Err(e)=>{j.phase="failed".into();j.message=e;}
        }
        save(p,q)
    })
}
pub(super) fn start(app:tauri::AppHandle){
    if !cfg!(target_os="linux"){return;}
    std::thread::spawn(move||{
        while !EXITING.load(Ordering::SeqCst){
            let error=tick(&app).err().unwrap_or_default();
            if let Ok(mut last)=SCHEDULER_ERROR.lock(){if *last!=error&&!error.is_empty(){eprintln!("Inference queue: {error}");}*last=error;}
            std::thread::sleep(Duration::from_secs(1));
        }
    });
}
pub(super) fn stop_on_exit(){
    EXITING.store(true,Ordering::SeqCst);
    // Wait for an in-flight dispatch transaction before stopping the worker.
    if let Ok(_guard)=LOCK.lock(){}
}
pub(super) async fn enqueue_character(app:tauri::AppHandle,name:String,mode:String,review_action:Option<String>)->Result<(),String>{
    tauri::async_runtime::spawn_blocking(move||{
        validate_character_name(&name)?;
        if !matches!(mode.as_str(),"manual"|"guided"|"automatic"){return Err("Unknown generation mode".into());}
        let review_action=review_action.unwrap_or_else(||"continue".into());
        if !matches!(review_action.as_str(),"continue"|"approve"|"front"|"left"|"back"|"right"){return Err("Unknown review action".into());}
        let root=checked_root(&load_settings(app.clone())?.repository)?;
        let design_digest=digest(&root,&name)?;
        with_queue(&app,|p,q|{
            if q.jobs.iter().any(|j|live(j)&&j.workspace==root&&j.name==name){return Err("This character already has a queued or running request.".into());}
            if q.jobs.len()>=LIMIT{return Err("Queue history limit reached. Clear finished jobs in Job Manager.".into());}
            let id=format!("{}-{}",std::process::id(),SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_nanos());
            q.jobs.push(Job{id,workspace:root,name,mode,review_action,design_digest,phase:"queued".into(),unit:None,message:"Waiting for the single generation slot.".into(),created:now()});
            save(p,q)
        })
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub async fn inference_queue_snapshot(app:tauri::AppHandle)->Result<serde_json::Value,String>{
    if !cfg!(target_os="linux"){return Ok(serde_json::json!({"supported":false,"paused":true,"jobs":[]}));}
    tauri::async_runtime::spawn_blocking(move||{
        let root=checked_root(&load_settings(app.clone())?.repository)?;
        with_queue(&app,|p,q|{
            if reconcile(q)?{save(p,q)?;}
            Ok(serde_json::json!({"supported":true,"paused":q.paused,"jobs":q.jobs,"workspace":root,"scheduler_error":SCHEDULER_ERROR.lock().map(|e|e.clone()).unwrap_or_default()}))
        })
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub async fn inference_queue_action(app:tauri::AppHandle,action:String,id:Option<String>)->Result<(),String>{
    tauri::async_runtime::spawn_blocking(move||with_queue(&app,|p,q|{
        if reconcile(q)?{save(p,q)?;}
        match action.as_str(){
            "pause"=>q.paused=true,
            "resume"=>q.paused=false,
            "clear_finished"=>q.jobs.retain(live),
            "cancel"|"move_next"=>{
                let i=q.jobs.iter().position(|j|Some(j.id.as_str())==id.as_deref()).ok_or("Queue job not found")?;
                let j=&mut q.jobs[i];
                if action=="move_next"{
                    if j.phase!="queued"{return Err("Only queued requests can be promoted.".into());}
                    let j=q.jobs.remove(i);
                    let at=q.jobs.iter().position(|j|j.phase=="queued").unwrap_or(q.jobs.len());
                    q.jobs.insert(at,j);
                }else if j.phase=="queued"{
                    j.phase="cancelled".into();j.message="Cancelled before launch.".into();
                }else if j.phase=="running"{
                    character_jobs::cancel_owned_run(&j.workspace,&j.name,j.unit.as_deref().ok_or("Missing scope")?)?;
                    j.phase="cancelled".into();j.message="Owned scope stopped; checkpoints retained.".into();
                }else{return Err("Only queued or owned running jobs can be cancelled.".into());}
            }
            _=>return Err("Unknown queue action".into()),
        }
        save(p,q)
    })).await.map_err(|e|e.to_string())?
}
#[cfg(test)]
mod tests{
    use super::*;
    fn job(root:&Path,id:&str,phase:&str)->Job{Job{id:id.into(),workspace:root.into(),name:id.into(),mode:"manual".into(),review_action:"continue".into(),design_digest:String::new(),phase:phase.into(),unit:None,message:String::new(),created:0}}
    #[test] fn fifo_pause_and_single_slot(){
        let root=Path::new("/workspace");
        let mut q=Queue::default();
        q.jobs=vec![job(root,"one","queued"),job(root,"two","queued")];
        assert_eq!(next(&q,root),Some(0));
        q.jobs[0].phase="running".into();assert_eq!(next(&q,root),None);
        q.jobs[0].phase="completed".into();assert_eq!(next(&q,root),Some(1));
        q.paused=true;assert_eq!(next(&q,root),None);
    }
    #[test] fn persisted_queue_is_workspace_scoped(){
        let dir=tempfile::tempdir().unwrap();let p=dir.path().join("queue.json");
        let mut q=Queue::default();q.jobs.push(job(Path::new("/other"),"one","queued"));
        save(&p,&q).unwrap();let q=read(&p).unwrap();
        assert_eq!(q.jobs[0].id,"one");assert_eq!(next(&q,Path::new("/workspace")),None);
    }
}

pub(crate) fn reserve_reasoning(app:&tauri::AppHandle,root:&Path)->Result<std::sync::MutexGuard<'static,()>,String>{
    let guard=RESOURCE_GATE.try_lock().map_err(|_|"Another inference operation or dispatch is in progress. Retry shortly.")?;
    if EXITING.load(Ordering::SeqCst){return Err("Studio is exiting.".into());}
    #[cfg(target_os="linux")]
    with_queue(app,|p,q|{
        if reconcile(q)?{save(p,q)?;}
        if q.jobs.iter().any(active)||character_jobs::runner_busy(root)?{return Err("Character generation is active. Finish or cancel it before reasoning.".into());}Ok(())
    })?;
    #[cfg(not(target_os="linux"))]
    {let _=(app,root);return Err("Managed reasoning resource coordination currently requires Linux.".into());}
    #[cfg(target_os="linux")]
    Ok(guard)
}
