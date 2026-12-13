//! Shared local GGUF runtime. Only kill children launched by this request.
use std::{path::{Path,PathBuf},process::{Child,Command,Stdio},net::{TcpStream,SocketAddr},time::{Duration,Instant},sync::{Mutex,atomic::{AtomicBool,Ordering}}};
use serde_json::Value;
use tauri::Manager;
static OWNED:Mutex<Option<Child>>=Mutex::new(None);
static EXITING:AtomicBool=AtomicBool::new(false);
pub(crate) struct Lease;
impl Drop for Lease{fn drop(&mut self){stop_owned();}}
fn stop_owned(){if let Ok(mut slot)=OWNED.lock(){if let Some(mut child)=slot.take(){let _=child.kill();let _=child.wait();}}}
pub(crate) fn stop_on_exit(){EXITING.store(true,Ordering::SeqCst);stop_owned();}
fn path_matches(id:&str,weight:&Path)->bool{
    let p=Path::new(id);p.is_absolute()&&p.canonicalize().ok().as_deref()==Some(weight)
}
fn model_id(list:&Value,weight:&Path)->Result<String,String>{
    let rows=list["data"].as_array().ok_or("Unexpected llama.cpp model list.")?;
    for row in rows{
        let Some(id)=row["id"].as_str() else{continue;};
        if path_matches(id,weight){return Ok(id.into());}
    }
    Err("Port is serving a different model or an unverifiable alias; no external server will be stopped.".into())
}
pub(crate) fn acquire(app:&tauri::AppHandle,root:&Path,port:u16,weight:&str)->Result<(String,Option<Lease>),String>{
    acquire_with_projector(app,root,port,weight,None)
}
pub(crate) fn acquire_with_projector(app:&tauri::AppHandle,root:&Path,port:u16,weight:&str,projector:Option<&str>)->Result<(String,Option<Lease>),String>{
    let projector=projector.map(|value|{
        let p=PathBuf::from(value);
        if !p.is_absolute()||!p.extension().and_then(|v|v.to_str()).is_some_and(|v|v.eq_ignore_ascii_case("gguf")){return Err("Vision projector must be an absolute GGUF path.".to_owned());}
        let p=p.canonicalize().map_err(|e|format!("Vision projector: {e}"))?;
        if !p.is_file(){return Err("Vision projector unavailable.".into());}Ok(p)
    }).transpose()?;
    let source=PathBuf::from(weight);
    if !source.is_absolute()||!source.extension().and_then(|v|v.to_str()).is_some_and(|v|v.eq_ignore_ascii_case("gguf")){return Err("Default local model must be an absolute GGUF path.".into());}
    let weight=source.canonicalize().map_err(|e|format!("Model file: {e}"))?;
    if !weight.is_file(){return Err("Model weights unavailable.".into());}
    let addr=SocketAddr::from(([127,0,0,1],port));
    let url=format!("http://127.0.0.1:{port}/v1/models");
    let client=super::inference::api_client(3)?;
    // A responding listener must be identified, never replaced or terminated.
    if TcpStream::connect_timeout(&addr,Duration::from_millis(500)).is_ok(){
        let list=super::inference::api_json(&client,&url,None)?;
        return Ok((model_id(&list,&weight)?,None));
    }
    let overrides=super::dependencies::read_overrides(app,root)?;
    let exe=if let Some(p)=overrides.get("llama"){p.clone()}else{super::locate(&["llama-server"],&super::dependencies::llama_candidates(root)).ok_or("Install or configure llama-server in Dependencies.")?};
    let exe=PathBuf::from(exe).canonicalize().map_err(|e|format!("llama-server: {e}"))?;
    if !exe.is_file(){return Err("llama-server executable unavailable.".into());}
    let logdir=app.path().app_log_dir().map_err(|e|e.to_string())?;
    std::fs::create_dir_all(&logdir).map_err(|e|e.to_string())?;
    let log=std::fs::File::create(logdir.join("llama-managed.log")).map_err(|e|e.to_string())?;
    let stderr=log.try_clone().map_err(|e|e.to_string())?;
    let mut slot=OWNED.lock().map_err(|_|"Runtime ownership lock unavailable.")?;
    if EXITING.load(Ordering::SeqCst)||slot.is_some(){return Err("Managed runtime unavailable.".into());}
    let mut command=Command::new(exe);command.arg("--model").arg(&source);
    if let Some(p)=&projector{command.arg("--mmproj").arg(p);}
    let child=command.args(["--host","127.0.0.1","--port",&port.to_string(),"--ctx-size","8192","--n-gpu-layers","99","--parallel","1"]).stdin(Stdio::null()).stdout(Stdio::from(log)).stderr(Stdio::from(stderr)).spawn().map_err(|e|format!("Could not launch llama-server: {e}"))?;
    *slot=Some(child);drop(slot);
    let lease=Lease;
    let start=Instant::now();
    while start.elapsed()<Duration::from_secs(90){
        if EXITING.load(Ordering::SeqCst){return Err("Studio is exiting.".into());}
        {let mut slot=OWNED.lock().map_err(|_|"Runtime ownership lock unavailable.")?;
         let child=slot.as_mut().ok_or("Managed server stopped.")?;
         if let Some(status)=child.try_wait().map_err(|e|e.to_string())?{return Err(format!("llama-server exited ({status}); inspect llama-managed.log."));}}
        if let Ok(list)=super::inference::api_json(&client,&url,None){return Ok((model_id(&list,&weight)?,Some(lease)));}
        std::thread::sleep(Duration::from_millis(400));
    }
    Err("llama-server readiness timed out; inspect llama-managed.log.".into())
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test] fn refuses_unrelated_model(){
        let dir=tempfile::tempdir().unwrap();let p=dir.path().join("model.gguf");std::fs::write(&p,b"test").unwrap();let p=p.canonicalize().unwrap();
        assert!(model_id(&serde_json::json!({"data":[{"id":"different"}]}),&p).is_err());
        assert_eq!(model_id(&serde_json::json!({"data":[{"id":p.to_str().unwrap()}]}),&p).unwrap(),p.to_str().unwrap());
    }
}
